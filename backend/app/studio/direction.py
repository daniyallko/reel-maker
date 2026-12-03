"""Structured Antigravity responses for the directed studio."""
from typing import Literal

from pydantic import BaseModel, Field

from app.studio.motion_recipes import MotionRecipe
from app.studio.schemas import ScoreDirection
from app.studio.spatial import SpatialRecipe


class ResearchIntent(BaseModel):
    queries: list[str] = Field(default_factory=list, max_length=3)


class EnhancedBrief(BaseModel):
    brief: str = Field(min_length=40, max_length=2000)


class ArtDirection(BaseModel):
    palette: dict[str, str]
    visual_style: str
    continuity: str


class DirectedShot(BaseModel):
    headline: str = Field(min_length=1, max_length=42)
    narration: str = Field(min_length=1, max_length=200)
    action: str = Field(min_length=1, max_length=1600)
    camera: str = "medium"
    claim_type: Literal["factual", "creative"]
    source_refs: list[int] = Field(max_length=6)
    evidence_quotes: list[str] = Field(max_length=6)
    tone: Literal["neutral", "curious", "measured", "building", "reflective"] = "neutral"
    delivery: str = ""
    motion_recipe: MotionRecipe | None = None
    spatial_recipe: SpatialRecipe | None = None


class DirectedPlan(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    art_direction: ArtDirection
    speech_style: str = "Conversational documentary"
    score: ScoreDirection | None = None
    shots: list[DirectedShot] = Field(min_length=4, max_length=6)


class ShotDefect(BaseModel):
    shot_id: str
    repair: str = Field(min_length=1, max_length=400)


class DirectedReview(BaseModel):
    usable: bool
    issues: str
    bad_shots: list[int] = Field(default_factory=list, max_length=8)
    defects: list[ShotDefect] = Field(default_factory=list, max_length=12)
