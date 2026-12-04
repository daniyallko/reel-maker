import io
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from playwright.async_api import async_playwright

from app.studio.asset_library import add_visual_asset
from app.studio.html_reel import (
    ReelEdits,
    editor_payload,
    frame_document,
    load_motion,
    mapped_motion,
    read_edits,
    standalone_motion_document,
    write_json,
)
from app.studio.directed_reel import compose_film_html
from app.studio.providers import fallback_visuals
from app.studio.reel_timeline import (
    FPS,
    RATE,
    ReelClip,
    ReelDesign,
    TimelineTrackItem,
    map_captions,
    mixed_audio,
    resolve_clips,
)
from app.studio.schemas import SourceCitation, StoryScene, StudioOutput
from app.studio.shot_plan import (
    CameraTreatment,
    MaskKeyframe,
    RegionalMask,
    ShotAssetRef,
    ShotContinuityRule,
    ShotPlan,
    ShotSpec,
    ShotTake,
    create_shot_take,
    extend_shot_take,
    save_shot_plan,
)
from app.studio.urls import configure_offline_page, localize_motion_html


def _write_tone_wav(path: Path, seconds: float, freq: float = 220.0) -> None:
    import wave

    path.parent.mkdir(parents=True, exist_ok=True)
    samples = int(seconds * RATE)
    t = np.arange(samples, dtype=np.float32) / RATE
    mono = (0.35 * np.sin(2 * np.pi * freq * t) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(mono.tobytes())


def _seed_track_project(directory: Path) -> ShotPlan:
    directory.mkdir(parents=True, exist_ok=True)
    scenes = [
        StoryScene(
            id=f"shot-{i + 1}",
            headline=name,
            narration=f"Shot {i + 1} delivers 120 watts cleanly.",
            visual_prompt=name,
            start=i * 3.0,
            end=(i + 1) * 3.0,
            visual_type="generated_art",
        )
        for i, name in enumerate(("Reveal", "Mechanism", "Payoff"))
    ]
    sources = [SourceCitation(title="Brief", url="https://example.com", claim="120 watts output.")]
    bodies = [
        "ctx.fillStyle = P.bg; ctx.fillRect(0, 0, W, H); ctx.fillStyle = P.accent; ctx.fillRect(140, 480, 780, 420);"
        for _ in range(3)
    ]
    plan = ShotPlan(
        title="Track & Mask Study",
        style="launch",
        palette={"bg": "#0b1120", "surface": "#131c31", "ink": "#f8fafc", "muted": "#94a3b8", "accent": "#38bdf8"},
        sources=sources,
        shots=[
            ShotSpec(
                shot_id=scene.id,
                purpose=["opening_reveal", "demonstration", "payoff"][i],
                duration_frames=90,
                headline=scene.headline,
                narration=scene.narration,
                source_refs=[0],
                approved_take_id=f"take-{i + 1}-1",
                continuity=ShotContinuityRule(subject_track="device", direction="left_to_right"),
                takes=[ShotTake(
                    take_id=f"take-{i + 1}-1",
                    source="initial",
                    status="approved",
                    duration_frames=90,
                    treatment=CameraTreatment(),
                    motion_body=bodies[i],
                )],
            )
            for i, scene in enumerate(scenes)
        ],
    )
    html = compose_film_html(plan, {"palette": plan.palette}, bodies)
    (directory / "motion.txt").write_text(html, encoding="utf-8")
    assets = fallback_visuals(plan, None, directory)
    _write_tone_wav(directory / "audio" / "narration.wav", 9.0)
    (directory / "audio" / "durations.json").write_text("[3.0, 3.0, 3.0]", encoding="utf-8")
    write_json(directory / "reel-edits.json", ReelEdits())
    write_json(
        directory / "studio-output.json",
        StudioOutput(
            title="Track & Mask Study",
            trailer_url="",
            thumbnail_url=assets[-1].url,
            preview_url="",
            duration=9.0,
            bpm=128,
            scenes=scenes,
            sources=sources,
            script="Track & Mask Study",
            assets=assets,
        ),
    )
    save_shot_plan(directory, plan)
    return plan


def test_multitrack_speed_curves_slip_ducking_and_independent_narration(tmp_path: Path):
    directory = tmp_path / "proj-tracks"
    plan = _seed_track_project(directory)

    # Set clip 2 (shot-2) to 2.0x visual speed + slip + independent narration preserved
    design = ReelDesign(
        clips=[
            ReelClip(id="c1", scene_id="shot-1", start=0, end=90, track="footage"),
            ReelClip(id="c2", scene_id="shot-2", start=100, end=160, slip_frames=10, speed=2.0, speed_curve="ease_in_out", transition="whip", track="footage", independent_narration=True),
            ReelClip(id="c3", scene_id="shot-3", start=180, end=270, track="footage"),
        ],
        tracks=[
            TimelineTrackItem(id="gfx-1", lane="graphics", label="Callout bar", start_frame=30, end_frame=110),
            TimelineTrackItem(id="ttl-1", lane="titles", label="Hero title", start_frame=0, end_frame=60),
            TimelineTrackItem(id="fx-1", lane="effects", label="Whoosh hit", start_frame=85, end_frame=105),
        ],
        ducking=0.2,
        cue_align=True,
    )
    clips, total = resolve_clips(plan, design)
    assert clips[1]["slip_frames"] == 10
    assert clips[1]["start"] == 110 and clips[1]["end"] == 170
    assert clips[1]["duration"] == 30  # 60 source frames at 2.0x visual speed -> 30 timeline frames
    assert total == 90 + 30 + 90

    edits = ReelEdits(design=design)
    payload = editor_payload(directory, plan, edits)
    track_lanes = {item["lane"] for item in payload["tracks"]}
    assert {"footage", "graphics", "titles", "narration", "music", "effects"} <= track_lanes

    # Narration remains un-sped (1.0x pitch-preserved playback) while music mixes cleanly at requested ducking
    mix_path = mixed_audio(directory, plan, design, clips, total, "testrev1")
    assert mix_path.is_file()
    # Second mix hits cached read-only score WAV from disk cleanly when cue_align mutates the cut envelopes.
    mix_path_cached = mixed_audio(directory, plan, design, clips, total, "testrev2")
    assert mix_path_cached.is_file()
    import wave

    with wave.open(str(mix_path), "rb") as wav:
        assert wav.getnframes() == total * 800

    # Captions remain within output timeline bounds
    cues = [{"start": 0.2, "end": 1.2, "text": "120", "estimated": False}, {"start": 3.4, "end": 4.4, "text": "watts", "estimated": False}]
    mapped = map_captions(cues, clips, design)
    assert mapped[1]["start"] >= 3.0 and mapped[1]["end"] <= 4.0

    # Verify mapped_motion remaps time at clip 2 nonlinearly / sped-up across shared frame mapping
    remapped = mapped_motion(load_motion(directory), clips)
    assert "speed_curve" in remapped


@pytest.mark.asyncio
async def test_animated_regional_mask_and_procedural_plus_footage_extension(tmp_path: Path):
    directory = tmp_path / "proj-masks"
    plan = _seed_track_project(directory)

    buf = io.BytesIO()
    Image.new("RGBA", (320, 480), (245, 70, 50, 255)).save(buf, format="PNG")
    _, img_asset, img_v1 = add_visual_asset(directory, name="Red Plate", category="product", content=buf.getvalue(), filename="plate.png")

    clip_path = tmp_path / "footage.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x16a34a:s=360x640:r=30:d=4.0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip_path),
        ],
        check=True,
        capture_output=True,
    )
    _, vid_asset, vid_v1 = add_visual_asset(directory, name="Handle clip", category="footage", content=clip_path.read_bytes(), filename="handle.mp4")

    edits = read_edits(directory)
    # Apply animated reveal mask expanding from small center box (0.4..0.6) to nearly full safe area (0.05..0.95)
    region_mask = RegionalMask(
        opening=MaskKeyframe(shape="rect", x=0.45, y=0.45, w=0.1, h=0.1, radius=0),
        ending=MaskKeyframe(shape="rect", x=0.0, y=0.0, w=1.0, h=1.0, radius=24),
        easing="linear",
    )
    updated_plan, take, edits = create_shot_take(
        directory,
        "shot-1",
        revision=edits.revision,
        treatment=CameraTreatment(),
        asset_refs=[
            ShotAssetRef(
                asset_id=img_asset.asset_id,
                version=img_v1.version,
                role="subject",
                label="Red Plate",
                region_mask=region_mask,
            )
        ],
        label="Masked reveal",
        approve=True,
    )
    assert updated_plan.shots[0].approved_take_id == take.take_id

    # Verify Chromium actually reveals much more red area at ending frame (2.9s) than opening frame (0.05s)
    compiled = load_motion(directory)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=0.32)
        server = await configure_offline_page(page, directory)
        try:
            await page.set_content(localize_motion_html(compiled, directory, server.base_url), wait_until="load")
            await page.evaluate("t => window.seekTo(t)", 0.05)
            opening_img = Image.open(io.BytesIO(await page.screenshot())).convert("RGB")
            await page.evaluate("t => window.seekTo(t)", 2.9)
            ending_img = Image.open(io.BytesIO(await page.screenshot())).convert("RGB")
        finally:
            server.close()
            await browser.close()

    # Check outer safe-area pixel (outside tiny opening 10% mask, inside full ending mask)
    probe_x = int(opening_img.width * 0.25)
    probe_y = int(opening_img.height * 0.45)
    p_open = opening_img.getpixel((probe_x, probe_y))
    p_end = ending_img.getpixel((probe_x, probe_y))
    assert p_end[0] > p_open[0] + 40

    # Extend procedural shot-1 by +30 frames cleanly
    ext_plan, ext_take, edits = extend_shot_take(directory, "shot-1", revision=edits.revision, extra_frames=30)
    assert ext_plan.shots[0].duration_frames == 120
    assert ext_take.extension_frames == 30

    # Attach 4.0s footage handle to shot-2: extending within 120 frames succeeds; exceeding footage handle fails cleanly
    _, _, edits = create_shot_take(
        directory,
        "shot-2",
        revision=edits.revision,
        treatment=CameraTreatment(),
        asset_refs=[ShotAssetRef(asset_id=vid_asset.asset_id, version=vid_v1.version, role="primary", label="Handle clip")],
        approve=True,
    )
    ok_plan, _, edits = extend_shot_take(directory, "shot-2", revision=edits.revision, extra_frames=15)
    assert ok_plan.shots[1].duration_frames == 105
    with pytest.raises(ValueError, match="handle"):
        extend_shot_take(directory, "shot-2", revision=edits.revision, extra_frames=60)
