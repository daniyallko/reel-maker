"""The Antigravity design contract and the compiled browser game package."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Short = Annotated[str, Field(min_length=1, max_length=64)]
Line = Annotated[str, Field(min_length=1, max_length=180)]
Hex = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
RaceFeature = Literal["throttle", "braking", "steering", "drifting", "gears", "garage", "rivals", "overtaking", "standings", "laps"]
ArcadeFeature = Literal["jump", "swim", "oxygen", "inventory", "shop", "escort", "switch", "shoot", "timer", "moving_platform"]
ScenarioMode = Literal["tactical", "lanes", "royale", "extraction", "hero", "idle", "craft", "deck", "delivery"]
ScenarioFeature = Literal["cover", "reload", "rounds", "capture", "waves", "towers", "cooldowns", "loot",
                          "shrinking_zone", "elimination", "extraction", "dash", "idle_progress", "upgrades",
                          "gathering", "crafting", "base_building", "card_battle", "deck_rewards", "waypoints", "vehicle_delivery"]
Feature = Literal[ArcadeFeature, RaceFeature, ScenarioFeature]
Surface = Literal["asphalt", "gravel", "wet"]
CarProfile = Literal["compact", "touring", "rally", "coupe", "utility"]
RacePace = Literal["balanced", "aggressive", "technical", "sprinter"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class BuildRequest(Contract):
    request_key: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    brief: Annotated[str, Field(min_length=1, max_length=30_000)]
    difficulty: Literal["easy", "normal", "hard"] = "normal"
    preference: Literal["auto", "platformer", "run-and-gun", "racing", ScenarioMode] = "auto"
    world: Literal["auto", "forest", "cavern", "sky"] = "auto"


class Shape(Contract):
    shape: Literal["ellipse", "rect", "diamond", "triangle", "line"]
    x: int = Field(ge=0, le=63)
    y: int = Field(ge=0, le=63)
    width: int = Field(ge=2, le=64)
    height: int = Field(ge=2, le=64)
    color: Hex


class Artwork(Contract):
    sky: Hex
    distance: Hex
    ground: Hex
    accent: Hex
    motif: Literal["canopy", "arches", "geodes", "bubbles", "city", "clouds", "lanterns", "coral"]
    player: list[Shape] = Field(min_length=3, max_length=10)
    prop: list[Shape] = Field(min_length=3, max_length=10)
    creature: list[Shape] = Field(min_length=3, max_length=10)


class AudioDesign(Contract):
    notes: list[Annotated[int, Field(ge=42, le=83)]] = Field(min_length=8, max_length=16)
    rhythm: list[Annotated[int, Field(ge=1, le=4)]] = Field(min_length=4, max_length=8)
    tempo: int = Field(ge=68, le=168)
    instrument: Literal["bell", "reed", "pluck", "pulse"]
    feedback: Literal["ascending", "falling", "spark", "soft"]


class Section(Contract):
    terrain: Literal["ground", "gap", "stairs", "water", "hazard", "moving"]
    length: int = Field(ge=4, le=8)
    event: Literal["none", "pickup", "shop", "escort", "switch", "enemy", "checkpoint"]
    label: Short


class Location(Contract):
    name: Short
    guidance: Line
    sections: list[Section] = Field(min_length=2, max_length=5)


class GameDesign(Contract):
    title: Short
    premise: Line
    objective: Line
    features: list[ArcadeFeature] = Field(max_length=10)
    unsupported: list[Short] = Field(max_length=8)
    timer_seconds: int | None = Field(ge=5, le=25)
    locations: list[Location] = Field(min_length=1, max_length=4)
    art: Artwork
    audio: AudioDesign


class Entity(Contract):
    x: int = Field(ge=0, le=90)
    y: int = Field(ge=0, le=10)
    kind: Literal["pickup", "shop", "escort", "switch", "enemy", "checkpoint", "exit"]
    label: Short


class Room(Contract):
    name: Short
    guidance: Line
    grid: list[str] = Field(min_length=10, max_length=10)
    entities: list[Entity] = Field(min_length=1, max_length=12)


class TrackPoint(Contract):
    x: float = Field(ge=-500, le=500)
    y: float = Field(ge=-500, le=500)


class TrackSector(Contract):
    name: Short
    radius: int = Field(ge=190, le=325)
    surface: Surface


class CarIdea(Contract):
    name: Short
    profile: CarProfile
    paint: Hex
    trim: Hex


class Rival(Contract):
    name: Short
    pace: RacePace
    car: int = Field(ge=0, le=3)


class RaceCar(CarIdea):
    asset: Literal["car_0", "car_1", "car_2", "car_3"]
    top_speed: float = Field(ge=200, le=320)
    acceleration: float = Field(ge=80, le=145)
    handling: float = Field(ge=.7, le=1.4)
    grip: float = Field(ge=.7, le=1.4)


class RaceSpec(Contract):
    circuit: Short
    laps: int = Field(ge=1, le=6)
    width: int = Field(ge=94, le=130)
    centerline: list[TrackPoint] = Field(min_length=72, max_length=192)
    sectors: list[TrackSector] = Field(min_length=6, max_length=8)
    garage: list[RaceCar] = Field(min_length=3, max_length=4)
    rivals: list[Rival] = Field(min_length=2, max_length=5)
    ground: Hex
    road: Hex
    shoulder: Hex

    @model_validator(mode="after")
    def playable_roster(self):
        if any(rival.car >= len(self.garage) for rival in self.rivals):
            raise ValueError("Give each rival a valid garage car.")
        if len({car.asset for car in self.garage}) != len(self.garage):
            raise ValueError("Give each garage car its own artwork.")
        return self


class ScenarioCard(Contract):
    name: Short
    effect: Literal["strike", "guard", "heal", "draw"]
    cost: int = Field(ge=0, le=2)
    power: int = Field(ge=1, le=8)


class ScenarioSpec(Contract):
    mode: ScenarioMode
    zone: Short
    collectible: Short
    opponent: Short
    target: int = Field(ge=2, le=5)
    layout: Literal["courtyard", "crossroads", "orchard"]
    tiles: list[str] = Field(min_length=13, max_length=13)
    cards: list[ScenarioCard] = Field(max_length=8)
    palette: list[Hex] = Field(min_length=4, max_length=4)


class Asset(Contract):
    role: Literal["player", "prop", "creature", "scenery", "tile", "music", "reward", "danger", "car_0", "car_1", "car_2", "car_3"]
    digest: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    url: Annotated[str, Field(min_length=24, max_length=900_000)]


class Package(Contract):
    version: Literal[2] = 2
    kind: Literal["original"] = "original"
    build_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{22}$")]
    title: Short
    premise: Line
    objective: Line
    features: list[Feature]
    timer_seconds: int | None
    difficulty: Literal["easy", "normal", "hard"]
    rooms: list[Room] = Field(max_length=4)
    race: RaceSpec | None = None
    scenario: ScenarioSpec | None = None
    assets: list[Asset] = Field(min_length=8, max_length=9)
    accent: Hex
    sound: bool = True
    music_volume: int = Field(default=65, ge=0, le=100)
    keyboard_layout: Literal["standard", "one-hand"] = "standard"

    @model_validator(mode="after")
    def runtime_matches(self):
        if sum(bool(runtime) for runtime in (self.rooms, self.race, self.scenario)) != 1:
            raise ValueError("Provide one arcade world, race circuit or scenario.")
        roles = {asset.role for asset in self.assets}
        expected = {"scenery", "tile", "music", "reward", "danger"}
        if self.race:
            expected.update(car.asset for car in self.race.garage)
        else:
            expected.update(("player", "prop", "creature"))
        if roles != expected or len(roles) != len(self.assets):
            raise ValueError("The game package is missing unique runtime assets.")
        return self


class Position(Contract):
    x: int = Field(ge=1, le=90)
    y: int = Field(ge=1, le=9)


class GameEdit(Contract):
    base_revision: int = Field(ge=1)
    title: Short
    objective: Line
    sound: bool
    accent: Hex
    music_volume: int = Field(ge=0, le=100)
    keyboard_layout: Literal["standard", "one-hand"]
    positions: list[list[Position]] = Field(max_length=4)
    room_guidance: list[Line] = Field(max_length=4)
    race_laps: int | None = Field(default=None, ge=1, le=6)


class PackageSource(Contract):
    build: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{22}$")] | None = None
    draft: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{22}$")] | None = None

class SceneResponse(Contract):
    name: Short
    guidance: Line
    beats: list[Annotated[str, Field(min_length=8, max_length=100)]] = Field(min_length=2, max_length=5)


Form = Annotated[str, Field(pattern=r"^[ortdl]{3,6}$")]


class DesignResponse(Contract):
    """A short transport contract for the headless model."""
    title: Short
    premise: Line
    objective: Line
    features: list[ArcadeFeature] = Field(max_length=10)
    unsupported: list[Short] = Field(max_length=8)
    survival_seconds: int = Field(ge=0, le=25)
    locations: list[SceneResponse] = Field(min_length=1, max_length=4)
    palette: list[Hex] = Field(min_length=4, max_length=4)
    motif: Literal["canopy", "arches", "geodes", "bubbles", "city", "clouds", "lanterns", "coral"]
    player: Form
    prop: Form
    creature: Form
    notes: list[Annotated[int, Field(ge=42, le=83)]] = Field(min_length=8, max_length=12)
    rhythm: list[Annotated[int, Field(ge=1, le=4)]] = Field(min_length=4, max_length=6)
    tempo: int = Field(ge=68, le=168)
    instrument: Literal["bell", "reed", "pluck", "pulse"]
    feedback: Literal["ascending", "falling", "spark", "soft"]



class RaceDesignResponse(Contract):
    """Compact Antigravity response for a new closed-circuit race."""
    title: Short
    premise: Line
    objective: Line
    circuit: Short
    laps: int = Field(ge=1, le=6)
    width: int = Field(ge=94, le=130)
    unsupported: list[Short] = Field(max_length=8)
    sectors: list[TrackSector] = Field(min_length=6, max_length=8)
    garage: list[CarIdea] = Field(min_length=3, max_length=4)
    rivals: list[Rival] = Field(min_length=2, max_length=5)
    palette: list[Hex] = Field(min_length=4, max_length=4)
    audio: AudioDesign



class ScenarioDesignResponse(Contract):
    title: Short
    premise: Line
    objective: Line
    zone: Short
    collectible: Short
    opponent: Short
    target: int = Field(ge=2, le=5)
    layout: Literal["courtyard", "crossroads", "orchard"]
    unsupported: list[Short] = Field(max_length=8)
    cards: list[ScenarioCard] = Field(max_length=8)
    palette: list[Hex] = Field(min_length=4, max_length=4)
    motif: Literal["canopy", "arches", "geodes", "bubbles", "city", "clouds", "lanterns", "coral"]
    player: Form
    prop: Form
    creature: Form
    audio: AudioDesign
