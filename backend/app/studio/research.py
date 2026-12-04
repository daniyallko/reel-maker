import asyncio
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlparse, urlsplit, urlunsplit

from app.studio.schemas import EvidenceClaim, ResearchPlan, ResearchReport, SourceBundle, SourceCitation

MAX_RESEARCH_SOURCES = 8
MAX_SOURCE_CONTENT = 4_000
MAX_TOTAL_CONTENT = 24_000


@dataclass(frozen=True)
class ResearchLookup:
    status: Literal["retrieved", "empty", "unavailable"]
    sources: list[SourceCitation]


def _bounded_sources(citations: list[SourceCitation]) -> list[SourceCitation]:
    bounded, seen = [], set()
    remaining = MAX_TOTAL_CONTENT
    for citation in citations:
        parts = urlsplit(citation.url.strip())
        path = parts.path.rstrip("/") or ("/" if parts.scheme and parts.netloc else "")
        url = urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))
        if url in seen:
            continue
        seen.add(url)
        content = citation.content[:min(MAX_SOURCE_CONTENT, remaining)]
        remaining -= len(content)
        bounded.append(citation.model_copy(update={"content": content}))
        if len(bounded) == MAX_RESEARCH_SOURCES:
            break
    return bounded


async def lookup_research(url: str, queries: list[str], timeout: float = 10, *, provider=None, directory=None) -> ResearchLookup:
    if not queries:
        return ResearchLookup("empty", [])
    if provider is None or directory is None:
        return ResearchLookup("unavailable", [])
    from app.studio.antigravity import AntigravityError
    from app.studio.direction import ResearchSources
    from app.studio.harvest import harvest

    try:
        response = await provider.generate(
            "Use the built-in search_web tool on these public queries. Return URLs from actual search results. "
            "Prefer primary evidence. " + json.dumps(queries),
            stage="research_sources", schema=ResearchSources,
        )
    except AntigravityError as error:
        if error.category == "search":
            return ResearchLookup("unavailable", [])
        raise
    links = list(dict.fromkeys(ResearchSources.model_validate_json(response).urls))

    async def capture(index, link):
        try:
            async with asyncio.timeout(timeout):
                page = await harvest(link, directory / f"research-{index}", record_scroll=False)
                content = page.dom_copy.strip()[:MAX_SOURCE_CONTENT]
                if content:
                    return SourceCitation(url=page.source_url, title=page.title or page.source_url,
                                          claim=content[:300], content=content,
                                          retrieved_at=datetime.now(timezone.utc).isoformat())
        except (TimeoutError, ValueError, RuntimeError, OSError):
            return None
        return None

    results = await asyncio.gather(*(capture(i, link) for i, link in enumerate(links, 1)))
    sources = _bounded_sources([source for source in results if source is not None])
    return ResearchLookup("retrieved" if sources else ("unavailable" if links else "empty"), sources)


async def research_queries(url: str, queries: list[str], timeout: float = 10) -> list[SourceCitation]:
    return (await lookup_research(url, queries, timeout)).sources


def fallback_research_plan(bundle: SourceBundle, style: str) -> ResearchPlan:
    topic = " ".join((bundle.title or bundle.dom_copy or bundle.source_url).split())
    return ResearchPlan(
        topic=topic,
        angle=style.replace("_", " ") or "evidence and context",
        queries=[
            topic,
            f"{topic} evidence and context",
            f"{topic} challenges and impact",
        ],
    )


def fallback_research_report(
    bundle: SourceBundle,
    plan: ResearchPlan,
    sources: list[SourceCitation],
) -> ResearchReport:
    citations = _bounded_sources([*bundle.citations, *sources])
    if not citations and bundle.dom_copy.strip():
        citations = [SourceCitation(
            url=bundle.source_url,
            title=plan.topic,
            claim=bundle.dom_copy.strip()[:500],
            content=bundle.dom_copy,
        )]
        citations = _bounded_sources(citations)
    claims = []
    for index, citation in enumerate(citations):
        text = (citation.claim or citation.content[:500]).strip()
        if text:
            claims.append(EvidenceClaim(text=text, source_refs=[index]))
    return ResearchReport(
        topic=plan.topic,
        angle=plan.angle,
        summary=" ".join(claim.text for claim in claims),
        claims=claims,
        sources=citations,
        queries=plan.queries,
        external_research=any(not source.url.startswith("inline://") for source in sources),
        provider="deterministic",
    )


async def research_url(url: str, title: str, timeout: float = 10) -> list[SourceCitation]:
    hostname = urlparse(url).hostname or title
    query_title = title if not title.startswith("http") else hostname
    sources = await research_queries(url, [
        f"{query_title} product launch reviews",
        f"{query_title} founder story",
    ], timeout=timeout)
    if not sources:
        return [SourceCitation(url=url, title=title, claim="Primary source supplied by the user")]
    return sources
