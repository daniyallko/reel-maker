import io
import json
from zipfile import ZipFile

import pytest

from app.config import Settings
from app.studio.antigravity import AntigravityProvider
from app.studio.direction import DirectedOutline, EnhancedBrief, ResearchIntent
from app.studio.jobs import StudioJobManager
from app.studio.research import ResearchLookup
from app.studio.schemas import SourceCitation
from app.studio.sources import ingest_uploads

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DOCUMENT_FACT = "The private specimen label is Cedar-218."
PUBLIC_BRIEF = "Explain how tree rings form."
ENHANCED = "Show a tree cross section, distinguish earlywood and latewood, and close on what a growth ring reveals."


def docx_bytes():
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("word/document.xml", (
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{DOCUMENT_FACT}</w:t></w:r></w:p></w:body></w:document>"
        ))
    return output.getvalue()


def test_docx_and_markdown_are_extracted_as_evidence(tmp_path):
    text, assets, images = ingest_uploads([
        ("notes.docx", DOCX_MIME, docx_bytes()),
        ("outline.md", "text/markdown", b"# Seasonal growth"),
    ], tmp_path)
    assert DOCUMENT_FACT in text and "# Seasonal growth" in text
    assert not assets and not images


@pytest.mark.asyncio
async def test_document_enhances_brief_but_does_not_enter_search_planning(tmp_path, monkeypatch):
    voice = tmp_path / "localvoices" / "en_US-lessac-high.onnx"
    voice.parent.mkdir()
    voice.touch()
    settings = Settings(_env_file=None, data_dir=tmp_path, studio_ai_provider="antigravity")
    stages = []

    async def generate(_provider, prompt, pictures=(), *, stage, schema):
        stages.append(stage)
        if stage == "brief":
            assert schema is EnhancedBrief
            assert DOCUMENT_FACT in prompt and PUBLIC_BRIEF in prompt and "## reel-brief" in prompt
            return json.dumps({"brief": ENHANCED})
        if stage == "research":
            assert schema is ResearchIntent
            assert PUBLIC_BRIEF in prompt and DOCUMENT_FACT not in prompt and ENHANCED not in prompt
            assert "## reel-research" in prompt
            return json.dumps({"queries": ["tree ring formation forestry"]})
        assert stage == "plan" and schema is DirectedOutline
        assert ENHANCED in prompt and DOCUMENT_FACT in prompt
        assert "## reel-story" in prompt and "## reel-motion" in prompt and "## reel-voice-score" in prompt
        assert "Forest source" in prompt and "Trees add wood as they grow." in prompt
        raise RuntimeError("Stopped at the planning boundary for the test.")

    async def retrieve(_url, queries, **_):
        assert queries == ["tree ring formation forestry"]
        return ResearchLookup("retrieved", [SourceCitation(url="https://example.org/tree-rings", title="Forest source",
                                                           claim="Trees add wood as they grow.")])

    monkeypatch.setattr(AntigravityProvider, "generate", generate)
    monkeypatch.setattr("app.studio.directed_reel.lookup_research", retrieve)
    manager = StudioJobManager(settings)
    snapshot = await manager.create_input(
        PUBLIC_BRIEF, "deep_dive", "Fenrir", [("notes.docx", DOCX_MIME, docx_bytes())],
    )
    job = manager.get(snapshot.id)
    await job.task
    assert stages == ["brief", "research", "plan"]
    assert "planning boundary" in job.error
