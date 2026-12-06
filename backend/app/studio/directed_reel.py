"""Antigravity motion direction with local speech and rendering."""
import asyncio
import hashlib
import json
import re
import time
from functools import lru_cache
from urllib.parse import urlsplit

import httpx
from playwright.async_api import Error as BrowserError

from app.studio.audio import NarrationOverrun, produce_audio
from app.studio.antigravity import AntigravityError, AntigravityProvider
from app.studio.cinematic import inline_script_json
from app.studio.claim_review import ClaimReviewBatch, ClaimVerificationError, claim_prompt, collect_claims, confirm_claims
from app.studio.direction import CompactOutline, DirectedPlan, DirectedReview, EnhancedBrief, ResearchIntent
from app.studio.motion_recipes import MotionRecipe, RECIPE_PROMPT, recipe_body
from app.studio.native_motion import compile_story_motion
from app.studio.html_reel import prepare_reel
from app.studio.reel_accuracy import EvidenceValidationError, check_support, evidence_passages, render_cues
from app.studio.reel_timeline import _atomic_file, artifact_key
from app.studio.reel_skills import skilled_prompt
from app.studio.research import lookup_research
from app.studio.schemas import SourceCitation, Storyboard, StoryScene, StudioAsset
from app.studio.shot_plan import build_shot_plan_from_storyboard, compile_shot_plan_html, save_shot_plan
from app.studio.spatial import SPATIAL_PROMPT, SpatialRecipe
from app.studio.storyboard_retry import expand_outline, resolve_storyboard, select_passages
from app.studio.terminal import terminal_event
from app.studio.timeline import ShotWindow, align_audio_timeline, allocate_directed_frames
from app.studio.timebase import DIRECTED_TARGET_FRAMES, FPS
from app.studio.vision import capture_keyframes, director_review_times, motion_diagnostics, review_sheets
from app.studio.voice_direction import synthesize_directed_voice

DEFAULT_PALETTE = {
    "bg": "#0e1117",
    "surface": "#161b24",
    "ink": "#f4f2ed",
    "accent": "#e09f3e",
    "muted": "#8b94a5",
}


@lru_cache(maxsize=4)
def load_piper_voice(path, modified):
    from piper import PiperVoice
    return PiperVoice.load(path)


def _unwrap_shot_body(code: str) -> str:
    cleaned = re.sub(r"^\s*```(?:javascript|js)?\s*|\s*```\s*$", "", code).strip()
    match = re.match(r"^(?:function\s+\w*\s*\([^)]*\)|(?:\([^)]*\)|[a-zA-Z_$][\w$]*)\s*=>)\s*\{([\s\S]*)\}\s*;?\s*$", cleaned)
    return match.group(1).strip() if match else cleaned


def _normalize_palette(raw: dict | None) -> dict[str, str]:
    palette = dict(DEFAULT_PALETTE)
    if isinstance(raw, dict):
        for key in palette:
            val = raw.get(key)
            if isinstance(val, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", val.strip()):
                palette[key] = val.strip()
    return palette


def compose_film_html(board: Storyboard, art_direction: dict, shot_bodies: list[str]) -> str:
    palette = _normalize_palette(art_direction.get("palette"))
    shots_meta = [
        {"headline": s.headline, "start": s.start, "end": s.end,
         "labels": [claim.text for claim in s.claims if claim.placement == "graphic"]}
        for s in board.scenes
    ]
    shot_fns = "\n".join(
        f"function drawShot_{i}(ctx, localT, duration, W, H, P) {{\n{_unwrap_shot_body(body)}\n}}"
        for i, body in enumerate(shot_bodies)
    )
    dispatch = ", ".join(f"drawShot_{i}" for i in range(len(shot_bodies)))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  html, body {{ margin: 0; padding: 0; width: 1080px; height: 1920px; overflow: hidden; background: {palette["bg"]}; }}
  canvas {{ display: block; width: 1080px; height: 1920px; }}
</style>
</head>
<body>
<canvas id="stage" width="1080" height="1920"></canvas>
<script>
const W = 1080, H = 1920;
const P = {json.dumps(palette)};
const SHOTS = {inline_script_json(shots_meta)};
const VERIFY_LABELS = {json.dumps(board.claim_verification == "verified")};
const canvas = document.getElementById('stage');
const ctx = canvas.getContext('2d');

function clamp(v, lo, hi) {{ return Math.max(lo, Math.min(hi, v)); }}
function lerp(a, b, t) {{ return a + (b - a) * t; }}
function easeOutCubic(t) {{ t = clamp(t, 0, 1); return 1 - Math.pow(1 - t, 3); }}
function easeInOutCubic(t) {{ t = clamp(t, 0, 1); return t < 0.5 ? 4*t*t*t : 1 - Math.pow(-2*t+2, 3)/2; }}
function roundRectPath(c, x, y, w, h, r) {{
  c.beginPath();
  if (c.roundRect) {{ c.roundRect(x, y, w, h, r); }}
  else {{ c.rect(x, y, w, h); }}
}}

{shot_fns}
const DRAWERS = [{dispatch}];

function drawHeader(ctx, headline, localT) {{
  const enter = easeOutCubic(localT / 0.35);
  ctx.save();
  ctx.fillStyle = P.accent;
  ctx.fillRect(85, 164, 40 + 35 * enter, 5);
  ctx.textBaseline = 'top';
  ctx.fillStyle = P.ink;
  ctx.font = '700 68px system-ui, -apple-system, sans-serif';
  const words = headline.split(' ');
  const lines = [];
  let line = '';
  for (const w of words) {{
    const test = line ? line + ' ' + w : w;
    if (ctx.measureText(test).width > 910 && line) {{ lines.push(line); line = w; }}
    else {{ line = test; }}
  }}
  if (line) lines.push(line);
  lines.slice(0, 2).forEach((ln, li) => {{
    ctx.fillText(ln, 85, 192 + li * 70, 910);
  }});
  ctx.restore();
}}

window.seekTo = function(t) {{
  t = clamp(t, 0, {board.duration});
  let idx = SHOTS.findIndex((s, i) => t < s.end || i === SHOTS.length - 1);
  if (idx < 0) idx = 0;
  const shot = SHOTS[idx];
  const localT = Math.max(0, t - shot.start);
  const dur = Math.max(0.1, shot.end - shot.start);
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = P.bg;
  ctx.fillRect(0, 0, W, H);
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 340, W, 1170);
  ctx.clip();
  const fill = ctx.fillText;
  const stroke = ctx.strokeText;
  if (VERIFY_LABELS) {{
    const approved = new Set(shot.labels);
    const checked = (draw) => (text, ...args) => {{
      if (!approved.has(String(text).trim())) throw new Error('Use only the approved graphic labels');
      return draw.call(ctx, text, ...args);
    }};
    ctx.fillText = checked(fill);
    ctx.strokeText = checked(stroke);
  }}
  try {{
    DRAWERS[idx](ctx, localT, dur, W, H, P);
  }} finally {{
    if (VERIFY_LABELS) {{
      ctx.fillText = fill;
      ctx.strokeText = stroke;
    }}
  }}
  ctx.restore();
  drawHeader(ctx, shot.headline, localT);
  ctx.restore();
}};

