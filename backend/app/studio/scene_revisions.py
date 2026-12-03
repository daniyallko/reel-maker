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
from app.studio.html_reel import load_timeline_source, motion_path, read_edits, write_json
from app.studio.motion_recipes import LAYER_RECIPE_INSTRUCTIONS, MotionRecipe, recipe_body
from app.studio.reel_skills import skilled_prompt
from app.studio.reel_timeline import _atomic_file, artifact_key, source_clips
from app.studio.shot_plan import (
    CameraKeyframe,
    CameraTreatment,
    ShotPlan,
    ShotTake,
    approve_shot_take_with_plan,
    camera_treatment_body,
    compile_shot_plan_html,
    load_shot_plan,
    save_shot_plan,
    shot_plan_path,
)
from app.studio.spatial import SPATIAL_PROMPT, SpatialRecipe
from app.studio.vision import capture_keyframes, motion_diagnostics

SHOT = re.compile(r"^function drawShot_(\d+)\(ctx, localT, duration, W, H, P\) \{\n", re.MULTILINE)
logger = logging.getLogger(__name__)


class SceneDraftError(Exception):
    pass


class SceneTreatment(BaseModel):
    focus_x: float = Field(default=0.5, ge=0.15, le=0.85)
    focus_y: float = Field(default=0.5, ge=0.23, le=0.73)
    zoom: float = Field(default=1.0, ge=0.85, le=2.5)
    pan_x: float = Field(default=0.0, ge=-0.4, le=0.4)
    pan_y: float = Field(default=0.0, ge=-0.4, le=0.4)
    easing: Literal["linear", "ease_in", "ease_out", "ease_in_out"] = "ease_out"
    opening: CameraKeyframe | None = None
    ending: CameraKeyframe | None = None
    accent_lift: float = Field(default=0, ge=0, le=0.4)

    def to_camera_treatment(self) -> CameraTreatment:
        opening = self.opening or CameraKeyframe(focus_x=self.focus_x, focus_y=self.focus_y, zoom=1.0, pan_x=0.0, pan_y=0.0)
        ending = self.ending or CameraKeyframe(
            focus_x=self.focus_x,
            focus_y=self.focus_y,
            zoom=self.zoom,
            pan_x=self.pan_x,
            pan_y=self.pan_y,
        )
        return CameraTreatment(opening=opening, ending=ending, easing=self.easing, accent_lift=self.accent_lift)


class SceneRevisionPlan(BaseModel):
    treatment: SceneTreatment | None = None
    recipe: MotionRecipe | None = None

    @model_validator(mode="after")
    def one_approach(self):
        if (self.treatment is None) == (self.recipe is None):
            raise ValueError("Provide exactly one visual approach.")
        return self


class SpatialRevisionPlan(BaseModel):
    treatment: SceneTreatment | None = None
    spatial_recipe: SpatialRecipe | None = None

    @model_validator(mode="after")
    def one_approach(self):
        if (self.treatment is None) == (self.spatial_recipe is None):
            raise ValueError("Provide a camera treatment or a revised 3D recipe.")
        return self


def _keeps_signal_labels(current: SpatialRecipe, updated: SpatialRecipe) -> bool:
    return {signal.label for signal in updated.signals} <= {signal.label for signal in current.signals}


def spatial_revision_prompt(context: dict, current: SpatialRecipe) -> str:
    return skilled_prompt(
        "motion_revision",
        "Use treatment for a camera-only request. Use spatial_recipe for changes to the object's motion or staging. "
        "Preserve the established subject, continuity, approved signal labels, and shot length. "
        + SPATIAL_PROMPT + "\n" + json.dumps({**context, "existing_spatial_recipe": current.model_dump()}),
    )


