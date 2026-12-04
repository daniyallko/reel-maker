import io
import subprocess
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from playwright.async_api import async_playwright

from app.events import EventBus
from app.main import app, dashboard, project_access, settings
from app.project_access import actor_id
from app.schemas import ProjectStatus
from app.studio.api import manager
from app.studio.asset_library import (
    AssetLibrary,
    LookSettings,
    add_visual_asset,
    create_look_asset,
    load_asset_library,
    resolve_asset_file,
)
from app.studio.html_reel import ReelEdits, frame_document, load_motion, standalone_motion_document, write_json
from app.studio.jobs import StudioJob
from app.studio.directed_reel import compose_film_html
from app.studio.providers import fallback_visuals
from app.studio.schemas import SourceCitation, Storyboard, StoryScene, StudioAsset, StudioAudio, StudioOutput
from app.studio.shot_plan import (
    CameraKeyframe,
    CameraTreatment,
    ShotAssetRef,
    ShotContinuityRule,
    ShotPlan,
    ShotSpec,
    ShotTake,
    approve_shot_take,
    create_shot_take,
    load_shot_plan,
    save_shot_plan,
    set_shot_lock,
)
from app.studio.urls import configure_offline_page, localize_motion_html


def _png_bytes(color: tuple[int, int, int], size: tuple[int, int] = (320, 480)) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGBA", size, color + (255,))
    img.save(buf, format="PNG")
    return buf.getvalue()


def _seed_asset_project(directory: Path) -> ShotPlan:
    directory.mkdir(parents=True, exist_ok=True)
    scenes = [
        StoryScene(
            id=f"shot-{i + 1}",
            headline=headline,
            narration=f"Narration line {i + 1} reports 240 Hz tracking and 14 ms shutter lock.",
            visual_prompt=headline,
            start=i * 3.0,
            end=(i + 1) * 3.0,
            visual_type="generated_art",
        )
        for i, headline in enumerate(("Reveal rig", "Measure tracking", "Confirm payoff"))
    ]
    sources = [SourceCitation(id=1, title="Spec", url="https://example.com/spec", claim="240 Hz tracking and 14 ms shutter lock.")]
    bodies = [
        f"""
        ctx.fillStyle = P.bg;
        ctx.fillRect(0, 0, W, H);
        ctx.fillStyle = P.accent;
        ctx.fillRect(140, {460 + i * 70}, 780, 420);
        """
        for i in range(3)
    ]
    shots = [
        ShotSpec(
            shot_id=f"shot-{i + 1}",
            purpose=["opening_reveal", "demonstration", "payoff"][i],
            duration_frames=90,
            headline=scene.headline,
            narration=scene.narration,
            approved_take_id=f"take-{i + 1}-1",
            continuity=ShotContinuityRule(subject_track="camera-rig", direction="left_to_right"),
            takes=[
                ShotTake(
                    take_id=f"take-{i + 1}-1",
                    source="initial",
                    status="approved",
                    label="Initial",
                    duration_frames=90,
                    treatment=CameraTreatment(),
                    motion_body=bodies[i].strip(),
                )
            ],
        )
        for i, scene in enumerate(scenes)
    ]
    plan = ShotPlan(
        title="Optical Rig",
        style="launch",
        palette={"bg": "#0b1120", "surface": "#131c31", "ink": "#f8fafc", "muted": "#94a3b8", "accent": "#38bdf8"},
        sources=sources,
        shots=shots,
    )
    html = compose_film_html(plan, {"palette": plan.palette}, bodies)
    (directory / "motion.txt").write_text(html, encoding="utf-8")
    assets = fallback_visuals(plan, None, directory)
    voice = directory / "audio" / "narration.wav"
    voice.parent.mkdir(parents=True, exist_ok=True)
    voice.write_bytes(b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\xc0]\x00\x00\x80\xbb\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00")
    output = StudioOutput(
        title="Optical Rig",
        trailer_url="",
        thumbnail_url=assets[-1].url,
        preview_url="",
        duration=9.0,
        bpm=128,
        scenes=scenes,
        sources=sources,
        script="Optical Rig",
        assets=assets,
    )
    (directory / "audio" / "durations.json").write_text("[3.0, 3.0, 3.0]", encoding="utf-8")
    write_json(directory / "reel-edits.json", ReelEdits())
    write_json(directory / "studio-output.json", output)
    save_shot_plan(directory, plan)
    return plan, output


