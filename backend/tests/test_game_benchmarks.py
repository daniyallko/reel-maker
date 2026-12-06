"""Original mechanics probes based on Valve's global Most Played snapshot."""
import json
import os
import random
from pathlib import Path

import pytest

from app.original_games import worker
from app.original_games.spec import ScenarioDesignResponse

from test_original_games import build_client, create, queued  # noqa: F401

# The source titles identify the benchmark only. All generated packages use original names and art.
CASES = [
    ("Counter-Strike 2", "Signal Relay", "tactical", "A tactical shooter with cover, reloads and multiple beacon capture rounds."),
    ("Dota 2", "Canopy Front", "lanes", "A lane strategy game with minion waves and defensive towers."),
    ("PUBG: BATTLEGROUNDS", "Frostline Signal", "royale", "A battle royale with loot, a shrinking zone and last player standing."),
    ("ROB RUN", "Marsh Retrieval", "extraction", "A short extraction game. Gather cargo under pressure and reach a return point."),
    ("Apex Legends", "Pulse Stations", "hero", "A hero arena with ability cooldowns, shields and zone capture."),
    ("Bongo Cat", "Lantern Workshop", "idle", "An idle game. Tap to collect lantern parts and upgrade passive production."),
    ("Deadlock", "Sunken Causeway", "lanes", "A hero shooter with minion waves, lane defense and ability cooldowns."),
    ("Rust", "Storm Shelter", "craft", "A survival sandbox with gathering, crafting and base building under attack."),
    ("Slay the Spire 2", "Nightglass Archive", "deck", "A deck-building game with energy, enemy intentions and card rewards."),
    ("Grand Theft Auto V Enhanced", "Coral Courier", "delivery", "A driving mission with ordered delivery checkpoints and acceleration."),
]


def benchmark_design(title, mode, variant):
    motif = ["geodes", "city", "clouds", "coral", "canopy", "lanterns", "bubbles", "arches", "geodes", "city"][variant]
    palettes = [
        ["#21303d", "#142b3a", "#526172", "#aceada"], ["#29472d", "#1a293e", "#42765d", "#f8c38c"],
        ["#465676", "#21424c", "#7889a3", "#d6e6fa"], ["#4a466d", "#27233c", "#365d7a", "#edbd5a"],
        ["#1a4949", "#144261", "#406f78", "#ff977e"], ["#38444f", "#57345c", "#574676", "#f7bf63"],
        ["#454a69", "#385684", "#68566b", "#77ead7"], ["#312b37", "#53445c", "#6c5f48", "#f8ac7c"],
        ["#302f40", "#3b3151", "#615788", "#bcafff"], ["#304461", "#233446", "#795a62", "#ffdb92"],
    ]
    cards = [{"name": name, "effect": effect, "cost": cost, "power": power} for name, effect, cost, power in (
        ("Lumen Ray", "strike", 1, 6), ("Glass Guard", "guard", 1, 5),
        ("Prism Beam", "strike", 1, 6), ("Archive Key", "draw", 0, 2),
        ("Night Bloom", "heal", 1, 4), ("Lantern Arc", "strike", 2, 8),
    )] if mode == "deck" else []
    score = random.Random(f"original-benchmark-score/{variant}")
    return ScenarioDesignResponse.model_validate({
        "title": title, "premise": "Explore the original rules and meet the challenge.", "objective": "Complete the " + mode + " objective.",
        "zone": title + " district", "collectible": "Signal crystal" if mode != "idle" else "Lantern gear",
        "opponent": "Echo sentry", "target": 2 if variant != 6 else 3, "layout": ["courtyard", "crossroads", "orchard"][variant % 3],
        "unsupported": [], "cards": cards, "palette": palettes[variant], "motif": motif,
        "player": ["rot", "otl", "dto", "rdl", "trd", "olr", "ltd", "orr", "tdr", "rtl"][variant],
        "prop": ["tdr", "rlo", "lor", "tor", "odt", "rlr", "rot", "dlt", "orl", "rto"][variant],
        "creature": ["olr", "dtr", "rld", "rtd", "lto", "tdo", "tld", "tdl", "lor", "dlr"][variant],
        "audio": {"notes": score.sample(range(53, 80), 9),
                  "rhythm": [score.randrange(1, 5) for _ in range(6)], "tempo": 88 + 5 * variant,
                  "instrument": ["bell", "reed", "pluck", "pulse"][variant % 4],
                  "feedback": ["spark", "falling", "soft", "ascending"][variant % 4]},
    })


@pytest.mark.parametrize("variant, benchmark", tuple(enumerate(CASES)), ids=[case[2] + "-" + str(i) for i, case in enumerate(CASES)])
def test_ranked_mechanics_build(build_client, monkeypatch, variant, benchmark):
    source, title, mode, brief = benchmark

    class Designer:
        def __init__(self, settings):
            pass

        async def generate(self, prompt, *, stage, schema):
            assert stage == "game_scenario_design" and schema is ScenarioDesignResponse
            assert '"mode": "' + mode + '"' in prompt
            return benchmark_design(title, mode, variant).model_dump_json()

    monkeypatch.setattr(worker, "AntigravityProvider", Designer)
    job_id = create(build_client, brief, 1)
    queued(job_id)
    path = f"/api/games/builds/{job_id}"
    status = build_client.get(path).json()
    assert status["status"] == "complete", (source, [event["text"] for event in status["events"]])
    game = build_client.get(path + "/package").json()
    assert game["title"] == title and game["scenario"]["mode"] == mode
    assert any(event["stage"] == "playtest" and "objective and restart" in event["text"] for event in status["events"])
    assert len({asset["digest"] for asset in game["assets"]}) == 8
    export = os.getenv("GAME_BENCHMARK_OUTPUT")
    if export:
        target = Path(export)
        target.mkdir(parents=True, exist_ok=True)
        (target / f"{variant+1:02}.json").write_text(json.dumps(game), encoding="utf-8")
