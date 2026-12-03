"""Single-provider motion studio with local speech and rendering."""
import asyncio
import io
import json
import re
import time
import wave
from functools import lru_cache

import httpx
from playwright.async_api import Error as BrowserError

from app.studio.audio import NarrationOverrun, produce_audio
from app.studio.tokenlab import StudioModelAPI, ask
from app.studio.motion import sanitize_motion_html
from app.studio.motion_recipes import MotionRecipe, RECIPE_PROMPT, recipe_body
from app.studio.html_reel import prepare_reel
from app.studio.reel_accuracy import check_support, evidence_passages, piper_word_timings, render_cues
from app.studio.reel_timeline import _atomic_file, artifact_key
from app.studio.schemas import SourceCitation, Storyboard, StoryScene, StudioAsset
from app.studio.timeline import align_audio_timeline
from app.studio.vision import capture_keyframes, director_review_times, review_sheets

VOICE_CADENCE = {
    "Fenrir": 1.04,
    "Charon": 1.08,
    "Puck": 0.94,
    "Aoede": 0.98,
    "Lessac": 1.00,
}

DEFAULT_PALETTE = {
    "bg": "#0e1117",
    "surface": "#161b24",
    "ink": "#f4f2ed",
    "accent": "#e09f3e",
    "muted": "#8b94a5",
}


@lru_cache(maxsize=4)
def amd_requests(loop):
    return asyncio.Semaphore(1)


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
        {"headline": s.headline, "start": s.start, "end": s.end}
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
const SHOTS = {json.dumps(shots_meta)};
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

