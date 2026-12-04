"""Persist browser-ready reels and defer encoding to explicit export requests."""
import asyncio
import hashlib
import json
import logging
import math
import re
import shutil
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Literal
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field, model_validator

from app.media.probe import media_duration
from app.studio.asset_library import inline_local_assets, load_asset_library, resolve_asset_file
from app.studio.timebase import DIRECTED_TARGET_FRAMES
from app.studio.terminal import terminal_context, terminal_event
from app.studio.audio import music_for_style
from app.studio.cinematic import inline_script_json
from app.studio.export_queue import ExportQueue, LEASE_SECONDS, WORKER_HEARTBEAT_SECONDS
from app.studio.renderer import build_mix_command, caption_cues, stream_motion_to_ffmpeg, verify_studio_video, write_ass_captions
from app.studio.reel_timeline import (
    FPS,
    ReelDesign,
    TimelineTrackItem,
    _atomic_file,
    artifact_key,
    audio_revision,
    map_captions,
    mixed_audio,
    resolve_clips,
    resolve_tracks,
    source_clips,
)
from app.studio.schemas import Storyboard, StudioAsset, StudioAudio, StudioOutput
from app.studio.shot_plan import (
    ShotPlan,
    build_shot_plan_from_storyboard,
    load_shot_plan,
    save_shot_plan,
    shot_plan_path,
)
from app.studio.urls import localize_motion_html

FONT_FAMILIES = {"original": "", "sans": "Liberation Sans", "serif": "Liberation Serif", "mono": "Liberation Mono"}


class ReelNoteInput(BaseModel):
    frame: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=2000)


class ReelNote(ReelNoteInput):
    id: str
    created_at: float
    status: Literal["open", "resolved"] = "open"


class ReelEdits(BaseModel):
    revision: int = 0
    design: ReelDesign = Field(default_factory=ReelDesign)
    notes: list[ReelNote] = Field(default_factory=list)
    undo: list[ReelDesign] = Field(default_factory=list)
    redo: list[ReelDesign] = Field(default_factory=list)
    motion_revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{20}$")
    motion_history: list[str | None] = Field(default_factory=list)


def write_json(path: Path, value: BaseModel):
    _atomic_file(path, lambda pending: pending.write_text(value.model_dump_json(indent=2), encoding="utf-8"))


def read_edits(directory: Path) -> ReelEdits:
    path = directory / "reel-edits.json"
    return ReelEdits.model_validate_json(path.read_text(encoding="utf-8")) if path.is_file() else ReelEdits()


def motion_path(directory: Path, revision: str | None) -> Path:
    if revision is None:
        return directory / "motion.txt"
    if not re.fullmatch(r"[0-9a-f]{20}", revision):
        raise ValueError("Invalid motion revision.")
    return directory.parent / ".studio-state" / directory.name / "motion" / f"{revision}.html"


def load_motion(directory: Path) -> str:
    return motion_path(directory, read_edits(directory).motion_revision).read_text(encoding="utf-8")


def add_note(directory: Path, duration: float, note: ReelNoteInput) -> ReelNote:
    if not note.text.strip() or note.frame >= math.ceil(duration * 30):
        raise ValueError("Enter a suggestion for a frame inside this reel.")
    edits = read_edits(directory)
    saved = ReelNote(id=uuid.uuid4().hex, created_at=time.time(), frame=note.frame, text=note.text.strip())
    edits.notes.append(saved)
    write_json(directory / "reel-edits.json", edits)
    return saved


def resolve_note(directory: Path, note_id: str, status: Literal["open", "resolved"]) -> ReelNote:
    edits = read_edits(directory)
    note = next((item for item in edits.notes if item.id == note_id), None)
    if note is None:
        raise LookupError("Suggestion not found.")
    note.status = status
    write_json(directory / "reel-edits.json", edits)
    return note