window.seekTo(0);
</script>
</body>
</html>"""


def _select_piper_voice(settings, voice_name: str):
    local_dir = settings.data_dir / "localvoices"
    candidate = local_dir / f"{voice_name.lower()}.onnx"
    if candidate.exists():
        return candidate
    return local_dir / "en_US-lessac-high.onnx"


async def make_film(settings, directory, brief, emit, style="deep_dive", citations=None,
                    quality_mode="draft", voice_name="Lessac", reference_images=(), source_url=None, provider=None,
                    search_description="", search_public=True, timing_version=2):
    api = provider or AntigravityProvider(settings)
    voice_file = _select_piper_voice(settings, voice_name)
    if not voice_file.is_file():
        raise ValueError("Local Piper voice missing. Install en_US-lessac-high in the data directory's localvoices folder.")
    directory.mkdir(parents=True, exist_ok=True)
    citations = list(citations or [SourceCitation(url="inline://brief", title="Production brief", claim=brief)])
    slots = asyncio.Semaphore(4)
    enhanced_brief = None
    web_sources = []
    async def generate(prompt, picture=None, pictures=(), stage="plan", cache=True, schema=None,
                       validate=None, defer_cache=False):
        pictures = (picture,) if picture else pictures
        prompt = skilled_prompt(stage, prompt)
        models = (api.models, settings.antigravity_cli_path)
        picture_ids = await asyncio.to_thread(lambda: [hashlib.sha256(path.read_bytes()).hexdigest() for path in pictures])
        key = artifact_key("hydrogen-xhigh-v1", models, stage, prompt, picture_ids,
                           schema.model_json_schema() if schema else None)
        checkpoint = directory.parent / ".studio-state" / directory.name / "responses" / f"{key}.json"
        started = time.monotonic()
        async with slots:
            queued = time.monotonic() - started
            if cache and checkpoint.is_file():
                saved = json.loads(checkpoint.read_text(encoding="utf-8"))
                model = saved["model"]
                if model and model not in api.used_models:
                    api.used_models.append(model)
                response = saved["response"]
                cached = True
            else:
                cached = False
                try:
                    response = await api.generate(prompt, pictures, stage=stage, schema=schema)
                    model = api.last_model
                except Exception as error:
                    with (directory / "model-timing.jsonl").open("a", encoding="utf-8") as log:
                        log.write(json.dumps({"stage": stage, "elapsed_seconds": round(time.monotonic() - started, 3),
                                              "error": type(error).__name__,
                                              "category": getattr(error, "category", None)}) + "\n")
                    if isinstance(error, AntigravityError) and error.category == "timeout":
                        label = {"plan": "storyboard planning", "plan_patch": "targeted storyboard repair"}.get(
                            stage, stage.replace("_", " "))
                        raise AntigravityError("timeout", f"Antigravity timed out during {label}. Resume to reuse saved work.") from error
                    raise
            try:
                result = validate(response) if validate else response
            except ValueError as error:
                with (directory / "model-timing.jsonl").open("a", encoding="utf-8") as log:
                    log.write(json.dumps({"stage": stage, "validation_error": type(error).__name__,
                                          "elapsed_seconds": round(time.monotonic() - started, 3)}) + "\n")
                raise

            def save():
                if cache and not cached:
                    _atomic_file(checkpoint, lambda path: path.write_text(
                        json.dumps({"model": model, "response": response}), encoding="utf-8"))

            if not defer_cache:
                save()
            with (directory / "model-timing.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"stage": stage, "model": model, "cached": cached,
                                      "queue_seconds": round(queued, 3),
                                      "elapsed_seconds": round(time.monotonic() - started, 3),
                                      **({"usage": api.last_usage,
                                          "provider_queue_seconds": round(api.last_queue_seconds, 3)}
                                         if not cached else {})}) + "\n")
            return (result, save) if defer_cache else result

    await emit("brief_editor", "Enhancing your reel brief with Antigravity.", 12)
    inputs = {
        "requested_style": style,
        "submitted_brief": (search_description or (brief if not source_url else ""))[:14000],
        "document_text": [source.content[:12000] for source in citations if source.url == "inline://uploads"],
        "page_text": [source.content[:9000] for source in citations
                      if source.url.startswith(("https://", "http://"))],
    }
    enhanced = EnhancedBrief.model_validate_json(await generate(
        f"Write a production brief for a {'60 second' if timing_version == 2 else '20–32 second'} vertical reel. Capture the audience, hook, "
        "story angle, supporting points and payoff. Return the brief as plain text in the brief field.\n"
        + json.dumps(inputs, ensure_ascii=False),
        stage="brief", schema=EnhancedBrief,
    ))
    enhanced_brief = enhanced.brief
    await emit("brief_editor", "Enhanced brief ready for the storyboard.", 14)
    public_topic = search_description.strip()
    if not public_topic and source_url and source_url.startswith(("http://", "https://")):
        public_topic = next((source.title for source in citations if source.url == source_url), urlsplit(source_url).hostname or "")
    queries = []
    if public_topic and search_public:
        await emit("researcher", "Planning public sources from your description.", 15)
        research = ResearchIntent.model_validate_json(await generate(
            "Propose up to three public web search queries for this reel topic.\n"
            + json.dumps({"public_topic": public_topic[:4000]}, ensure_ascii=False),
            stage="research", schema=ResearchIntent,
        ))
        queries = list(dict.fromkeys(
            " ".join(query.split())[:160] for query in research.queries
            if query.strip() and "@" not in query and "://" not in query
        ))
        if queries:
            await emit("researcher", "Searching the web for supporting sources.", 17)
            research_path = directory.parent / ".studio-state" / directory.name / f"research-{artifact_key(queries)}.json"
            if research_path.is_file():
                web_sources = [SourceCitation.model_validate(value) for value in json.loads(research_path.read_text())]
            if not web_sources:
                research_result = await lookup_research(source_url or "", queries, provider=api, directory=directory)
                web_sources = [source for source in research_result.sources
                               if source.url.startswith(("https://", "http://")) and (source.content or source.claim).strip()]
                if web_sources:
                    payload = [{**source.model_dump(), "content": source.content} for source in web_sources]
                    _atomic_file(research_path, lambda path: path.write_text(json.dumps(payload), encoding="utf-8"))
                elif research_result.status == "unavailable":
                    await emit("researcher", "Public search was unavailable. Checking the submitted sources.", 19)
                else:
                    await emit("researcher", "Public search returned no usable sources.", 19)
            if web_sources:
                await emit("researcher", f"Found {len(web_sources)} web sources for the storyboard.", 19)
    elif not search_public:
        await emit("researcher", "Public search is off for this reel.", 19)
    evidence_sources = []
    topic_only = False
    for citation in citations:
        text = (citation.content or citation.claim).strip()
        single_line = not re.search(r"[.!?]\s+|[\r\n]", text)
        if citation.url == "inline://text" and single_line and (
            text.endswith("?") or re.match(r"^(?:how|what|why|when|where|who|which)\b", text, re.I)
        ):
            topic_only = True
            continue
        evidence_sources.append(citation)
    passages = evidence_passages(evidence_sources)
    if web_sources:
        passages = [*passages[:48], *evidence_passages(web_sources)[:24]]
    if search_public and topic_only and not passages and quality_mode == "strict":
        raise ValueError("Public research returned no usable sources for this question. Add a source link or document to ground a strict reel.")
    if timing_version == 2:
        passages = select_passages(passages, " ".join([public_topic, enhanced_brief, *queries]))
    citations = [*passages, SourceCitation(url="inline://creative", title="Creative direction", claim="Conceptual illustration.")]
    fictional_brief = bool(re.search(r"(?<![\w-])(?:fictional|imaginary|imagined|invented)\b", search_description, re.I))

    async def verify_scene_text(scenes, recipes, title=None, *, spatial=None, state=None):
        checks = []
        spatial = spatial_recipes if spatial is None else spatial
        verified = state.verified if state is not None else {}
        rejected = state.rejected if state is not None else {}
        for index, scene in scenes:
            recipe = recipes.get(index)
            labels = [layer.label for layer in recipe.layers] if recipe else []
            if visual := spatial.get(index):
                labels.extend(signal.label for signal in visual.signals)
            fictional = fictional_brief and state is not None
            checks.extend(collect_claims(scene, labels, len(passages), title if index == 0 else None, fictional_scene=fictional))
        keys = {claim.id: artifact_key(claim.model_dump(exclude_defaults=True)) for claim in checks}
        pending = [claim for claim in checks if keys[claim.id] not in verified and keys[claim.id] not in rejected]

        def remember(results):
            for claim in results:
                verified[keys[claim.id]] = claim
            if state is not None:
                state.save(checkpoint)

        size = state.review_batch_size if state is not None else max(1, len(pending))
        for start in range(0, len(pending), size):
            batch = pending[start:start + size]
            if state is not None:
                await emit("fact_checker", f"Checking claims {start + 1}–{start + len(batch)} of {len(pending)}.", 32)
            try:
                reviewed = await generate(
                    claim_prompt(batch, passages), stage="claim_review", schema=ClaimReviewBatch,
                    validate=lambda response: confirm_claims(batch, passages, ClaimReviewBatch.model_validate_json(response)),
                )
            except ClaimVerificationError as error:
                if not error.rejected:
                    raise
                rejected.update({keys[claim_id]: finding for claim_id, finding in error.rejected.items()})
                remember(error.verified)
            except AntigravityError as error:
                if state is not None and error.category == "timeout" and len(batch) > 1:
                    state.review_batch_size = max(1, len(batch) // 2)
                    state.save(checkpoint)
                    await emit("fact_checker", f"Saved claim checks. Resume will review up to {state.review_batch_size} claims per request.", 32)
                raise
            else:
                remember(reviewed)
        findings = [rejected[key] for key in keys.values() if key in rejected]
        if findings:
            raise EvidenceValidationError(findings)
        return [scene.model_copy(update={"claims": [verified[keys[claim.id]] for claim in checks
                                                    if claim.id.startswith(f"{scene.id}:")]}) for _, scene in scenes]

    async def materialize(plan, state=None):
        shots = plan["shots"]
        if fictional_brief and state is not None:
            # Uncited events in an explicitly invented scene go to strict semantic review first.
            shots = [{**shot, "claim_type": "creative"} if not shot["source_refs"] else shot for shot in shots]
        claim_verification = "pending"
        if timing_version == 1 and not 4 <= len(shots) <= 6:
            raise ValueError("4 to 6 shots required")
        windows = None
        if timing_version == 2:
            beats = {beat["id"]: beat for beat in plan.get("beats", [])}
            if not beats or len(beats) != len(plan.get("beats", [])) or set(beats) != {s.get("beat_id") for s in shots}:
                raise ValueError("Every authored beat must have a unique ID and at least one shot.")
            windows = [
                ShotWindow(max(s["min_frames"], 1 + max((e["frame"] for e in s.get("events", [])
                                                      if e.get("frame") is not None), default=-1)),
                           s["preferred_frames"], s["max_frames"], s["proof_hold_frames"])
                for s in shots
            ]
            lengths = allocate_directed_frames(windows, [0.0] * len(shots))
            duration = DIRECTED_TARGET_FRAMES / FPS
            boundaries = [0]
            for length in lengths:
                boundaries.append(boundaries[-1] + length)
            starts = [frame / FPS for frame in boundaries[:-1]]
            ends = [frame / FPS for frame in boundaries[1:]]
        else:
            duration = round(len(shots) * 5.2, 4)
            starts = [round(i * 5.2, 4) for i in range(len(shots))]
            ends = [round((i + 1) * 5.2, 4) for i in range(len(shots))]
        refs = []
        findings = []
        for index, shot in enumerate(shots):
            try:
                refs.append(check_support(shot, passages, len(passages), quality_mode == "strict", shot_id=f"shot-{index + 1}"))
            except EvidenceValidationError as error:
                findings.extend(error.findings)
        if findings:
            raise EvidenceValidationError(findings)
        scenes = [
            StoryScene(
                id=f"shot-{i+1}",
                start=starts[i],
                end=ends[i],
                headline=s["headline"],
                narration=s["narration"],
                visual_prompt=f"[{s.get('camera', 'medium')}] {s['action']}",
                source_refs=refs[i],
                layout="full_bleed",
                tone=s.get("tone", "neutral"),
                delivery=s.get("delivery", ""),
                beat_id=s.get("beat_id", ""),
                subject_id=s.get("subject_id", ""),
                transition=s.get("transition", "cut"),
                transition_frames=s.get("transition_frames") if timing_version == 2 else None,
            )
            for i, s in enumerate(shots)
        ]
        if timing_version == 1 and any(not 3 <= len(s.narration.split()) <= 16 for s in scenes):
            raise ValueError("Keep each spoken line within 16 words")
        art_direction = plan.get("art_direction") or {}
        recipes = {}
        spatial_recipes = {}
        for index, shot in enumerate(shots):
            if shot.get("spatial_recipe"):
                spatial = SpatialRecipe.model_validate(shot["spatial_recipe"])
                labels = [signal.label for signal in spatial.signals]
                check_support(shot, passages, len(passages), quality_mode == "strict",
                              shot_id=f"shot-{index + 1}", labels=labels)
                spatial_recipes[index] = spatial
                continue
            try:
                recipe = MotionRecipe.model_validate(shot.get("motion_recipe"))
            except ValueError:
                continue
            if any(layer.motion != "still" for layer in recipe.layers):
                labels = [layer.label for layer in recipe.layers]
                check_support(shot, passages, len(passages), quality_mode == "strict",
                              shot_id=f"shot-{index + 1}", labels=labels)
                recipes[index] = recipe
        if timing_version == 2:
            native_vectors, native_spatial = compile_story_motion(shots)
            for index, recipe in native_vectors.items():
                if index not in spatial_recipes:
                    recipes.setdefault(index, recipe)
            for index, recipe in native_spatial.items():
                if index not in recipes:
                    spatial_recipes.setdefault(index, recipe)
            await emit("motion_coder", f"Prepared native motion for {len(scenes)} storyboard shots.", 28)
        if quality_mode == "strict":
            await emit("fact_checker", "Checking narration, headlines, and graphics against the cited evidence.", 32)
            try:
                scenes = await verify_scene_text(list(enumerate(scenes)), recipes, plan["title"],
                                                 spatial=spatial_recipes, state=state)
            except (ValueError, AntigravityError):
                if settings.studio_claim_review != "observe":
                    raise
                await emit("fact_checker", "Claim verification remains pending for this reel.", 33)
            else:
                claim_verification = "verified"
        return plan, shots, windows, duration, scenes, art_direction, recipes, spatial_recipes, claim_verification

    await emit("scriptwriter", f"{api.label} is planning the story and visual direction.", 20)
    if timing_version == 2:
        evidence = [{"id": i, "source": source.title[:80], "excerpt": source.claim} for i, source in enumerate(passages)]
        prompt = (
            "Direct a one-minute vertical reel. Aim for 6–8 shots. Give each a short headline, a spoken line, and a visible action. "
            "Keep recurring subjects recognizable. Use silence for an intentional insert and mark shots that need a proof hold. "
            "Make the opening and payoff visible. For factual shots cite supplied passage IDs and quote a short verbatim excerpt. "
            "Use evidence for measurements. The brief supplies direction. Use creative for nonfactual scenes. "
            "Keep the story on the requested subject throughout. Return the typed outline.\n"
            + json.dumps({"style": style, "brief": (enhanced_brief or brief)[:950], "evidence": evidence},
                         ensure_ascii=False, separators=(",", ":"))
        )
        picture_ids = await asyncio.to_thread(lambda: [hashlib.sha256(path.read_bytes()).hexdigest() for path in reference_images[:2]])
        key = artifact_key("compact-outline-v1", api.models, settings.antigravity_cli_path,
                           skilled_prompt("plan", prompt), quality_mode, CompactOutline.model_json_schema(),
                           [source.model_dump() for source in passages], picture_ids)
        checkpoint = directory.parent / ".studio-state" / directory.name / f"storyboard-{key}.json"

        async def validate_candidate(state):
            return await materialize(expand_outline(state.candidate, style), state)

        result = await resolve_storyboard(checkpoint, prompt, reference_images[:2], passages, generate, validate_candidate, emit,
                                          review_policy="fiction-v2" if fictional_brief else "evidence-v1")
    else:
        prompt = (
            "Direct a 20–32 second editorial motion reel. Use 4 to 6 connected shots with concise factual or creative narration. "
            "Cite the indexed evidence for factual shots and give a short verbatim supporting excerpt. Each cut must advance "
            "the story and keep the same subject geometry. Include art direction and a score with one energy per shot. "
            + SPATIAL_PROMPT + RECIPE_PROMPT + "\n" + json.dumps({"brief": (enhanced_brief or brief)[:2000],
                "evidence": [{"index": i, "excerpt": source.claim} for i, source in enumerate(passages)]}, ensure_ascii=False)
        )
        response, accept_plan = await generate(prompt, pictures=reference_images[:2], schema=DirectedPlan, defer_cache=True)
        try:
            result = await materialize(json.loads(response))
        except (ValueError, KeyError, TypeError) as error:
            response, accept_plan = await generate(prompt + f"\nFix this issue: {error}", pictures=reference_images[:2],
                                                   schema=DirectedPlan, defer_cache=True)
            result = await materialize(json.loads(response))
        accept_plan()
    plan, shots, windows, duration, scenes, art_direction, recipes, spatial_recipes, claim_verification = result
    board = Storyboard(title=plan["title"], style=style, voice=voice_name, duration=duration, scenes=scenes,
                       sources=citations, speech_style=plan.get("speech_style", "Conversational documentary"),
                       score=plan.get("score"), score_version=4, directed_motion=True, timing_version=timing_version,
                       claim_verification=claim_verification)

    await emit("voice_studio", f"Recording locally with Piper ({voice_name}).", 40)
    voice = await asyncio.to_thread(load_piper_voice, voice_file, voice_file.stat().st_mtime_ns)
    word_timings = {}
    scene_cache = {}

    async def speak(idx, line, *_):
        scene = board.scenes[idx]

        def synthesize():
            key = artifact_key("piper-mood-v1", voice_file.name, voice_file.stat().st_mtime_ns,
                               voice_name, line, scene.tone, scene.delivery)
            wave_path = directory / "generation-cache" / f"{key}.wav"
            timing_path = wave_path.with_suffix(".json")
            if wave_path.is_file() and timing_path.is_file():
                return wave_path.read_bytes(), json.loads(timing_path.read_text(encoding="utf-8"))
            payload, timings = synthesize_directed_voice(
                voice, line, voice_name=voice_name, tone=scene.tone, delivery=scene.delivery,
            )
            _atomic_file(wave_path, lambda path: path.write_bytes(payload))
            _atomic_file(timing_path, lambda path: path.write_text(json.dumps(timings), encoding="utf-8"))
            return payload, timings

        payload, word_timings[idx] = await asyncio.to_thread(synthesize)
        await terminal_event("voice_studio", "output", f"Piper narration ready for shot {idx + 1}.", stream="stdout")
        return payload

    revised = set()
    while True:
        try:
            audio = await produce_audio(
                board, directory, speak,
                narration_voice=f"Piper · {voice_file.stem} (local)", strict_voice=True,
                segments_only=True, scene_cache=scene_cache,
            )
            if windows is not None:
                try:
                    allocate_directed_frames(windows, audio.durations)
                except ValueError:
                    candidates = [i for i, duration in enumerate(audio.durations) if duration and i not in revised]
                    if not candidates:
                        raise
                    index = max(candidates, key=lambda i: audio.durations[i] * FPS / max(1, windows[i].preferred))
                    target = max(0.5, (windows[index].preferred - windows[index].proof_hold) / FPS)
                    raise NarrationOverrun(index, audio.durations[index], min(target, audio.durations[index] * .9))
            break
        except NarrationOverrun as error:
            if error.index in revised:
                raise
            revised.add(error.index)
            scene = board.scenes[error.index]
            words = max(3, int(len(scene.narration.split()) / error.ratio * 0.85))
            line = await generate(
                f"Rewrite this spoken line in at most {words} words. Preserve meaning, return only the line. "
                f"Line: {scene.narration}", stage="voice_repair",
            )
            if not 3 <= len(line.split()) <= words:
                raise ValueError("The revised narration still exceeds its word budget.")
            if all(ref < len(passages) for ref in scene.source_refs):
                check_support({"headline": scene.headline, "narration": line, "source_refs": scene.source_refs},
                              passages, len(passages), False)
            revised_scene = scene.model_copy(update={"narration": line})
            if board.claim_verification == "verified" and line != scene.narration:
                revised_scene, = await verify_scene_text([(error.index, revised_scene)], recipes, board.title)
            board.scenes[error.index] = revised_scene
    board, audio = await asyncio.to_thread(align_audio_timeline, board, audio, directory, windows=windows)
    if windows is not None:
        for index, (scene, shot) in enumerate(zip(board.scenes, shots, strict=True)):
            recorded = word_timings.get(index, [])
            words = scene.narration.split()
            match = len(recorded) == len(words)
            limit = round((scene.end - scene.start) * FPS) - 1
            events = []
            for item in shot.get("events", []):
                position = item.get("frame")
                estimated = False
                if position is None:
                    word = min(item["word_index"], max(0, len(words) - 1))
                    edge = int(item.get("edge") == "end")
                    estimated = not match or index in revised
                    seconds = recorded[word][edge] if match and words else audio.durations[index] * (word + edge) / max(1, len(words))
                    position = round(seconds * FPS)
                frame = max(0, min(limit, position + item.get("offset_frames", 0)))
                events.append({"id": item["id"], "frame": frame, "estimated": estimated,
                               "effect": item.get("effect", "none"), "music_gain": item.get("music_gain"),
                               "word_index": item.get("word_index"), "edge": item.get("edge", "start"),
                               "offset_frames": item.get("offset_frames", 0)})
            board.scenes[index] = StoryScene.model_validate({**scene.model_dump(), "events": events})
    used = sorted({ref for scene in board.scenes for ref in scene.source_refs})
    compact = {ref: index for index, ref in enumerate(used)}
    board = board.model_copy(update={
        "sources": [citations[index] for index in used],
        "scenes": [scene.model_copy(update={"source_refs": [compact[ref] for ref in scene.source_refs]})
                   for scene in board.scenes],
    })
    (directory / "storyboard.json").write_text(board.model_dump_json(indent=2))
    cues = await asyncio.to_thread(render_cues, board, audio.durations, word_timings, audio.segment_paths)
    (directory / "audio" / "cues.json").write_text(json.dumps(cues), encoding="utf-8")

    await emit("motion_coder", "Building the scenes and camera moves in HTML.", 55)
    palette = _normalize_palette(art_direction.get("palette"))
    visual_style = art_direction.get("visual_style", "Clean editorial vector motion")
    continuity = art_direction.get("continuity", "")
    finished_shots = 0

    async def generate_shot(index: int, scene: StoryScene, extra_note: str = "") -> str:
        nonlocal finished_shots
        if index in spatial_recipes:
            if extra_note:
                def validate_patch(response):
                    patch = SpatialRecipe.model_validate_json(response)
                    allowed = {signal.label for signal in spatial_recipes[index].signals}
                    if any(signal.label not in allowed for signal in patch.signals):
                        raise ValueError("The revised shot introduced new signal labels.")
                    return patch

                spatial_recipes[index] = await generate(
                    "Repair this 3D shot using the scene recipe schema. Keep the subject and camera continuity. "
                    "Retain the approved signal labels; do not add new ones. "
                    + SPATIAL_PROMPT + json.dumps({
                        "required_action": scene.visual_prompt, "narration": scene.narration,
                        "defect": extra_note, "continuity": continuity,
                        "recipe": spatial_recipes[index].model_dump(),
                    }),
                    stage=f"motion_spatial_patch_{index + 1}", schema=SpatialRecipe,
                    validate=validate_patch,
                )
            else:
                finished_shots += 1
                await emit("motion_coder", f"Built {finished_shots} of {len(board.scenes)} shots.",
                           55 + 18 * finished_shots / len(board.scenes))
            return "/* Picture rendered by the spatial stage. */"
        shot_prompt = (
            f"Write ONLY the JavaScript body (no function wrapper, no markdown fences, no HTML) for "
            f"shot {index + 1} of {len(board.scenes)} on a 1080x1920 Canvas 2D context.\n"
            f"Available parameters: ctx, localT (seconds from 0 to {scene.end - scene.start:.2f}), "
            f"duration ({scene.end - scene.start:.2f}), W (1080), H (1920), P ({json.dumps(palette)}).\n"
            f"Available helpers: clamp(v,lo,hi), lerp(a,b,t), easeOutCubic(t), easeInOutCubic(t), roundRectPath(c,x,y,w,h,r).\n"
            f"Style: {visual_style}. Topic: {board.title}. Shared visual continuity: {continuity}.\n"
            f"This shot's headline '{scene.headline}' is already drawn in y=155..330, and captions go in y=1500..1920.\n"
            f"Draw rich, bespoke, continuously animated graphics strictly inside x=80..1000 and y=360..1460.\n"
            f"Action to animate: {scene.visual_prompt}\n"
            f"Rules: deterministic pure function of localT (no Math.random, timers, or external assets). "
            f"Keep the body under 80 concise lines, with no prose or comments. "
            f"Reveal the key subject immediately. Use bold, high-contrast outlines for moving parts and "
            f"keep the recurring subject recognizable from one cut to the next. Direct attention with motion "
            f"that explains the action. "
            f"Leave a brief hold after the reveal. Do NOT redraw the headline or background fill."
            + (f" Draw text only from these verified graphic labels: "
               f"{json.dumps([claim.text for claim in scene.claims if claim.placement == 'graphic'])}."
               if board.claim_verification == "verified" else "")
            + (f"\nFix this issue: {extra_note}" if extra_note else "")
        )
        if index in recipes and not extra_note:
            body = recipe_body(recipes[index], recipes.get(index - 1))
        else:
            body = None
            if index in recipes:
                allowed = {claim.text for claim in scene.claims if claim.placement == "graphic"}

                def valid_repair(response):
                    patch = MotionRecipe.model_validate_json(response)
                    if not any(layer.motion != "still" for layer in patch.layers):
                        raise ValueError("The revised recipe must have visible motion.")
                    if board.claim_verification == "verified" and any(
                        layer.label.strip() and layer.label.strip() not in allowed for layer in patch.layers
                    ):
                        raise ValueError("The revised recipe changed the approved labels.")
                    return patch

                repair_payload = {
                    "required_action": scene.visual_prompt,
                    "defect": extra_note,
                    "current_recipe": recipes[index].model_dump(),
                    "palette": palette,
                    "subject_continuity": continuity,
                }
                try:
                    patch = await generate(
                        "Repair the supplied vector recipe for this shot. Keep the established subject, timing, "
                        "and label wording. Change the layers needed to address the defect.\n"
                        + RECIPE_PROMPT + json.dumps(repair_payload, ensure_ascii=False),
                        stage=f"motion_patch_{index + 1}", schema=MotionRecipe, validate=valid_repair,
                    )
                    recipes[index] = patch
                    body = recipe_body(patch, recipes.get(index - 1))
                except ValueError:
                    pass
            if body is None:
                body = await generate(shot_prompt, stage=f"motion_{index + 1}")
        if not extra_note:
            finished_shots += 1
            await emit("motion_coder", f"Animated {finished_shots} of {len(board.scenes)} shots.",
                       55 + 18 * finished_shots / len(board.scenes))
        return body

    async def draw_shots(indices, note="", repairs=None):
        tasks = []
        try:
            async with asyncio.TaskGroup() as group:
                for index in indices:
                    tasks.append(group.create_task(generate_shot(index, board.scenes[index], (repairs or {}).get(index, note))))
        except ExceptionGroup as errors:
            raise errors.exceptions[0] from errors
        return [task.result() for task in tasks]

    shot_bodies = await draw_shots(range(len(board.scenes)))
    times = director_review_times(board, include_cuts=True)
    turn_samples = {
        round(scene.start + phase * (scene.end - scene.start), 3)
        for index, scene in enumerate(board.scenes)
        if index in spatial_recipes and any(obj.shape == "wheel" and obj.end_pose is not None
                                            and obj.end_pose.roll != obj.pose.roll for obj in spatial_recipes[index].objects)
        for phase in (.2, .79)
    } if timing_version == 2 else set()
    review_times = director_review_times(board) if timing_version == 1 else sorted({
        0.0, *(round((scene.start + scene.end) / 2, 3) for scene in board.scenes), *turn_samples,
    })
    times = sorted(set(times) | turn_samples)
    visual_verified = False
    review_unavailable = False
    await emit("vision_director", "Checking motion and scene transitions.", 78)

    async def review_sheet(prompt, sheets):
        if quality_mode == "draft":
            try:
                async with asyncio.timeout(60):
                    return json.loads(await generate(prompt, pictures=sheets, stage="visual_review", schema=DirectedReview))
            except (TimeoutError, AntigravityError, ValueError):
                await emit("vision_director", "Visual review was unavailable. Preparing an unreviewed draft.", 92)
                return None
        for attempt in range(2):
            try:
                return json.loads(await generate(prompt, pictures=sheets, stage="visual_review",
                                                 schema=DirectedReview))
            except AntigravityError as error:
                if attempt or error.category not in {"timeout", "transient"}:
                    raise
                await emit("vision_director", "Retrying visual review after a temporary Antigravity failure.", 79)
            except (TimeoutError, RuntimeError, ValueError):
                if attempt:
                    raise

    for attempt in range(3):
        wheel_samples = {} if turn_samples else None
        try:
            shot_plan = build_shot_plan_from_storyboard(
                board, "", art_direction=art_direction, recipes=recipes, spatial_recipes=spatial_recipes,
                shot_bodies=shot_bodies, directory=directory,
            )
            html = compile_shot_plan_html(directory, shot_plan)
            await capture_keyframes(html, directory, times, validate_clock=True, wheel_samples=wheel_samples)
        except (ValueError, BrowserError) as exc:
            if attempt == 2:
                raise
            indices = list(range(len(shot_bodies)))
            if hasattr(exc, "time"):
                indices = [next((i for i, scene in enumerate(board.scenes) if exc.time < scene.end), len(shot_bodies) - 1)]
            for i, body in zip(indices, await draw_shots(indices, str(exc)[:600]), strict=True):
                shot_bodies[i] = body
            continue
        if attempt:
            await emit("vision_director", "Checking revised motion and continuity.", 84 + attempt * 3)
        frames_per_sheet = 12 if timing_version == 2 else 9
        sheets = await asyncio.to_thread(review_sheets, directory / "audit", times, review_times,
                                         frames_per_sheet=frames_per_sheet)
        diagnostics = await asyncio.to_thread(motion_diagnostics, board, directory, times)
        responses = []
        for sheet_index in range(0, len(sheets), 2):
            sample = review_times[sheet_index * frames_per_sheet:(sheet_index + 2) * frames_per_sheet]
            responses.append(await review_sheet(
                f"Inspect these contact sheets against the supplied story. They show {len(sample)} "
                f"sampled frames at timestamps {sample} (trailing dark cells without a timestamp are grid padding, "
                "not blank frames; multiple timestamps within the same shot's [start, end] range naturally share "
                "that shot's headline). Return JSON with usable (boolean), issues (short string), and optional "
                "defects (array of objects with shot_id and concrete local repair, required when usable is false). "
                "Fail unreadable/cropped/overlapped "
                "headlines, blank sampled frames, unrelated subject or static shots. Check visual continuity "
                "across cuts and ensure depicted actions match the narration. For 3D, flag occlusion of the "
                "main action, decorative geometry with no story purpose, and misleading movement. Use frame-change diagnostics "
                "as a cue. Whole-frame change averages include the static background. Compare moving parts at multiple "
                "timestamps within the shot. Measured wheel angles are clockwise degrees from the rendered CSS transforms "
                "at the listed timestamps, modulo 360, and help distinguish motion from spoke symmetry. An intentional macro "
                "can crop the wider object if the focal action is clear. "
                + json.dumps({"frame_diagnostics": diagnostics,
                              "wheel_angles": {t: wheel_samples[t] for t in sample if wheel_samples and t in wheel_samples}}) + "\n" +
                json.dumps([scene.model_dump(include={"id", "start", "end", "headline", "narration", "visual_prompt"})
                            for scene in board.scenes]), sheets[sheet_index:sheet_index + 2]))
            if responses[-1] is None:
                review_unavailable = True
                break
        if review_unavailable:
            (directory / "visual-review.json").write_text(json.dumps({"usable": False, "status": "unavailable"}), encoding="utf-8")
            break
        review = {
            "usable": all(item["usable"] for item in responses),
            "issues": " ".join(item["issues"] for item in responses if item["issues"]),
            "defects": [defect for item in responses for defect in item.get("defects", [])],
            "bad_shots": [index for item in responses for index in item.get("bad_shots", [])],
        }
        (directory / "visual-review.json").write_text(json.dumps(review, indent=2))
        if review.get("usable") is True:
            visual_verified = True
            break
        if quality_mode == "draft":
            break
        bad_indices = sorted({i for i in review.get("bad_shots", []) or []
                              if type(i) is int and 0 <= i < len(board.scenes)})
        by_id = {scene.id: index for index, scene in enumerate(board.scenes)}
        repairs = {}
        for defect in review.get("defects", []):
            index = by_id.get(defect["shot_id"])
            if index is not None:
                previous = repairs.get(index, "")
                repairs[index] = f"{previous} {defect['repair']}".strip()[:800]
        if repairs:
            bad_indices = sorted(repairs)
        note = str(review.get("issues") or "The reviewer rejected the animation.")[:800]
        if attempt == 2 or not bad_indices:
            raise ValueError(note)
        await emit("motion_coder", f"Redrawing {len(bad_indices)} shots flagged during visual review.", 83 + attempt * 3)
        regenerated = await draw_shots(bad_indices, f"Review pass {attempt + 1}: {note}", repairs)
        for i, body in zip(bad_indices, regenerated, strict=True):
            shot_bodies[i] = body
    (directory / "motion.txt").write_text(html)
    save_shot_plan(directory, shot_plan)

    cover = sorted((directory / "audit").glob("frame-*.png"))[1]
    asset = StudioAsset(id="cover", kind="thumbnail", label="Cover", mime_type="image/png",
                        url=f"/media/{directory.name}/audit/{cover.name}", local_path=cover)
    await emit("renderer", "Assembling the browser reel.", 95)
    return prepare_reel(
        html, board, [asset], audio, directory, quality_mode,
        review_label=(f"{api.label}-reviewed animation" if visual_verified else
                      "Draft · visual review unavailable" if review_unavailable else "Draft · visual issues flagged"),
        production_provider=api.label, production_models=api.used_models, source_url=source_url,
        enhanced_brief=enhanced_brief,
    )


async def review_export(settings, directory, api=None):
    api = api or AntigravityProvider(settings)
    storyboard = directory / "storyboard.json"
    timing = ""
    if storyboard.is_file():
        board = Storyboard.model_validate_json(storyboard.read_text(encoding="utf-8"))
        samples = director_review_times(board)
        locations = [next(i for i, scene in enumerate(board.scenes, 1) if time < scene.end) for time in samples]
        timing = f" Samples in reading order: {list(zip(samples, locations, strict=True))}, as (seconds, shot number)."
    prompt = (
            "Inspect these encoded frames at phone size (3-column grid of sampled timestamps; any trailing dark "
            "cells after the last sample are grid padding, not blank frames). A heading stays visible within its shot. "
            "The same caption may appear in multiple samples when the line is still being spoken. Only flag duplicated "
            "text when it appears twice within one frame. Check composition, contrast, "
            "caption legibility, subject continuity and clarity. Return JSON with usable (boolean), "
            "strengths (string), issues (string)." + timing
    )
    pictures = (directory / "audit/contact-sheet.png",)
    response = await api.generate(skilled_prompt("export_review", prompt), pictures, stage="export_review", schema=DirectedReview)
    review = json.loads(response)
    if not isinstance(review.get("usable"), bool) or not isinstance(review.get("issues"), str):
        raise ValueError(f"{api.label} returned an invalid final review")
    (directory / "export-review.json").write_text(json.dumps(review, indent=2))
    return review
