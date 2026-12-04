import json
import re
from pathlib import Path

from app.studio.audio import produce_audio
from app.studio.research import fallback_research_plan, fallback_research_report
from app.studio.schemas import (
    HarvestResult,
    ResearchPlan,
    ResearchReport,
    SourceCitation,
    Storyboard,
    StoryScene,
    StudioAsset,
    StudioAudio,
)
from app.studio.visuals import build_fallback_visuals, build_scene_visuals, build_visual_prompt

def mock_storyboard(style: str, voice: str) -> Storyboard:
    scenes = [
        StoryScene(
            id="hook",
            start=0,
            end=2.5,
            headline="YOUR NEXT IDEA IS ALREADY IN ORBIT",
            narration="Your next big idea is already hiding in your notes.",
            visual_prompt="Kinetic 3D website slab slam with the Orbit Notes brand.",
            source_refs=[0],
            visual_type="screenshot",
            layout="full_bleed",
            camera="push_in",
            animation="clip_reveal",
            transition="cut",
            sfx="pop",
        ),
        StoryScene(
            id="problem",
            start=2.5,
            end=12,
            headline="SCATTERED THOUGHTS GET LOST",
            narration="Most notes apps store words. Orbit reconnects the thinking between them, so the idea you forgot comes back when it matters.",
            visual_prompt="Constellation of connected ideas resolving from scattered notes.",
            source_refs=[0, 1],
            visual_type="generated_art",
            layout="hero",
            camera="pan_right",
            animation="parallax",
            transition="wipe",
            sfx="whoosh",
        ),
        StoryScene(
            id="system",
            start=12,
            end=25,
            headline="LOCAL FIRST. LINKED BY DESIGN.",
            narration="The constellation view maps every link on your device. Offline search, open exports, and private sync keep deep work fast and portable.",
            visual_prompt="Real Orbit Notes interface with glowing graph connections and privacy callouts.",
            source_refs=[0, 1],
            visual_type="screenshot",
            layout="split",
            camera="pull_out",
            animation="stagger",
            transition="whip",
            sfx="bass_drop",
        ),
        StoryScene(
            id="takeaway",
            start=25,
            end=32,
            headline="THINK IN PUBLIC. KEEP IT YOURS.",
            narration="Seven minutes every Monday is enough to see what moved. Orbit Notes. Think in public, while keeping your thinking yours.",
            visual_prompt="Monday review card resolving into the Orbit Notes cover thumbnail.",
            source_refs=[0],
            visual_type="source_image",
            layout="hero",
            camera="static",
            animation="clip_reveal",
            transition="dissolve",
            sfx="none",
        ),
    ]
    return Storyboard(
        title="Orbit Notes — Think in Public",
        style=style,
        voice=voice,
        duration=32,
        bpm=128,
        scenes=scenes,
        sources=[
            SourceCitation(url="https://example.com/orbit", title="Orbit Notes product site", claim="Local-first notes, constellation links, offline search, open exports, and Monday review"),
            SourceCitation(url="https://example.com/orbit-review", title="Orbit Notes field review", claim="A seven-minute weekly review reconnects recent ideas"),
        ],
        speech_style="High-energy, precise product launch delivery with short pauses between acts",
    )


