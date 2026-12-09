"""Independent production-sandboxed Playwright behavioral QA, thumbnail, and contact-sheet builder."""
import asyncio
import base64
import html as html_lib
import io
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat
from playwright.async_api import Error as PlaywrightError, async_playwright

from app.original_games.spec import QAControlAction
from app.studio.urls import configure_offline_page

CHROMIUM_ARGS = [
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-webgl",
    "--ignore-gpu-blocklist",
]


@dataclass
class QAReport:
    passed: bool
    issues: list[str] = field(default_factory=list)
    console_errors: int = 0
    canvas_changed: bool = False
    verified_frames: int = 0
    contact_sheet_path: Path = field(default_factory=Path)
    thumbnail_data_url: str = ""
    qa_snapshots: list[dict] = field(default_factory=list)


def _image_metrics(path_a: Path, path_b: Path) -> tuple[float, float]:
    with Image.open(path_a) as img_a, Image.open(path_b) as img_b:
        w, h = img_a.size
        pad_x, pad_y = min(24, w // 12), min(24, h // 12)
        box = (pad_x, pad_y, w - pad_x, h - pad_y)
        rgb_a = img_a.convert("RGB").crop(box).resize((320, 180))
        rgb_b = img_b.convert("RGB").crop(box).resize((320, 180))
        detail = max(ImageStat.Stat(rgb_b).stddev)
        diff = max(ImageStat.Stat(ImageChops.difference(rgb_a, rgb_b)).mean)
        return detail, diff


def _build_contact_sheet_and_thumb(frames: list[tuple[str, Path]], out_dir: Path) -> tuple[Path, str]:
    header_h = 24
    sheet = Image.new("RGB", (1280, 2 * (360 + header_h)), "#0a0f18")
    draw = ImageDraw.Draw(sheet)
    for index, (label, path) in enumerate(frames[:4]):
        with Image.open(path) as img:
            tile = img.convert("RGB").resize((640, 360), Image.Resampling.LANCZOS)
        x = (index % 2) * 640
        band_y = (index // 2) * (360 + header_h)
        draw.rectangle([x, band_y, x + 639, band_y + header_h - 1], fill="#090d14")
        draw.text((x + 12, band_y + 6), label, fill="#8fe7d2")
        sheet.paste(tile, (x, band_y + header_h))
    sheet_path = out_dir / "qa-sheet.png"
    sheet.save(sheet_path, "PNG")

    thumb_src = frames[min(2, len(frames) - 1)][1]
    with Image.open(thumb_src) as thumb_img:
        thumb = thumb_img.convert("RGB").resize((960, 540), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        thumb.save(buf, "JPEG", quality=82)
    thumb_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    return sheet_path, thumb_url


def _host_document(game_html: str) -> str:
    escaped = html_lib.escape(game_html, quote=True)
    return (
        "<!doctype html><html><head><style>html,body{margin:0;padding:0;width:100%;height:100%;overflow:hidden;background:#080b12;}"
        "iframe{width:100%;height:100%;border:0;display:block;}</style></head>"
        f"<body><iframe id='game-frame' sandbox='allow-scripts' allow='fullscreen; autoplay' srcdoc=\"{escaped}\"></iframe></body></html>"
    )


KEY_ALIASES = {
    " ": "Space",
    "space": "Space",
    "spacebar": "Space",
    "enter": "Enter",
    "return": "Enter",
    "esc": "Escape",
    "escape": "Escape",
    "left": "ArrowLeft",
    "arrowleft": "ArrowLeft",
    "right": "ArrowRight",
    "arrowright": "ArrowRight",
    "up": "ArrowUp",
    "arrowup": "ArrowUp",
    "down": "ArrowDown",
    "arrowdown": "ArrowDown",
    "shift": "Shift",
    "tab": "Tab",
}


def _normalize_key(raw: str) -> str:
    token = raw.split("/")[0].split(",")[0].strip()
    mapped = KEY_ALIASES.get(token.lower())
    if mapped:
        return mapped
    if len(token) == 1 and token.isalpha():
        return f"Key{token.upper()}"
    if len(token) == 1 and token.isdigit():
        return f"Digit{token}"
    return token or "Space"


async def _focus_iframe(page) -> None:
    try:
        await page.locator("#game-frame").focus(timeout=2000)
        child_frame = page.frames[-1] if len(page.frames) > 1 else page.main_frame
        await child_frame.evaluate("() => window.focus?.()")
    except PlaywrightError:
        pass


async def _read_qa_snapshot(page, stage: str, snapshots: list[dict]) -> None:
    child_frame = page.frames[-1] if len(page.frames) > 1 else page.main_frame
    try:
        snap = await child_frame.evaluate("() => globalThis.__GAME_QA__?.snapshot?.() ?? null")
        if isinstance(snap, dict):
            snapshots.append({**snap, "stage": stage})
    except Exception:
        pass


async def _capture_frame(page, path: Path) -> None:
    await page.screenshot(path=str(path), animations="allow", timeout=20000)


async def _drive_scenario(page, frame, action: QAControlAction):
    if action.action == "click_center":
        await page.mouse.click(640, 360)
    elif action.action == "click_start":
        btn = frame.locator(
            "button:has-text('Start'):visible, button:has-text('Play'):visible, "
            "[data-action='start']:visible, button:has-text('Launch'):visible"
        ).first
        clicked = False
        try:
            if await btn.count() and await btn.is_visible():
                await btn.click(timeout=2500)
                clicked = True
        except (PlaywrightError, ValueError):
            clicked = False
        if not clicked:
            await page.mouse.click(640, 360)
    elif action.action == "pointer_move":
        await page.mouse.move(460, 300)
        await page.mouse.down()
        await page.mouse.move(820, 420, steps=6)
        await page.mouse.up()
    elif action.action == "key" and action.key:
        await _focus_iframe(page)
        key = _normalize_key(action.key)
        try:
            await page.keyboard.down(key)
        except PlaywrightError:
            key = "Space"
            await page.keyboard.down(key)
        await page.wait_for_timeout(action.hold_ms)
        try:
            await page.keyboard.up(key)
        except PlaywrightError:
            pass
        return
    await page.wait_for_timeout(min(600, action.hold_ms))


async def verify_game_html(
    game_html: str,
    work_dir: Path,
    scenarios: list[QAControlAction] | None = None,
    *,
    deadline_seconds: float = 120.0,
) -> QAReport:
    qa_dir = work_dir / ".qa"
    qa_dir.mkdir(parents=True, exist_ok=True)
    issues: list[str] = []
    console_errors: list[str] = []
    frames: list[tuple[str, Path]] = []
    snapshots: list[dict] = []

    steps = list(scenarios or [
        QAControlAction(action="click_start", hold_ms=250),
        QAControlAction(action="key", key="Enter", hold_ms=150),
        QAControlAction(action="key", key="ArrowRight", hold_ms=320),
        QAControlAction(action="key", key="Space", hold_ms=200),
    ])

    try:
        async with async_playwright() as playwright:
            browser = None
            server = None
            try:
                async with asyncio.timeout(deadline_seconds):
                    browser = await playwright.chromium.launch(args=CHROMIUM_ARGS)
                    page = await browser.new_page(viewport={"width": 1280, "height": 720}, service_workers="block")
                    server = await configure_offline_page(page, qa_dir)
                    page.on("pageerror", lambda err: console_errors.append(f"pageerror: {err}"))
                    page.on("console", lambda msg: console_errors.append(f"console.error: {msg.text}") if msg.type == "error" else None)
                    page.on(
                        "requestfailed",
                        lambda req: console_errors.append(f"blocked request: {req.url}")
                        if not req.url.startswith(("about:", "data:", "blob:"))
                        else None,
                    )
                    await page.set_content(_host_document(game_html), wait_until="load")
                    await page.wait_for_timeout(350)

                    frame = page.frame_locator("#game-frame")
                    p1 = qa_dir / "01-title.png"
                    await _capture_frame(page, p1)
                    frames.append(("01 Title", p1))
                    await _read_qa_snapshot(page, "01 Title", snapshots)

                    try:
                        box = await frame.locator("canvas, svg, main, body").first.bounding_box(timeout=5000)
                    except PlaywrightError:
                        box = None
                    if not box or box["width"] < 200 or box["height"] < 150:
                        issues.append("Game render surface is missing or collapsed.")

                    await _drive_scenario(page, frame, steps[0])
                    p2 = qa_dir / "02-start.png"
                    await _capture_frame(page, p2)
                    frames.append(("02 Start", p2))

                    for step in steps[1:]:
                        await _drive_scenario(page, frame, step)
                        await page.wait_for_timeout(120)

                    p3 = qa_dir / "03-active.png"
                    await _capture_frame(page, p3)
                    frames.append(("03 Active", p3))
                    await _read_qa_snapshot(page, "03 Active", snapshots)

                    await page.mouse.click(640, 360)
                    await page.keyboard.down("KeyD")
                    await page.wait_for_timeout(250)
                    await page.keyboard.up("KeyD")
                    await page.keyboard.press("KeyR")
                    await page.wait_for_timeout(200)
                    p4 = qa_dir / "04-action.png"
                    await _capture_frame(page, p4)
                    frames.append(("04 Restart / Late", p4))
                    await _read_qa_snapshot(page, "04 Restart / Late", snapshots)
            finally:
                if server is not None:
                    server.close()
                if browser is not None:
                    await browser.close()
    except (TimeoutError, PlaywrightError) as exc:
        issues.append(f"Playwright QA aborted cleanly before completion ({type(exc).__name__}).")
        sheet_path, thumb_url = (
            await asyncio.to_thread(_build_contact_sheet_and_thumb, frames, qa_dir)
            if frames
            else (Path(), "")
        )
        return QAReport(
            passed=False,
            issues=issues,
            console_errors=len(console_errors),
            canvas_changed=False,
            verified_frames=len(frames),
            contact_sheet_path=sheet_path,
            thumbnail_data_url=thumb_url,
            qa_snapshots=snapshots,
        )

    detail_start, diff_start = _image_metrics(frames[0][1], frames[1][1])
    detail_active, diff_active = _image_metrics(frames[0][1], frames[2][1])
    detail_late, diff_late = _image_metrics(frames[1][1], frames[2][1])
    max_detail = max(detail_start, detail_active, detail_late)
    canvas_changed = max(diff_start, diff_active, diff_late) > 0.35

    if max_detail < 2.0:
        issues.append("Rendered game viewport appears blank or flat across frames.")
    if not canvas_changed:
        issues.append("Game visuals remained frozen and did not respond to simulated player input.")
    if console_errors:
        issues.extend(console_errors[:5])

    sheet_path, thumb_url = await asyncio.to_thread(_build_contact_sheet_and_thumb, frames, qa_dir)
    return QAReport(
        passed=not issues,
        issues=issues,
        console_errors=len(console_errors),
        canvas_changed=canvas_changed,
        verified_frames=len(frames),
        contact_sheet_path=sheet_path,
        thumbnail_data_url=thumb_url,
        qa_snapshots=snapshots,
    )
