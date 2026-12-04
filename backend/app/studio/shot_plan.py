"""Versioned shot plan, keyframed camera treatment, take management, and HTML compilation."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import math
import re
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from bs4 import BeautifulSoup
from PIL import Image
from playwright.async_api import async_playwright
from pydantic import BaseModel, Field, model_validator

from app.studio.asset_library import (
    LookSettings,
    load_asset_library,
    look_css_filter,
    resolve_asset_file,
)
from app.studio.cinematic import inline_script_json
from app.studio.motion import sanitize_motion_html
from app.studio.motion_recipes import MotionRecipe, recipe_body
from app.studio.reel_timeline import FPS, ReelClip, _atomic_file, artifact_key, resolve_clips
from app.studio.schemas import (
    SceneMetric,
    ResolvedShotEvent,
    ScoreDirection,
    SourceCitation,
    Storyboard,
    StoryScene,
    StudioAsset,
    VerifiedClaim,
)
from app.studio.spatial import SpatialRecipe, inject_spatial_stage
from app.studio.timebase import DIRECTED_TARGET_FRAMES
from app.studio.urls import configure_offline_page, localize_motion_html

if TYPE_CHECKING:
    from app.studio.html_reel import ReelEdits

SHOT_BLOCK = re.compile(r"^function drawShot_(\d+)\(ctx, localT, duration, W, H, P\) \{\n", re.MULTILINE)
SHOTS_ASSIGN = re.compile(r"^const SHOTS = .*?;$", re.MULTILINE)
SEEK_CLAMP = re.compile(r"(window\.seekTo\s*=\s*function\s*\(\s*t\s*\)\s*\{\s*\n?\s*t\s*=\s*clamp\(t,\s*0,\s*)[0-9]+(?:\.[0-9]+)?(\);)")
_preview_lane = asyncio.Lock()


class CameraKeyframe(BaseModel):
    focus_x: float = Field(default=0.5, ge=0.05, le=0.95)
    focus_y: float = Field(default=0.5, ge=0.05, le=0.95)
    zoom: float = Field(default=1.0, ge=0.85, le=2.5)
    pan_x: float = Field(default=0.0, ge=-0.4, le=0.4)
    pan_y: float = Field(default=0.0, ge=-0.4, le=0.4)


class CameraTreatment(BaseModel):
    opening: CameraKeyframe = Field(default_factory=CameraKeyframe)
    ending: CameraKeyframe = Field(default_factory=CameraKeyframe)
    easing: Literal["linear", "ease_in", "ease_out", "ease_in_out"] = "ease_in_out"
    accent_lift: float = Field(default=0.0, ge=0.0, le=0.4)

    def is_identity(self) -> bool:
        return (
            self.accent_lift == 0
            and self.opening == CameraKeyframe()
            and self.ending == CameraKeyframe()
        )

    @classmethod
    def from_camera_hint(cls, camera: str) -> CameraTreatment:
        if camera == "push_in":
            return cls(
                opening=CameraKeyframe(zoom=0.96),
                ending=CameraKeyframe(zoom=1.06),
                easing="ease_out",
            )
        if camera == "pull_out":
            return cls(
                opening=CameraKeyframe(zoom=1.08),
                ending=CameraKeyframe(zoom=1.0),
                easing="ease_out",
            )
        if camera == "pan_left":
            return cls(
                opening=CameraKeyframe(zoom=1.04, pan_x=0.03),
                ending=CameraKeyframe(zoom=1.04, pan_x=-0.03),
                easing="ease_in_out",
            )
        if camera == "pan_right":
            return cls(
                opening=CameraKeyframe(zoom=1.04, pan_x=-0.03),
                ending=CameraKeyframe(zoom=1.04, pan_x=0.03),
                easing="ease_in_out",
            )
        return cls()


class MaskKeyframe(BaseModel):
    shape: Literal["none", "rounded", "circle", "rect", "inset"] = "rounded"
    x: float = Field(default=0.0, ge=0.0, le=0.95)
    y: float = Field(default=0.0, ge=0.0, le=0.95)
    w: float = Field(default=1.0, ge=0.05, le=1.0)
    h: float = Field(default=1.0, ge=0.05, le=1.0)
    radius: float = Field(default=36.0, ge=0.0, le=240.0)


class RegionalMask(BaseModel):
    opening: MaskKeyframe = Field(default_factory=MaskKeyframe)
    ending: MaskKeyframe = Field(default_factory=MaskKeyframe)
    easing: Literal["linear", "ease_in", "ease_out", "ease_in_out"] = "ease_in_out"


class ShotAssetRef(BaseModel):
    asset_id: str = Field(min_length=1, max_length=80)
    version: str = Field(default="v1", min_length=1, max_length=64)
    role: Literal["primary", "background", "subject", "foreground", "reference", "audio", "look"] = "primary"
    label: str = ""
    url: str = ""
    layer_order: int = 0
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    mask: Literal["none", "rounded", "circle", "inset"] = "none"
    region_mask: RegionalMask | None = None
    parallax: float | None = Field(default=None, ge=0.0, le=2.5)


class ShotContinuityRule(BaseModel):
    subject_track: str = Field(default="", max_length=80)
    direction: Literal["none", "left_to_right", "right_to_left", "push_in", "pull_out", "match_cut"] = "none"
    eyeline: str = Field(default="", max_length=120)
    carry_palette: bool = True


class ShotTake(BaseModel):
    take_id: str = Field(min_length=1, max_length=80)
    created_at: float = Field(default_factory=time.time)
    source: Literal["initial", "manual", "antigravity", "restored"] = "initial"
    status: Literal["approved", "draft", "rejected"] = "draft"
    label: str = Field(default="", max_length=120)
    note: str = Field(default="", max_length=500)
    duration_frames: int = Field(ge=15, le=DIRECTED_TARGET_FRAMES)
    extension_frames: int = Field(default=0, ge=0, le=600)
    treatment: CameraTreatment = Field(default_factory=CameraTreatment)
    asset_refs: list[ShotAssetRef] = Field(default_factory=list)
    look: LookSettings | None = None
    recipe: MotionRecipe | None = None
    spatial_recipe: SpatialRecipe | None = None
    motion_body: str | None = None
    review: str = ""
    note_id: str | None = None


class ShotSpec(BaseModel):
    shot_id: str = Field(min_length=1, max_length=80)
    purpose: str = Field(default="story_beat", max_length=80)
    duration_frames: int = Field(ge=15, le=DIRECTED_TARGET_FRAMES)
    headline: str = Field(max_length=80)
    narration: str = ""
    visual_prompt: str = ""
    visual_type: Literal["screenshot", "source_image", "generated_art", "kinetic_type", "diagram", "data"] = "generated_art"
    layout: Literal["hero", "split", "bento", "full_bleed"] = "full_bleed"
    camera: Literal["push_in", "pull_out", "pan_left", "pan_right", "static"] = "push_in"
    animation: Literal["clip_reveal", "stagger", "counter_roll", "path_draw", "parallax"] = "clip_reveal"
    transition: Literal["cut", "wipe", "whip", "dissolve"] = "cut"
    transition_frames: int | None = Field(default=None, ge=0, le=12)
    beat_id: str = ""
    subject_id: str = ""
    events: list[ResolvedShotEvent] = Field(default_factory=list, max_length=8)
    sfx: Literal["whoosh", "pop", "bass_drop", "none"] = "none"
    tone: Literal["neutral", "curious", "measured", "building", "reflective"] = "neutral"
    delivery: str = ""
    callouts: list[str] = Field(default_factory=list, max_length=4)
    metrics: list[SceneMetric] = Field(default_factory=list, max_length=3)
    palette: dict[str, str] = Field(default_factory=dict)
    continuity: ShotContinuityRule = Field(default_factory=ShotContinuityRule)
    source_refs: list[int] = Field(default_factory=list)
    claims: list[VerifiedClaim] = Field(default_factory=list)
    asset_refs: list[ShotAssetRef] = Field(default_factory=list)
    approved_take_id: str = Field(min_length=1, max_length=80)
    locked: bool = False
    takes: list[ShotTake] = Field(min_length=1)
    take_history: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid_takes(self):
        ids = [take.take_id for take in self.takes]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Duplicate take IDs in shot {self.shot_id}.")
        if self.approved_take_id not in ids:
            raise ValueError(f"Approved take {self.approved_take_id} missing from shot {self.shot_id}.")
        return self

    def approved_take(self) -> ShotTake:
        return next(take for take in self.takes if take.take_id == self.approved_take_id)


class ShotPlan(BaseModel):
    version: Literal[1, 2] = 1
    target_frames: int | None = Field(default=None, ge=30, le=DIRECTED_TARGET_FRAMES)
    plan_revision: int = 0
    fps: int = FPS
    title: str
    style: str = "launch"
    voice: str = "Fenrir"
    speech_style: str = "Conversational documentary"
    bpm: int = Field(default=128, gt=0)
    palette: dict[str, str] = Field(default_factory=dict)
    visual_style: str = ""
    continuity: str = ""
    score: ScoreDirection | None = None
    score_version: Literal[3, 4] = 3
    directed_motion: bool = False
    claim_verification: Literal["verified", "pending", "legacy_review"] = "legacy_review"
    sources: list[SourceCitation] = Field(default_factory=list)
    shots: list[ShotSpec] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def unique_shots(self):
        ids = [shot.shot_id for shot in self.shots]
        if len(ids) != len(set(ids)):
            raise ValueError("Shot IDs must be unique.")
        total = self.total_frames
        if not self.fps <= total <= DIRECTED_TARGET_FRAMES:
            raise ValueError("Total shot plan duration must stay between 1 and 60 seconds.")
        return self

    @property
    def total_frames(self) -> int:
        return sum(shot.duration_frames for shot in self.shots)

    @property
    def duration(self) -> float:
        return self.total_frames / self.fps

    @property
    def scenes(self) -> list[StoryScene]:
        return self.to_scenes()

    def to_source_clips(self) -> list[ReelClip]:
        cursor = 0
        clips: list[ReelClip] = []
        for shot in self.shots:
            end = cursor + shot.duration_frames
            clips.append(ReelClip(id=shot.shot_id, scene_id=shot.shot_id, start=cursor, end=end,
                                  transition_frames=shot.transition_frames))
            cursor = end
        return clips

    def to_scenes(self) -> list[StoryScene]:
        cursor = 0
        scenes: list[StoryScene] = []
        for shot in self.shots:
            end = cursor + shot.duration_frames
            scenes.append(
                StoryScene.model_construct(
                    id=shot.shot_id,
                    start=cursor / self.fps,
                    end=end / self.fps,
                    headline=shot.headline[:42],
                    narration=shot.narration,
                    visual_prompt=shot.visual_prompt,
                    source_refs=shot.source_refs,
                    claims=shot.claims,
                    visual_type=shot.visual_type,
                    layout=shot.layout,
                    camera=shot.camera,
                    animation=shot.animation,
                    transition=shot.transition,
                    transition_frames=shot.transition_frames,
                    beat_id=shot.beat_id,
                    subject_id=shot.subject_id,
                    events=shot.events,
                    sfx=shot.sfx,
                    tone=shot.tone,
                    delivery=shot.delivery,
                    callouts=shot.callouts,
                    metrics=shot.metrics,
                )
            )
            cursor = end
        return scenes


class ShotTakeInput(BaseModel):
    treatment: CameraTreatment
    duration_frames: int | None = Field(default=None, ge=15, le=DIRECTED_TARGET_FRAMES)
    label: str = Field(default="", max_length=120)
    note: str = Field(default="", max_length=500)
    asset_refs: list[ShotAssetRef] | None = Field(default=None, max_length=12)
    look: LookSettings | None = None
    approve: bool = False


class ShotLockInput(BaseModel):
    locked: bool


class ShotDraftInput(BaseModel):
    note: str = Field(min_length=1, max_length=1000)


class ShotEventInput(BaseModel):
    frame: int = Field(ge=0, lt=DIRECTED_TARGET_FRAMES)


def shot_plan_path(directory: Path) -> Path:
    return directory / "shot-plan.json"


def save_shot_plan(directory: Path, plan: ShotPlan) -> None:
    _atomic_file(shot_plan_path(directory), lambda path: path.write_text(plan.model_dump_json(indent=2), encoding="utf-8"))


def _extract_canvas_bodies(html: str, count: int) -> list[str] | None:
    shots = list(SHOT_BLOCK.finditer(html))
    dispatch = "\nconst DRAWERS = [" + ", ".join(f"drawShot_{i}" for i in range(count)) + "];"
    if [int(match[1]) for match in shots] != list(range(count)) or html.count(dispatch) != 1:
        return None
    blocks = [
        (match.end(), next_match.start() - 1 if next_match else html.index(dispatch))
        for match, next_match in zip(shots, [*shots[1:], None], strict=True)
    ]
    if any(end <= start or html[end - 2:end] != "\n}" for start, end in blocks):
        return None
    return [html[start:end - 2] for start, end in blocks]


def _default_purpose(index: int, total: int) -> str:
    if index == 0:
        return "opening_reveal"
    if index == total - 1:
        return "payoff"
    return "demonstration"


def build_shot_plan_from_storyboard(
    board: Storyboard,
    html: str | None = None,
    *,
    art_direction: dict | None = None,
    assets: list[StudioAsset] | None = None,
    recipes: dict[int, MotionRecipe] | None = None,
    spatial_recipes: dict[int, SpatialRecipe] | None = None,
    shot_bodies: list[str] | None = None,
    directory: Path | None = None,
) -> ShotPlan:
    bodies = list(shot_bodies) if shot_bodies is not None else (_extract_canvas_bodies(html, len(board.scenes)) if html else None)
    asset_list = list(assets or [])
    if not asset_list and directory is not None:
        output_path = directory / "output" / "studio-output.json"
        if output_path.is_file():
            try:
                data = json.loads(output_path.read_text(encoding="utf-8"))
                for item in data.get("assets") or []:
                    asset_list.append(StudioAsset(
                        id=item["id"], kind=item["kind"], label=item["label"],
                        url=item["url"], mime_type=item["mime_type"], local_path=Path(item["id"]),
                    ))
            except (OSError, ValueError, KeyError):
                pass
    palette = dict((art_direction or {}).get("palette") or {})
    visual_style = str((art_direction or {}).get("visual_style") or "")
    continuity = str((art_direction or {}).get("continuity") or "")
    shots: list[ShotSpec] = []
    for index, scene in enumerate(board.scenes):
        start_frame = math.ceil(scene.start * FPS - 1e-7)
        end_frame = math.ceil(scene.end * FPS - 1e-7) if index < len(board.scenes) - 1 else round(board.duration * FPS)
        duration_frames = max(15, end_frame - start_frame)
        take_id = f"{scene.id}-take-1"
        refs: list[ShotAssetRef] = []
        matched_asset = next((asset for asset in asset_list if asset.id == f"scene-{scene.id}"), None)
        if matched_asset is not None:
            refs.append(ShotAssetRef(
                asset_id=matched_asset.id, version="v1", role="primary",
                label=matched_asset.label, url=matched_asset.url,
            ))
        elif index not in (spatial_recipes or {}) and scene.visual_type in {"screenshot", "source_image", "generated_art"}:
            refs.append(ShotAssetRef(
                asset_id=f"scene-{scene.id}", version="v1", role="primary",
                label=scene.visual_prompt[:60] or scene.headline,
            ))
        treatment = CameraTreatment() if bodies is not None else CameraTreatment.from_camera_hint(scene.camera)
        body = bodies[index] if bodies and index < len(bodies) else None
        recipe = (recipes or {}).get(index)
        take = ShotTake(
            take_id=take_id,
            source="initial",
            status="approved",
            label="Initial take",
            duration_frames=duration_frames,
            treatment=treatment,
            asset_refs=refs,
            recipe=recipe,
            spatial_recipe=(spatial_recipes or {}).get(index),
            motion_body=body,
        )
        subject_track = next((layer.track for layer in recipe.layers if layer.track), "") if recipe else ""
        shots.append(
            ShotSpec(
                shot_id=scene.id,
                purpose=_default_purpose(index, len(board.scenes)),
                duration_frames=duration_frames,
                headline=scene.headline,
                narration=scene.narration,
                visual_prompt=scene.visual_prompt,
                visual_type=scene.visual_type,
                layout=scene.layout,
                camera=scene.camera,
                animation=scene.animation,
                transition=scene.transition,
                transition_frames=scene.transition_frames,
                beat_id=scene.beat_id,
                subject_id=scene.subject_id,
                events=scene.events,
                sfx=scene.sfx,
                tone=scene.tone,
                delivery=scene.delivery,
                callouts=scene.callouts,
                metrics=scene.metrics,
                palette=palette,
                continuity=ShotContinuityRule(subject_track=subject_track),
                source_refs=scene.source_refs,
                claims=scene.claims,
                asset_refs=refs,
                approved_take_id=take_id,
                takes=[take],
            )
        )
    return ShotPlan(
        version=getattr(board, "timing_version", 1),
        target_frames=DIRECTED_TARGET_FRAMES if getattr(board, "timing_version", 1) == 2 else None,
        title=board.title,
        style=board.style,
        voice=board.voice,
        speech_style=board.speech_style,
        bpm=board.bpm,
        palette=palette,
        visual_style=visual_style,
        continuity=continuity,
        score=board.score,
        score_version=board.score_version,
        directed_motion=board.directed_motion,
        claim_verification=board.claim_verification,
        sources=board.sources,
        shots=shots,
    )


def load_shot_plan(directory: Path) -> ShotPlan:
    path = shot_plan_path(directory)
    if path.is_file():
        return ShotPlan.model_validate_json(path.read_text(encoding="utf-8"))
    from app.studio.html_reel import load_board, load_motion

    board = load_board(directory)
    html = load_motion(directory) if (directory / "motion.txt").is_file() else None
    return build_shot_plan_from_storyboard(board, html, directory=directory)


ROLE_LAYER_ORDER = {"background": 0, "primary": 1, "subject": 2, "foreground": 3}
ROLE_DEFAULT_PARALLAX = {"background": 0.55, "primary": 1.0, "subject": 1.0, "foreground": 1.35}


def _resolve_take_layers(directory: Path | None, take: ShotTake) -> tuple[list[dict], list[tuple[str, str]]]:
    if directory is None:
        return [], []
    image_refs = [ref for ref in take.asset_refs if ref.role in ROLE_LAYER_ORDER]
    if not image_refs:
        return [], []
    image_refs.sort(key=lambda item: (ROLE_LAYER_ORDER[item.role], item.layer_order))
    layers: list[dict] = []
    preload: list[tuple[str, str]] = []
    for ref in image_refs:
        try:
            file_path, media_type = resolve_asset_file(directory, ref.asset_id, ref.version, derivative="preview")
        except LookupError:
            continue
        if not media_type.startswith("image/"):
            continue
        key = f"{ref.asset_id}:{ref.version}"
        parallax = ref.parallax if ref.parallax is not None else ROLE_DEFAULT_PARALLAX[ref.role]
        layers.append({
            "key": key,
            "role": ref.role,
            "opacity": ref.opacity,
            "mask": ref.mask,
            "region_mask": ref.region_mask.model_dump() if ref.region_mask is not None else None,
            "parallax": parallax,
        })
        preload.append((key, f"file://{file_path.as_posix()}"))
    return layers, preload


def camera_treatment_body(
    original: str,
    treatment: CameraTreatment,
    *,
    layers: list[dict] | None = None,
    look: LookSettings | None = None,
) -> str:
    layer_list = layers or []
    active_look = look if (look is not None and not look.is_identity()) else None
    if treatment.is_identity() and not layer_list and active_look is None:
        return original
    settings = inline_script_json(treatment.model_dump())
    layers_json = inline_script_json(layer_list)
    look_json = inline_script_json({
        "filter": look_css_filter(active_look),
        "temperature": active_look.temperature if active_look else 0.0,
        "accent": active_look.accent if active_look else "",
        "background": active_look.background if active_look else "",
    })
    return f"""