def has_motion(directory: Path) -> bool:
    return (
        (directory / "motion.txt").is_file()
        and (directory / "audio/narration.wav").is_file()
        and ((directory / "storyboard.json").is_file() or shot_plan_path(directory).is_file())
    )


def prepare_reel(html: str, board: Storyboard, assets: list[StudioAsset], audio: StudioAudio,
                 directory: Path, quality_mode: str, **metadata) -> StudioOutput:
    (directory / "motion.txt").write_text(html, encoding="utf-8")
    write_json(directory / "storyboard.json", board)
    if not shot_plan_path(directory).is_file():
        save_shot_plan(directory, build_shot_plan_from_storyboard(board, html, assets=assets, directory=directory))
    (directory / "audio" / "durations.json").write_text(inline_script_json(audio.durations), encoding="utf-8")
    thumbnail = next((asset for asset in assets if asset.kind == "thumbnail"), assets[-1])
    project_id = directory.name
    output = StudioOutput(
        html_url=f"/project/play/?id={project_id}", trailer_url="",
        thumbnail_url=thumbnail.url, preview_url=audio.preview_url, narration_voice=audio.narration_voice,
        title=board.title, duration=board.duration, bpm=board.bpm, scenes=board.scenes, sources=board.sources,
        script="\n\n".join(f"{scene.headline}\n{scene.narration}" for scene in board.scenes),
        style=board.style, voice=board.voice, quality_mode=quality_mode,
        claim_verification=board.claim_verification, **metadata,
    )
    output_dir = directory / "output"
    output_dir.mkdir(exist_ok=True)
    write_json(output_dir / "studio-output.json", output)
    return output


def load_board(directory: Path) -> Storyboard:
    return Storyboard.model_validate_json((directory / "storyboard.json").read_text(encoding="utf-8"))


def load_timeline_source(directory: Path) -> ShotPlan | Storyboard:
    if shot_plan_path(directory).is_file():
        return load_shot_plan(directory)
    return load_board(directory)


def source_total_frames(source: ShotPlan | Storyboard) -> int:
    return source.total_frames if isinstance(source, ShotPlan) else round(source.duration * FPS)


def load_durations(directory: Path, board: Storyboard) -> list[float]:
    import json
    durations_path = directory / "audio/durations.json"
    if durations_path.is_file():
        return json.loads(durations_path.read_text(encoding="utf-8"))
    # Older directed projects already have their measured voice segments on disk.
    result = []
    for index, scene in enumerate(board.scenes):
        audio = directory / f"audio/scene-{index:02d}.wav"
        length = scene.end - scene.start
        result.append(min(length, media_duration(audio)) if audio.is_file() else length)
    return result


def reel_cues(directory, board):
    path = directory / "audio/cues.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return [{**cue, "estimated": True} for cue in caption_cues(board, load_durations(directory, board))]


def editor_payload(directory, board, edits):
    from app.studio.continuity import evaluate_shot_continuity
    from app.studio.voice_auditions import load_voice_auditions

    plan = board if isinstance(board, ShotPlan) else (
        load_shot_plan(directory) if shot_plan_path(directory).is_file() else build_shot_plan_from_storyboard(board, directory=directory)
    )
    clips, total = resolve_clips(board, edits.design)
    cues = reel_cues(directory, board)
    audio = audio_revision(directory, edits.design, clips, board.score, board.score_version)
    verification = board.claim_verification
    if verification == "verified" and any(
        0 <= cue < len(cues) and " ".join(text.split()) != " ".join(cues[cue]["text"].split())
        for cue, text in edits.design.caption_text.items()
    ):
        verification = "pending"
    stills = []
    seeded_stills = [] if (edits.motion_revision or plan.plan_revision > 0) else sorted((directory / "audit").glob("frame-*.png"))
    for path in seeded_stills:
        match = re.fullmatch(r"frame-\d+-(\d+(?:\.\d+)?)\.png", path.name)
        if match:
            stills.append({"frame": round(float(match[1]) * FPS), "url": f"/media/{directory.name}/audit/{path.name}"})
    return {
        **edits.model_dump(), "clips": clips, "total_frames": total, "fps": FPS, "max_total_frames": DIRECTED_TARGET_FRAMES,
        "tracks": resolve_tracks(board, edits.design, clips, total),
        "source_clips": [clip.model_dump() for clip in source_clips(board)],
        "captions": map_captions(cues, clips, edits.design),
        "claim_verification": verification,
        "audio_url": f"/api/studio/projects/{directory.name}/mix/{audio}?format=aac",
        "stills": stills,
        "shot_plan": plan.model_dump(),
        "asset_library": load_asset_library(directory).model_dump(),
        "continuity": evaluate_shot_continuity(directory, plan, edits).model_dump(),
        "voice_auditions": load_voice_auditions(directory).model_dump(),
    }


