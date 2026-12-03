from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.studio.html_reel import ReelDesign, ReelExports, ReelNoteInput, add_note, frame_document, prepare_reel, read_edits, styled_motion
from app.studio.providers import mock_storyboard
from app.studio.schemas import StudioAsset, StudioAudio


@pytest.mark.asyncio
async def test_html_publish_and_revision_cached_export(tmp_path, monkeypatch):
    board = mock_storyboard("launch", "Fenrir")
    sound = tmp_path / "audio"
    sound.mkdir()
    voice = sound / "narration.wav"
    voice.touch()
    audio = StudioAudio(
        voice_path=voice, music_path=sound / "music.wav", captions_path=sound / "captions.ass",
        preview_url="/media/test/audio/narration.wav", durations=[1.2] * len(board.scenes),
    )
    cover = StudioAsset(id="cover", kind="thumbnail", label="Cover", url="/media/test/cover.png",
                       mime_type="image/png", local_path=tmp_path / "cover.png")
    async def encode(html, directory, storyboard, command):
        assert "Liberation Serif" in html
        assert "anullsrc=r=48000:cl=stereo" in command
        from pathlib import Path
        Path(command[-1]).write_bytes(b"mock video")

    encoder = AsyncMock(side_effect=encode)
    monkeypatch.setattr("app.studio.html_reel.stream_motion_to_ffmpeg", encoder)
    monkeypatch.setattr("app.studio.html_reel.verify_studio_video", lambda path: SimpleNamespace(valid=True))
    html = "<html><head></head><body><script>window.seekTo = (t) => t;</script></body></html>"
    output = prepare_reel(html, board, [cover], audio, tmp_path, "draft")
    assert output.html_url == f"/project/play/?id={tmp_path.name}" and not output.trailer_url
    assert not list(tmp_path.rglob("*.mp4"))
    encoder.assert_not_awaited()
    assert "link2reel-frame" in frame_document(tmp_path)

    export = ReelExports()
    design = ReelDesign(font="serif", music="none")
    first = export.start(tmp_path, design)
    assert first["status"] == "rendering"
    assert export.start(tmp_path, design) == first
    await next(iter(export.tasks.values()))
    assert export.start(tmp_path, design)["status"] == "complete"
    encoder.assert_awaited_once()


def test_frame_notes_persist_and_are_bounded(tmp_path):
    saved = add_note(tmp_path, 32, ReelNoteInput(frame=740, text="  Hold this shot.  "))
    assert saved.text == "Hold this shot."
    assert read_edits(tmp_path).notes == [saved]
    with pytest.raises(ValueError):
        add_note(tmp_path, 32, ReelNoteInput(frame=960, text="Too late"))


@pytest.mark.asyncio
async def test_export_caption_layer_seeks_with_the_same_cue_intervals():
    from playwright.async_api import async_playwright

    html = "<html><head></head><body><script>window.seekTo = (t) => t;</script></body></html>"
    cues = [{"start": 0.5, "end": 1, "text": "A chain moves."}]
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page()
            await page.set_content(styled_motion(html, ReelDesign(font="serif"), captions=cues))
            layer = page.locator("#reel-caption-layer")
            for time, expected in [(0, ""), (0.5, "A chain moves."), (1, ""), (0.5, "A chain moves.")]:
                await page.evaluate("time => window.seekTo(time)", time)
                assert (await layer.inner_text()).strip() == expected
                assert await layer.is_visible() is bool(expected)
        finally:
            await browser.close()