def treatment_body(original: str, treatment: SceneTreatment) -> str:
    return camera_treatment_body(original, treatment.to_camera_treatment())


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
    spatial_recipe: SpatialRecipe | None = None
    camera_treatment: CameraTreatment | None = None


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
        board = load_timeline_source(directory)
        if not board.directed_motion:
            raise ValueError("Scene drafting requires a directed reel.")
        index = next((i for i, clip in enumerate(source_clips(board)) if clip.start <= note.frame < clip.end), None)
        if index is None:
            raise ValueError("The suggestion is outside the scene timeline.")
        if shot_plan_path(directory).is_file():
            shot_plan = load_shot_plan(directory)
            if index < len(shot_plan.shots) and shot_plan.shots[index].locked:
                raise ValueError("Unlock this shot before drafting a scene revision.")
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
            active = board.shots[draft.shot].approved_take() if isinstance(board, ShotPlan) else None
            current_spatial = active.spatial_recipe if active else None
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
            schema = SpatialRevisionPlan if current_spatial else SceneRevisionPlan
            if current_spatial:
                prompt = spatial_revision_prompt(context, current_spatial)
            draft.review = "Antigravity is drafting the motion."
            write_json(root / "status.json", draft)
            async with asyncio.timeout(3 * (provider.settings.antigravity_timeout_seconds + 5) + 90):
                correction = ""
                for attempt in range(2):
                    try:
                        raw = await provider.generate(prompt + correction, stage="motion_revision",
                                                      schema=schema if attempt == 0 else None)
                        plan = schema.model_validate_json(raw)
                    except ValueError as error:
                        details = error if hasattr(error, "errors") else error.__cause__
                        fields = [(item["loc"], item["type"]) for item in details.errors(include_input=False)[:5]] if hasattr(details, "errors") else []
                        logger.info("Antigravity scene %s recipe schema mismatch at %s", directory.name, fields)
                        visual_key = "spatial_recipe" if current_spatial else "recipe"
                        correction = f"\nReturn JSON with either treatment or {visual_key} as the only key."
                    else:
                        if plan.treatment:
                            if not plan.treatment.to_camera_treatment().is_identity():
                                break
                            correction = "\nThe treatment did not change the visuals. Apply a relevant, visible adjustment."
                        elif current_spatial:
                            if plan.spatial_recipe != current_spatial and _keeps_signal_labels(current_spatial, plan.spatial_recipe):
                                break
                            correction = "\nChange the relevant motion or view and keep the existing signal labels."
                        elif any(layer.label and layer.label not in labels for layer in plan.recipe.layers):
                            correction = "\nThe prior recipe introduced unapproved text. Leave every label empty."
                        elif not any(layer.motion != "still" for layer in plan.recipe.layers):
                            correction = "\nThe prior recipe was static. Animate the subject to demonstrate the requested action."
                        else:
                            break
                else:
                    raise SceneDraftError("Antigravity could not produce a valid animated recipe with the approved labels.")
                if current_spatial:
                    current = board.model_copy(deep=True)
                    take = current.shots[draft.shot].approved_take()
                    take.spatial_recipe = plan.spatial_recipe or current_spatial
                    if plan.treatment:
                        take.treatment = plan.treatment.to_camera_treatment()
                    revised = compile_shot_plan_html(directory, current, base_html=html)
                    draft.spatial_recipe = take.spatial_recipe
                    draft.camera_treatment = take.treatment
                else:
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
        if shot_plan_path(directory).is_file():
            plan = load_shot_plan(directory)
            if draft.shot < len(plan.shots):
                shot = plan.shots[draft.shot]
                if not shot.locked:
                    left, right = shot_body(revised, draft.shot, len(plan.shots))
                    new_take = ShotTake(
                        take_id=f"take-{draft.id[:10]}",
                        source="antigravity",
                        status="approved",
                        label="Antigravity revision",
                        duration_frames=shot.duration_frames,
                        treatment=draft.camera_treatment or CameraTreatment(),
                        asset_refs=list(shot.asset_refs),
                        spatial_recipe=draft.spatial_recipe,
                        motion_body=revised[left:right],
                        review=draft.review,
                        note_id=draft.note_id,
                    )
                    shot.take_history = [*shot.take_history[-19:], shot.approved_take_id]
                    for item in shot.takes:
                        if item.status == "approved":
                            item.status = "draft"
                    shot.takes.append(new_take)
                    shot.approved_take_id = new_take.take_id
                    plan.plan_revision += 1
                    save_shot_plan(directory, plan)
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
        if restored_draft and shot_plan_path(directory).is_file():
            plan = load_shot_plan(directory)
            if draft.shot < len(plan.shots) and plan.shots[draft.shot].take_history:
                shot = plan.shots[draft.shot]
                if not shot.locked:
                    previous_id = shot.take_history.pop()
                    for item in shot.takes:
                        item.status = "approved" if item.take_id == previous_id else ("draft" if item.status == "approved" else item.status)
                    shot.approved_take_id = previous_id
                    plan.plan_revision += 1
                    save_shot_plan(directory, plan)
        if restored_draft:
            draft.status = "restored"
            write_json(self.directory(directory) / "status.json", draft)
        return edits

    async def stop(self):
        tasks = tuple(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def draft_shot_take_with_antigravity(job, settings, shot_id: str, note: str, *, revision: int):
    if job.output.production_provider != AntigravityProvider.label:
        raise ValueError("AI shot drafting is available on directed Antigravity reels.")
    directory = job.directory
    edits = read_edits(directory)
    if edits.revision != revision:
        raise ValueError("Reload the latest reel before drafting a take.")
    plan = load_shot_plan(directory)
    shot_index = next((i for i, item in enumerate(plan.shots) if item.shot_id == shot_id), None)
    if shot_index is None:
        raise LookupError(f"Shot {shot_id} not found.")
    shot = plan.shots[shot_index]
    if shot.locked:
        raise PermissionError("Unlock this shot before drafting a new take.")
    approved = shot.approved_take()
    labels = [claim.text for claim in shot.claims if claim.placement == "graphic"]
    context = {
        "suggestion": note,
        "title": plan.title,
        "style": plan.style,
        "shot_id": shot.shot_id,
        "purpose": shot.purpose,
        "scene": shot.visual_prompt,
        "narration": shot.narration,
        "duration": round(shot.duration_frames / plan.fps, 2),
        "allowed_labels": labels,
        "adjacent_scenes": [item.visual_prompt for item in plan.shots[max(0, shot_index - 1):shot_index + 2] if item.shot_id != shot.shot_id],
    }
    provider = AntigravityProvider(settings)
    if len(job.ai_models) == 3:
        provider.models = job.ai_models
    prompt = skilled_prompt(
        "motion_revision",
        "Return a JSON object with either treatment (opening/ending keyframed pan/zoom/focus/easing) "
        "or recipe (layers array of 3 to 16 elements). "
        "For camera, framing, pan, zoom, or emphasis requests, use treatment with opening and ending keyframes "
        "(focus_x 0.15–0.85, focus_y 0.23–0.73, zoom 0.85–2.5, pan_x/pan_y -0.4–0.4) and easing "
        "(linear, ease_in, ease_out, ease_in_out). "
        + LAYER_RECIPE_INSTRUCTIONS
        + "Leave label fields empty unless using an exact allowed label.\n"
        + json.dumps(context),
    )
    new_spatial, recipe = None, None
    if approved.spatial_recipe:
        prompt = spatial_revision_prompt(context, approved.spatial_recipe)
        raw = await provider.generate(prompt, stage="motion_revision", schema=SpatialRevisionPlan)
        revision_plan = SpatialRevisionPlan.model_validate_json(raw)
        new_spatial = revision_plan.spatial_recipe or approved.spatial_recipe
        if not _keeps_signal_labels(approved.spatial_recipe, new_spatial):
            raise ValueError("Draft take introduced new signal labels.")
    else:
        raw = await provider.generate(prompt, stage="motion_revision", schema=SceneRevisionPlan)
        revision_plan = SceneRevisionPlan.model_validate_json(raw)
        recipe = revision_plan.recipe
    if recipe and any(layer.label and layer.label not in labels for layer in recipe.layers):
        raise ValueError("Draft take introduced unapproved graphic text.")
    treatment = revision_plan.treatment.to_camera_treatment() if revision_plan.treatment else approved.treatment
    new_take = ShotTake(
        take_id=f"take-{uuid4().hex[:10]}",
        source="antigravity",
        status="draft",
        label=f"AI draft · {note[:48]}",
        note=note,
        duration_frames=approved.duration_frames,
        treatment=treatment,
        asset_refs=list(approved.asset_refs),
        recipe=recipe or approved.recipe,
        spatial_recipe=new_spatial,
        motion_body=None if recipe else approved.motion_body,
        look=approved.look,
        review="Draft take ready for comparison.",
    )
    # Re-read edits after async inference to enforce optimistic revision concurrency.
    latest_edits = read_edits(directory)
    if latest_edits.revision != revision:
        raise ValueError("The reel changed while drafting this take. Reload and try again.")
    latest_plan = load_shot_plan(directory)
    latest_shot = next(item for item in latest_plan.shots if item.shot_id == shot_id)
    if latest_shot.locked:
        raise PermissionError("Unlock this shot before saving a draft take.")
    latest_shot.takes.append(new_take)
    latest_plan.plan_revision += 1
    latest_edits.revision += 1
    save_shot_plan(directory, latest_plan)
    write_json(directory / "reel-edits.json", latest_edits)
    return latest_plan, new_take, latest_edits
