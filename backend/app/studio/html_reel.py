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
from pydantic import BaseModel, Field

from app.media.probe import media_duration
from app.studio.audio import music_for_style
from app.studio.cinematic import inline_script_json
from app.studio.export_queue import ExportQueue, LEASE_SECONDS, WORKER_HEARTBEAT_SECONDS
from app.studio.renderer import build_mix_command, caption_cues, stream_motion_to_ffmpeg, verify_studio_video, write_ass_captions
from app.studio.reel_timeline import (
    FPS, ReelDesign, _atomic_file, artifact_key, audio_revision, map_captions, mixed_audio, resolve_clips, source_clips,
)
from app.studio.schemas import Storyboard, StudioAsset, StudioAudio, StudioOutput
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
    return all((directory / name).is_file() for name in ("motion.txt", "storyboard.json", "audio/narration.wav"))


def prepare_reel(html: str, board: Storyboard, assets: list[StudioAsset], audio: StudioAudio,
                 directory: Path, quality_mode: str, **metadata) -> StudioOutput:
    (directory / "motion.txt").write_text(html, encoding="utf-8")
    write_json(directory / "storyboard.json", board)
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
    seeded_stills = [] if edits.motion_revision else sorted((directory / "audit").glob("frame-*.png"))
    for path in seeded_stills:
        match = re.fullmatch(r"frame-\d+-(\d+(?:\.\d+)?)\.png", path.name)
        if match:
            stills.append({"frame": round(float(match[1]) * FPS), "url": f"/media/{directory.name}/audit/{path.name}"})
    return {
        **edits.model_dump(), "clips": clips, "total_frames": total,
        "source_clips": [clip.model_dump() for clip in source_clips(board)],
        "captions": map_captions(cues, clips, edits.design),
        "claim_verification": verification,
        "audio_url": f"/api/studio/projects/{directory.name}/mix/{audio}?format=aac",
        "stills": stills,
    }


def mapped_motion(html, clips):
    mapping = inline_script_json(clips)
    soup = BeautifulSoup(html, "html.parser")
    script = soup.new_tag("script")
    script.string = f"""
(() => {{
  const sourceSeek = window.seekTo;
  const clips = {mapping};
  window.seekTo = (time) => {{
    const frame = Math.round(time * {FPS});
    const clip = clips.find(c => frame < c.offset + c.end - c.start) ?? clips.at(-1);
    return sourceSeek((clip.start + Math.min(clip.end - clip.start - 1, frame - clip.offset)) / {FPS});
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


def styled_motion(html: str, design: ReelDesign, browser=False, captions=None) -> str:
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
    if browser:
        for tag in soup.find_all("meta", attrs={"http-equiv": re.compile("^(content-security-policy|refresh)$", re.I)}):
            tag.decompose()
        script.string += """
window.addEventListener('message', (event) => {
  if (event.source !== parent || typeof window.seekTo !== 'function') return;
  if (event.data?.type === 'link2reel-ping') {
    parent.postMessage({ type: 'link2reel-ready' }, '*');
    return;
  }
  if (event.data?.type !== 'link2reel-frame') return;
  const { time, font, notify, caption } = event.data;
  if (font !== selection) window.setReelFont(font);
  if (typeof time === 'number' && Number.isFinite(time)) {
    window.seekTo?.(time);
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
    html = load_motion(directory)
    html = localize_motion_html(html, directory, f"/media/{directory.name}")
    return styled_motion(html, ReelDesign(), browser=True)


class ExportRequest(BaseModel):
    html: str
    board: Storyboard
    design: ReelDesign
    cues: list[dict]
    durations: list[float]
    voice_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    edited: bool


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
        board = load_board(directory)
        voice = directory / "audio/narration.wav"
        with voice.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
            request = ExportRequest(html=html, board=board, design=design, edited=edited,
                                    cues=reel_cues(directory, board) if edited else [],
                                    durations=[] if edited else load_durations(directory, board), voice_digest=digest)
            payload = request.model_dump_json()
            revision = artifact_key("html-reel-v7", payload)
            if not self.path(directory, revision).is_file():
                staged_voice = self._voice_path(directory, digest)
                if not staged_voice.is_file():
                    source.seek(0)
                    def save_voice(path):
                        with path.open("wb") as target:
                            shutil.copyfileobj(source, target)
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
                    await self._render(directory, revision, owner, request, queue, wait)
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
        html, board, design = request.html, request.board, request.design
        voice = self._voice_path(directory, request.voice_digest)
        embedded = None
        try:
            if request.edited:
                clips, total = resolve_clips(board, design)
                voice = await asyncio.to_thread(mixed_audio, directory, board, design, clips, total,
                                                artifact_key("export-mix", revision), source_audio=voice)
                embedded = map_captions(request.cues, clips, design)
                html = mapped_motion(html, clips)
                board = board.model_copy(update={"duration": total / FPS})
                command = build_mix_command(directory, board, voice, None, captions, draft, piped=True,
                                            mixed=True, embedded_captions=True)
            else:
                write_ass_captions(board, request.durations, captions, font=FONT_FAMILIES[design.font])
                track = None if design.music == "none" else music_for_style(board.style if design.music == "original" else design.music)
                command = build_mix_command(directory, board, voice, track, captions, draft, piped=True)
            encode_started = time.monotonic()
            await stream_motion_to_ffmpeg(styled_motion(html, design, captions=embedded), directory, board, command)
            qa_started = time.monotonic()
            if request.edited:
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
