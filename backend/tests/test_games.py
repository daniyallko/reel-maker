import asyncio
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import game_storage, games
from app.config import Settings
from app.studio.antigravity import AntigravityError


def sample_game():
    return {
        "version": 1, "kind": "sort", "title": "Shapes", "instructions": "Choose the number of sides.",
        "groups": ["Three", "Four"], "theme": "orchid", "font": "modern", "sound": False, "points": 10,
        "items": [
            {"label": "Triangle", "detail": "Three sides.", "group": 0},
            {"label": "Square", "detail": "Four sides.", "group": 1},
            {"label": "Rectangle", "detail": "Four sides.", "group": 1},
        ],
    }


def api(tmp_path, monkeypatch):
    settings = Settings(_env_file=None, data_dir=tmp_path)
    monkeypatch.setattr(games, "get_settings", lambda: settings)
    monkeypatch.setattr(game_storage, "get_settings", lambda: settings)
    app = FastAPI()
    app.include_router(games.router)

    @app.middleware("http")
    async def actor(request, call_next):
        request.state.actor = request.headers.get("X-Test-Actor")
        return await call_next(request)

    return TestClient(app)


def run_queued_game():
    lease = "test-worker"
    row = game_storage.claim_revision(lease)
    assert row is not None
    asyncio.run(games.process_revision(row, lease))


def test_published_game_is_a_validated_snapshot(tmp_path, monkeypatch):
    client = api(tmp_path, monkeypatch)
    game = sample_game()
    first = client.post("/api/games/publish", json=game)
    assert first.status_code == 201
    game["title"] = "Shape lab"
    second = client.post("/api/games/publish", json=game)
    assert second.status_code == 201
    assert client.get(f"/api/games/published/{first.json()['id']}").json()["title"] == "Shapes"
    assert client.get(f"/api/games/published/{second.json()['id']}").json()["title"] == "Shape lab"
    assert client.post("/api/games/publish", json={**game, "groups": ["Same", "Same"]}).status_code == 422
    assert client.get("/api/games/published/unknown").status_code == 404


def test_document_extraction_only_returns_text(tmp_path, monkeypatch):
    client = api(tmp_path, monkeypatch)
    result = client.post("/api/games/document", files={"file": ("lesson.txt", "Useful notes".encode())})
    assert result.json() == {"text": "Useful notes"}
    assert not list(tmp_path.iterdir())
    assert client.post("/api/games/document", files={"file": ("lesson.html", b"<p>Notes</p>")}).status_code == 422


def test_arcade_snapshots_validate_edits_and_preserve_puzzle_links(tmp_path, monkeypatch):
    client = api(tmp_path, monkeypatch)
    level = {"version": 1, "kind": "run-and-gun", "title": "Relay", "objective": "Reach the exit.", "theme": "sky",
             "difficulty": "easy", "platforms": [{"x": 245, "y": 320, "width": 120}], "enemies": [480],
             "checkpoint": 420, "exit": 2740, "pickups": ["Signal beacon"]}
    result = client.post("/api/games/publish", json=level)
    assert result.status_code == 201
    assert client.get(f"/api/games/published/{result.json()['id']}").json() == level
    assert client.post("/api/games/publish", json={**level, "enemies": [650]}).status_code == 422
    assert client.post("/api/games/publish", json={**level, "platforms": [{"x": 136, "y": 252, "width": 60}]}).status_code == 422
    puzzle = client.post("/api/games/publish", json=sample_game())
    assert client.get(f"/api/games/published/{puzzle.json()['id']}").json() == sample_game()

    class ConceptProvider:
        def __init__(self, settings):
            pass

        async def generate(self, prompt, *, stage, schema):
            assert stage == "game_arcade_design" and schema is games.ArcadeLayout
            assert all("## " + name in prompt for name in (
                "game-maker", "game-world-building", "game-mechanics", "game-level-design", "game-polish", "game-playtest",
            ))
            return schema(title="Relay at dusk", objective="Find the relay.", theme="cavern", pickups=["Light"],
                          platforms=[{"x": 320, "y": 315, "width": 150}], enemies=[500, 1150],
                          checkpoint=998, exit=2710, route="ridge").model_dump_json()

    monkeypatch.setattr(games, "AntigravityProvider", ConceptProvider)
    started = client.post("/api/games/improve", json={"game": level, "source": "A dusk relay station.", "preserve_theme": True})
    run_queued_game()
    path = f"/api/games/improve/{started.json()['id']}"
    revision = client.get(path, params={"after": 0}).json()
    assert revision["status"] == "complete"
    improved = revision["game"]
    assert improved["title"] == "Relay at dusk"
    assert improved["platforms"] != level["platforms"] and improved["enemies"] == [500, 1150]
    assert improved["checkpoint"] == 998 and improved["route"] == "ridge"
    assert improved["kind"] == level["kind"] and improved["difficulty"] == level["difficulty"]
    assert improved["theme"] == level["theme"]
    assert any(entry["stage"] == "game_validate" and entry["kind"] == "result" for entry in revision["events"])
    assert client.get(path, params={"after": revision["events"][-1]["sequence"]}).json()["events"] == []
    assert client.get(path, params={"after": 0}, headers={"X-Test-Actor": "stranger"}).status_code == 404

    class UnreachableProvider(ConceptProvider):
        async def generate(self, prompt, *, stage, schema):
            content = schema.model_validate_json(await super().generate(prompt, stage=stage, schema=schema))
            content.platforms = [games.Platform(x=136, y=252, width=60)]
            return content.model_dump_json()

    monkeypatch.setattr(games, "AntigravityProvider", UnreachableProvider)
    started = client.post("/api/games/improve", json={"game": level, "source": "A dusk relay station."})
    run_queued_game()
    rejected = client.get(f"/api/games/improve/{started.json()['id']}", params={"after": 0}).json()
    assert rejected["status"] == "failed" and "game" not in rejected
    assert any(entry["kind"] == "error" for entry in rejected["events"])