TRANSITION_BRIDGE = """
window.setReelTransition = (transition, localFrame, frames = 8) => {
  const stage = document.getElementById('reel-picture') || document.getElementById('stage') || document.querySelector('.stage') || document.body;
  if (!stage) return;
  const p = frames ? Math.min(1, (localFrame + 1) / frames) : 1;
  stage.style.opacity = p < 1 && transition === 'dissolve' ? String(0.35 + 0.65 * p) : '';
  stage.style.translate = p < 1 && transition === 'whip' ? `${((1 - p) * 6).toFixed(2)}%` : '';
  stage.style.clipPath = p < 1 && transition === 'wipe' ? `inset(0 ${((1 - p) * 100).toFixed(1)}% 0 0)` : '';
};
"""


def mapped_motion(html, clips):
    mapping = inline_script_json(clips)
    soup = BeautifulSoup(html, "html.parser")
    script = soup.new_tag("script")
    script.string = f"""
(() => {{
  const sourceSeek = window.seekTo;
  const clips = {mapping};
  {TRANSITION_BRIDGE}
  window.seekTo = (time) => {{
    const frame = Math.round(time * {FPS});
    const clip = clips.find(c => frame < c.offset + (c.duration ?? (c.end - c.start))) ?? clips.at(-1);
    const clipDur = clip.duration ?? (clip.end - clip.start);
    const localF = Math.max(0, Math.min(clipDur - 1, frame - clip.offset));
    const mappedFrame = clip.picture_frames?.[localF] ?? Math.min(clip.end - 1, clip.start + localF);
    const out = sourceSeek(mappedFrame / {FPS});
    window.setReelTransition(clip.offset > 0 ? clip.transition : 'cut', localF, clip.transition_frames);
    return out;
  }};
}})();
"""
    (soup.body or soup).append(script)
    return str(soup)


FONT_BRIDGE = r"""
(() => {
const families = FAMILIES;
let active = '';
const style = document.createElement('style');
document.head.append(style);
const descriptor = Object.getOwnPropertyDescriptor(CanvasRenderingContext2D.prototype, 'font');
Object.defineProperty(CanvasRenderingContext2D.prototype, 'font', {
  ...descriptor,
  set(value) {
    const font = active && /px\s/i.test(value) ?
      value.replace(/(px\s+).*/i, '$1"' + active + '", ' + ({sans:'Arial, sans-serif', serif:'Georgia, serif', mono:'monospace'}[selection] || 'sans-serif')) : value;
    descriptor.set.call(this, font);
  },
});
let selection = 'original';
window.setReelFont = (key) => {
  selection = Object.hasOwn(families, key) ? key : 'original';
  active = families[selection];
  style.textContent = active ? 'body, body * {font-family:"' + active + '",' +
    ({sans:'Arial, sans-serif', serif:'Georgia, serif', mono:'monospace'}[selection]) + ' !important}' : '';
};
window.setReelFont(INITIAL);
"""