const treatment = {settings};
const shotLayers = {layers_json};
const shotLook = {look_json};
const originalShot = (ctx, localT, duration, W, H, P) => {{
{original}
}};
const rawU = clamp(localT / Math.max(0.001, duration), 0, 1);
const easedT = treatment.easing === 'linear' ? rawU
  : treatment.easing === 'ease_in' ? rawU * rawU * rawU
  : treatment.easing === 'ease_out' ? 1 - Math.pow(1 - rawU, 3)
  : (rawU < 0.5 ? 4 * rawU * rawU * rawU : 1 - Math.pow(-2 * rawU + 2, 3) / 2);
const focusX = W * lerp(treatment.opening.focus_x, treatment.ending.focus_x, easedT);
const focusY = H * lerp(treatment.opening.focus_y, treatment.ending.focus_y, easedT);
const zoom = lerp(treatment.opening.zoom, treatment.ending.zoom, easedT);
const panX = W * lerp(treatment.opening.pan_x, treatment.ending.pan_x, easedT);
const panY = H * lerp(treatment.opening.pan_y, treatment.ending.pan_y, easedT);
const palette = {{ ...P }};
if (shotLook.background) palette.bg = shotLook.background;
if (shotLook.accent) palette.accent = shotLook.accent;
if (/^#[0-9a-f]{{6}}$/i.test(palette.accent) && treatment.accent_lift) {{
  palette.accent = '#' + (palette.accent.match(/[0-9a-f]{{2}}/ig) || []).map(hex =>
    Math.round(lerp(parseInt(hex, 16), 255, treatment.accent_lift)).toString(16).padStart(2, '0')).join('');
}}
const safeX = 54, safeY = 340, safeW = W - 108, safeH = 1120;
const drawAssetLayer = (layer) => {{
  const el = document.querySelector('img[data-asset-ref="' + layer.key + '"]');
  if (!el || !el.complete || !el.naturalWidth || !el.naturalHeight) return;
  const factor = Number(layer.parallax || 1);
  const layerZoom = 1 + (zoom - 1) * factor;
  const layerPanX = panX * factor;
  const layerPanY = panY * factor;
  const box = layer.role === 'foreground'
    ? {{ x: safeX + safeW * 0.14, y: safeY + safeH * 0.52, w: safeW * 0.72, h: safeH * 0.36 }}
    : layer.role === 'subject' || layer.role === 'primary'
    ? {{ x: safeX + 56, y: safeY + 80, w: safeW - 112, h: safeH - 160 }}
    : {{ x: safeX, y: safeY, w: safeW, h: safeH }};
  const imgRatio = el.naturalWidth / el.naturalHeight;
  const boxRatio = box.w / box.h;
  const drawW = imgRatio > boxRatio ? box.h * imgRatio : box.w;
  const drawH = imgRatio > boxRatio ? box.h : box.w / imgRatio;
  const drawX = box.x + (box.w - drawW) / 2;
  const drawY = box.y + (box.h - drawH) / 2;
  ctx.save();
  try {{
    ctx.globalAlpha = clamp(Number(layer.opacity ?? 1), 0, 1);
    ctx.beginPath();
    if (layer.region_mask) {{
      const rm = layer.region_mask;
      const mu = rm.easing === 'linear' ? rawU
        : rm.easing === 'ease_in' ? rawU * rawU * rawU
        : rm.easing === 'ease_out' ? 1 - Math.pow(1 - rawU, 3)
        : (rawU < 0.5 ? 4 * rawU * rawU * rawU : 1 - Math.pow(-2 * rawU + 2, 3) / 2);
      const rx = box.x + box.w * lerp(rm.opening.x, rm.ending.x, mu);
      const ry = box.y + box.h * lerp(rm.opening.y, rm.ending.y, mu);
      const rw = Math.max(4, box.w * lerp(rm.opening.w, rm.ending.w, mu));
      const rh = Math.max(4, box.h * lerp(rm.opening.h, rm.ending.h, mu));
      const rr = lerp(rm.opening.radius || 0, rm.ending.radius || 0, mu);
      if (rm.opening.shape === 'circle' || rm.ending.shape === 'circle') {{
        ctx.arc(rx + rw / 2, ry + rh / 2, Math.min(rw, rh) * 0.5, 0, Math.PI * 2);
      }} else if (rr > 0 || rm.opening.shape === 'rounded' || rm.ending.shape === 'rounded') {{
        roundRectPath(ctx, rx, ry, rw, rh, rr);
      }} else {{
        ctx.rect(rx, ry, rw, rh);
      }}
    }} else if (layer.mask === 'circle') {{
      const r = Math.min(box.w, box.h) * 0.45;
      ctx.arc(box.x + box.w / 2, box.y + box.h / 2, r, 0, Math.PI * 2);
    }} else if (layer.mask === 'rounded') {{
      roundRectPath(ctx, box.x, box.y, box.w, box.h, 36);
    }} else if (layer.mask === 'inset') {{
      roundRectPath(ctx, box.x + 28, box.y + 28, box.w - 56, box.h - 56, 28);
    }} else {{
      ctx.rect(box.x, box.y, box.w, box.h);
    }}
    ctx.clip();
    ctx.translate(focusX + layerPanX, focusY + layerPanY);
    ctx.scale(layerZoom, layerZoom);
    ctx.translate(-focusX, -focusY);
    ctx.drawImage(el, drawX, drawY, drawW, drawH);
  }} finally {{
    ctx.restore();
  }}
}};
ctx.save();
try {{
  if (shotLook.filter && shotLook.filter !== 'none') {{
    ctx.filter = shotLook.filter;
  }}
  ctx.beginPath();
  ctx.rect(safeX, safeY, safeW, safeH);
  ctx.clip();
  ctx.save();
  ctx.translate(focusX + panX, focusY + panY);
  ctx.scale(zoom, zoom);
  ctx.translate(-focusX, -focusY);
  originalShot(ctx, localT, duration, W, H, palette);
  ctx.restore();
  for (const layer of shotLayers) {{
    drawAssetLayer(layer);
  }}
  if (Math.abs(shotLook.temperature || 0) > 0.01) {{
    ctx.save();
    ctx.filter = 'none';
    ctx.globalCompositeOperation = 'soft-light';
    ctx.fillStyle = shotLook.temperature > 0
      ? 'rgba(255, 168, 76, ' + (Math.min(0.45, shotLook.temperature * 0.42)).toFixed(3) + ')'
      : 'rgba(84, 176, 255, ' + (Math.min(0.45, Math.abs(shotLook.temperature) * 0.42)).toFixed(3) + ')';
    ctx.fillRect(safeX, safeY, safeW, safeH);
    ctx.restore();
  }}
}} finally {{
  ctx.restore();
}}
""".strip()


def _compiled_shot_body(
    shot: ShotSpec,
    take: ShotTake,
    previous_take: ShotTake | None,
    directory: Path | None = None,
) -> tuple[str, list[tuple[str, str]]]:
    if take.motion_body is not None:
        base = take.motion_body
    elif take.recipe is not None:
        base = recipe_body(take.recipe, previous_take.recipe if previous_take else None)
    else:
        base = "ctx.fillStyle = P.surface; ctx.fillRect(140, 520, 800, 640);"
    layers, preload = _resolve_take_layers(directory, take)
    return camera_treatment_body(base, take.treatment, layers=layers, look=take.look), preload


def _sync_preload_images(html: str, preload: list[tuple[str, str]]) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for old in soup.find_all(attrs={"id": "shot-asset-preload"}):
        old.decompose()
    seen: dict[str, str] = {}
    for key, src in preload:
        seen.setdefault(key, src)
    if not seen:
        return str(soup)
    holder = soup.new_tag("div", id="shot-asset-preload", hidden="hidden")
    for key, src in seen.items():
        img = soup.new_tag("img", attrs={"data-asset-ref": key, "src": src, "alt": ""})
        holder.append(img)
    body = soup.body or soup
    body.insert(0, holder)
    return str(soup)


def _inject_dom_camera_bridge(html: str, plan: ShotPlan, original_scenes=None) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all("script", attrs={"data-shot-camera-bridge": "1"}):
        tag.decompose()
    shots_data = []
    cursor = 0
    for index, shot in enumerate(plan.shots):
        take = shot.approved_take()
        end = cursor + shot.duration_frames
        active_look = take.look if (take.look is not None and not take.look.is_identity()) else None
        original = original_scenes[index] if original_scenes else None
        shots_data.append({
            "start": cursor / plan.fps,
            "end": end / plan.fps,
            "sourceStart": original.start if original else cursor / plan.fps,
            "sourceEnd": original.end if original else end / plan.fps,
            "treatment": take.treatment.model_dump(),
            "filter": look_css_filter(active_look),
            "identity": take.treatment.is_identity() and active_look is None,
        })
        cursor = end
    has_non_identity = any(not item["identity"] or item["start"] != item["sourceStart"] or item["end"] != item["sourceEnd"]
                           for item in shots_data)
    if not has_non_identity:
        return str(soup)
    script = soup.new_tag("script", attrs={"data-shot-camera-bridge": "1"})
    script.string = f"""