def test_revision_success_and_timeout_leave_original_intact(tmp_path, monkeypatch):
    client = api(tmp_path, monkeypatch)
    calls = []

    class FakeProvider:
        def __init__(self, settings):
            pass

        async def generate(self, prompt, *, stage, schema):
            calls.append(stage)
            if len(calls) == 2:
                raise AntigravityError("timeout", "Test timeout.")
            return schema(title="New title", instructions=sample_game()["instructions"],
                          groups=sample_game()["groups"], items=sample_game()["items"]).model_dump_json()

    monkeypatch.setattr(games, "AntigravityProvider", FakeProvider)
    game = sample_game()
    saved = client.post("/api/games/publish", json=game).json()["id"]
    for expected in ("complete", "failed"):
        started = client.post("/api/games/improve", json={"game": game, "source": "Shapes have sides."})
        assert started.status_code == 202
        run_queued_game()
        revision = client.get(f"/api/games/improve/{started.json()['id']}").json()
        assert revision["status"] == expected
        if expected == "complete":
            assert revision["game"]["title"] == "New title" and revision["game"]["kind"] == "sort"
        else:
            assert revision.get("game") is None and "current game is still playable" in revision["error"]
    assert calls == ["game_improve", "game_improve"]
    assert client.get(f"/api/games/published/{saved}").json() == game


def test_named_draft_versions_and_revocable_share_are_owner_scoped(tmp_path, monkeypatch):
    client = api(tmp_path, monkeypatch)
    creator = {"X-Test-Actor": "owner"}
    stranger = {"X-Test-Actor": "other"}
    original = sample_game()
    saved = client.post("/api/games/drafts", json=original, headers=creator).json()
    draft_id = saved["id"]
    edited = {**original, "title": "Revised shapes"}
    edited_request = {"game": edited, "base_revision": 1}
    assert client.put(f"/api/games/drafts/{draft_id}", json=edited_request, headers=creator).json()["revision"] == 2
    assert client.put(f"/api/games/drafts/{draft_id}", json=edited_request, headers=creator).status_code == 409
    assert client.get(f"/api/games/drafts/{draft_id}?revision=1", headers=creator).json()["game"] == original
    assert client.get(f"/api/games/drafts/{draft_id}", headers=stranger).status_code == 404
    assert client.get("/api/games/drafts", headers=stranger).json() == {"drafts": [], "shares": []}
    published = client.post(f"/api/games/publish?draft_id={draft_id}", json=edited, headers=creator).json()["id"]
    assert client.get(f"/api/games/published/{published}", headers=stranger).json() == edited
    assert client.delete(f"/api/games/published/{published}", headers=stranger).status_code == 404
    assert client.delete(f"/api/games/published/{published}", headers=creator).status_code == 204
    assert client.get(f"/api/games/published/{published}").status_code == 404
    assert client.get(f"/api/games/drafts/{draft_id}", headers=creator).json()["game"] == edited


def test_job_reclaims_expired_lease_and_cancel_preserves_terminal_state(tmp_path, monkeypatch):
    client = api(tmp_path, monkeypatch)
    assert client.get("/api/games/ready").json()["service"] == "games"
    request = {"game": sample_game(), "source": "Shapes"}
    job = client.post("/api/games/improve", json=request).json()["id"]
    assert client.get(f"/api/games/improve/{job}").json()["status"] == "queued"
    assert game_storage.claim_revision("first")["id"] == job
    assert game_storage.claim_revision("second") is None
    with game_storage.game_db() as db:
        db.execute("UPDATE game_revision_jobs SET lease_until = ? WHERE id = ?", (time.time() - 1, job))
    assert game_storage.claim_revision("restarted")["id"] == job
    assert client.delete(f"/api/games/improve/{job}").status_code == 204
    game_storage.finish_revision(job, "restarted", "complete", output="{}")
    assert client.get(f"/api/games/improve/{job}").json()["status"] == "cancelled"
