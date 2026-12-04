from pathlib import Path

import pytest

from app.studio.providers import (
    MockStudioProvider,
)
from app.studio.schemas import HarvestResult, SourceBundle, SourceCitation
from app.studio.sources import ingest_text
from app.studio.urls import sample_site_url








def test_storyboard_prompt_requires_evidence_for_every_claim():
    from app.studio.providers import build_storyboard_prompt

    harvest = HarvestResult(
        source_url="https://example.com",
        title="Example",
        palette=[],
        fonts=[],
        dom_copy="Example builds shared planning tools.",
        assets=[],
        scroll_video=Path("unused"),
    )
    prompt = build_storyboard_prompt(harvest, [SourceCitation(url="https://example.com", title="Example", claim="Shared planning tools")], "tech_launch", "Fenrir")
    assert "Use only the supplied evidence" in prompt
    assert "Never introduce a platform, technical problem, code filename, integration, metric, customer, or capability absent from that evidence" in prompt
    assert "Every scene must cite its supporting evidence in source_refs" in prompt
    assert "Headlines must contain at most 42 characters" in prompt


def test_visual_prompt_excludes_embedded_typography():
    from app.studio.providers import build_visual_prompt

    prompt = build_visual_prompt("A three-dimensional product interface")
    assert "Do not render words, headlines, captions, letters, numbers, or fake UI copy" in prompt
    assert "Leave calm negative space for a separate motion typography layer" in prompt
    assert "A three-dimensional product interface" in prompt


@pytest.mark.asyncio
async def test_mock_storyboard_and_audio(tmp_path: Path):
    provider = MockStudioProvider()
    storyboard = await provider.write_storyboard(None, [], "launch", "Fenrir")
    assert storyboard.duration == 32
    assert len(storyboard.scenes) == 4
    assert storyboard.scenes[0].start == 0
    assert storyboard.scenes[-1].end == 32
    assert storyboard.sources
    audio = await provider.synthesize(storyboard, tmp_path)
    assert audio.voice_path.exists()
    assert len(audio.durations) == 4
    assert audio.preview_url.startswith("/media/")




def test_text_storyboard_uses_user_evidence_and_inline_citations():
    from app.studio.providers import fallback_storyboard

    bundle = ingest_text("A rehabilitation robot helps patients walk safely.")
    storyboard = fallback_storyboard(bundle, bundle.citations, "cinematic", "Fenrir")
    assert "rehabilitation robot" in storyboard.title
    assert "Orbit" not in storyboard.title
    assert storyboard.sources[0].url == "inline://text"
    assert storyboard.sources[0].claim.startswith("A rehabilitation robot")


def test_fallback_storyboard_avoids_generic_template_narration():
    from app.studio.providers import fallback_storyboard

    bundle = ingest_text("Ocean robots collect plastic. They map currents. Their batteries recharge at sea. Fleets coordinate cleanup.")
    storyboard = fallback_storyboard(bundle, bundle.citations, "deep_dive", "Fenrir")
    script = " ".join(scene.narration for scene in storyboard.scenes)
    assert "This is" not in script
    assert "Behind the landing page" not in script
    assert "The takeaway is simple" not in script
    assert "They map currents" in script
    assert "Their batteries recharge at sea" in script
    assert all(len(scene.headline) <= 42 for scene in storyboard.scenes)
