# Game engine mechanics benchmark

The ten inputs follow the worldwide Steam concurrent-player chart snapshot checked on December 6, 2026. This chart covers Steam. Each case creates a new 2D game with its own name, art, map or gameplay configuration, and music. [Valve’s Most Played chart](https://store.steampowered.com/charts/mostplayed)

| Rank | Steam title | Original test game | Mechanics checked |
| --- | --- | --- | --- |
| 1 | Counter-Strike 2 | Signal Relay | Cover, finite ammo, reload, relay capture, multiple rounds |
| 2 | Dota 2 | Canopy Front | AI waves, towers, cooldown abilities |
| 3 | PUBG: BATTLEGROUNDS | Frostline Signal | Loot, shrinking safe zone, AI elimination |
| 4 | ROB RUN | Marsh Retrieval | Cargo collection, AI sentries, gated extraction |
| 5 | Apex Legends | Pulse Stations | Ability cooldown, shield or dash kit, zone capture |
| 6 | Bongo Cat | Lantern Workshop | Input rewards, passive income, upgrades |
| 7 | Deadlock | Sunken Causeway | Lanes, minion pressure, towers, hero abilities |
| 8 | Rust | Storm Shelter | Gathering, crafting, barricades, rival waves |
| 9 | Slay the Spire 2 | Nightglass Archive | Energy, attack intentions, card effects, upgraded rewards |
| 10 | Grand Theft Auto V Enhanced | Coral Courier | Acceleration, obstacle movement, ordered delivery checkpoints |

The backend tests inject the design-stage response. They exercise the actual build worker, asset compiler, simulator, originality gate, and package API. Chromium loads the resulting packages and exercises browser controls. The original Indian-car racing brief is a separate live Antigravity check with a generated circuit and garage.

Run the backend checks from backend with GAME_BENCHMARK_OUTPUT=../frontend/test-results/benchmark-games python -m pytest -q tests/test_game_benchmarks.py tests/test_racing_builds.py. Run node tests/game-benchmarks-e2e.mjs from frontend with the local dashboard running.

Current engine coverage is for original single-player 2D games with local AI. Remaining platform capabilities include first-person and 3D physics, real-time network play and matchmaking, persistent shared worlds, and native desktop companion behavior.