function drawHeader(ctx, headline, localT, index) {{
  const enter = easeOutCubic(localT / 0.35);
  ctx.save();
  ctx.fillStyle = P.accent;
  ctx.fillRect(85, 168, 28 + 26 * enter, 5);
  ctx.fillStyle = P.muted;
  ctx.font = '600 22px system-ui, -apple-system, sans-serif';
  ctx.textBaseline = 'top';
  ctx.fillText('0' + (index + 1) + ' / 0' + SHOTS.length, 152, 159);
  ctx.fillStyle = P.ink;
  ctx.font = '700 54px system-ui, -apple-system, sans-serif';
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
    ctx.fillText(ln, 85, 198 + li * 64, 910);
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
  DRAWERS[idx](ctx, localT, dur, W, H, P);
  ctx.restore();
  drawHeader(ctx, shot.headline, localT, idx);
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
                    quality_mode="draft", voice_name="Lessac", reference_images=(), source_url=None):
    api = StudioModelAPI(settings)
    if not api.key:
        raise ValueError("Configure the API key for the selected studio provider.")
    from piper import SynthesisConfig
    voice_file = _select_piper_voice(settings, voice_name)
    if not voice_file.is_file():
        raise ValueError("Local Piper voice missing. Install en_US-lessac-high in the data directory's localvoices folder.")
    directory.mkdir(parents=True, exist_ok=True)
    passages = evidence_passages(citations or [SourceCitation(url="inline://brief", title="Production brief", claim=brief)])
    citations = [*passages, SourceCitation(url="inline://creative", title="Creative direction", claim="Conceptual illustration.")]
    slots = amd_requests(asyncio.get_running_loop()) if api.amd else asyncio.Semaphore(4)
    voice_task = asyncio.create_task(asyncio.to_thread(load_piper_voice, voice_file, voice_file.stat().st_mtime_ns))
    async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=15)) as client:
        async def generate(prompt, picture=None, max_tokens=12000, pictures=(), stage="plan", cache=True):
            pictures = (picture,) if picture else pictures
            models = (settings.amd_tokenlab_text_model, api.backup_text_model, api.vision_model) if api.amd else (api.text_model,)
            picture_ids = [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in pictures]
            key = artifact_key("production-v3", api.label, models, prompt, picture_ids, max_tokens)
            checkpoint = directory / "generation-cache" / f"{key}.json"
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
                        response = await api.generate(client, prompt, pictures, max_tokens)
                    except Exception as error:
                        with (directory / "model-timing.jsonl").open("a", encoding="utf-8") as log:
                            log.write(json.dumps({"stage": stage, "elapsed_seconds": round(time.monotonic() - started, 3),
                                                  "error": type(error).__name__}) + "\n")
                        raise
                    model = api.vision_model if pictures else api.text_model
                    if cache:
                        _atomic_file(checkpoint, lambda path: path.write_text(json.dumps({"model": model, "response": response}), encoding="utf-8"))
                with (directory / "model-timing.jsonl").open("a", encoding="utf-8") as log:
                    log.write(json.dumps({"stage": stage, "model": model, "cached": cached,
                                          "queue_seconds": round(queued, 3),
                                          "elapsed_seconds": round(time.monotonic() - started, 3)}) + "\n")
                return response

        await emit("scriptwriter", f"{api.label} is planning the story and visual direction.", 20)
        prompt = (
            "Direct a 32-second bespoke editorial motion explainer film. Output ONLY valid JSON with: "
            "title (string), art_direction ({palette: {bg, surface, ink, accent, muted} as 6-digit hex colors "
            "tailored specifically to the topic mood — vary dark/light/saturated themes, do NOT default to cream; "
            "visual_style: short description of the graphic aesthetic; continuity: specify the recurring subject's "
            "shape, accent, and key proportions so it looks the same across shots}), and shots (4 to 5 connected shots). "
            "Each shot has: headline (under 32 chars), narration (one complete spoken sentence of 7–13 words), "
            "action (concrete visible motion and geometry), and camera (e.g. macro_detail, cutaway, wide_system, "
            "data_comparison, kinetic_flow), claim_type (factual or creative), source_refs (list of zero-based "
            "indexes from supplied evidence), and evidence_quotes (short verbatim supporting excerpts). "
            "Use creative only for visibly conceptual or opinion-led shots without factual assertions. "
            "Give each shot a tone (neutral, curious, measured, building, or reflective) to guide the score. "
            "For factual shots, cite evidence passages that directly establish the claim. State quantities and units "
            "as written in the evidence, and avoid claims that the passages do not support or contradict. "
            "Open on a striking physical or conceptual hook, progress through "
            "distinct camera distances and cause-and-effect visuals, and land on a clear payoff. "
            "Avoid production directions in speech. Ground factual claims in the supplied evidence where available. "
            "Use short sentences that sound natural read aloud. " + RECIPE_PROMPT +
            "Brief:\n" + brief[:16000] + "\nEvidence:\n" +
            json.dumps([{"index": i, "title": source.title, "locator": source.locator, "excerpt": source.claim}
                        for i, source in enumerate(passages)])
        )
        for attempt in range(2):
            try:
                plan = json.loads(await generate(prompt, max_tokens=12000, pictures=reference_images[:2]))
                shots = plan["shots"]
                if not 4 <= len(shots) <= 6:
                    raise ValueError("4 to 6 shots required")
                slot = 32.0 / len(shots)
                scenes = [
                    StoryScene(
                        id=f"shot-{i+1}",
                        start=round(i * slot, 4),
                        end=32.0 if i == len(shots) - 1 else round((i + 1) * slot, 4),
                        headline=s["headline"],
                        narration=s["narration"],
                        visual_prompt=f"[{s.get('camera', 'medium')}] {s['action']}",
                        source_refs=check_support(s, passages, len(passages), quality_mode == "strict"),
                        layout="full_bleed",
                        tone=s.get("tone", "neutral"),
                    )
                    for i, s in enumerate(shots)
                ]
                if any(not 3 <= len(s.narration.split()) <= 16 for s in scenes):
                    raise ValueError("Keep each spoken line within 16 words")
                art_direction = plan.get("art_direction") or {}
                recipes = {}
                for index, shot in enumerate(shots):
                    try:
                        recipe = MotionRecipe.model_validate(shot.get("motion_recipe"))
                    except ValueError:
                        continue
                    if any(layer.motion != "still" for layer in recipe.layers):
                        labels = " ".join(layer.label for layer in recipe.layers)
                        check_support({**shot, "headline": f"{shot['headline']} {labels}"}, passages,
                                      len(passages), quality_mode == "strict")
                        recipes[index] = recipe
                break
            except (ValueError, TypeError, KeyError) as exc:
                if attempt:
                    raise
                prompt += f" Correct the output: {exc}"
        board = Storyboard(title=plan["title"], style=style, voice=voice_name, duration=32, scenes=scenes,
                           sources=citations, speech_style="Conversational documentary", directed_motion=True)

        await emit("voice_studio", f"Recording locally with Piper ({voice_name}).", 40)
        voice = await voice_task
        base_scale = VOICE_CADENCE.get(voice_name, 1.0)
        cadence_offsets = [0.98, 1.01, 0.99, 1.04, 0.97, 1.02]
        word_timings = {}
        scene_cache = {}

        async def speak(idx, line, *_):
            scale = base_scale * cadence_offsets[idx % len(cadence_offsets)]

            def synthesize():
                key = artifact_key("piper-v1", voice_file.name, voice_file.stat().st_mtime_ns, scale, line)
                wave_path = directory / "generation-cache" / f"{key}.wav"
                timing_path = wave_path.with_suffix(".json")
                if wave_path.is_file() and timing_path.is_file():
                    return wave_path.read_bytes(), json.loads(timing_path.read_text(encoding="utf-8"))
                buf = io.BytesIO()
                with wave.open(buf, "wb") as wav:
                    alignments = voice.synthesize_wav(line, wav, syn_config=SynthesisConfig(length_scale=scale), include_alignments=True)
                    timings = piper_word_timings(alignments, wav.getframerate())
                payload = buf.getvalue()
                _atomic_file(wave_path, lambda path: path.write_bytes(payload))
                _atomic_file(timing_path, lambda path: path.write_text(json.dumps(timings), encoding="utf-8"))
                return payload, timings

            payload, word_timings[idx] = await asyncio.to_thread(synthesize)
            return payload

        revised = set()
        while True:
            try:
                audio = await produce_audio(
                    board, directory, speak,
                    narration_voice=f"Piper · {voice_file.stem} (local)", strict_voice=True,
                    segments_only=True, scene_cache=scene_cache,
                )
                break
            except NarrationOverrun as error:
                if error.index in revised:
                    raise
                revised.add(error.index)
                scene = board.scenes[error.index]
                words = max(3, int(len(scene.narration.split()) / error.ratio * 0.85))
                line = await generate(
                    f"Rewrite this spoken line in at most {words} words. Preserve meaning, return only the line. "
                    f"Line: {scene.narration}", max_tokens=1600, stage="voice_repair",
                )
                if not 3 <= len(line.split()) <= words:
                    raise ValueError("The revised narration still exceeds its word budget.")
                if all(ref < len(passages) for ref in scene.source_refs):
                    check_support({"headline": scene.headline, "narration": line, "source_refs": scene.source_refs},
                                  passages, len(passages), False)
                board.scenes[error.index] = scene.model_copy(update={"narration": line})
        board, audio = await asyncio.to_thread(align_audio_timeline, board, audio, directory)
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

        await emit("motion_coder", f"{api.label} is animating the scenes.", 55)
        palette = _normalize_palette(art_direction.get("palette"))
        visual_style = art_direction.get("visual_style", "Clean editorial vector motion")
        continuity = art_direction.get("continuity", "")
        finished_shots = 0

        async def generate_shot(index: int, scene: StoryScene, extra_note: str = "") -> str:
            nonlocal finished_shots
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
                + (f"\nFix this issue: {extra_note}" if extra_note else "")
            )
            if index in recipes and not extra_note:
                body = recipe_body(recipes[index], recipes.get(index - 1))
            else:
                body = await generate(shot_prompt, max_tokens=12000, stage=f"motion_{index + 1}")
            if not extra_note:
                finished_shots += 1
                await emit("motion_coder", f"Animated {finished_shots} of {len(board.scenes)} shots.",
                           55 + 18 * finished_shots / len(board.scenes))
            return body

        async def draw_shots(indices, note=""):
            tasks = []
            try:
                async with asyncio.TaskGroup() as group:
                    for index in indices:
                        tasks.append(group.create_task(generate_shot(index, board.scenes[index], note)))
            except ExceptionGroup as errors:
                raise errors.exceptions[0] from errors
            return [task.result() for task in tasks]

        shot_bodies = await draw_shots(range(len(board.scenes)))
        times = director_review_times(board, include_cuts=True)
        await emit("vision_director", "Checking motion and scene transitions.", 78)

        async def review_sheet(prompt, sheets):
            for attempt in range(2):
                try:
                    return json.loads(await generate(prompt, pictures=sheets, max_tokens=2400, stage="visual_review", cache=False))
                except (TimeoutError, RuntimeError, ValueError):
                    if attempt:
                        raise

        for attempt in range(3):
            try:
                html = sanitize_motion_html(compose_film_html(board, art_direction, shot_bodies))
                await capture_keyframes(html, directory, times, validate_clock=True)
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
            sheets = await asyncio.to_thread(review_sheets, directory / "audit", times)
            review = await review_sheet(
                    f"Inspect these contact sheets against the supplied story. They show {len(times)} "
                    f"sampled frames at timestamps {times} (trailing dark cells without a timestamp are grid padding, "
                    "not blank frames; multiple timestamps within the same shot's [start, end] range naturally share "
                    "that shot's headline). Return JSON with usable (boolean), issues (short string), and optional "
                    "bad_shots (array of 0-based shot indices that need redrawing, required when usable is false). "
                    "Fail unreadable/cropped/overlapped "
                    "headlines, blank sampled frames, unrelated subject or static shots. Check visual continuity "
                    "across cuts and ensure depicted actions match the narration. " +
                    json.dumps([scene.model_dump(include={"start", "end", "headline", "narration", "visual_prompt"})
                                for scene in board.scenes]), sheets)
            (directory / "visual-review.json").write_text(json.dumps(review, indent=2))
            if review.get("usable") is True:
                break
            bad_indices = sorted({i for i in review.get("bad_shots", []) or []
                                  if type(i) is int and 0 <= i < len(board.scenes)})
            note = str(review.get("issues") or "The reviewer rejected the animation.")[:800]
            if attempt == 2 or not bad_indices:
                raise ValueError(note)
            await emit("motion_coder", f"Redrawing {len(bad_indices)} shots flagged during visual review.", 83 + attempt * 3)
            regenerated = await draw_shots(bad_indices, f"Review pass {attempt + 1}: {note}")
            for i, body in zip(bad_indices, regenerated, strict=True):
                shot_bodies[i] = body
        (directory / "motion.txt").write_text(html)

    cover = sorted((directory / "audit").glob("frame-*.png"))[1]
    asset = StudioAsset(id="cover", kind="thumbnail", label="Cover", mime_type="image/png",
                        url=f"/media/{directory.name}/audit/{cover.name}", local_path=cover)
    await emit("renderer", "Assembling the browser reel.", 95)
    return prepare_reel(
        html, board, [asset], audio, directory, quality_mode,
        review_label=f"{api.label}-reviewed animation",
        production_provider=api.label, production_models=api.used_models, source_url=source_url,
    )


