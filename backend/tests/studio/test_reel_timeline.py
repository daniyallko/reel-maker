import math
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from app.studio.providers import mock_storyboard
from app.studio.motion_recipes import MotionRecipe, match_cut_offsets, recipe_body
from app.studio.reel_accuracy import check_support, evidence_passages, piper_word_timings
from app.media.probe import media_duration
from app.studio.reel_timeline import FPS, ReelDesign, _score, browser_audio, map_captions, resolve_clips, source_clips
from app.studio.schemas import SourceCitation


def test_cut_moves_picture_and_clipped_caption_together():
    board = mock_storyboard("deep_dive", "Fenrir")
    first, second, *_ = source_clips(board)
    source_start = first.start / FPS
    trim = first.model_copy(update={"start": first.start + 30, "end": first.start + 60})
    design = ReelDesign(clips=[second, trim], caption_text={0: "Updated caption"})
    clips, total = resolve_clips(board, design)
    second_duration = second.end - second.start
    assert clips[1]["offset"] == second_duration
    assert total == second_duration + 30
    cues = map_captions([{"start": source_start + 0.5, "end": source_start + 1.5, "text": "Old caption"}], clips, design)
    assert cues[0]["text"] == "Updated caption"
    assert cues[0]["start"] == pytest.approx(second_duration / FPS)
    assert cues[0]["end"] == pytest.approx(second_duration / FPS + 0.5)
    with pytest.raises(ValueError, match="unique ID"):
        resolve_clips(board, ReelDesign(clips=[first, first]))


def test_score_changes_with_variation_and_reuses_same_seed(tmp_path):
    board = mock_storyboard("deep_dive", "Fenrir")
    clips, total = resolve_clips(board, ReelDesign())
    original = _score(tmp_path, board, clips, total, 0)
    alternate = _score(tmp_path, board, clips, total, 1)
    original_again = _score(tmp_path, board, clips, total, 0)
    assert len(list((tmp_path / "audio").glob("score-*.wav"))) == 2
    assert not np.allclose(original, alternate)
    assert np.allclose(original, original_again, atol=4e-5)


def test_browser_audio_is_seekable_and_preserves_the_mix_duration(tmp_path):
    master = tmp_path / "mix-fixture.wav"
    signal = (8000 * np.sin(np.arange(36_000) * 440 * 2 * np.pi / 24_000)).astype("<i2")
    with wave.open(str(master), "wb") as wav:
        wav.setparams((2, 2, 24_000, 0, "NONE", "not compressed"))
        wav.writeframes(np.column_stack((signal, signal)).tobytes())
    compressed = browser_audio(master)
    payload = compressed.read_bytes()
    assert payload.index(b"moov") < payload.index(b"mdat")
    assert len(payload) < master.stat().st_size / 3
    assert media_duration(compressed) == pytest.approx(1.5, abs=1 / FPS)
    assert browser_audio(master) == compressed


def test_strict_claim_requires_a_quote_and_matching_unit():
    passages = evidence_passages([
        SourceCitation(url="inline://report", title="Report", claim="Overview", content="Intro. The route spans 12 km.")
    ])
    assert passages[1].locator
    shot = {"headline": "Route", "narration": "The route spans 12 km.", "source_refs": [1],
            "evidence_quotes": ["The route spans 12 km."]}
    assert check_support(shot, passages, 2, True) == [1]
    with pytest.raises(ValueError, match="Quantities"):
        check_support({**shot, "narration": "The route spans 12 mph."}, passages, 2, True)
    with pytest.raises(ValueError, match="supporting passage"):
        check_support({**shot, "source_refs": []}, passages, 2, True)
    with pytest.raises(ValueError, match="verbatim"):
        check_support({**shot, "evidence_quotes": ["The report confirms the route."]}, passages, 2, True)


def test_piper_alignment_keeps_pauses_outside_caption_words():
    alignments = [SimpleNamespace(phoneme=phoneme, num_samples=samples)
                  for phoneme, samples in [("^", 10), ("a", 40), (" ", 20), ("b", 30), ("$", 10)]]
    first, second = piper_word_timings(alignments, 100)
    assert math.isclose(first[0], 0.1) and math.isclose(first[1], 0.5)
    assert math.isclose(second[0], 0.7) and math.isclose(second[1], 1)


def test_vector_recipe_accepts_a_full_width_background_and_zero_height_line():
    recipe = MotionRecipe.model_validate({"layers": [
        {"shape": "rect", "x": 0.5, "y": 0.85, "width": 1, "height": 0.3, "color": "surface"},
        {"shape": "line", "x": 0.5, "y": 0.6, "width": 0.6, "height": 0, "angle": -30},
        {"shape": "circle", "x": 0.2, "y": 0.35, "width": 0.08, "height": 0.07, "motion": "move", "dx": 0.5},
    ]})
    assert 'ctx.ellipse' in recipe_body(recipe)


def test_neighboring_recipes_preserve_the_subject_at_the_cut():
    previous = MotionRecipe.model_validate({"layers": [
        {"shape": "rect", "x": 0.5, "y": 0.85},
        {"shape": "circle", "label": "marble", "x": 0.25, "y": 0.4, "dx": 0.3, "motion": "move"},
        {"shape": "line", "x": 0.5, "y": 0.65},
    ]})
    following = previous.model_copy(update={"layers": [
        previous.layers[0], previous.layers[1].model_copy(update={"x": 0.5, "y": 0.43}), previous.layers[2],
    ]})
    assert match_cut_offsets(previous, following)[1] == pytest.approx((0.05, -0.03))
