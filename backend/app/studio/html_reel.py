"""Persist browser-ready reels and defer encoding to explicit export requests."""
import asyncio
import hashlib
import json
import math
import re
import time
import uuid
from pathlib import Path
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from app.media.probe import media_duration
from app.studio.audio import music_for_style
from app.studio.cinematic import inline_script_json
from app.studio.renderer import build_mix_command, caption_cues, stream_motion_to_ffmpeg, verify_studio_video, write_ass_captions
from app.studio.reel_timeline import (
    FPS, ReelDesign, _atomic_file, audio_revision, map_captions, mixed_audio, resolve_clips, source_clips,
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


class ReelEdits(BaseModel):
    revision: int = 0
    design: ReelDesign = Field(default_factory=ReelDesign)
    notes: list[ReelNote] = Field(default_factory=list)


def write_json(path: Path, value: BaseModel):
    _atomic_file(path, lambda pending: pending.write_text(value.model_dump_json(indent=2), encoding="utf-8"))


def read_edits(directory: Path) -> ReelEdits:
    path = directory / "reel-edits.json"
    return ReelEdits.model_validate_json(path.read_text(encoding="utf-8")) if path.is_file() else ReelEdits()


def add_note(directory: Path, duration: float, note: ReelNoteInput) -> ReelNote:
    if not note.text.strip() or note.frame >= math.ceil(duration * 30):
        raise ValueError("Enter a suggestion for a frame inside this reel.")
    edits = read_edits(directory)
    saved = ReelNote(id=uuid.uuid4().hex, created_at=time.time(), frame=note.frame, text=note.text.strip())
    edits.notes.append(saved)
    write_json(directory / "reel-edits.json", edits)
    return saved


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
        html_url=f"/project/{project_id}/play", trailer_url="",
        thumbnail_url=thumbnail.url, preview_url=audio.preview_url, narration_voice=audio.narration_voice,
        title=board.title, duration=board.duration, bpm=board.bpm, scenes=board.scenes, sources=board.sources,
        script="\n\n".join(f"{scene.headline}\n{scene.narration}" for scene in board.scenes),
        style=board.style, voice=board.voice, quality_mode=quality_mode, **metadata,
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
    audio = audio_revision(directory, edits.design, clips)
    stills = []
    for path in sorted((directory / "audit").glob("frame-*.png")):
        match = re.fullmatch(r"frame-\d+-(\d+(?:\.\d+)?)\.png", path.name)
        if match:
            stills.append({"frame": round(float(match[1]) * FPS), "url": f"/media/{directory.name}/audit/{path.name}"})
    return {
        **edits.model_dump(), "clips": clips, "total_frames": total,
        "source_clips": [clip.model_dump() for clip in source_clips(board)],
        "captions": map_captions(cues, clips, edits.design),
        "audio_url": f"/api/studio/projects/{directory.name}/mix/{audio}",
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


def styled_motion(html: str, design: ReelDesign, browser=False) -> str:
    soup = BeautifulSoup(html, "html.parser")
    if soup.head is None:
        head = soup.new_tag("head")
        (soup.html or soup).insert(0, head)
    script = soup.new_tag("script")
    script.string = FONT_BRIDGE.replace("FAMILIES", inline_script_json(FONT_FAMILIES)).replace("INITIAL", inline_script_json(design.font))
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
  const { time, font, notify } = event.data;
  if (font !== selection) window.setReelFont(font);
  if (typeof time === 'number' && Number.isFinite(time)) {
    window.seekTo?.(time);
    if (notify) requestAnimationFrame(() => parent.postMessage({ type: 'link2reel-painted', time }, '*'));
  }
});
window.addEventListener('load', () => {
  if (typeof window.seekTo === 'function') parent.postMessage({ type: 'link2reel-ready' }, '*');
});
"""
    script.string += "\n})();"
    # Font interception must precede the first Canvas draw and follow any CSP meta.
    policy = soup.head.find("meta", attrs={"http-equiv": re.compile("^content-security-policy$", re.I)})
    if policy:
        policy.insert_after(script)
    else:
        soup.head.insert(0, script)
    return str(soup)


def frame_document(directory: Path) -> str:
    html = (directory / "motion.txt").read_text(encoding="utf-8")
    html = localize_motion_html(html, directory, f"/media/{directory.name}")
    return styled_motion(html, ReelDesign(), browser=True)


class ReelExports:
    def __init__(self):
        self.tasks: dict[tuple[str, str], asyncio.Task] = {}
        self.errors: dict[tuple[str, str], str] = {}
        self.worker = asyncio.Semaphore(1)

    def start(self, directory: Path, design: ReelDesign, edited=False):
        html = (directory / "motion.txt").read_text(encoding="utf-8")
        board = (directory / "storyboard.json").read_text(encoding="utf-8")
        voice = (directory / "audio/narration.wav").stat()
        cue_path = directory / "audio/cues.json"
        cues = cue_path.read_text(encoding="utf-8") if cue_path.is_file() else ""
        revision = hashlib.sha256(
            (html + board + cues + design.model_dump_json() + f"{voice.st_mtime_ns}:{voice.st_size}:html-reel-v4:{edited}").encode()
        ).hexdigest()[:20]
        key = (str(directory), revision)
        if not self.path(directory, revision).is_file() and key not in self.tasks:
            self.errors.pop(key, None)
            self.tasks[key] = asyncio.create_task(self._render(directory, revision, html, design, edited))
        return self.status(directory, revision)

    @staticmethod
    def path(directory: Path, revision: str) -> Path:
        if not re.fullmatch(r"[\da-f]{20}", revision):
            raise LookupError("Export not found")
        return directory / "output" / f"video-{revision}.mp4"

    def status(self, directory: Path, revision: str) -> dict:
        path = self.path(directory, revision)
        key = (str(directory), revision)
        if path.is_file():
            return {"revision": revision, "status": "complete", "url": f"/api/studio/projects/{directory.name}/exports/{revision}/video"}
        if key in self.errors:
            return {"revision": revision, "status": "failed", "error": self.errors[key]}
        if key in self.tasks:
            return {"revision": revision, "status": "rendering"}
        raise LookupError("Export not found")

    async def _render(self, directory: Path, revision: str, html: str, design: ReelDesign, edited=False):
        key = (str(directory), revision)
        destination = self.path(directory, revision)
        draft = destination.with_suffix(".part.mp4")
        captions = destination.with_suffix(".ass")
        queued = time.monotonic()
        try:
            async with self.worker:
                wait = time.monotonic() - queued
                board = load_board(directory)
                if edited:
                    clips, total = resolve_clips(board, design)
                    audio = audio_revision(directory, design, clips)
                    voice = await asyncio.to_thread(mixed_audio, directory, board, design, clips, total, audio)
                    cues = map_captions(reel_cues(directory, board), clips, design)
                    html = mapped_motion(html, clips)
                    board = board.model_copy(update={"duration": total / FPS})
                    write_ass_captions(board, [], captions, font=FONT_FAMILIES[design.font], cues=cues)
                    command = build_mix_command(directory, board, voice, None, captions, draft, piped=True, mixed=True)
                else:
                    durations = await asyncio.to_thread(load_durations, directory, board)
                    write_ass_captions(board, durations, captions, font=FONT_FAMILIES[design.font])
                    track = None if design.music == "none" else music_for_style(board.style if design.music == "original" else design.music)
                    command = build_mix_command(directory, board, directory / "audio/narration.wav", track, captions, draft, piped=True)
                await stream_motion_to_ffmpeg(styled_motion(html, design), directory, board, command)
                qa = await asyncio.to_thread(verify_studio_video, draft, board.duration) if edited else await asyncio.to_thread(verify_studio_video, draft)
                if not qa.valid:
                    raise RuntimeError("; ".join(qa.errors))
                draft.replace(destination)
                with (directory / "output" / "export-timing.jsonl").open("a", encoding="utf-8") as log:
                    log.write(json.dumps({"revision": revision, "queue_seconds": round(wait, 3),
                                          "elapsed_seconds": round(time.monotonic() - queued, 3)}) + "\n")
        except Exception as exc:
            self.errors[key] = str(exc) or type(exc).__name__
        finally:
            captions.unlink(missing_ok=True)
            draft.unlink(missing_ok=True)
            self.tasks.pop(key, None)