def portfolio_storyboard(style: str = "launch", voice: str = "Fenrir") -> Storyboard:
    return Storyboard(
        title="Mohd Daniyal — Production AI in Motion",
        style=style,
        voice=voice,
        duration=32,
        bpm=128,
        scenes=[
            StoryScene(
                id="hook",
                start=0,
                end=2.5,
                headline="PRODUCTION AI. REAL IMPACT.",
                narration="Mohd Daniyal builds production AI systems that turn complex research into reliable products.",
                visual_prompt="A dramatic close crop of the real Mohd Daniyal portfolio interface with no added text.",
                source_refs=[0, 1],
                visual_type="screenshot",
                layout="full_bleed",
                camera="push_in",
                animation="clip_reveal",
                transition="cut",
                sfx="pop",
            ),
            StoryScene(
                id="scale",
                start=2.5,
                end=12,
                headline="AI AT PRODUCTION SCALE",
                narration="As a core engineer on AI BotKit, Mohd helped build a multi-tenant RAG platform live on more than 1,000 websites and serving over 100,000 users.",
                visual_prompt="Real AI BotKit and portfolio product interfaces with layered depth and no invented metrics or text.",
                source_refs=[0, 1],
                visual_type="screenshot",
                layout="split",
                camera="pan_right",
                animation="parallax",
                transition="wipe",
                sfx="whoosh",
            ),
            StoryScene(
                id="engineering",
                start=12,
                end=25,
                headline="AGENTS. RAG. REAL-TIME VOICE.",
                narration="His work spans LangGraph agents, hybrid retrieval with reranking, FastAPI, Next.js, and real-time voice. His custom voice stack reaches first audio in under 500 milliseconds, while his licensing platform maintains 99.9 percent uptime.",
                visual_prompt="Real portfolio engineering projects, voice-agent telemetry, and product UI details with no fake dashboards or added copy.",
                source_refs=[0, 1],
                visual_type="source_image",
                layout="bento",
                camera="pull_out",
                animation="stagger",
                transition="whip",
                sfx="bass_drop",
            ),
            StoryScene(
                id="takeaway",
                start=25,
                end=32,
                headline="BUILD WHAT MOVES AI FORWARD",
                narration="Mohd Daniyal is a Full Stack AI Engineer focused on agentic AI, advanced RAG, and voice systems. Explore his work at daniyal.pro.",
                visual_prompt="The real Mohd Daniyal portfolio closing view and brand imagery with calm negative space for the separate headline layer.",
                source_refs=[0],
                visual_type="source_image",
                layout="hero",
                camera="static",
                animation="clip_reveal",
                transition="dissolve",
                sfx="none",
            ),
        ],
        sources=[
            SourceCitation(url="https://daniyal.pro", title="Mohd Daniyal portfolio", claim="Production AI engineering, AI BotKit, voice systems, and selected project evidence"),
            SourceCitation(url="inline://portfolio-cv", title="Mohd Daniyal professional CV", claim="1,000+ websites, 100,000+ users, sub-500ms first audio, and 99.9% platform uptime"),
        ],
        speech_style="Cinematic, precise, third-person engineering portrait with confident pacing and clean pauses",
    )


def fallback_visuals(storyboard: Storyboard, harvest: HarvestResult | None, project_dir: Path) -> list[StudioAsset]:
    return build_fallback_visuals(storyboard, harvest, project_dir)


def _fallback_headline(text: str, fallback: str) -> str:
    cleaned = (text.strip() or fallback).upper()
    if len(cleaned) <= 42:
        return cleaned
    return cleaned[:42].rsplit(" ", 1)[0]


def _fallback_sentence(text: str) -> str:
    cleaned = text.strip()
    return cleaned if cleaned.endswith((".", "!", "?")) else f"{cleaned}."


