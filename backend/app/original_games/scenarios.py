"""Route briefs to reusable 2D scenarios and compile their maps."""
import random
import re
from types import SimpleNamespace

from .compiler import expand_art
from .spec import ScenarioSpec

SCENARIO_FEATURES = {
    "tactical": ["cover", "reload", "rounds", "capture"],
    "lanes": ["waves", "towers", "cooldowns"],
    "royale": ["loot", "shrinking_zone", "elimination"],
    "extraction": ["loot", "extraction", "reload"],
    "hero": ["cooldowns", "dash", "capture"],
    "idle": ["idle_progress", "upgrades"],
    "craft": ["gathering", "crafting", "base_building", "waves"],
    "deck": ["card_battle", "deck_rewards"],
    "delivery": ["waypoints", "vehicle_delivery"],
}
SCENARIO_INTENT = (
    ("deck", r"\b(?:deck.?build\w*|card battle|turn.based cards?)\b"),
    ("idle", r"\b(?:clicker|idle game|incremental game|passive income|typing game)\b"),
    ("royale", r"\b(?:battle royale|shrinking (?:zone|circle)|last (?:player|team) standing)\b"),
    ("lanes", r"\b(?:moba|minion waves?|lane strategy|lane defense|lane defence|towers and minions)\b"),
    ("extraction", r"\b(?:extraction|extract the loot)\b"),
    ("craft", r"\b(?:base.building|crafting|gather resources|survival sandbox)\b"),
    ("delivery", r"\b(?:courier|driving mission|delivery mission|delivery route|drive through checkpoints)\b"),
    ("hero", r"\b(?:hero shooter|hero arena|ability cooldowns|hero abilities)\b"),
    ("tactical", r"\b(?:tactical shooter|arena combat|team deathmatch|capture beacon|capture point)\b"),
)


def scenario_mode(request):
    if request.preference in {"platformer", "run-and-gun", "racing"}:
        return None
    if request.preference in SCENARIO_FEATURES:
        return request.preference
    return next((mode for mode, pattern in SCENARIO_INTENT if re.search(pattern, request.brief, re.I)), None)


def compile_scenario(response, mode, seed):
    rng = random.Random(seed)
    width, height = 19, 13
    grid = [["#" if x in (0, width-1) or y in (0, height-1) else "." for x in range(width)] for y in range(height)]
    if mode not in {"deck", "idle"}:
        for i in range(4 if response.layout == "orchard" else 6):
            x = 4 + (i * 3 + rng.randrange(3)) % 12
            y = (2, 10, 4, 8)[i % 4]
            grid[y][x] = "#"
            if response.layout == "courtyard" and x + 1 < 17:
                grid[y][x+1] = "#"
    if mode == "deck":
        effects = {card.effect for card in response.cards}
        if len(response.cards) < 4 or not {"strike", "guard"} <= effects:
            raise ValueError("A deck battle needs at least four cards, including strike and guard cards.")
    spec = ScenarioSpec(mode=mode, zone=response.zone, collectible=response.collectible, opponent=response.opponent,
                        target=response.target, layout=response.layout, tiles=["".join(row) for row in grid],
                        cards=response.cards if mode == "deck" else [], palette=response.palette)
    art = expand_art(response.palette, response.motif, (response.player, response.prop, response.creature), seed)
    material = SimpleNamespace(art=art, audio=response.audio)
    topology = ["scenario", mode, spec.tiles, response.layout]
    encounters = ["scenario", mode, response.layout, response.target,
                  [(card.effect, card.cost, card.power) for card in spec.cards]]
    return spec, material, topology, encounters
