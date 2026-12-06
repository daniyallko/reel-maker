import asyncio
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import quote, urlencode, urljoin, urlparse, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from app.studio.schemas import EvidenceClaim, ResearchPlan, ResearchReport, SourceBundle, SourceCitation

MAX_RESEARCH_SOURCES = 8
MAX_SOURCE_CONTENT = 4_000
MAX_TOTAL_CONTENT = 24_000
MAX_PAGE_BYTES = 2 * 1024 * 1024
REFERENCE_HOST = "https://en.wikipedia.org"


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


async def _public_html(client, url, *, host=None):
    from app.studio.urls import validate_public_url

    for _ in range(5):
        if host is not None and urlsplit(url).netloc.casefold() != host:
            raise ValueError("Reference lookup left the expected host.")
        await validate_public_url(url)
        async with client.stream("GET", url, follow_redirects=False) as response:
            if response.is_redirect and response.headers.get("location"):
                url = urljoin(url, response.headers["location"])
                continue
            response.raise_for_status()
            if "html" not in response.headers.get("content-type", "").lower():
                raise ValueError("Source did not return an HTML page.")
            content = bytearray()
            async for chunk in response.aiter_bytes():
                content.extend(chunk)
                if len(content) > MAX_PAGE_BYTES:
                    raise ValueError("Source page exceeds the text capture limit.")
            return url, BeautifulSoup(bytes(content), "html.parser")
    raise ValueError("Source page exceeded the redirect limit.")


def _page_evidence(url, page):
    title = page.select_one("h1") or page.title
    heading = title.get_text(" ", strip=True) if title else urlsplit(url).hostname or url
    body = page.select_one("#mw-content-text, article, main, [role='main']") or page.body
    if body is None:
        return None
    paras = []
    for node in body.find_all("p"):
        if node.find_parent(["nav", "aside", "footer", "header"]):
            continue
        for note in node.select("sup.reference, .mw-editsection"):
            note.decompose()
        text = " ".join(node.get_text(" ", strip=True).split())
        if len(text.split()) >= 8:
            paras.append(text)
        if sum(len(item) for item in paras) >= MAX_SOURCE_CONTENT:
            break
    content = "\n\n".join(paras)[:MAX_SOURCE_CONTENT]
    if not content:
        return None
    return SourceCitation(url=url, title=heading, claim=content[:300], content=content,
                          retrieved_at=datetime.now(timezone.utc).isoformat())


async def _reference_pages(client, queries, timeout):
    # Use the common beginning of Antigravity's queries for a reference article or title search.
    words = [re.findall(r"\b[\w-]+\b", query.casefold()) for query in queries]
    prefix = []
    for position in zip(*words):
        if len(set(position)) != 1 or len(prefix) == 4:
            break
        prefix.append(position[0])
    topic = " ".join(prefix or words[0][:5])
    if not topic:
        return [], False
    host = urlsplit(REFERENCE_HOST).netloc
    title = quote(topic[0].upper() + topic[1:].replace(" ", "_"), safe="")
    available = False
    for address in (f"{REFERENCE_HOST}/wiki/{title}",
                    f"{REFERENCE_HOST}/w/index.php?{urlencode({'title': 'Special:Search', 'search': topic, 'ns0': 1})}"):
        try:
            async with asyncio.timeout(timeout):
                url, page = await _public_html(client, address, host=host)
        except (TimeoutError, httpx.HTTPError, ValueError):
            continue
        available = True
        if urlsplit(url).path.startswith("/wiki/") and ":" not in urlsplit(url).path:
            if source := _page_evidence(url, page):
                return [source], True
        links = [urljoin(REFERENCE_HOST, link["href"]) for link in page.select(".mw-search-result-heading a[href]")[:3]]
        if links:
            return await _capture_pages(client, links, timeout, host=host), True
    return [], available


async def _capture_pages(client, links, timeout, *, host=None):
    async def capture(link):
        try:
            async with asyncio.timeout(timeout):
                return _page_evidence(*(await _public_html(client, link, host=host)))
        except (TimeoutError, httpx.HTTPError, ValueError):
            return None

    results = await asyncio.gather(*(capture(link) for link in links))
    return _bounded_sources([source for source in results if source is not None])


async def lookup_research(url: str, queries: list[str], timeout: float = 10, *, provider=None, directory=None) -> ResearchLookup:
    if not queries:
        return ResearchLookup("empty", [])
    if provider is None or directory is None:
        return ResearchLookup("unavailable", [])
    from app.studio.antigravity import AntigravityError
    from app.studio.direction import ResearchSources
    links = []
    search_available = False
    try:
        async with asyncio.timeout(45):
            response = await provider.generate(
                "Call search_web directly on these public queries. All inputs are here. Use only search_web. "
                "Do not inspect files, load skills, run commands or delegate. Return URLs from the results and prefer primary sources. "
                + json.dumps(queries), stage="research_sources", schema=ResearchSources,
            )
        links = list(dict.fromkeys(ResearchSources.model_validate_json(response).urls))
        search_available = True
    except AntigravityError as error:
        if error.category not in {"search", "timeout", "transient"}:
            raise
    except (TimeoutError, ValueError):
        pass
    async with httpx.AsyncClient(timeout=timeout, headers={"User-Agent": "ReelMaker/1.0 (public source citation lookup)"}) as client:
        sources = await _capture_pages(client, links, timeout)
        if not sources:
            sources, reference_available = await _reference_pages(client, queries, timeout)
            search_available |= reference_available
    return ResearchLookup("retrieved" if sources else ("empty" if search_available else "unavailable"), sources)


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
