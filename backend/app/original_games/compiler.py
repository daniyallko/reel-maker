"""Compile the chosen world beats into a bounded, varied tile world."""
import random
import re

from .spec import Artwork, AudioDesign, Entity, GameDesign, Location, Room, Section, Shape

FEATURE_WORDS = {
    "swim": r"\bswimm?\w*|\bunderwater\b",
    "oxygen": r"\boxygen\b",
    "shop": r"\b(?:shop|sell|sells|selling|vendor|bakery sales)\b",
    "inventory": r"\binventory\b",
    "escort": r"\b(?:escort|rescue)\b",
    "switch": r"\b(?:switch|lever)\b",
    "shoot": r"\b(?:shoot|blaster|run.and.gun)\b",
    "timer": r"\b(?:survive for|countdown|time limit)\b",
    "moving_platform": r"\bmoving platforms?\b",
}


def requested_features(brief, preference):
    result = {feature for feature, pattern in FEATURE_WORDS.items() if re.search(pattern, brief, re.I)}
    if preference == "run-and-gun":
        result.add("shoot")
    return result


def verify_design(design: GameDesign, expected):
    if design.unsupported:
        raise ValueError("The engine needs support for " + ", ".join(design.unsupported) + ".")
    missing = expected - set(design.features)
    if missing:
        raise ValueError("The design omitted " + ", ".join(sorted(missing)) + ".")
    sections = [section for room in design.locations for section in room.sections]
    terrains = {section.terrain for section in sections}
    events = {section.event for section in sections}
    for feature, available in {
        "swim": "water" in terrains,
        "oxygen": "water" in terrains and "swim" in design.features,
        "inventory": "pickup" in events,
        "shop": {"pickup", "shop"} <= events and "inventory" in design.features,
        "escort": "escort" in events,
        "switch": "switch" in events,
        "timer": design.timer_seconds is not None,
        "moving_platform": "moving" in terrains,
    }.items():
        if feature in design.features and not available:
            raise ValueError(f"The level needs a playable {feature} encounter.")
    pickup_at = next((i for i, section in enumerate(sections) if section.event == "pickup"), None)
    if "shop" in design.features and any(section.event == "shop" and i < pickup_at for i, section in enumerate(sections)):
        raise ValueError("Place goods before the shop.")


def compile_world(design: GameDesign, seed: str):
    rng = random.Random(seed)
    rooms = []
    topology = []
    encounters = []
    for location in design.locations:
        sections = list(location.sections)
        width = 6 + sum(section.length + 2 for section in sections)
        grid = [["."] * width for _ in range(10)]
        for y in range(7, 10):
            grid[y] = ["#"] * width
        entities = []
        start = 3
        counts = []
        route = []
        for section in sections:
            end = start + section.length
            center = start + rng.randrange(1, section.length - 1)
            terrain = section.terrain
            y = 6
            if terrain == "gap":
                for x in range(center, min(center + 2, end)):
                    for row in grid[7:]:
                        row[x] = "."
                center = end
            elif terrain == "stairs":
                for x in range(start + 1, end - 1):
                    grid[6][x] = "#"
                y = 5
            elif terrain == "water":
                for x in range(start, end):
                    for row in grid[6:9]:
                        row[x] = "~"
                y = 8
            elif terrain == "hazard":
                grid[6][center] = "^"
                center = end
            elif terrain == "moving":
                grid[6][center] = "="
                center = end
            route.append((terrain, center - start, section.length))
            if section.event != "none":
                entities.append(Entity(x=center, y=y, kind=section.event, label=section.label))
            counts.append((section.event, terrain))
            start = end + 2
        entities.append(Entity(x=width - 2, y=6, kind="exit", label=location.name))
        rooms.append(Room(name=location.name, guidance=location.guidance,
                          grid=["".join(row) for row in grid], entities=entities))
        topology.append(route)
        encounters.append(counts)
    return rooms, topology, encounters

def expand_art(palette, motif, forms, seed):
    rng = random.Random(seed)
    shapes = {"o": "ellipse", "r": "rect", "t": "triangle", "d": "diamond", "l": "line"}
    sky, distance, ground, accent = palette

    def layers(recipe):
        colors = (accent, distance, "#f1f6fb", ground, accent, "#fff1c2")
        result = []
        for i, form in enumerate(recipe):
            x, y = (rng.randrange(5, 13), rng.randrange(7, 17)) if i == 0 else (rng.randrange(9, 39), rng.randrange(12, 44))
            width, height = (rng.randrange(34, 49), rng.randrange(24, 40)) if i == 0 else (rng.randrange(10, 28), rng.randrange(8, 25))
            result.append(Shape(shape=shapes[form], color=colors[i], x=x, y=y, width=width, height=height))
        return result

    player, prop, creature = (layers(form) for form in forms)
    return Artwork(sky=sky, distance=distance, ground=ground, accent=accent, motif=motif,
                   player=player, prop=prop, creature=creature)


def expand_design(response, seed):
    locations = []
    for scene in response.locations:
        sections = []
        for beat in scene.beats:
            try:
                terrain, length, event, label = beat.split("|", 3)
                sections.append(Section(terrain=terrain.strip(), length=int(length), event=event.strip(), label=label.strip()))
            except ValueError as error:
                raise ValueError("Use terrain|length|event|label for each world beat.") from error
        locations.append(Location(name=scene.name, guidance=scene.guidance, sections=sections))
    return GameDesign(title=response.title, premise=response.premise, objective=response.objective, features=response.features,
                      unsupported=response.unsupported, timer_seconds=response.survival_seconds or None, locations=locations,
                      art=expand_art(response.palette, response.motif, (response.player, response.prop, response.creature), seed),
                      audio=AudioDesign(notes=response.notes, rhythm=response.rhythm, tempo=response.tempo,
                                        instrument=response.instrument, feedback=response.feedback))
