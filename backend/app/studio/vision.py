import asyncio
from math import ceil
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat
from playwright.async_api import async_playwright
from pydantic import BaseModel

from app.studio.motion import sanitize_motion_html
from app.studio.schemas import Storyboard
from app.studio.urls import configure_offline_page, localize_motion_html

MAX_REVISIONS = 1


def rendered_contact_sheet(video: Path, storyboard: Storyboard, project_dir: Path) -> Path:
    import cv2
    times = director_review_times(storyboard)
    sheet = Image.new("RGB", (1080, ceil(len(times) / 3) * 640))
    capture = cv2.VideoCapture(str(video))
    try:
        for index, timestamp in enumerate(times):
            capture.set(cv2.CAP_PROP_POS_MSEC, timestamp * 1000)
            ok, frame = capture.read()
            if not ok:
                raise ValueError(f"Could not decode review frame at {timestamp}s")
            rgb = cv2.cvtColor(cv2.resize(frame, (360, 640)), cv2.COLOR_BGR2RGB)
            sheet.paste(Image.fromarray(rgb), (index % 3 * 360, index // 3 * 640))
    finally:
        capture.release()
    path = project_dir / "audit" / "contact-sheet.png"
    path.parent.mkdir(exist_ok=True)
    sheet.save(path)
    return path


class CriterionScore(BaseModel):
    criterion: str
    score: int


class VisionAudit(BaseModel):
    passed: bool
    issues: list[str]
    scores: list[CriterionScore] = []
    patched_html: str | None = None


REQUIRED_CRITERIA = frozenset({
    "typography/contrast",
    "safe-zone compliance",
    "editorial craft",
    "visual momentum",
    "narrative alignment",
    "asset relevance",
})


def director_review_times(storyboard: Storyboard, include_cuts: bool = False) -> list[float]:
    midpoints = sorted({round((scene.start + scene.end) / 2, 3) for scene in storyboard.scenes})
    extras = sorted({0.6, 1.0, round(storyboard.duration - 0.5, 3)} - set(midpoints))
    if getattr(storyboard, "timing_version", 1) == 2:
        extras.extend([0.0, 0.3])
        extras.extend(scene.start + event.frame / 30 for scene in storyboard.scenes for event in scene.events)
    if include_cuts:
        for scene in storyboard.scenes[1:]:
            first_frame = ceil(scene.start * 30 - 1e-7)
            extras.extend([(first_frame - 1) / 30, first_frame / 30])
    return sorted(set(midpoints + extras))


def validate_vision_audit(audit: VisionAudit) -> VisionAudit:
    criteria = [score.criterion for score in audit.scores]
    if len(criteria) != 6 or set(criteria) != REQUIRED_CRITERIA or len(set(criteria)) != 6:
        raise ValueError("Vision response must contain exactly six unique criteria")
    if any(score.score < 1 or score.score > 10 for score in audit.scores):
        raise ValueError("Vision scores must be between 1 and 10")
    return audit.model_copy(update={"passed": all(score.score >= 8 for score in audit.scores)})


def require_passing_audit(audit: VisionAudit, quality_mode: str = "strict") -> None:
    threshold = 7 if quality_mode == "draft" else 8
    try:
        audit = validate_vision_audit(audit)
    except ValueError as error:
        raise RuntimeError(f"Visual audit did not pass the six-criterion {threshold}/10 render gate: {{}}") from error
    scores = {score.criterion: score.score for score in audit.scores}
    if any(score < threshold for score in scores.values()):
        raise RuntimeError(f"Visual audit did not pass the six-criterion {threshold}/10 render gate: {scores}")


def require_unaudited_allowed(quality_mode: str) -> None:
    if quality_mode != "draft":
        raise RuntimeError("AI visual review is required in strict quality mode")


def should_use_unaudited_fallback(quality_mode: str, attempt: int) -> bool:
    return quality_mode == "draft" and attempt >= MAX_REVISIONS


def review_label_for(audit: VisionAudit | None, quality_mode: str) -> str | None:
    if quality_mode != "draft":
        return None
    if audit is None or not audit.scores or any(score.score < 8 for score in audit.scores):
        return "Unreviewed draft"
    return None


class MotionFrameError(ValueError):
    def __init__(self, time, message):
        super().__init__(f"Frame at {time:.3f}s failed: {message}")
        self.time = time


def build_contact_sheet(frames, path, columns=3):
    contact = Image.new("RGB", (columns * 360, ceil(len(frames) / columns) * 640), "#05060a")
    draw = ImageDraw.Draw(contact)
    for index, frame in enumerate(frames):
        with Image.open(frame) as source:
            image = source.convert("RGB").resize((360, 640), Image.Resampling.LANCZOS)
        x = (index % columns) * 360
        y = (index // columns) * 640
        contact.paste(image, (x, y))
        timestamp = frame.stem.rsplit("-", 1)[-1]
        draw.text((x + 20, y + 18), f"t={timestamp}s", fill="#d4a853")
    contact.save(path, "PNG")
    return path


def review_sheets(directory, times, selected_times=None, *, frames_per_sheet=9):
    selected = set(selected_times) if selected_times is not None else set(times)
    frames = [directory / f"frame-{index:02d}-{timestamp:.3f}.png" for index, timestamp in enumerate(times)
              if timestamp in selected]
    columns = 4 if frames_per_sheet > 9 else 3
    return tuple(build_contact_sheet(frames[start:start + frames_per_sheet],
                                     directory / f"review-{start // frames_per_sheet}.png", columns=columns)
                 for start in range(0, len(frames), frames_per_sheet))


def motion_diagnostics(board: Storyboard, directory: Path, times: list[float]) -> list[dict]:
    frames: dict[str, list[Image.Image]] = {}
    for index, time in enumerate(times):
        scene = next((scene for scene in board.scenes if time < scene.end), board.scenes[-1])
        path = directory / "audit" / f"frame-{index:02d}-{time:.3f}.png"
        with Image.open(path) as image:
            frame = image.crop((80, 340, 1000, 1510)).convert("RGB").resize((80, 100))
        frames.setdefault(scene.id, []).append(frame)
    report = []
    for scene_id, samples in frames.items():
        max_detail = max(max(ImageStat.Stat(sample).stddev) for sample in samples)
        max_change = max((max(ImageStat.Stat(ImageChops.difference(a, b)).mean)
                          for a, b in zip(samples, samples[1:])), default=0)
        report.append({"id": scene_id, "samples": len(samples), "body_detail": round(max_detail, 2),
                       "adjacent_sample_change": round(max_change, 2)})
    return report


async def capture_keyframes(html: str, project_dir: Path, times: list[float], validate_clock: bool = False,
                            wheel_samples: dict[float, int] | None = None) -> Path:
    audit_dir = project_dir / "audit"
    audit_dir.mkdir(parents=True, exist_ok=True)
    frames: list[Path] = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page(viewport={"width": 1080, "height": 1920}, service_workers="block")
        server = await configure_offline_page(page, project_dir)
        try:
            await page.set_content(localize_motion_html(html, project_dir, server.base_url), wait_until="load")
            if validate_clock and not await page.evaluate("typeof window.seekTo === 'function'"):
                raise ValueError("Motion HTML has no callable seekTo")
            for index, timestamp in enumerate(times):
                try:
                    await page.evaluate("time => window.seekTo(time)", timestamp)
                except Exception as error:
                    if not validate_clock:
                        raise
                    raise MotionFrameError(timestamp, str(error)) from error
                path = audit_dir / f"frame-{index:02d}-{timestamp:.3f}.png"
                await page.screenshot(path=str(path))
                frames.append(path)
                if wheel_samples is not None:
                    angle = await page.evaluate("""() => {
                        const wheel = document.querySelector('#reel-spatial [data-spatial-shape="wheel"]');
                        if (!wheel) return null;
                        const matrix = new DOMMatrix(getComputedStyle(wheel).transform);
                        return Math.round((Math.atan2(matrix.m12, matrix.m11) * 180 / Math.PI + 360) % 360);
                    }""")
                    if angle is not None:
                        wheel_samples[timestamp] = angle % 360
            if validate_clock and times:
                await page.evaluate("time => window.seekTo(time)", times[0])
                if frames[0].read_bytes() != await page.screenshot():
                    raise MotionFrameError(times[0], "Motion must reproduce the same frame when seeking backwards")
        finally:
            await browser.close()
            server.close()
    return await asyncio.to_thread(build_contact_sheet, frames, audit_dir / "contact-sheet.png")
