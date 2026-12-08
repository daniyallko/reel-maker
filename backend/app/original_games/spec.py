"""Contracts for Autonomous HTML5 Game Studio planning, building, QA, and delivery."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Short = Annotated[str, Field(min_length=1, max_length=64)]
Line = Annotated[str, Field(min_length=1, max_length=180)]
Medium = Annotated[str, Field(min_length=1, max_length=600)]
Hex = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]

GamePreference = Literal[
    "auto",
    "platformer",
    "run-and-gun",
    "racing",
    "shooter",
    "roguelite",
    "puzzle",
    "3d",
    "tactical",
    "lanes",
    "royale",
    "extraction",
    "hero",
    "idle",
    "craft",
    "deck",
    "delivery",
]
RenderingStack = Literal["canvas2d", "webgl2", "threejs"]
CameraView = Literal["side-scroller", "top-down", "isometric", "chase", "cockpit", "arena", "3d-orbit", "first-person"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class BuildRequest(Contract):
    request_key: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    brief: Annotated[str, Field(min_length=1, max_length=30_000)]
    difficulty: Literal["easy", "normal", "hard"] = "normal"
    preference: GamePreference = "auto"
    world: Literal["auto", "forest", "cavern", "sky"] = "auto"


class ControlBinding(Contract):
    label: Short
    keys: Annotated[str, Field(min_length=1, max_length=80)]


class QAControlAction(Contract):
    action: Literal["click_center", "click_start", "key", "pointer_move"]
    key: Annotated[str | None, Field(default=None, max_length=32)] = None
    hold_ms: int = Field(default=250, ge=30, le=2500)


class GameBlueprint(Contract):
    title: Short
    premise: Line
    objective: Line
    genre: Short
    difficulty: Literal["easy", "normal", "hard"] = "normal"
    rendering_stack: RenderingStack
    camera_view: CameraView
    core_loop: Medium
    visual_direction: Medium
    audio_direction: Medium
    palette: list[Hex] = Field(min_length=4, max_length=6)
    controls: list[ControlBinding] = Field(min_length=1, max_length=8)
    qa_scenarios: list[QAControlAction] = Field(min_length=2, max_length=8)


class BuildArtifact(Contract):
    entry_file: Annotated[str, Field(min_length=1, max_length=160)] = "dist/index.html"
    title: Short
    premise: Line
    objective: Line
    genre: Short
    controls: list[ControlBinding] = Field(min_length=1, max_length=8)
    implemented_features: list[Line] = Field(default_factory=list, max_length=12)
    self_test_notes: Annotated[str, Field(default="", max_length=1200)] = ""


CriticDimension = Literal["visual_craft", "readability", "hud_and_ui", "gameplay_dynamism", "prompt_fidelity"]


class VisualCritique(Contract):
    passed: bool
    scores: dict[CriticDimension, Annotated[int, Field(ge=1, le=10)]]
    issues: list[Annotated[str, Field(min_length=1, max_length=240)]] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def complete_rubric(self):
        required = {"visual_craft", "readability", "hud_and_ui", "gameplay_dynamism", "prompt_fidelity"}
        if set(self.scores) != required:
            raise ValueError("Visual critique must score all five required rubric dimensions.")
        return self


class QASummary(Contract):
    verified_frames: int = Field(ge=1, le=64)
    console_errors: int = Field(ge=0)
    canvas_changed: bool
    critic_scores: dict[str, int] = Field(default_factory=dict)
    repair_rounds: int = Field(default=0, ge=0, le=10)


class Package(Contract):
    version: Literal[3] = 3
    kind: Literal["original"] = "original"
    build_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{22}$")]
    title: Short
    premise: Line
    objective: Line
    genre: Short
    controls: list[ControlBinding] = Field(min_length=1, max_length=8)
    html: Annotated[str, Field(min_length=200, max_length=4_500_000)]
    thumbnail_url: Annotated[str, Field(min_length=24, max_length=500_000)]
    qa_summary: QASummary
    sound: bool = True
    music_volume: int = Field(default=65, ge=0, le=100)


class ReviseRequest(Contract):
    base_revision: int = Field(ge=1)
    instructions: Annotated[str, Field(min_length=3, max_length=8000)]
    request_key: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class PackageSource(Contract):
    build: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{22}$")] | None = None
    draft: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{22}$")] | None = None