def _fallback_callouts(text: str) -> list[str]:
    parts = [part.strip() for part in re.split(r"[,;:]", text) if part.strip()]
    if len(parts) < 2:
        words = text.split()
        midpoint = max(1, len(words) // 2)
        parts = [" ".join(words[:midpoint]), " ".join(words[midpoint:]) or words[0]]
    return [part[:32].rsplit(" ", 1)[0] if len(part) > 32 else part for part in parts[:2]]


def _fallback_visual_direction(harvest: HarvestResult, index: int, text: str) -> tuple[str, list[str]]:
    slot = index % 4
    if slot == 0:
        if harvest.screenshots:
            return "screenshot", []
        if harvest.image_paths:
            return "source_image", []
        return "kinetic_type", []
    if slot == 2:
        return "kinetic_type", []
    if harvest.image_paths:
        return "source_image", []
    return "diagram", _fallback_callouts(text)


def fallback_storyboard(
    harvest: HarvestResult,
    sources: list[SourceCitation],
    style: str,
    voice: str,
    research: ResearchReport | None = None,
) -> Storyboard:
    title = (research.topic if research and research.topic.strip() else harvest.title) or "Source Story"
    citations = (research.sources if research and research.sources else sources) or [
        SourceCitation(url=harvest.source_url, title=title, claim="Primary source supplied by the user")
    ]
    if research and any(claim.text.strip() for claim in research.claims):
        entries = [
            (claim.text, claim.source_refs or [0])
            for claim in research.claims
            if claim.text.strip() and not re.search(
                r"\b(the (?:documentary|video|film) (?:opens|closes|should|will)|make a \d+[- ]second|open with|close with)\b",
                claim.text, re.I,
            )
        ][:8]
        existing = {text for text, _ in entries}
        sentences = [part.strip() for part in harvest.dom_copy.replace("\n", " ").split(".") if part.strip()]
        for sentence in sentences:
            if len(entries) >= 4:
                break
            if sentence not in existing:
                entries.append((sentence, [0]))
                existing.add(sentence)
        if not entries:
            raise ValueError("The brief needs factual evidence before a narrated draft can be made.")
        while len(entries) < 4:
            entries.append(entries[-1])
        ids = ("hook", "context", "evidence", "system", "impact", "insight", "application", "takeaway")
        count = len(entries)
        budget = max(9, 75 // count)
        edited = []
        for text, refs in entries:
            clauses = re.split(r"(?<=[.!?])\s+|[,;:]\s+|\s+[—–]\s+", text)
            first = clauses[0].strip()
            if len(first.split()) > budget and len(clauses) > 1:
                first = next((c for c in clauses if 4 <= len(c.split()) <= budget and
                              not re.match(r"^(when|where|which|while|thereby|because|and)\b", c, re.I)), first)
            edited.append((first if len(text.split()) > budget else text, refs))
        entries = edited
        scenes = [
            StoryScene(
                id=ids[index],
                start=index * 32 / count,
                end=(index + 1) * 32 / count,
                headline=_fallback_headline(text, title),
                narration=_fallback_sentence(text),
                visual_prompt=f"Evidence-led editorial imagery for {title}: {text}",
                source_refs=refs,
                visual_type=_fallback_visual_direction(harvest, index, text)[0],
                callouts=_fallback_visual_direction(harvest, index, text)[1],
            )
            for index, (text, refs) in enumerate(entries)
        ]
    else:
        sentences = [part.strip() for part in harvest.dom_copy.replace("\n", " ").split(".") if part.strip()]
        first = sentences[0] if sentences else title
        second = sentences[1] if len(sentences) > 1 else first
        third = sentences[2] if len(sentences) > 2 else second
        fourth = sentences[3] if len(sentences) > 3 else third
        scenes = [
            StoryScene(id="hook", start=0, end=2.5, headline=_fallback_headline(first, title), narration=_fallback_sentence(first), visual_prompt=f"Real source imagery for {title}", source_refs=[0], visual_type=_fallback_visual_direction(harvest, 0, first)[0], callouts=_fallback_visual_direction(harvest, 0, first)[1]),
            StoryScene(id="problem", start=2.5, end=12, headline=_fallback_headline(second, "THE CHALLENGE"), narration=_fallback_sentence(second), visual_prompt=f"Editorial source imagery for {title}", source_refs=[0], visual_type=_fallback_visual_direction(harvest, 1, second)[0], callouts=_fallback_visual_direction(harvest, 1, second)[1]),
            StoryScene(id="system", start=12, end=25, headline=_fallback_headline(third, "HOW IT WORKS"), narration=_fallback_sentence(third), visual_prompt=f"Real source interface or supplied images for {title}", source_refs=[0], visual_type=_fallback_visual_direction(harvest, 2, third)[0], callouts=_fallback_visual_direction(harvest, 2, third)[1]),
            StoryScene(id="takeaway", start=25, end=32, headline=_fallback_headline(fourth, "WHY IT MATTERS"), narration=_fallback_sentence(fourth), visual_prompt=f"Cover artwork for {title}", source_refs=[0], visual_type=_fallback_visual_direction(harvest, 3, fourth)[0], callouts=_fallback_visual_direction(harvest, 3, fourth)[1]),
        ]
    return Storyboard(
        title=title,
        style=style,
        voice=voice,
        duration=32,
        bpm=128,
        scenes=scenes,
        sources=citations,
        speech_style="Clear, sourced, restrained product storytelling",
    )


def build_storyboard_prompt(
    harvest: HarvestResult,
    sources: list[SourceCitation],
    style: str,
    voice: str,
    research: ResearchReport | None = None,
) -> str:
    evidence_sources = research.sources if research and research.sources else sources
    research_section = ""
    if research:
        research_payload = {
            "topic": research.topic,
            "angle": research.angle,
            "summary": research.summary,
            "claims": [
                {
                    "text": claim.text,
                    "source_refs": [ref for ref in claim.source_refs if 0 <= ref < len(research.sources)],
                }
                for claim in research.claims
            ],
            "sources": [source.model_dump() for source in research.sources],
        }
        research_section = f"Research report (claim source_refs index its sources): {json.dumps(research_payload, ensure_ascii=False)}\n"
    return f"""
Create 6–8 sourced scenes for a 30–40 second vertical cinematic video.
Build a researched narrative from the supplied evidence and ResearchReport when present.
Give narration and concise on-screen text different purposes: narration is spoken;
the headline is concise on-screen text, never a static full-narration paragraph.
Use typed shot direction with visual_type, layout, camera, animation, transition, sfx,
callouts, and metrics. Use exactly these values:
- visual_type: screenshot | source_image | generated_art | kinetic_type | diagram | data
- layout: hero | split | bento | full_bleed
- camera: push_in | pull_out | pan_left | pan_right | static
- animation: clip_reveal | stagger | counter_roll | path_draw | parallax
- transition: cut | wipe | whip | dissolve
- sfx: whoosh | pop | bass_drop | none
Scene IDs must be unique strings and scene times must be contiguous and nonoverlapping.
source_refs must be integer indexes into sources, never URLs.
callouts must be strings, never objects. metrics must contain label, numeric value, and display.
Diagram scenes need at least two callouts; data scenes need sourced metrics. Headlines must contain at most 42 characters; every scene must last at least 1.8 seconds.
Use only the supplied evidence, never prior knowledge or plausible invention.
Never introduce a platform, technical problem, code filename, integration, metric, customer, or capability absent from that evidence.
Every scene must cite its supporting evidence in source_refs. If research has no
external result, tell a primary-source overview instead of inventing a problem.
Return title, style, voice, duration 32, bpm 128, scenes with id/start/end/headline/
narration/visual_prompt/source_refs/visual_type/layout/camera/animation/transition/sfx/callouts/metrics,
sources, and speech_style.
Primary source ({harvest.kind}): {harvest.title}\n{harvest.dom_copy}\nPalette: {harvest.palette}\nFonts: {harvest.fonts}
{research_section}Citations: {json.dumps([source.model_dump() for source in evidence_sources], ensure_ascii=False)}
Video style: {style}. Voice: {voice}.
"""


class MockStudioProvider:
    async def write_storyboard(self, harvest: HarvestResult | None, sources: list[SourceCitation], style: str, voice: str, research: ResearchReport | None = None) -> Storyboard:
        return mock_storyboard(style, voice)

    async def generate_visuals(self, storyboard: Storyboard, harvest: HarvestResult | None, project_dir: Path) -> list[StudioAsset]:
        return await build_scene_visuals(storyboard, harvest, project_dir)

    async def synthesize(self, storyboard: Storyboard, project_dir: Path) -> StudioAudio:
        return await produce_audio(storyboard, project_dir)