def test_project_asset_library_versioning_and_derivatives(tmp_path: Path):
    directory = tmp_path / "proj-assets"
    directory.mkdir()

    lib1, asset1, v1 = add_visual_asset(
        directory,
        name="Hero Lidar",
        category="product",
        content=_png_bytes((220, 40, 40), (600, 900)),
        filename="lidar.png",
        tags=["hero", "lidar"],
    )
    assert len(lib1.assets) == 1
    assert asset1.category == "product"
    assert v1.version == "v1"
    orig_path, orig_mime = resolve_asset_file(directory, asset1.asset_id, "v1", derivative="original")
    thumb_path, thumb_mime = resolve_asset_file(directory, asset1.asset_id, "v1", derivative="thumb")
    assert orig_path.is_file() and orig_mime == "image/png"
    assert thumb_path.is_file() and thumb_mime == "image/webp"

    # Update the same asset ID to v2 without overwriting v1.
    lib2, asset2, v2 = add_visual_asset(
        directory,
        name="Hero Lidar",
        category="product",
        content=_png_bytes((30, 200, 90), (600, 900)),
        filename="lidar-v2.png",
        asset_id=asset1.asset_id,
        note="Matte anodized finish",
    )
    assert len(lib2.assets) == 1
    assert asset2.latest_version == "v2"
    v1_path, _ = resolve_asset_file(directory, asset1.asset_id, "v1", derivative="original")
    v2_path, _ = resolve_asset_file(directory, asset1.asset_id, "v2", derivative="original")
    assert v1_path != v2_path and v1_path.is_file() and v2_path.is_file()

    # Reusable SVG vector graphic and reusable Look preset
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120"><circle cx="60" cy="60" r="48" fill="#38bdf8"/></svg>'
    _, gfx, gfx_v1 = add_visual_asset(directory, name="Reticle Vector", category="graphic", content=svg, filename="reticle.svg")
    assert gfx_v1.original.media_type == "image/svg+xml"
    assert resolve_asset_file(directory, gfx.asset_id, "v1", derivative="original")[0].is_file()

    look = LookSettings(name="Warm Tungsten", font="serif", exposure=1.18, contrast=1.12, saturation=1.15, temperature=0.45, accent="#f59e0b")
    lib3, look_asset, look_v1 = create_look_asset(directory, name="Warm Tungsten", look=look)
    assert look_asset.category == "look"
    assert look_v1.look is not None and look_v1.look.temperature == pytest.approx(0.45)

    with pytest.raises(LookupError):
        resolve_asset_file(directory, asset1.asset_id, "../v1")
    with pytest.raises(ValueError):
        add_visual_asset(directory, name="Bad SVG", category="graphic", content=b"<svg><script>alert(1)</script></svg>", filename="bad.svg")


def test_bounded_video_asset_inspection(tmp_path: Path):
    directory = tmp_path / "proj-video"
    directory.mkdir()
    clip_path = tmp_path / "sample.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x1e293b:s=360x640:r=30:d=1.2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip_path),
        ],
        check=True,
        capture_output=True,
    )
    _, asset, ver = add_visual_asset(
        directory,
        name="Turntable Clip",
        category="footage",
        content=clip_path.read_bytes(),
        filename="turntable.mp4",
    )
    assert ver.original.width == 360 and ver.original.height == 640
    assert ver.original.duration_seconds and ver.original.duration_seconds == pytest.approx(1.2, abs=0.2)
    thumb, mime = resolve_asset_file(directory, asset.asset_id, ver.version, derivative="thumb")
    assert thumb.is_file() and mime == "image/webp"


