"""Capture lightweight thumbnails from the same seekable composition as playback."""
import asyncio
import io

from PIL import Image
from playwright.async_api import async_playwright

from app.studio.html_reel import ReelDesign, load_motion, styled_motion
from app.studio.reel_timeline import FPS, _atomic_file, artifact_key
from app.studio.urls import configure_offline_page, localize_motion_html

_capture_lane = asyncio.Lock()


async def filmstrip(directory, font, frames):
    html = load_motion(directory)
    revision = artifact_key("stills-v1", html, font)
    folder = directory / "timeline-stills" / revision
    async with _capture_lane:
        missing = [frame for frame in frames if not (folder / f"{frame}.webp").is_file()]
        if missing:
            async with asyncio.timeout(45), async_playwright() as playwright:
                browser = await playwright.chromium.launch()
                server = await configure_offline_page(
                    page := await browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=0.15,
                                                   service_workers="block"),
                    directory,
                )
                try:
                    document = localize_motion_html(styled_motion(html, ReelDesign(font=font)), directory, server.base_url)
                    await page.set_content(document, wait_until="load")
                    for frame in missing:
                        await page.evaluate("time => window.seekTo(time)", frame / FPS)
                        with Image.open(io.BytesIO(await page.screenshot())) as image:
                            _atomic_file(folder / f"{frame}.webp", lambda pending: image.save(pending, quality=75))
                finally:
                    server.close()
                    await browser.close()
    return [{"frame": frame, "url": f"/media/{directory.name}/timeline-stills/{revision}/{frame}.webp"}
            for frame in frames]