CAPTION_STYLE = """
#reel-caption-layer {
  position: fixed; z-index: 999; bottom: 245px; left: 76px; right: 76px;
  text-align: center; color: white; font: 700 78px/1.22 Arial, sans-serif;
  overflow-wrap: anywhere; pointer-events: none;
}
#reel-caption-layer span {
  background: #0d1015; padding: .08em .16em;
  box-decoration-break: clone; -webkit-box-decoration-break: clone;
}
"""

CAPTION_BRIDGE = r"""
let captionLayer;
let captionText;
window.setReelCaption = (text) => {
  if (!captionLayer) {
    captionLayer = document.createElement('div');
    captionLayer.id = 'reel-caption-layer';
    captionLayer.setAttribute('aria-hidden', 'true');
    captionText = document.createElement('span');
    captionLayer.append(captionText);
    document.body.append(captionLayer);
  }
  const hidden = typeof text !== 'string' || !text;
  if (captionLayer.hidden !== hidden) captionLayer.hidden = hidden;
  const value = hidden ? '' : text;
  if (captionText.textContent !== value) captionText.textContent = value;
};
"""


def timeline_overlays(directory: Path, design: ReelDesign) -> list[dict]:
    overlays = []
    for item in design.tracks:
        if item.lane == "titles" and item.label.strip():
            overlays.append(item.model_dump())
        elif item.lane == "graphics" and item.asset_id:
            try:
                path, mime = resolve_asset_file(directory, item.asset_id, item.asset_version, derivative="preview")
            except LookupError:
                continue
            if mime.startswith("image/"):
                src = inline_local_assets(path.as_uri(), directory)
                if src.startswith("data:"):
                    overlays.append({**item.model_dump(), "src": src})
    return overlays


def styled_motion(html: str, design: ReelDesign, browser=False, captions=None, overlays=()) -> str:
    soup = BeautifulSoup(html, "html.parser")
    if soup.head is None:
        head = soup.new_tag("head")
        (soup.html or soup).insert(0, head)
    script = soup.new_tag("script")
    script.string = FONT_BRIDGE.replace("FAMILIES", inline_script_json(FONT_FAMILIES)).replace("INITIAL", inline_script_json(design.font))
    if browser or captions is not None:
        style_tag = soup.new_tag("style")
        style_tag.string = CAPTION_STYLE
        soup.head.append(style_tag)
        script.string += CAPTION_BRIDGE
    if overlays:
        script.string += """
const overlays = OVERLAYS;
const overlayNodes = [];
window.setReelOverlay = (time) => {
  const frame = Math.round(time * 30);
  for (const [index, overlay] of overlays.entries()) {
    if (!overlayNodes[index]) {
      const node = document.createElement(overlay.src ? 'img' : 'div');
      if (overlay.src) {
        node.src = overlay.src; node.alt = '';
        node.style.cssText = 'position:fixed;z-index:970;top:520px;left:216px;width:648px;height:640px;object-fit:contain;pointer-events:none';
      } else {
        node.textContent = overlay.label;
        node.style.cssText = 'position:fixed;z-index:980;top:420px;left:90px;right:90px;overflow-wrap:anywhere;padding:24px;background:#13161dee;color:#fff;text-align:center;font:700 54px/1.15 Arial,sans-serif;pointer-events:none';
      }
      node.dataset.reelOverlay = overlay.id;
      document.body.append(node); overlayNodes[index] = node;
    }
    overlayNodes[index].hidden = !(frame >= overlay.start_frame && frame < overlay.end_frame);
  }
};
""".replace("OVERLAYS", inline_script_json(overlays))
    if browser:
        for tag in soup.find_all("meta", attrs={"http-equiv": re.compile("^(content-security-policy|refresh)$", re.I)}):
            tag.decompose()
        script.string += TRANSITION_BRIDGE + """
window.addEventListener('message', (event) => {
  if (event.source !== parent || typeof window.seekTo !== 'function') return;
  if (event.data?.type === 'link2reel-ping') {
    parent.postMessage({ type: 'link2reel-ready' }, '*');
    return;
  }
  if (event.data?.type !== 'link2reel-frame') return;
  const { time, font, notify, caption, transition, localFrame, transitionFrames, editTime } = event.data;
  if (font !== selection) window.setReelFont(font);
  if (typeof time === 'number' && Number.isFinite(time)) {
    window.seekTo?.(time);
    window.setReelTransition(transition, localFrame, transitionFrames);
    window.setReelOverlay?.(editTime);
    if ('caption' in event.data) window.setReelCaption(caption);
    if (notify) requestAnimationFrame(() => parent.postMessage({ type: 'link2reel-painted', time }, '*'));
  }
});
window.addEventListener('load', () => {
  if (typeof window.seekTo === 'function') parent.postMessage({ type: 'link2reel-ready' }, '*');
});
"""
    if captions is not None:
        render_captions = soup.new_tag("script")
        render_captions.string = """(() => {
  const cues = CUES;
  const seek = window.seekTo;
  window.seekTo = (time) => {
    seek(time);
    const cue = cues.find(c => time >= c.start && time < c.end);
    window.setReelCaption(cue?.text || '');
    window.setReelOverlay?.(time);
  };
})();""".replace("CUES", inline_script_json(captions))
        (soup.body or soup).append(render_captions)
    script.string += "\n})();"
    # Font interception must precede the first Canvas draw and follow any CSP meta.
    policy = soup.head.find("meta", attrs={"http-equiv": re.compile("^content-security-policy$", re.I)})
    if policy:
        policy.insert_after(script)
    else:
        soup.head.insert(0, script)
    return str(soup)


