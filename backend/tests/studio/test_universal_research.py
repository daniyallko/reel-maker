from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from pydantic import ValidationError

from app.studio.research import fallback_research_plan, fallback_research_report, lookup_research, research_queries, research_url
from app.studio.schemas import EvidenceClaim, ResearchPlan, ResearchReport, SourceBundle, SourceCitation
from app.studio.sources import ingest_text


def test_text_topic_builds_external_research_plan():
    plan = fallback_research_plan(ingest_text("Ocean cleanup robots"), "deep_dive")
    assert plan.topic == "Ocean cleanup robots"
    assert 1 <= len(plan.queries) <= 4
    assert all("Ocean cleanup robots" in query for query in plan.queries)


def test_research_plan_requires_one_to_four_queries():
    with pytest.raises(ValidationError):
        ResearchPlan(topic="Ocean cleanup robots", angle="deep dive", queries=[])
    with pytest.raises(ValidationError):
        ResearchPlan(topic="Ocean cleanup robots", angle="deep dive", queries=["one", "two", "three", "four", "five"])


def test_image_only_research_retains_supplied_evidence():
    bundle = ingest_text("Uploaded image: robot.png", title="robot.png")
    plan = fallback_research_plan(bundle, "deep_dive")
    report = fallback_research_report(bundle, plan, [])
    assert report.provider == "deterministic"
    assert report.claims
    assert report.sources[0].url.startswith("inline://")


def test_research_report_rejects_invalid_claim_references():
    source = SourceCitation(url="inline://text", title="Robot notes", claim="Robots collect plastic")
    with pytest.raises(ValidationError):
        ResearchReport(
            topic="Robots",
            angle="deep dive",
            summary="Robots collect plastic",
            claims=[EvidenceClaim(text="Robots collect plastic", source_refs=[1])],
            sources=[source],
            queries=["robots"],
            external_research=False,
            provider="deterministic",
        )








@pytest.mark.asyncio
async def test_failed_url_research_report_retains_supplied_evidence(monkeypatch):
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    bundle = SourceBundle(
        kind="url",
        title="Acme AI",
        source_url="https://acme.example",
        dom_copy="Acme robots inspect underwater hulls.",
        palette=[],
        fonts=[],
        assets=[],
        citations=[],
        scroll_video=Path(),
    )
    plan = fallback_research_plan(bundle, "deep_dive")
    sources = await research_queries(bundle.source_url, plan.queries, timeout=1)
    report = fallback_research_report(bundle, plan, sources)
    assert sources == []
    assert report.summary == "Acme robots inspect underwater hulls."
    assert report.external_research is False


@pytest.mark.asyncio
async def test_inline_research_does_not_invent_primary_source(monkeypatch):
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    assert await research_queries("inline://text", ["ocean robots"], timeout=1) == []


@pytest.mark.asyncio
async def test_blocked_antigravity_search_recovers_with_fetched_article_text(tmp_path, monkeypatch):
    from bs4 import BeautifulSoup

    from app.studio.antigravity import AntigravityError

    async def blocked(prompt, **kwargs):
        assert kwargs["stage"] == "research_sources"
        raise AntigravityError("search", "Public search was interrupted by a blocked read_file request.")

    async def fetch(client, url, *, host):
        assert host == "en.wikipedia.org"
        assert url == "https://en.wikipedia.org/wiki/Photosynthesis"
        return url, BeautifulSoup(
            "<h1>Photosynthesis</h1><main><nav><p>This navigation paragraph contains no useful evidence for a reel.</p></nav>"
            "<p>Plants use light energy to convert carbon dioxide and water into sugars.</p></main>", "html.parser",
        )

    monkeypatch.setattr("app.studio.research._public_html", fetch)
    result = await lookup_research(
        "inline://text", ["photosynthesis light reactions", "photosynthesis carbon fixation"],
        provider=SimpleNamespace(generate=blocked), directory=tmp_path,
    )
    assert result.status == "retrieved"
    source, = result.sources
    assert source.title == "Photosynthesis"
    assert source.content == "Plants use light energy to convert carbon dioxide and water into sugars."