async def review_export(settings, directory, api=None):
    api = api or StudioModelAPI(settings)
    storyboard = directory / "storyboard.json"
    timing = ""
    if storyboard.is_file():
        board = Storyboard.model_validate_json(storyboard.read_text(encoding="utf-8"))
        samples = director_review_times(board)
        locations = [next(i for i, scene in enumerate(board.scenes, 1) if time < scene.end) for time in samples]
        timing = f" Samples in reading order: {list(zip(samples, locations, strict=True))}, as (seconds, shot number)."
    async with httpx.AsyncClient(timeout=httpx.Timeout(100, connect=15)) as client:
        response = await api.generate(client,
            "Inspect these encoded frames at phone size (3-column grid of sampled timestamps; any trailing dark "
            "cells after the last sample are grid padding, not blank frames). A heading stays visible within its shot. "
            "The same caption may appear in multiple samples when the line is still being spoken. Only flag duplicated "
            "text when it appears twice within one frame. Check composition, contrast, "
            "caption legibility, subject continuity and clarity. Return JSON with usable (boolean), "
            "strengths (string), issues (string)." + timing,
            (directory / "audit/contact-sheet.png",), max_tokens=2000)
    review = json.loads(response)
    if not isinstance(review.get("usable"), bool) or not isinstance(review.get("issues"), str):
        raise ValueError(f"{api.label} returned an invalid final review")
    (directory / "export-review.json").write_text(json.dumps(review, indent=2))
    return review
