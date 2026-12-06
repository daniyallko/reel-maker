"""Structured Antigravity responses for the directed studio."""
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.studio.motion_recipes import MotionRecipe
from app.studio.schemas import ScoreDirection
from app.studio.spatial import SpatialRecipe
from app.studio.timebase import MIN_SHOT_FRAMES


class StoryBeat(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    purpose: str = Field(min_length=1, max_length=200)
    visible_change: str = Field(min_length=1, max_length=400)
    proof: str = Field(min_length=1, max_length=400)
    source_refs: list[int] = Field(default_factory=list, max_length=6)


class ShotEvent(BaseModel):
    id: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9_-]+$")
    frame: int | None = Field(default=None, ge=0, le=449)
    word_index: int | None = Field(default=None, ge=0, le=49)
    edge: Literal["start", "end"] = "start"
    offset_frames: int = Field(default=0, ge=-30, le=30)
    effect: Literal["whoosh", "pop", "bass_drop", "none"] = "none"
    music_gain: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def one_anchor(self):
        if (self.frame is None) == (self.word_index is None):
            raise ValueError("An event needs one frame or spoken-word anchor.")
        return self


class ResearchIntent(BaseModel):
    queries: list[str] = Field(default_factory=list, max_length=3)


class ResearchSources(BaseModel):
    urls: list[str] = Field(default_factory=list, max_length=4)


class EnhancedBrief(BaseModel):
    brief: str = Field(min_length=40, max_length=2000)


class ArtDirection(BaseModel):
    palette: dict[str, str]
    visual_style: str
    continuity: str


class OutlineShot(BaseModel):
    headline: str = Field(min_length=1, max_length=42)
    narration: str = Field(max_length=280)
    action: str = Field(min_length=1, max_length=1600)
    camera: str = "medium"
    claim_type: Literal["factual", "creative"]
    source_refs: list[int] = Field(max_length=6)
    evidence_quotes: list[str] = Field(max_length=6)
    tone: Literal["neutral", "curious", "measured", "building", "reflective"] = "neutral"
    delivery: str = ""
    beat_id: str = Field(default="", max_length=40)
    subject_id: str = Field(default="", max_length=40)
    min_frames: int = Field(default=MIN_SHOT_FRAMES, ge=MIN_SHOT_FRAMES, le=450)
    preferred_frames: int = Field(default=120, ge=MIN_SHOT_FRAMES, le=450)
    max_frames: int = Field(default=240, ge=MIN_SHOT_FRAMES, le=450)
    proof_hold_frames: int = Field(default=0, ge=0, le=180)
    silent_reason: str = Field(default="", max_length=160)
    events: list[ShotEvent] = Field(default_factory=list, max_length=8)
    transition: Literal["cut", "wipe", "whip", "dissolve"] = "cut"
    transition_frames: int = Field(default=0, ge=0, le=12)

    @model_validator(mode="after")
    def timing_window(self):
        if not self.min_frames <= self.preferred_frames <= self.max_frames:
            raise ValueError("Shot duration bounds must be in increasing order.")
        if not self.narration.strip() and not self.silent_reason.strip():
            raise ValueError("A silent shot needs an editorial reason.")
        if len({event.id for event in self.events}) != len(self.events):
            raise ValueError("Shot event IDs must be unique within the shot.")
        if any(event.word_index is not None and event.word_index >= len(self.narration.split()) for event in self.events):
            raise ValueError("Shot event points to a missing spoken word.")
        return self


class DirectedShot(OutlineShot):
    motion_recipe: MotionRecipe | None = None
    spatial_recipe: SpatialRecipe | None = None


class DirectedOutline(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    art_direction: ArtDirection
    speech_style: str = "Conversational documentary"
    score: ScoreDirection | None = None
    shots: list[OutlineShot] = Field(min_length=4, max_length=16)
    beats: list[StoryBeat] = Field(default_factory=list, max_length=16)


class DirectedPlan(DirectedOutline):
    shots: list[DirectedShot] = Field(min_length=4, max_length=16)


class CompactShot(BaseModel):
    headline: str = Field(min_length=1, max_length=42)
    narration: str = Field(max_length=180)
    action: str = Field(min_length=1, max_length=220)
    claim_type: Literal["factual", "creative"]
    source_refs: list[int] = Field(default_factory=list, max_length=3)
    evidence_quotes: list[str] = Field(default_factory=list, max_length=2)
    camera: Literal["wide", "macro", "comparison", "cutaway", "tracking"] = "wide"
    tone: Literal["neutral", "curious", "measured", "building", "reflective"] = "neutral"
    subject_id: str = Field(default="", max_length=40)
    beat_id: str = Field(default="", max_length=40)
    proof: bool = False


class CompactOutline(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    accent: str = Field(default="#e09f3e", pattern=r"^#[0-9a-fA-F]{6}$")
    shots: list[CompactShot] = Field(min_length=4, max_length=16)


class ShotEvidencePatch(BaseModel):
    shot_id: str
    headline: str | None = Field(default=None, min_length=1, max_length=42)
    narration: str | None = Field(default=None, min_length=1, max_length=180)
    source_refs: list[int] | None = Field(default=None, max_length=3)
    evidence_quotes: list[str] | None = Field(default=None, max_length=2)


class StoryboardPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    shots: list[ShotEvidencePatch] = Field(default_factory=list, max_length=16)


class CitationRepair(BaseModel):
    shot_id: str
    source_refs: list[int] = Field(min_length=1, max_length=3)
    quote: str = Field(min_length=8, max_length=360)


class CitationRepairs(BaseModel):
    citations: list[CitationRepair] = Field(min_length=1, max_length=16)


class ShotDefect(BaseModel):
    shot_id: str
    repair: str = Field(min_length=1, max_length=400)


class DirectedReview(BaseModel):
    usable: bool
    issues: str
    bad_shots: list[int] = Field(default_factory=list, max_length=8)
    defects: list[ShotDefect] = Field(default_factory=list, max_length=12)