@pytest.mark.asyncio
async def test_text_only_graph_researches_and_synthesizes(monkeypatch, tmp_path):
    from app.studio.graph import research_bundle

    bundle = ingest_text("Ocean cleanup robots")
    seen = []
    styles = []

    async def fake_queries(url, queries, timeout=10):
        seen.extend(queries)
        return [SourceCitation(url="https://example.com/ocean", title="Ocean evidence", claim="Robots collect plastic", content="Robots collect plastic")]

    class Provider:
        async def plan_research(self, harvest, style):
            styles.append(style)
            return ResearchPlan(topic=harvest.title, angle="Systems", queries=["ocean cleanup robots"])

        async def synthesize_research(self, harvest, plan, sources):
            return fallback_research_report(harvest, plan, sources).model_copy(update={"provider": "gemini"})

    monkeypatch.setattr("app.studio.graph.research_queries", fake_queries)
    harvested, report = await research_bundle(Provider(), bundle, bundle.source_url, tmp_path, style="founder")
    assert seen == ["ocean cleanup robots"]
    assert styles == ["founder"]
    assert report.provider == "gemini"
    assert report.external_research is True


@pytest.mark.asyncio
async def test_url_research_plans_from_original_brief_and_merges_uploaded_evidence(monkeypatch, tmp_path):
    from app.studio.graph import research_bundle

    bundle = SourceBundle(
        kind="url",
        title="https://acme.example",
        source_url="https://acme.example",
        dom_copy="Uploaded robot notes",
        palette=[],
        fonts=[],
        assets=[],
        citations=[SourceCitation(url="inline://uploads", title="Upload", claim="Uploaded robot notes")],
        scroll_video=Path(),
    )
    website = SourceBundle(
        kind="url",
        title="Acme Robots",
        source_url="https://acme.example",
        dom_copy="Acme robots inspect hulls",
        palette=[],
        fonts=[],
        assets=[],
        citations=[SourceCitation(url="https://acme.example", title="Acme", claim="Acme robots inspect hulls")],
        scroll_video=Path(),
    )
    planned_from = []

    async def fake_harvest(url, project_dir):
        return website

    async def fake_queries(url, queries, timeout=10):
        return [SourceCitation(url="https://evidence.example/robots", title="Robot evidence", claim="Hull robots reduce inspection risk", content="Hull robots reduce inspection risk")]

    class Provider:
        async def plan_research(self, harvest, style):
            planned_from.append(harvest)
            return ResearchPlan(topic="Acme robots", angle=style, queries=["Acme robots"])

        async def synthesize_research(self, harvest, plan, sources):
            return fallback_research_report(harvest, plan, sources).model_copy(update={"provider": "gemini"})

    monkeypatch.setattr("app.studio.graph.harvest", fake_harvest)
    monkeypatch.setattr("app.studio.graph.research_queries", fake_queries)
    harvested, report = await research_bundle(Provider(), bundle, bundle.source_url, tmp_path)
    assert len(planned_from) == 1
    assert planned_from[0].dom_copy == bundle.source_url
    assert not planned_from[0].citations
    assert "Acme robots inspect hulls" in harvested.dom_copy
    assert "Uploaded robot notes" in harvested.dom_copy
    assert {source.url for source in report.sources} == {
        "https://acme.example",
        "inline://uploads",
        "https://evidence.example/robots",
    }
    assert report.external_research is True








@pytest.mark.asyncio
async def test_storyboard_accepts_optional_research_without_changing_legacy_arguments():
    from app.studio.providers import MockStudioProvider

    bundle = ingest_text("Ocean cleanup robots")
    plan = fallback_research_plan(bundle, "deep_dive")
    research = fallback_research_report(bundle, plan, [])
    storyboard = await MockStudioProvider().write_storyboard(None, [], "launch", "Fenrir", research=research)
    assert storyboard.duration == 32