(() => {{
  const shotFrames = {inline_script_json(shots_data)};
  const prevSeek = window.seekTo;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  function ease(u, kind) {{
    const t = clamp(u, 0, 1);
    if (kind === 'linear') return t;
    if (kind === 'ease_in') return t * t * t;
    if (kind === 'ease_out') return 1 - Math.pow(1 - t, 3);
    return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  }}
  window.seekTo = (time) => {{
    const active = shotFrames.find((item, idx) => time < item.end || idx === shotFrames.length - 1);
    const sourceTime = active ? clamp(active.sourceStart + time - active.start, active.sourceStart,
      Math.max(active.sourceStart, active.sourceEnd - 1 / {plan.fps})) : time;
    const result = prevSeek ? prevSeek(sourceTime) : undefined;
    const target = document.querySelector('.scene[data-active="true"] .composition') || document.querySelector('.stage') || document.body;
    if (!target) return result;
    if (!active || active.identity) {{
      target.style.transformOrigin = '';
      target.style.transform = '';
      target.style.filter = '';
      return result;
    }}
    const dur = Math.max(0.001, active.end - active.start);
    const e = ease((time - active.start) / dur, active.treatment.easing);
    const fx = lerp(active.treatment.opening.focus_x, active.treatment.ending.focus_x, e) * 100;
    const fy = lerp(active.treatment.opening.focus_y, active.treatment.ending.focus_y, e) * 100;
    const z = lerp(active.treatment.opening.zoom, active.treatment.ending.zoom, e);
    const px = lerp(active.treatment.opening.pan_x, active.treatment.ending.pan_x, e) * 100;
    const py = lerp(active.treatment.opening.pan_y, active.treatment.ending.pan_y, e) * 100;
    target.style.transformOrigin = `${{fx}}% ${{fy}}%`;
    target.style.transform = `translate(${{px}}%, ${{py}}%) scale(${{z}})`;
    target.style.filter = active.filter && active.filter !== 'none' ? active.filter : '';
    return result;
  }};
}})();
"""
    (soup.body or soup).append(script)
    return str(soup)


def compile_shot_plan_html(directory: Path, plan: ShotPlan, base_html: str | None = None) -> str:
    from app.studio.directed_reel import _normalize_palette, compose_film_html

    approved = [shot.approved_take() for shot in plan.shots]
    spatial = [{
        "start": scene.start, "end": scene.end,
        "recipe": take.spatial_recipe.model_dump() if take.spatial_recipe else None,
        "events": {item.id: min(item.frame, take.duration_frames - 1) / take.duration_frames for item in scene.events},
        "treatment": take.treatment.model_dump(),
        "filter": look_css_filter(take.look) if take.look and not take.look.is_identity() else "",
    } for scene, take in zip(plan.to_scenes(), approved, strict=True)]

    def with_layers(html: str) -> str:
        with_assets = _sync_preload_images(html, preload)
        if any(item["recipe"] for item in spatial) or 'id="reel-spatial"' in with_assets:
            return inject_spatial_stage(with_assets, spatial, _normalize_palette(plan.palette))
        return with_assets

    compiled_pairs = [
        _compiled_shot_body(shot, take, approved[index - 1] if index > 0 else None, directory)
        for index, (shot, take) in enumerate(zip(plan.shots, approved, strict=True))
    ]
    compiled_bodies = [body for body, _ in compiled_pairs]
    preload = [entry for _, items in compiled_pairs for entry in items]
    if base_html is not None:
        existing_bodies = _extract_canvas_bodies(base_html, len(plan.shots))
        if existing_bodies is None:
            board_path = directory / "storyboard.json"
            original = Storyboard.model_validate_json(board_path.read_text(encoding="utf-8")) if board_path.is_file() else None
            return _inject_dom_camera_bridge(base_html, plan, original.scenes if original and len(original.scenes) == len(plan.shots) else None)
        shots = list(SHOT_BLOCK.finditer(base_html))
        dispatch = "\nconst DRAWERS = [" + ", ".join(f"drawShot_{i}" for i in range(len(plan.shots))) + "];"
        blocks = [
            (match.end(), next_match.start() - 1 if next_match else base_html.index(dispatch))
            for match, next_match in zip(shots, [*shots[1:], None], strict=True)
        ]
        parts = []
        cursor = 0
        for (start, end), current_body, new_body in zip(blocks, existing_bodies, compiled_bodies, strict=True):
            parts.append(base_html[cursor:start])
            parts.append(current_body if current_body == new_body else new_body)
            cursor = end - 2
        parts.append(base_html[cursor:])
        updated = "".join(parts)
        shots_meta = [
            {
                "headline": scene.headline,
                "start": scene.start,
                "end": scene.end,
                "labels": [claim.text for claim in scene.claims if claim.placement == "graphic"],
            }
            for scene in plan.to_scenes()
        ]
        updated = SHOTS_ASSIGN.sub(lambda _: f"const SHOTS = {inline_script_json(shots_meta)};", updated, count=1)
        updated = SEEK_CLAMP.sub(lambda m: f"{m.group(1)}{plan.duration}{m.group(2)}", updated, count=1)
        return with_layers(updated)

    composed = compose_film_html(plan, {"palette": plan.palette}, compiled_bodies)
    return sanitize_motion_html(with_layers(composed))


def _sync_clips_after_duration_change(
    edits: ReelEdits,
    old_clips: list[ReelClip],
    new_clips: list[ReelClip],
) -> None:
    if edits.design.clips is None:
        return
    old_by_id = {clip.scene_id: clip for clip in old_clips}
    new_by_id = {clip.scene_id: clip for clip in new_clips}
    migrated: list[ReelClip] = []
    for clip in edits.design.clips:
        old_src = old_by_id.get(clip.scene_id)
        new_src = new_by_id.get(clip.scene_id)
        if not old_src or not new_src:
            continue
        start_offset = clip.start - old_src.start
        if clip.end == old_src.end:
            new_end = new_src.end
        else:
            new_end = min(new_src.end, new_src.start + (clip.end - old_src.start))
        new_start = min(new_end - 1, new_src.start + start_offset)
        migrated.append(clip.model_copy(update={"start": new_start, "end": new_end}))
    if migrated:
        edits.design = edits.design.model_copy(update={"clips": migrated})


def _commit_plan_change(directory: Path, plan: ShotPlan, edits: ReelEdits, *, recompile: bool) -> None:
    from app.studio.html_reel import load_motion, motion_path, write_json

    old_plan = load_shot_plan(directory)
    if recompile:
        timing_changed = old_plan.to_source_clips() != plan.to_source_clips()
        if timing_changed:
            for shot in plan.shots:
                shot.events = [item.model_copy(update={"frame": min(item.frame, shot.duration_frames - 1)})
                               for item in shot.events]
            _sync_clips_after_duration_change(edits, old_plan.to_source_clips(), plan.to_source_clips())
            resolve_clips(plan, edits.design)
        base_html = load_motion(directory) if (directory / "motion.txt").is_file() else None
        compiled = sanitize_motion_html(compile_shot_plan_html(directory, plan, base_html=base_html))
        motion = artifact_key("shot-motion-v1", compiled)
        _atomic_file(motion_path(directory, motion), lambda path: path.write_text(compiled, encoding="utf-8"))
        if motion != edits.motion_revision:
            edits.motion_history = [*edits.motion_history[-19:], edits.motion_revision]
            edits.motion_revision = motion
        if timing_changed:
            from app.studio.voice_auditions import rebase_narration
            rebase_narration(directory, old_plan, plan, edits)
    plan.plan_revision += 1
    edits.revision += 1
    save_shot_plan(directory, plan)
    write_json(directory / "reel-edits.json", edits)


def set_shot_event_frame(directory: Path, shot_id: str, event_id: str, frame: int, revision: int):
    from app.studio.html_reel import read_edits

    edits = read_edits(directory)
    if edits.revision != revision:
        raise ValueError("Reload the latest reel before adjusting a cue.")
    plan = load_shot_plan(directory)
    shot = next((item for item in plan.shots if item.shot_id == shot_id), None)
    if shot is None:
        raise LookupError("Shot not found.")
    if shot.locked:
        raise PermissionError("Unlock this shot before adjusting a cue.")
    if not 0 <= frame < shot.duration_frames:
        raise ValueError("The cue must be inside the current shot.")
    for index, item in enumerate(shot.events):
        if item.id == event_id:
            shot.events[index] = item.model_copy(update={"frame": frame, "estimated": False, "word_index": None, "offset_frames": 0})
            _commit_plan_change(directory, plan, edits, recompile=True)
            return plan, edits
    raise LookupError("Cue not found.")


def create_shot_take(
    directory: Path,
    shot_id: str,
    *,
    revision: int,
    treatment: CameraTreatment,
    duration_frames: int | None = None,
    label: str = "",
    note: str = "",
    asset_refs: list[ShotAssetRef] | None = None,
    look: LookSettings | None = None,
    source: Literal["initial", "manual", "antigravity", "restored"] = "manual",
    recipe: MotionRecipe | None = None,
    motion_body: str | None = None,
    review: str = "",
    approve: bool = False,
) -> tuple[ShotPlan, ShotTake, ReelEdits]:
    from app.studio.html_reel import read_edits, write_json

    edits = read_edits(directory)
    if edits.revision != revision:
        raise ValueError("Reload the latest reel before editing this shot.")
    plan = load_shot_plan(directory)
    shot = next((item for item in plan.shots if item.shot_id == shot_id), None)
    if shot is None:
        raise LookupError(f"Shot {shot_id} not found.")
    if shot.locked:
        raise PermissionError("Unlock this shot before modifying its takes.")
    if len(shot.takes) >= 40:
        raise ValueError("This shot has reached its visual take limit.")
    approved = shot.approved_take()
    candidate = ShotTake(
        take_id=f"take-{uuid.uuid4().hex[:10]}",
        created_at=time.time(),
        source=source,
        status="draft",
        label=label or f"Take {len(shot.takes) + 1}",
        note=note,
        duration_frames=duration_frames if duration_frames is not None else approved.duration_frames,
        treatment=treatment,
        asset_refs=asset_refs if asset_refs is not None else list(approved.asset_refs),
        look=look if look is not None else approved.look,
        recipe=recipe if recipe is not None else approved.recipe,
        spatial_recipe=approved.spatial_recipe if recipe is None else None,
        motion_body=motion_body if motion_body is not None else approved.motion_body,
        review=review,
    )
    shot.takes.append(candidate)
    if approve:
        return approve_shot_take_with_plan(directory, plan, edits, shot, candidate.take_id), candidate, edits
    plan.plan_revision += 1
    edits.revision += 1
    save_shot_plan(directory, plan)
    write_json(directory / "reel-edits.json", edits)
    return plan, candidate, edits


def approve_shot_take_with_plan(
    directory: Path,
    plan: ShotPlan,
    edits: ReelEdits,
    shot: ShotSpec,
    take_id: str,
) -> ShotPlan:
    candidate = next((item for item in shot.takes if item.take_id == take_id), None)
    if candidate is None:
        raise LookupError(f"Take {take_id} not found.")
    if shot.locked:
        raise PermissionError("Unlock this shot before approving a take.")
    if plan.total_frames - shot.duration_frames + candidate.duration_frames > DIRECTED_TARGET_FRAMES:
        raise ValueError("The approved take would extend the reel past 60 seconds.")
    library = load_asset_library(directory)
    for ref in candidate.asset_refs:
        asset = library.get(ref.asset_id)
        if asset is None:
            continue
        duration = asset.version_record(ref.version).original.duration_seconds
        if duration and candidate.duration_frames > round(duration * plan.fps):
            raise ValueError("This take exceeds an attached footage clip's available duration.")
    if shot.approved_take_id != take_id:
        shot.take_history = [*shot.take_history[-19:], shot.approved_take_id]
    for item in shot.takes:
        if item.take_id == take_id:
            item.status = "approved"
        elif item.status == "approved":
            item.status = "draft"
    shot.approved_take_id = take_id
    shot.duration_frames = candidate.duration_frames
    shot.asset_refs = list(candidate.asset_refs)
    _commit_plan_change(directory, plan, edits, recompile=True)
    return plan


def approve_shot_take(
    directory: Path,
    shot_id: str,
    take_id: str,
    *,
    revision: int,
) -> tuple[ShotPlan, ReelEdits]:
    from app.studio.html_reel import read_edits

    edits = read_edits(directory)
    if edits.revision != revision:
        raise ValueError("Reload the latest reel before approving this take.")
    plan = load_shot_plan(directory)
    shot = next((item for item in plan.shots if item.shot_id == shot_id), None)
    if shot is None:
        raise LookupError(f"Shot {shot_id} not found.")
    return approve_shot_take_with_plan(directory, plan, edits, shot, take_id), edits


def restore_shot_take(
    directory: Path,
    shot_id: str,
    *,
    revision: int,
) -> tuple[ShotPlan, ReelEdits]:
    from app.studio.html_reel import read_edits

    edits = read_edits(directory)
    if edits.revision != revision:
        raise ValueError("Reload the latest reel before restoring this shot.")
    plan = load_shot_plan(directory)
    shot = next((item for item in plan.shots if item.shot_id == shot_id), None)
    if shot is None:
        raise LookupError(f"Shot {shot_id} not found.")
    if shot.locked:
        raise PermissionError("Unlock this shot before restoring its previous take.")
    if not shot.take_history:
        raise ValueError("No earlier approved take is available to restore.")
    previous_id = shot.take_history.pop()
    target = next((item for item in shot.takes if item.take_id == previous_id), None)
    if target is None:
        raise LookupError("The previous take is no longer available.")
    if plan.total_frames - shot.duration_frames + target.duration_frames > DIRECTED_TARGET_FRAMES:
        raise ValueError("The restored take would extend the reel past 60 seconds.")
    for item in shot.takes:
        if item.take_id == previous_id:
            item.status = "approved"
        elif item.status == "approved":
            item.status = "draft"
    shot.approved_take_id = previous_id
    shot.duration_frames = target.duration_frames
    shot.asset_refs = list(target.asset_refs)
    _commit_plan_change(directory, plan, edits, recompile=True)
    return plan, edits


def set_shot_lock(
    directory: Path,
    shot_id: str,
    locked: bool,
    *,
    revision: int,
) -> tuple[ShotPlan, ReelEdits]:
    from app.studio.html_reel import read_edits

    edits = read_edits(directory)
    if edits.revision != revision:
        raise ValueError("Reload the latest reel before locking this shot.")
    plan = load_shot_plan(directory)
    shot = next((item for item in plan.shots if item.shot_id == shot_id), None)
    if shot is None:
        raise LookupError(f"Shot {shot_id} not found.")
    shot.locked = locked
    _commit_plan_change(directory, plan, edits, recompile=False)
    return plan, edits


class ShotExtendInput(BaseModel):
    extra_frames: int = Field(ge=5, le=300)
    note: str = Field(default="", max_length=300)


def extend_shot_take(
    directory: Path,
    shot_id: str,
    *,
    revision: int,
    extra_frames: int,
    note: str = "",
) -> tuple[ShotPlan, ShotTake, ReelEdits]:
    from app.studio.html_reel import read_edits, write_json

    edits = read_edits(directory)
    if edits.revision != revision:
        raise ValueError("Reload the latest reel before extending this shot.")
    plan = load_shot_plan(directory)
    shot = next((item for item in plan.shots if item.shot_id == shot_id), None)
    if shot is None:
        raise LookupError(f"Shot {shot_id} not found.")
    if shot.locked:
        raise PermissionError("Unlock this shot before extending its action.")
    approved = shot.approved_take()
    new_duration = approved.duration_frames + extra_frames
    total_after = sum(item.duration_frames for item in plan.shots) - shot.duration_frames + new_duration
    if new_duration > DIRECTED_TARGET_FRAMES or total_after > DIRECTED_TARGET_FRAMES:
        raise ValueError("Extended reel duration exceeds the 60-second ceiling.")
    library = load_asset_library(directory)
    for ref in approved.asset_refs:
        asset = library.get(ref.asset_id)
        if asset and asset.category == "footage":
            ver = asset.version_record(ref.version)
            handle_frames = round((ver.original.duration_seconds or 0.0) * plan.fps)
            if handle_frames > 0 and new_duration > handle_frames:
                raise ValueError(
                    f"Requested extension ({new_duration}f) exceeds imported footage handle duration ({handle_frames}f)."
                )
    candidate = ShotTake(
        take_id=f"take-{uuid.uuid4().hex[:10]}",
        created_at=time.time(),
        source="manual",
        status="draft",
        label=f"Extended +{extra_frames}f",
        note=note or f"Action extended by {extra_frames} frames",
        duration_frames=new_duration,
        extension_frames=approved.extension_frames + extra_frames,
        treatment=approved.treatment.model_copy(deep=True),
        asset_refs=list(approved.asset_refs),
        look=approved.look,
        recipe=approved.recipe,
        spatial_recipe=approved.spatial_recipe,
        motion_body=approved.motion_body,
    )
    shot.takes.append(candidate)
    updated_plan = approve_shot_take_with_plan(directory, plan, edits, shot, candidate.take_id)
    write_json(directory / "reel-edits.json", edits)
    return updated_plan, candidate, edits


async def capture_take_preview(
    directory: Path,
    shot_id: str,
    take_id: str,
    side: Literal["opening", "ending"],
) -> Path:
    from app.studio.html_reel import ReelDesign, load_motion, styled_motion

    plan = load_shot_plan(directory)
    shot_index = next((i for i, item in enumerate(plan.shots) if item.shot_id == shot_id), None)
    if shot_index is None:
        raise LookupError(f"Shot {shot_id} not found.")
    shot = plan.shots[shot_index]
    take = next((item for item in shot.takes if item.take_id == take_id), None)
    if take is None:
        raise LookupError(f"Take {take_id} not found.")

    preview_plan = plan.model_copy(deep=True)
    preview_shot = preview_plan.shots[shot_index]
    preview_shot.approved_take_id = take_id
    preview_shot.duration_frames = take.duration_frames
    start_frame = sum(item.duration_frames for item in preview_plan.shots[:shot_index])
    end_frame = start_frame + preview_shot.duration_frames
    base_html = load_motion(directory) if (directory / "motion.txt").is_file() else None
    html = sanitize_motion_html(compile_shot_plan_html(directory, preview_plan, base_html=base_html))
    cache_key = artifact_key(
        "take-preview-v1",
        shot_id,
        take_id,
        start_frame,
        end_frame,
        hashlib.sha256(html.encode("utf-8")).hexdigest()[:16],
    )
    folder = directory.parent / ".studio-state" / directory.name / "shot-previews"
    opening_path = folder / f"{cache_key}-opening.webp"
    ending_path = folder / f"{cache_key}-ending.webp"
    requested = opening_path if side == "opening" else ending_path
    if requested.is_file():
        return requested

    document_html = styled_motion(html, ReelDesign())
    async with _preview_lane:
        if requested.is_file():
            return requested
        async with asyncio.timeout(45), async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            page = await browser.new_page(
                viewport={"width": 1080, "height": 1920},
                device_scale_factor=0.32,
                service_workers="block",
            )
            server = await configure_offline_page(page, directory)
            try:
                await page.set_content(localize_motion_html(document_html, directory, server.base_url), wait_until="load")
                for target_frame, out_path in (
                    (start_frame, opening_path),
                    (max(start_frame, end_frame - 1), ending_path),
                ):
                    await page.evaluate("time => window.seekTo(time)", target_frame / FPS)
                    with Image.open(io.BytesIO(await page.screenshot())) as image:
                        _atomic_file(out_path, lambda pending: image.save(pending, format="WEBP", quality=82))
            finally:
                server.close()
                await browser.close()
    return requested