def frame_document(directory: Path) -> str:
    html = inline_local_assets(load_motion(directory), directory)
    html = localize_motion_html(html, directory, f"/media/{directory.name}")
    return styled_motion(html, ReelDesign(), browser=True, overlays=timeline_overlays(directory, read_edits(directory).design))


def standalone_motion_document(directory: Path, design: ReelDesign | None = None) -> str:
    """Build a self-contained HTML reel document sharing the editor/export frame mapping and captions."""
    source = load_timeline_source(directory)
    active_design = design if design is not None else read_edits(directory).design
    clips, _total = resolve_clips(source, active_design)
    captions = map_captions(reel_cues(directory, source), clips, active_design)
    html = inline_local_assets(load_motion(directory), directory)
    html = localize_motion_html(html, directory, f"/media/{directory.name}")
    return styled_motion(mapped_motion(html, clips), active_design, captions=captions,
                         overlays=timeline_overlays(directory, active_design))


class ExportRequest(BaseModel):
    html: str
    board: Storyboard | None = None
    shot_plan: ShotPlan | None = None
    overlays: list[dict] = Field(default_factory=list)
    design: ReelDesign
    cues: list[dict]
    durations: list[float]
    voice_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    edited: bool

    @model_validator(mode="after")
    def require_timeline_source(self):
        if self.board is None and self.shot_plan is None:
            raise ValueError("Provide a storyboard or shot plan for export.")
        return self


@lru_cache(maxsize=8)
def export_queue(root: Path) -> ExportQueue:
    return ExportQueue(root / ".studio-state" / "exports.sqlite3")


