"""Build and playtest a new racing package from the normal worker path."""
from app.original_games import racing, storage, worker
from app.original_games.spec import BuildRequest, RaceDesignResponse

from test_original_games import build_client, create, design, queued  # noqa: F401


def race_response():
    return RaceDesignResponse.model_validate({
        "title": "Monsoon Circuit", "premise": "Race up the coast through a late monsoon squall.",
        "objective": "Complete two laps around the monsoon circuit.", "circuit": "Harbour Loop",
        "laps": 2, "width": 110, "unsupported": [],
        "sectors": [{"name": name, "radius": radius, "surface": surface} for name, radius, surface in (
            ("Start", 249, "asphalt"), ("Spice market", 204, "gravel"),
            ("North pier", 290, "asphalt"), ("Sea wall", 244, "wet"),
            ("Old lighthouse", 286, "wet"), ("Salt marsh", 212, "asphalt"),
            ("Coast road", 254, "asphalt"),
        )],
        "garage": [
            {"name": "Chai Compact", "profile": "compact", "paint": "#e89c21", "trim": "#f2d79a"},
            {"name": "Deccan Touring", "profile": "touring", "paint": "#1a677a", "trim": "#b7f2d7"},
            {"name": "Ghat Rally", "profile": "rally", "paint": "#b94038", "trim": "#ffbcd1"},
        ],
        "rivals": [{"name": "Asha", "pace": "technical", "car": 0}, {"name": "Dev", "pace": "aggressive", "car": 1},
                   {"name": "Mira", "pace": "sprinter", "car": 2}],
        "palette": ["#234e64", "#2b343f", "#096d6c", "#f5bd68"],
        "audio": design(1).audio.model_dump(),
    })


def test_race_intent_and_generated_garage(build_client, monkeypatch):
    assert racing.is_racing(BuildRequest(request_key="b"*32, brief="Make Indian car racing with three selectable models."))
    assert not racing.is_racing(BuildRequest(request_key="b"*32, brief="Race to the exit in a platformer.", preference="platformer"))

    class Provider:
        def __init__(self, settings):
            pass

        async def generate(self, prompt, *, stage, schema):
            assert stage == "game_race_design" and schema is RaceDesignResponse
            assert "original-racing" in prompt and "Indian cars" in prompt
            return race_response().model_dump_json()

    monkeypatch.setattr(worker, "AntigravityProvider", Provider)
    job_id = create(build_client, "Create a racing game using Indian cars.", 1)
    # Reopen a build that originally failed because the arcade-only engine lacked racing.
    with storage.game_db() as db:
        db.execute("UPDATE game_builds SET state='failed', error=? WHERE id=?",
                   ("This brief needs engine support for car handling and AI lap races.", job_id))
    path = f"/api/games/builds/{job_id}"
    assert build_client.get(path).json()["can_retry"]
    assert build_client.post(path + "/retry").status_code == 202
    queued(job_id)
    status = build_client.get(path).json()
    assert status["status"] == "complete", [(item["stage"], item["text"]) for item in status["events"]]
    package = build_client.get(path + "/package").json()
    assert not package["rooms"] and package["race"]["laps"] == 2
    assert len({car["profile"] for car in package["race"]["garage"]}) == 3
    assert {"drifting", "gears", "laps", "standings"} <= set(package["features"])
    assert len({asset["digest"] for asset in package["assets"]}) == 8
    assert any(event["stage"] == "playtest" and "overtaking" in event["text"] for event in status["events"])

    saved = build_client.post(path + "/save").json()["id"]
    assert build_client.put(f"/api/games/original/drafts/{saved}", json={
        "base_revision": 1, "title": package["title"], "objective": package["objective"],
        "sound": True, "accent": package["accent"], "music_volume": 65, "keyboard_layout": "standard",
        "room_guidance": [], "positions": [], "race_laps": 3,
    }).status_code == 200
    shared = build_client.post("/api/games/original/share", json={"draft": saved}).json()["id"]
    assert build_client.get(f"/api/games/published/{shared}").json()["race"]["laps"] == 3
