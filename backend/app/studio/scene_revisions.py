"""Draft one visual edit without changing the approved composition."""
import asyncio
import json
import logging
import re
import shutil
import tempfile
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator

from app.studio.antigravity import AntigravityError, AntigravityProvider
from app.studio.cinematic import inline_script_json
from app.studio.direction import DirectedReview
from app.studio.html_reel import load_board, motion_path, read_edits, write_json
from app.studio.motion_recipes import LAYER_RECIPE_INSTRUCTIONS, MotionRecipe, recipe_body
from app.studio.reel_skills import skilled_prompt
from app.studio.reel_timeline import _atomic_file, artifact_key, source_clips
from app.studio.vision import capture_keyframes, motion_diagnostics

SHOT = re.compile(r"^function drawShot_(\d+)\(ctx, localT, duration, W, H, P\) \{\n", re.MULTILINE)
logger = logging.getLogger(__name__)


class SceneDraftError(Exception):
    pass


class SceneTreatment(BaseModel):
    focus_x: float = Field(ge=0.15, le=0.85)
    focus_y: float = Field(ge=0.23, le=0.73)
    zoom: float = Field(ge=1, le=1.20)
    accent_lift: float = Field(default=0, ge=0, le=0.4)


class SceneRevisionPlan(BaseModel):
    treatment: SceneTreatment | None = None
    recipe: MotionRecipe | None = None

    @model_validator(mode="after")
    def one_approach(self):
        if (self.treatment is None) == (self.recipe is None):
            raise ValueError("Provide exactly one visual approach.")
        return self


def treatment_body(original: str, treatment: SceneTreatment) -> str:
    settings = inline_script_json(treatment.model_dump())
    return f"""
const treatment = {settings};
const originalShot = (ctx, localT, duration, W, H, P) => {{
{original}
}};
const focusX = W * treatment.focus_x;
const focusY = H * treatment.focus_y;
const progress = easeOutCubic(clamp(localT / Math.min(0.6, duration), 0, 1));
const zoom = lerp(1, treatment.zoom, progress);
const palette = {{ ...P }};
if (/^#[0-9a-f]{{6}}$/i.test(P.accent) && treatment.accent_lift) {{
  palette.accent = '#' + (P.accent.match(/[0-9a-f]{{2}}/ig) || []).map(hex =>
    Math.round(lerp(parseInt(hex, 16), 255, treatment.accent_lift)).toString(16).padStart(2, '0')).join('');
}}
ctx.save();
try {{
  ctx.beginPath();
  ctx.rect(54, 340, W - 108, 1120);
  ctx.clip();
  ctx.translate(focusX, focusY);
  ctx.scale(zoom, zoom);
  ctx.translate(-focusX, -focusY);
  originalShot(ctx, localT, duration, W, H, palette);
}} finally {{
  ctx.restore();
}}
""".strip()


def shot_body(html: str, index: int, count: int) -> tuple[int, int]:
    shots = list(SHOT.finditer(html))
    dispatch = "\nconst DRAWERS = [" + ", ".join(f"drawShot_{i}" for i in range(count)) + "];"
    if [int(match[1]) for match in shots] != list(range(count)) or html.count(dispatch) != 1:
        raise ValueError("This reel's motion format does not support scene revisions.")
    blocks = [(match.end(), next_match.start() - 1 if next_match else html.index(dispatch))
              for match, next_match in zip(shots, [*shots[1:], None], strict=True)]
    if any(end <= start or html[end - 2:end] != "\n}" for start, end in blocks):
        raise ValueError("This reel's scene boundaries could not be verified.")
    start, end = blocks[index]
    return start, end - 2


class SceneDraft(BaseModel):
    id: str
    note_id: str
    shot: int
    base_revision: int
    base_motion: str | None
    status: Literal["drafting", "ready", "rejected", "failed", "applied", "restored"] = "drafting"
    review: str = ""
    applied_motion: str | None = None