@pytest.mark.asyncio
async def test_shot_parallax_layers_and_look_render_across_frame_standalone_and_playwright(tmp_path: Path):
    directory = tmp_path / "proj-layers"
    plan, _ = _seed_asset_project(directory)

    _, bg_asset, bg_v1 = add_visual_asset(directory, name="Backdrop Slate", category="place", content=_png_bytes((240, 60, 40)), filename="bg.png")
    _, fg_asset, fg_v1 = add_visual_asset(directory, name="Subject Badge", category="prop", content=_png_bytes((250, 220, 40)), filename="fg.png")

    warm_look = LookSettings(name="Amber Grade", exposure=1.22, contrast=1.15, saturation=1.2, temperature=0.6)
    _, _, _, = create_look_asset(directory, name="Amber Grade", look=warm_look)

    edits = json_rev = None
    from app.studio.html_reel import read_edits

    edits = read_edits(directory)
    updated_plan, take, edits = create_shot_take(
        directory,
        "shot-1",
        revision=edits.revision,
        treatment=CameraTreatment(
            opening=CameraKeyframe(focus_x=0.5, focus_y=0.5, zoom=1.0, pan_x=0.0, pan_y=0.0),
            ending=CameraKeyframe(focus_x=0.5, focus_y=0.5, zoom=1.18, pan_x=-0.06, pan_y=0.04),
            easing="ease_in_out",
        ),
        asset_refs=[
            ShotAssetRef(asset_id=bg_asset.asset_id, version=bg_v1.version, role="background", label="Backdrop"),
            ShotAssetRef(asset_id=fg_asset.asset_id, version=fg_v1.version, role="foreground", label="Badge", mask="rounded", opacity=0.88),
        ],
        look=warm_look,
        label="Layered warm take",
        approve=True,
    )
    assert updated_plan.shots[0].approved_take_id == take.take_id
    assert len(updated_plan.shots[0].approved_take().asset_refs) == 2

    # Adjacent shots must keep their original approved takes cleanly
    assert updated_plan.shots[1].approved_take_id == "take-2-1"
    assert updated_plan.shots[2].approved_take_id == "take-3-1"

    # Frame document and standalone HTML inline local data URIs so sandboxed browser iframes render with no network calls
    frame_html = frame_document(directory)
    standalone_html = standalone_motion_document(directory)
    assert "data:image/" in frame_html
    assert "data:image/" in standalone_html
    assert bg_asset.asset_id in frame_html

    # Playwright screenshot check: shot 1 renders attached orange/gold layers inside the safe area
    # while shot 2 keeps its clean blue procedural look.
    compiled = load_motion(directory)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=0.32)
        server = await configure_offline_page(page, directory)
        try:
            await page.set_content(localize_motion_html(compiled, directory, server.base_url), wait_until="load")
            await page.evaluate("t => window.seekTo(t)", 0.5)
            shot1_img = Image.open(io.BytesIO(await page.screenshot())).convert("RGB")
            await page.evaluate("t => window.seekTo(t)", 3.5)
            shot2_img = Image.open(io.BytesIO(await page.screenshot())).convert("RGB")
        finally:
            server.close()
            await browser.close()

    # Sample center pixel inside safe area: shot 1 reflects red/amber layered assets; shot 2 remains cyan/slate
    c1 = shot1_img.getpixel((shot1_img.width // 2, shot1_img.height // 2))
    c2 = shot2_img.getpixel((shot2_img.width // 2, shot2_img.height // 2))
    assert c1[0] > c1[2] + 30
    assert c2[2] >= c2[0]


@pytest.mark.asyncio
async def test_asset_library_http_routes_and_access_control(tmp_path: Path, monkeypatch):
    project_id = "proj-asset-api"
    project_dir = tmp_path / project_id
    plan, output = _seed_asset_project(project_dir)

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "deploy_origin_secret", "origin-secret")
    monkeypatch.setattr(settings, "access_team_domain", "https://team.cloudflareaccess.com")
    monkeypatch.setattr(settings, "access_audience", "aud")

    async def fake_verify(assertion, issuer, audience):
        return actor_id(issuer, assertion) if assertion in {"owner", "viewer"} else None

    monkeypatch.setattr(dashboard, "verify", fake_verify)
    store = project_access(tmp_path / ".studio-state" / "projects.sqlite3")
    store.register(project_id, "studio", actor_id(settings.access_team_domain, "owner"))
    store.set_grant(project_id, actor_id(settings.access_team_domain, "viewer"), "viewer")

    manager.jobs.clear()
    manager.jobs[project_id] = StudioJob(
        id=project_id,
        source_url="inline://brief",
        style=plan.style,
        voice=plan.voice,
        directory=project_dir,
        events=EventBus(project_id),
        status=ProjectStatus.COMPLETE,
        output=output,
    )

    owner_headers = {"X-Reel-Origin-Secret": "origin-secret", "X-Reel-Dashboard-Assertion": "owner"}
    viewer_headers = {"X-Reel-Origin-Secret": "origin-secret", "X-Reel-Dashboard-Assertion": "viewer"}

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            res = await client.post(
                f"/api/studio/projects/{project_id}/assets",
                files={"file": ("prop.png", _png_bytes((20, 180, 140)), "image/png")},
                data={"name": "Grip Handle", "category": "prop", "tags": "hardware,hero"},
                headers=owner_headers,
            )
            assert res.status_code == 200
            body = res.json()
            asset_id = body["asset"]["asset_id"]
            version = body["asset"]["latest_version"]

            look_res = await client.post(
                f"/api/studio/projects/{project_id}/assets/looks",
                json={"name": "Crisp Studio", "look": {"name": "Crisp Studio", "contrast": 1.2, "saturation": 1.1, "temperature": -0.2}},
                headers=owner_headers,
            )
            assert look_res.status_code == 200

            thumb_url = f"/api/studio/projects/{project_id}/assets/{asset_id}/versions/{version}/content?derivative=thumb"
            assert (await client.get(thumb_url, headers=viewer_headers)).status_code == 404
            thumb_res = await client.get(thumb_url, headers=owner_headers)
            assert thumb_res.status_code == 200
            assert thumb_res.headers["content-type"].startswith("image/webp")

            denied = await client.post(
                f"/api/studio/projects/{project_id}/assets/looks",
                json={"name": "Illegal", "look": {"name": "Illegal"}},
                headers=viewer_headers,
            )
            assert denied.status_code == 404

            snap = (await client.get(f"/api/studio/projects/{project_id}/edit", headers=owner_headers)).json()
            attach_res = await client.post(
                f"/api/studio/projects/{project_id}/shots/shot-2/takes?revision={snap['revision']}",
                json={
                    "treatment": snap["shot_plan"]["shots"][1]["takes"][0]["treatment"],
                    "asset_refs": [{"asset_id": asset_id, "version": version, "role": "subject", "label": "Grip Handle"}],
                    "look": {"name": "Crisp Studio", "contrast": 1.2, "saturation": 1.1, "temperature": -0.2},
                    "label": "With prop",
                    "approve": True,
                },
                headers=owner_headers,
            )
            assert attach_res.status_code == 200
            updated_snap = attach_res.json()
            assert len(updated_snap["asset_library"]["assets"]) >= 2
            assert updated_snap["shot_plan"]["shots"][1]["asset_refs"][0]["asset_id"] == asset_id
    finally:
        manager.jobs.clear()
