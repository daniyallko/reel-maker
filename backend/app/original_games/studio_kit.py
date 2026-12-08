"""Prepare isolated per-build engineering workspaces with reusable game craft kits and Playwright smoke helpers."""
import shutil
from pathlib import Path

from app.config import BACKEND_DIR
from app.original_games.spec import GameBlueprint

STUDIO_DIR = Path(__file__).resolve().parent.parent / "studio"
RUNTIME_KIT_PATH = STUDIO_DIR / "game_kit" / "runtime-kit.js"
SKILL_PATH = STUDIO_DIR / "skills" / "game-studio-html5" / "SKILL.md"
VENDOR_DIR = BACKEND_DIR / "assets" / "vendor"

SMOKE_TEST_PY = """import asyncio
import json
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.async_api import async_playwright


async def main():
    root = Path(__file__).resolve().parent.parent
    rel = (sys.argv[1] if len(sys.argv) > 1 else "src/index.html").lstrip("/")
    target = (root / rel).resolve()
    if not target.is_file():
        raise SystemExit(f"Missing entry file: {target}")

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"]
            )
            try:
                page = await browser.new_page(viewport={"width": 1280, "height": 720})
                errors = []
                page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
                page.on("console", lambda msg: errors.append(f"console.error: {msg.text}") if msg.type == "error" else None)
                url = f"http://127.0.0.1:{server.server_port}/{target.relative_to(root).as_posix()}"
                await page.goto(url, wait_until="load")
                await page.wait_for_timeout(300)
                before = await page.screenshot(path=str(root / "qa-title.png"))
                await page.mouse.click(640, 360)
                await page.keyboard.press("Enter")
                await page.wait_for_timeout(300)
                await page.keyboard.down("ArrowRight")
                await page.wait_for_timeout(350)
                await page.keyboard.up("ArrowRight")
                await page.keyboard.press("Space")
                await page.wait_for_timeout(350)
                after = await page.screenshot(path=str(root / "qa-active.png"))
                qa = await page.evaluate("() => globalThis.__GAME_QA__?.snapshot?.() ?? null")
                print(json.dumps({"errors": errors, "pixelsChanged": before != after, "qa": qa, "bytes": target.stat().st_size}, indent=2))
                if errors:
                    raise SystemExit(1)
            finally:
                await browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


if __name__ == "__main__":
    asyncio.run(main())
"""


def prepare_game_workspace(
    workspace: Path,
    brief: str,
    blueprint: GameBlueprint,
    *,
    existing_html: str | None = None,
    revision_instructions: str | None = None,
) -> dict[str, Path]:
    workspace.mkdir(parents=True, exist_ok=True)
    for sub in ("src", "dist", "kit", "vendor", "skills", "qa"):
        (workspace / sub).mkdir(parents=True, exist_ok=True)

    blueprint_path = workspace / "blueprint.json"
    blueprint_path.write_text(blueprint.model_dump_json(indent=2), encoding="utf-8")

    brief_path = workspace / "brief.txt"
    brief_path.write_text(brief, encoding="utf-8")

    runtime_kit = workspace / "kit" / "runtime-kit.js"
    shutil.copy2(RUNTIME_KIT_PATH, runtime_kit)

    craft_guide = workspace / "skills" / "CRAFT.md"
    shutil.copy2(SKILL_PATH, craft_guide)

    smoke_helper = workspace / "qa" / "smoke_test.py"
    smoke_helper.write_text(SMOKE_TEST_PY, encoding="utf-8")

    three_src = VENDOR_DIR / "three.min.js"
    if blueprint.rendering_stack == "threejs" and three_src.is_file():
        shutil.copy2(three_src, workspace / "vendor" / "three.min.js")

    if existing_html:
        (workspace / "src" / "index.html").write_text(existing_html, encoding="utf-8")
    if revision_instructions:
        (workspace / "revision.txt").write_text(revision_instructions, encoding="utf-8")

    return {
        "blueprint": blueprint_path,
        "brief": brief_path,
        "runtime_kit": runtime_kit,
        "craft_guide": craft_guide,
        "smoke_helper": smoke_helper,
        "vendor_dir": workspace / "vendor",
        "src_dir": workspace / "src",
        "dist_dir": workspace / "dist",
    }