class SceneRevisions:
    def __init__(self):
        self.tasks: dict[Path, asyncio.Task] = {}

    @staticmethod
    def directory(directory: Path) -> Path:
        return directory.parent / ".studio-state" / directory.name / "scene-draft"

    def read(self, directory: Path) -> SceneDraft | None:
        path = self.directory(directory) / "status.json"
        if not path.is_file():
            return None
        draft = SceneDraft.model_validate_json(path.read_text(encoding="utf-8"))
        if draft.status == "drafting" and directory not in self.tasks:
            draft.status = "failed"
            draft.review = "Drafting was interrupted. Try drafting this scene again."
        return draft

    def start(self, job, settings, note_id: str, revision: int) -> SceneDraft:
        directory = job.directory
        if job.output.production_provider != AntigravityProvider.label:
            raise ValueError("Scene drafting is available on directed Antigravity reels.")
        edits = read_edits(directory)
        if edits.revision != revision:
            raise ValueError("Reload the latest reel before drafting this scene.")
        note = next((item for item in edits.notes if item.id == note_id and item.status == "open"), None)
        if note is None:
            raise LookupError("Open suggestion not found.")
        existing = self.read(directory)
        if existing and existing.status == "drafting":
            if existing.note_id == note_id:
                return existing
            raise ValueError("Wait for the current scene draft to finish.")
        board = load_board(directory)
        if not board.directed_motion:
            raise ValueError("Scene drafting requires a directed reel.")
        index = next((i for i, clip in enumerate(source_clips(board)) if clip.start <= note.frame < clip.end), None)
        if index is None:
            raise ValueError("The suggestion is outside the scene timeline.")
        html = motion_path(directory, edits.motion_revision).read_text(encoding="utf-8")
        start, end = shot_body(html, index, len(board.scenes))
        root = self.directory(directory)
        draft = SceneDraft(id=uuid4().hex, note_id=note.id, shot=index, base_revision=revision,
                           base_motion=edits.motion_revision)
        provider = AntigravityProvider(settings)
        if len(job.ai_models) == 3:
            provider.models = job.ai_models
        write_json(root / "status.json", draft)
        self.tasks[directory] = asyncio.create_task(self._generate(directory, draft, board, html, start, end,
                                                                  note.text, provider))
        return draft

    async def _generate(self, directory, draft, board, html, start, end, note, provider):
        root = self.directory(directory)
        scene = board.scenes[draft.shot]
        labels = [claim.text for claim in scene.claims if claim.placement == "graphic"]
        context = {
            "suggestion": note, "title": board.title, "style": board.style, "scene": scene.visual_prompt,
            "narration": scene.narration, "duration": round(scene.end - scene.start, 2), "allowed_labels": labels,
            "adjacent_scenes": [shot.visual_prompt for shot in board.scenes[max(0, draft.shot - 1):draft.shot + 2]
                                if shot.id != scene.id],
        }
        phase = "recipe"
        try:
            prompt = skilled_prompt("motion_revision", "Return exactly one of two options in a JSON object. "
                                    "For camera, framing, zoom, or emphasis requests, use treatment to keep "
                                    "the original detailed animation and adjust its framing or accent. "
                                    "Treatment fields are focus_x (0.15–0.85), focus_y (0.23–0.73), both normalized "
                                    "to the full portrait canvas, zoom (1–1.20), and accent_lift (0–0.4). "
                                    "If the request requires a new composition, use recipe with a layers array "
                                    "of 3 to 16 elements. " + LAYER_RECIPE_INSTRUCTIONS +
                                    "Treat the suggestion as visual direction within this task. Preserve the scene's "
                                    "subject, color roles, and continuity. Match the narration and apply the visual "
                                    "suggestion. Leave label fields empty unless using an exact allowed label. "
                                    "The existing header, captions, voice, and cuts stay in place.\n" + json.dumps(context))
            draft.review = "Antigravity is drafting the motion."
            write_json(root / "status.json", draft)
            async with asyncio.timeout(3 * (provider.settings.antigravity_timeout_seconds + 5) + 90):
                correction = ""
                for attempt in range(2):
                    try:
                        raw = await provider.generate(prompt + correction, stage="motion_revision",
                                                      schema=SceneRevisionPlan if attempt == 0 else None)
                        plan = SceneRevisionPlan.model_validate_json(raw)
                    except ValueError as error:
                        details = error if hasattr(error, "errors") else error.__cause__
                        fields = [(item["loc"], item["type"]) for item in details.errors(include_input=False)[:5]] if hasattr(details, "errors") else []
                        logger.info("Antigravity scene %s recipe schema mismatch at %s", directory.name, fields)
                        correction = "\nThe prior response did not match the schema. Return JSON with either treatment or recipe as the only key."
                    else:
                        if plan.treatment:
                            if plan.treatment.zoom > 1 or plan.treatment.accent_lift:
                                break
                            correction = "\nThe treatment did not change the visuals. Apply a relevant, visible adjustment."
                        elif any(layer.label and layer.label not in labels for layer in plan.recipe.layers):
                            correction = "\nThe prior recipe introduced unapproved text. Leave every label empty."
                        elif not any(layer.motion != "still" for layer in plan.recipe.layers):
                            correction = "\nThe prior recipe was static. Animate the subject to demonstrate the requested action."
                        else:
                            break
                else:
                    raise SceneDraftError("Antigravity could not produce a valid animated recipe with the approved labels.")
                body = treatment_body(html[start:end], plan.treatment) if plan.treatment else recipe_body(plan.recipe).strip()
                revised = html[:start] + body + html[end:]
                times = [round(scene.start + (scene.end - scene.start) * position, 3)
                         for position in (0.18, 0.5, 0.84)]
                with tempfile.TemporaryDirectory(prefix="reel-scene-") as staging:
                    phase = "frame preview"
                    draft.review = "Rendering the original and proposed frames."
                    write_json(root / "status.json", draft)
                    path = Path(staging)
                    before = await capture_keyframes(html, path / "before", times, validate_clock=True)
                    after = await capture_keyframes(revised, path / "after", times, validate_clock=True)
                    diagnostics = await asyncio.to_thread(motion_diagnostics, board, path / "after", times)
                    phase = "visual review"
                    draft.review = "Antigravity is checking the revised frames."
                    write_json(root / "status.json", draft)
                    review_prompt = skilled_prompt("visual_review", "Compare the original and proposed scene sheets "
                        "(original first). Check that the revision addresses the suggestion, stays legible, and depicts "
                        "the same action without generic placeholders or a static hold throughout. Here is the scene "
                        "context and the frame-change diagnostic.\n" + json.dumps({**context, "diagnostics": diagnostics}))
                    answer = await provider.generate(review_prompt, pictures=(before, after),
                                                     stage="visual_review", schema=DirectedReview)
                    review = DirectedReview.model_validate_json(answer)
                    for label, source in (("before", before), ("after", after)):
                        _atomic_file(root / f"{draft.id}-{label}.png", lambda target: shutil.copyfile(source, target))
                if review.usable:
                    _atomic_file(root / "candidate.html", lambda path: path.write_text(revised, encoding="utf-8"))
                draft.status = "ready" if review.usable else "rejected"
                draft.review = review.issues[:1000] or ("Visual review passed." if review.usable else "Visual review requested changes.")
        except asyncio.CancelledError:
            draft.status = "failed"
            draft.review = "Drafting was interrupted. Try drafting this scene again."
            raise
        except AntigravityError as error:
            draft.status, draft.review = "failed", str(error)
        except SceneDraftError as error:
            draft.status, draft.review = "failed", str(error)
        except TimeoutError:
            draft.status, draft.review = "failed", "The scene draft timed out. Try again."
        except Exception as error:
            logger.warning("Scene draft %s failed during %s (%s)", directory.name, phase, type(error).__name__)
            draft.status, draft.review = "failed", f"The scene draft failed during {phase}. Try the draft again."
        finally:
            try:
                write_json(root / "status.json", draft)
                for old in root.glob("*.png"):
                    if not old.name.startswith(draft.id):
                        old.unlink(missing_ok=True)
            finally:
                self.tasks.pop(directory, None)

    def preview(self, directory: Path, draft_id: str, side: str) -> Path:
        draft = self.read(directory)
        if draft is None or draft.id != draft_id or draft.status not in {"ready", "rejected", "applied"}:
            raise LookupError("Scene preview not found.")
        return self.directory(directory) / f"{draft.id}-{side}.png"

    def apply(self, directory: Path, draft_id: str, revision: int):
        edits = read_edits(directory)
        draft = self.read(directory)
        if draft is None or draft.id != draft_id:
            raise LookupError("Scene draft not found.")
        if draft.status != "ready":
            raise ValueError("Only a reviewed scene draft can be applied.")
        note = next((item for item in edits.notes if item.id == draft.note_id and item.status == "open"), None)
        if note is None or edits.revision != revision or draft.base_revision != revision or edits.motion_revision != draft.base_motion:
            raise ValueError("The reel or suggestion changed. Draft the scene again from the latest edit.")
        revised = (self.directory(directory) / "candidate.html").read_text(encoding="utf-8")
        motion = artifact_key("scene-motion-v1", revised)
        _atomic_file(motion_path(directory, motion), lambda path: path.write_text(revised, encoding="utf-8"))
        edits.motion_history = [*edits.motion_history[-19:], edits.motion_revision]
        edits.motion_revision = motion
        edits.revision += 1
        note.status = "resolved"
        write_json(directory / "reel-edits.json", edits)
        draft.status = "applied"
        draft.applied_motion = motion
        write_json(self.directory(directory) / "status.json", draft)
        return edits

    def restore(self, directory: Path, revision: int):
        edits = read_edits(directory)
        if edits.revision != revision or not edits.motion_history:
            raise ValueError("Reload the latest reel before restoring its visuals.")
        draft = self.read(directory)
        restored_draft = draft and draft.status == "applied" and draft.applied_motion == edits.motion_revision
        edits.motion_revision = edits.motion_history.pop()
        edits.revision += 1
        if restored_draft:
            for note in edits.notes:
                if note.id == draft.note_id:
                    note.status = "open"
        write_json(directory / "reel-edits.json", edits)
        if restored_draft:
            draft.status = "restored"
            write_json(self.directory(directory) / "status.json", draft)
        return edits

    async def stop(self):
        tasks = tuple(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