class ReelExports:
    def __init__(self, *, inline=True):
        self.inline = inline
        self.tasks: dict[tuple[str, str], asyncio.Task] = {}
        self.worker = asyncio.Semaphore(1)

    @staticmethod
    def _work_dir(directory: Path) -> Path:
        return directory.parent / ".studio-state" / directory.name / "exports"

    @classmethod
    def _voice_path(cls, directory: Path, digest: str) -> Path:
        return cls._work_dir(directory) / "inputs" / f"{digest}.wav"

    def _schedule(self, directory: Path, revision: str):
        key = (str(directory), revision)
        if key not in self.tasks:
            self.tasks[key] = asyncio.create_task(self._work(directory, revision))

    def start(self, directory: Path, design: ReelDesign, edited=False):
        html = load_motion(directory)
        plan = load_shot_plan(directory) if shot_plan_path(directory).is_file() else None
        board = load_board(directory) if (directory / "storyboard.json").is_file() else None
        source = plan or board
        if source is None:
            raise FileNotFoundError("Missing storyboard.json or shot-plan.json.")
        voice = directory / "audio/narration.wav"
        with voice.open("rb") as source_file:
            digest = hashlib.file_digest(source_file, "sha256").hexdigest()
            use_edited = edited or board is None or (plan is not None and plan.directed_motion)
            request = ExportRequest(
                html=html,
                board=board,
                shot_plan=plan,
                overlays=timeline_overlays(directory, design),
                design=design,
                edited=use_edited,
                cues=reel_cues(directory, source) if use_edited else [],
                durations=[] if use_edited else load_durations(directory, source),
                voice_digest=digest,
            )
            payload = request.model_dump_json()
            revision = artifact_key("html-reel-v7", payload)
            if not self.path(directory, revision).is_file():
                staged_voice = self._voice_path(directory, digest)
                if not staged_voice.is_file():
                    source_file.seek(0)
                    def save_voice(path):
                        with path.open("wb") as target:
                            shutil.copyfileobj(source_file, target)
                    _atomic_file(staged_voice, save_voice)
                export_queue(directory.parent).enqueue(directory.name, revision, payload)
                if self.inline:
                    self._schedule(directory, revision)
        return self.status(directory, revision)

    @staticmethod
    def path(directory: Path, revision: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{20}", revision):
            raise LookupError("Export not found")
        return directory / "output" / f"video-{revision}.mp4"

    def status(self, directory: Path, revision: str) -> dict:
        path = self.path(directory, revision)
        if path.is_file():
            return {"revision": revision, "status": "complete", "url": f"/api/studio/projects/{directory.name}/exports/{revision}/video"}
        queued = export_queue(directory.parent).status(directory.name, revision)
        if queued:
            state, reason = queued
            if state in {"queued", "running"}:
                return {"revision": revision, "status": "rendering"}
            return {"revision": revision, "status": "failed", "error": reason or "The export file is missing."}
        saved_path = self._work_dir(directory) / f"{revision}.json"
        if saved_path.is_file():
            saved = json.loads(saved_path.read_text(encoding="utf-8"))
            reason = saved.get("error") or "The export was interrupted. Download again to retry this revision."
            return {"revision": revision, "status": "failed", "error": reason}
        raise LookupError("Export not found")

    async def run_pending(self, root: Path):
        queue = export_queue(root)
        next_pulse = 0.0
        try:
            while True:
                now = time.monotonic()
                if now >= next_pulse:
                    queue.heartbeat()
                    next_pulse = now + WORKER_HEARTBEAT_SECONDS
                available = 20 - len(self.tasks)
                if available > 0:
                    for project, revision in queue.pending(limit=available):
                        self._schedule(root / project, revision)
                await asyncio.sleep(1)
        finally:
            tasks = tuple(self.tasks.values())
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _work(self, directory: Path, revision: str):
        key = (str(directory), revision)
        owner = uuid.uuid4().hex
        queue = export_queue(directory.parent)
        logger = logging.getLogger(__name__)
        try:
            async with self.worker:
                row = queue.claim(directory.name, revision, owner)
                if row is None:
                    return
                payload, enqueued_at, previous_owner = row
                task = asyncio.current_task()

                async def heartbeat():
                    while True:
                        await asyncio.sleep(LEASE_SECONDS / 3)
                        if not queue.renew(directory.name, revision, owner):
                            task.cancel()
                            return

                pulse = asyncio.create_task(heartbeat())
                try:
                    destination = self.path(directory, revision)
                    if destination.is_file():
                        queue.finish(directory.name, revision, owner, "complete")
                        return
                    if previous_owner:
                        stale = self._work_dir(directory) / f"{revision}-{previous_owner}.part.mp4"
                        stale.unlink(missing_ok=True)
                        stale.with_suffix(".ass").unlink(missing_ok=True)
                    request = ExportRequest.model_validate_json(payload)
                    wait = max(0, time.time() - enqueued_at)
                    with terminal_context(directory.parent, directory.name, f"export-{revision}"):
                        await terminal_event("export", "status", "Preparing the approved picture and audio revision.")
                        try:
                            await self._render(directory, revision, owner, request, queue, wait)
                        except Exception:
                            await terminal_event("export", "error", "The export failed. Try downloading it again.", stream="stderr")
                            raise
                        await terminal_event("export", "exit", "Export verified and ready to download.")
                except asyncio.CancelledError:
                    queue.finish(directory.name, revision, owner, "queued")
                    raise
                except Exception:
                    logger.exception("Export failed for %s revision %s", directory.name, revision)
                    queue.finish(directory.name, revision, owner, "failed",
                                 error="This revision could not be rendered. Try downloading it again.")
                finally:
                    pulse.cancel()
                    await asyncio.gather(pulse, return_exceptions=True)
        finally:
            self.tasks.pop(key, None)

    async def _render(self, directory, revision, owner, request, queue, wait):
        destination = self.path(directory, revision)
        draft = self._work_dir(directory) / f"{revision}-{owner}.part.mp4"
        captions = draft.with_suffix(".ass")
        destination.parent.mkdir(exist_ok=True)
        prepared = time.monotonic()
        html, design = request.html, request.design
        source = request.shot_plan or request.board
        voice = self._voice_path(directory, request.voice_digest)
        embedded = None
        use_edited = request.edited or request.board is None
        try:
            if use_edited:
                clips, total = resolve_clips(source, design)
                voice = await asyncio.to_thread(mixed_audio, directory, source, design, clips, total,
                                                artifact_key("export-mix", revision), source_audio=voice)
                embedded = map_captions(request.cues, clips, design)
                html = mapped_motion(html, clips)
                board = source.model_copy(update={"duration": total / FPS}) if isinstance(source, Storyboard) else Storyboard.model_construct(
                    title=source.title, style=source.style, voice=source.voice, duration=total / FPS,
                    bpm=source.bpm, scenes=source.to_scenes(), sources=source.sources, speech_style=source.speech_style,
                    directed_motion=source.directed_motion, score=source.score, score_version=source.score_version,
                    claim_verification=source.claim_verification,
                )
                command = build_mix_command(directory, board, voice, None, captions, draft, piped=True,
                                            mixed=True, embedded_captions=True)
            else:
                board = request.board
                write_ass_captions(board, request.durations, captions, font=FONT_FAMILIES[design.font])
                track = None if design.music == "none" else music_for_style(board.style if design.music == "original" else design.music)
                command = build_mix_command(directory, board, voice, track, captions, draft, piped=True)
            encode_started = time.monotonic()
            await stream_motion_to_ffmpeg(styled_motion(html, design, captions=embedded, overlays=request.overlays), directory, board, command)
            qa_started = time.monotonic()
            if use_edited:
                muted = design.voice_gain == 0 and (design.music == "none" or design.music_gain == 0)
                qa = await asyncio.to_thread(verify_studio_video, draft, board.duration, allow_silence=muted)
            else:
                qa = await asyncio.to_thread(verify_studio_video, draft)
            if not qa.valid:
                raise RuntimeError("; ".join(qa.errors))
            if not queue.finish(directory.name, revision, owner, "complete", draft=draft, destination=destination):
                return
            with (directory / "output" / "export-timing.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"revision": revision, "queue_seconds": round(wait, 3),
                                      "prepare_seconds": round(encode_started - prepared, 3),
                                      "encode_seconds": round(qa_started - encode_started, 3),
                                      "qa_seconds": round(time.monotonic() - qa_started, 3),
                                      "elapsed_seconds": round(wait + time.monotonic() - prepared, 3)}) + "\n")
        finally:
            captions.unlink(missing_ok=True)
            draft.unlink(missing_ok=True)
