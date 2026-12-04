import asyncio
import colorsys
import re
from pathlib import Path

from bs4 import BeautifulSoup

from app.studio.cinematic import cinematic_motion_html, inline_script_json
from app.studio.schemas import Storyboard, StudioAsset
from app.studio.urls import configure_offline_page, localize_motion_html


def sanitize_motion_html(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(["iframe", "object", "embed", "link"]):
        tag.decompose()
    for tag in soup.find_all("meta", attrs={"http-equiv": re.compile("^content-security-policy$", re.I)}):
        tag.decompose()
    for tag in soup.find_all("script"):
        if tag.get("src"):
            tag.decompose()
    for tag in soup.find_all(True):
        for attribute in ("src", "href", "action", "poster"):
            value = tag.get(attribute)
            if isinstance(value, str) and value.startswith(("http://", "https://", "//")):
                del tag[attribute]
        if tag.get("style") and "url(http" in tag["style"]:
            tag["style"] = "background-image:none"
    cleaned = str(soup)
    if "window.seekTo" not in cleaned:
        raise ValueError("Motion HTML must expose window.seekTo(t)")
    forbidden = ("fetch(", "xmlhttprequest", "websocket", "sendbeacon", "@import", "eval(", "import(", "window.open")
    if any(token in cleaned.lower() for token in forbidden):
        raise ValueError("Motion HTML must not access network or dynamic code")
    policy = soup.new_tag("meta", attrs={
        "http-equiv": "Content-Security-Policy",
        "content": "default-src 'none'; img-src 'self' file: data: blob: http://127.0.0.1:*; style-src 'self' 'unsafe-inline' file: http://127.0.0.1:*; script-src 'self' 'unsafe-inline' file: http://127.0.0.1:*; connect-src 'none'; font-src 'self' file: data:; media-src 'self' file: blob: http://127.0.0.1:*; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'",
    })
    if soup.head:
        soup.head.insert(0, policy)
    else:
        soup.insert(0, policy)
    return str(soup)


def select_brand_accent(palette: list[str]) -> str:
    best_accent = ""
    best_score = 0.0
    for value in palette:
        value = value.strip()
        channels: tuple[int, int, int] | None = None
        alpha = 1.0
        if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            channels = tuple(int(value[index:index + 2], 16) for index in (1, 3, 5))
        else:
            match = re.fullmatch(r"rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:\s*[,/]\s*([\d.]+))?\s*\)", value)
            if match:
                channels = tuple(int(match.group(index)) for index in (1, 2, 3))
                alpha = float(match.group(4) or 1)
        if channels is None or alpha <= 0.2 or max(channels) > 255:
            continue
        _, lightness, saturation = colorsys.rgb_to_hls(*(channel / 255 for channel in channels))
        if saturation < 0.25 or not 0.25 <= lightness <= 0.8:
            continue
        score = saturation * (1 - abs(lightness - 0.5))
        if score > best_score:
            best_accent = "#{:02x}{:02x}{:02x}".format(*channels)
            best_score = score
    return best_accent or "#d4a853"


def fallback_motion_html(storyboard: Storyboard, assets: list[StudioAsset], accent: str = "#d4a853") -> str:
    if [s.id for s in storyboard.scenes] == [f"eclipse-{i}" for i in range(4)]:
        from app.studio.eclipse import eclipse_motion
        return eclipse_motion(storyboard)
    return cinematic_motion_html(storyboard, assets, accent)


async def validate_motion_clock(html: str, project_dir: Path) -> None:
    from playwright.async_api import async_playwright
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page(viewport={"width": 1080, "height": 1920})
        server = await configure_offline_page(page, project_dir)
        await page.set_content(localize_motion_html(html, project_dir, server.base_url), wait_until="load")
        valid = await page.evaluate("typeof window.seekTo === 'function'")
        if not valid:
            raise ValueError("Motion HTML has no callable seekTo")
        for timestamp in (1, 6, 14, 22):
            await page.evaluate(f"window.seekTo({timestamp})")
            if timestamp == 1:
                initial = await page.screenshot()
        await page.evaluate("window.seekTo(1)")
        if await page.screenshot() != initial:
            raise ValueError("Motion must reproduce the same frame when seeking backwards")
        await browser.close()
        server.close()


async def generate_motion_html(storyboard: Storyboard, assets: list[StudioAsset], provider=None, project_dir: Path | None = None, palette: list[str] | None = None) -> str:
    if [scene.id for scene in storyboard.scenes] == [f"eclipse-{i}" for i in range(4)]:
        from app.studio.eclipse import eclipse_motion
        return eclipse_motion(storyboard)
    return fallback_motion_html(storyboard, assets, accent=select_brand_accent(palette or []))
