import io
import wave

import pytest
from playwright.async_api import async_playwright

from app.studio.shot_plan import (
    CameraKeyframe,
    CameraTreatment,
    approve_shot_take,
    build_shot_plan_from_storyboard,
    compile_shot_plan_html,
    create_shot_take,
    save_shot_plan,
)
from app.studio.spatial import SpatialObject, SpatialPose, SpatialRecipe, SpatialView
from app.studio.vision import capture_keyframes
from app.studio.voice_direction import synthesize_directed_voice
from tests.studio.directed_fixtures import directed_storyboard


@pytest.mark.asyncio
async def test_spatial_take_seeks_backwards_and_keeps_geometry_when_reframed(tmp_path):
    board = directed_storyboard()
    recipe = SpatialRecipe(
        opening=SpatialView(yaw=-30), ending=SpatialView(yaw=10, zoom=1.2),
        objects=[
            SpatialObject(shape="wheel", width=380, height=380, depth=125,
                          end_pose=SpatialPose(roll=220)),
            SpatialObject(shape="box", width=420, height=100, depth=320,
                          pose=SpatialPose(y=255, z=-75), color="muted"),
        ],
    )
    plan = build_shot_plan_from_storyboard(board, "", spatial_recipes={0: recipe},
                                         shot_bodies=["/* fixture */"] * len(board.scenes))
    save_shot_plan(tmp_path, plan)
    initial = compile_shot_plan_html(tmp_path, plan)
    (tmp_path / "motion.txt").write_text(initial, encoding="utf-8")
    _, take, _ = create_shot_take(
        tmp_path, plan.shots[0].shot_id, revision=0,
        treatment=CameraTreatment(ending=CameraKeyframe(zoom=1.12)),
    )
    assert take.spatial_recipe == recipe
    approved, edits = approve_shot_take(tmp_path, plan.shots[0].shot_id, take.take_id, revision=1)
    assert edits.motion_revision is not None
    html = compile_shot_plan_html(tmp_path, approved, base_html=initial)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=.5)
        await page.set_content(html)
        stage = page.locator("#reel-spatial")
        assert await stage.locator(".sp-face").count() == 28
        assert await page.locator("img").count() == 0
        first = await stage.screenshot()
        await page.evaluate("t => window.seekTo(t)", board.scenes[0].end / 2)
        assert first != await stage.screenshot()
        await page.evaluate("window.seekTo(11)")
        assert await stage.is_hidden()
        await page.evaluate("window.seekTo(0)")
        assert await stage.screenshot() == first
        await browser.close()

    angles = {}
    middle = board.scenes[0].end / 2
    await capture_keyframes(html, tmp_path, [0, middle, 11], validate_clock=True, wheel_samples=angles)
    assert angles == {0: 0, middle: 110}


def test_voice_mood_changes_local_pacing_and_adds_timed_phrase_breaks():
    class Voice:
        def __init__(self):
            self.calls = []

        def synthesize_wav(self, phrase, wav, *, syn_config, include_alignments):
            self.calls.append((phrase, syn_config))
            wav.setparams((1, 2, 1000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\x10\x10" * 300)
            return []

    line = "Watch the wheel, then follow the shaft."
    building, reflective = Voice(), Voice()
    fast, _ = synthesize_directed_voice(building, line, voice_name="Lessac", tone="building")
    calm, _ = synthesize_directed_voice(reflective, line, voice_name="Lessac", tone="reflective", lead_ms=30)
    assert [phrase for phrase, _ in building.calls] == ["Watch the wheel,", "then follow the shaft."]
    assert building.calls[0][1].length_scale < reflective.calls[0][1].length_scale
    assert building.calls[0][1].volume > reflective.calls[0][1].volume
    with wave.open(io.BytesIO(fast), "rb") as active, wave.open(io.BytesIO(calm), "rb") as steady:
        assert active.getnframes() == 712
        assert steady.getnframes() == 870
        assert steady.readframes(30) == bytes(60)
