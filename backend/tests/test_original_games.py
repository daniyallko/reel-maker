import asyncio
import time
from collections import deque

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app import game_storage, games
from app.config import Settings
from app.original_games import routes, storage, worker
from app.original_games.assets import compile_assets
from app.original_games.compiler import compile_world
from app.original_games.spec import DesignResponse, GameDesign, Package
from app.studio.antigravity import AntigravityError


def artwork(variant):
    palettes = [("#191c37", "#265e67", "#263a55", "#8de6d1"), ("#201e36", "#474166", "#50435a", "#ffd087"),
                ("#2d172b", "#654a29", "#764847", "#ffad92")]
    kinds = [("ellipse", "rect", "line"), ("triangle", "diamond", "ellipse"), ("rect", "line", "diamond")]
    sky, distance, ground, accent = palettes[variant]

    def layers(role):
        primary, secondary, detail = kinds[(variant + role) % 3]
        return [{"shape": primary, "x": 5 + role, "y": 6, "width": 49, "height": 37, "color": accent},
                {"shape": secondary, "x": 18, "y": 31 + role * 2, "width": 34, "height": 25, "color": distance},
                {"shape": detail, "x": 16, "y": 17, "width": 15 + role, "height": 11, "color": "#ffffff"}]
    return {"sky": sky, "distance": distance, "ground": ground, "accent": accent,
            "motif": ["bubbles", "geodes", "city"][variant], "player": layers(0), "prop": layers(1), "creature": layers(2)}


def design(variant):
    def beat(terrain, event, label, length=5):
        return {"terrain": terrain, "event": event, "label": label, "length": length}

    if variant == 0:
        title, features = "Submarine Rescue", ["swim", "oxygen", "escort", "inventory"]
        sections = [[beat("ground", "checkpoint", "Air station"), beat("water", "pickup", "Radio beacon"),
                     beat("ground", "escort", "Diver")]]
    elif variant == 1:
        title, features = "Submarine Rescue at the Reef", ["swim", "oxygen", "escort", "inventory"]
        sections = [[beat("stairs", "checkpoint", "Lighthouse"), beat("water", "pickup", "Reef token", 7)],
                    [beat("water", "pickup", "Survey instrument"), beat("ground", "escort", "Researcher"), beat("gap", "none", "Broken jetty")]]
    else:
        title, features = "Midnight Bakery", ["inventory", "shop", "switch"]
        sections = [[beat("stairs", "pickup", "Loaf"), beat("ground", "switch", "Light the stalls"),
                     beat("ground", "shop", "Market buyer")]]
    return GameDesign.model_validate({
        "title": title, "premise": "An original game.", "objective": "Complete the expedition.", "features": features,
        "unsupported": [], "timer_seconds": None, "art": artwork(variant),
        "audio": {"notes": [[58, 62, 66, 70, 72, 64, 60, 55], [74, 65, 72, 61, 65, 68, 57, 64], [48, 54, 52, 61, 57, 66, 69, 67]][variant],
                  "rhythm": [[1, 2, 1, 3], [3, 1, 4, 2], [4, 3, 2, 1]][variant], "tempo": 90 + variant * 10,
                  "instrument": ["bell", "pluck", "reed"][variant], "feedback": ["spark", "falling", "soft"][variant]},
        "locations": [{"name": f"{title} {i+1}", "guidance": "Find the marked objective and continue.", "sections": beats}
                      for i, beats in enumerate(sections)],
    })


def response(variant):
    concept = design(variant)
    return DesignResponse(
        title=concept.title, premise=concept.premise, objective=concept.objective, features=concept.features,
        unsupported=[], survival_seconds=0,
        locations=[{"name": room.name, "guidance": room.guidance,
                    "beats": [f"{beat.terrain}|{beat.length}|{beat.event}|{beat.label}" for beat in room.sections]}
                   for room in concept.locations],
        palette=[concept.art.sky, concept.art.distance, concept.art.ground, concept.art.accent],
        motif=concept.art.motif, player=("ord", "tro", "rlr")[variant],
        prop=("rtl", "dor", "otr")[variant], creature=("dto", "olr", "tdl")[variant],
        **concept.audio.model_dump(),
    )


def queued(job_id=None):
    lease = f"worker-{time.monotonic_ns()}"
    row = storage.claim(lease)
    assert row and (job_id is None or row["id"] == job_id)
    asyncio.run(worker.process(row, lease))


def create(client, brief, key):
    response = client.post("/api/games/builds", json={"brief": brief, "request_key": f"{key:032x}"})
    assert response.status_code == 202
    return response.json()["id"]


@pytest.fixture
def build_client(tmp_path, monkeypatch):
    settings = Settings(_env_file=None, data_dir=tmp_path)
    for module in (routes, worker, game_storage):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    app = FastAPI()
    app.include_router(routes.router)
    app.include_router(games.router)

    @app.middleware("http")
    async def actor(request: Request, call_next):
        request.state.actor = request.headers.get("X-Test-Actor", "tester")
        return await call_next(request)

    return TestClient(app)


def test_three_new_games_and_original_asset_gate(build_client, monkeypatch):
    model_outputs = deque(response(variant) for variant in (0, 1, 2, 2, 2))

    class FakeAntigravity:
        def __init__(self, settings):
            pass

        async def generate(self, prompt, *, stage, schema):
            assert stage == "game_original_design"
            assert "original-assets" in prompt and "original-mechanics" in prompt
            return model_outputs.popleft().model_dump_json()

    monkeypatch.setattr(worker, "AntigravityProvider", FakeAntigravity)
    client = build_client
    rescue = "Design a submarine rescue with swimming and oxygen."
    first_id = create(client, rescue, 1)
    assert create(client, rescue, 1) == first_id
    other_id = create(client, rescue, 2)
    bakery_id = create(client, "Make a bakery shop with inventory and sales.", 3)
    assert len({first_id, other_id, bakery_id}) == 3
    packages = []
    for job in (first_id, other_id, bakery_id):
        path = f"/api/games/builds/{job}"
        assert client.get(path, headers={"X-Test-Actor": "another"}).status_code == 404
        assert client.get(path + "/package").status_code == 409
        queued(job)
        status = client.get(path).json()
        assert status["status"] == "complete", status
        assert any(event["stage"] == "playtest" and event["kind"] == "result" for event in status["events"])
        packages.append(client.get(path + "/package").json())
    assert all({"swim", "oxygen", "escort"} <= set(package["features"]) for package in packages[:2])
    assert {"inventory", "shop"} <= set(packages[2]["features"])
    assert packages[0]["rooms"][0]["grid"] != packages[1]["rooms"][0]["grid"]
    assets = [asset["digest"] for package in packages for asset in package["assets"]]
    assert len(assets) == len(set(assets)) == 24

    duplicate = create(client, "Create another identical bakery shop with inventory.", 4)
    queued(duplicate)
    rejected = client.get(f"/api/games/builds/{duplicate}").json()
    assert rejected["status"] == "failed" and ("repeats a prior build" in rejected["error"] or "resembles a prior asset" in rejected["error"])
    retry = client.post(f"/api/games/builds/{duplicate}/retry")
    assert retry.status_code == 202 and retry.json()["id"] == duplicate
    assert client.delete(f"/api/games/builds/{duplicate}").status_code == 204
    assert client.get(f"/api/games/builds/{duplicate}").json()["status"] == "cancelled"

    draft = client.post(f"/api/games/builds/{first_id}/save").json()["id"]
    assert client.post(f"/api/games/builds/{first_id}/save").json()["id"] == draft
    saved = client.get(f"/api/games/drafts/{draft}").json()
    edited = client.put(f"/api/games/original/drafts/{draft}", json={
        "base_revision": 1, "title": "Submarine Rescue Deluxe", "objective": saved["game"]["objective"],
        "sound": True, "accent": "#a0fcab", "music_volume": 42, "keyboard_layout": "one-hand",
        "room_guidance": [room["guidance"] for room in saved["game"]["rooms"]],
        "positions": [[{key: item[key] for key in ("x", "y")} for item in room["entities"]] for room in saved["game"]["rooms"]],
    })
    assert edited.status_code == 200 and edited.json()["revision"] == 2
    shared = client.post("/api/games/original/share", json={"draft": draft}).json()["id"]
    assert saved["game"]["build_id"] == first_id
    snapshot = client.get(f"/api/games/published/{shared}").json()
    assert snapshot["kind"] == "original" and snapshot["music_volume"] == 42
    assert snapshot["keyboard_layout"] == "one-hand"


def test_simulation_exercises_opposed_rules():
    for variant in (0, 1, 2):
        concept = design(variant)
        seed = str(variant)
        rooms, _, _ = compile_world(concept, seed)
        assets, _ = compile_assets(concept, seed)
        package = Package(build_id="a" * 22, title=concept.title, premise=concept.premise, objective=concept.objective,
                          features=concept.features, timer_seconds=None, difficulty="easy",
                          rooms=rooms, assets=list(assets), accent=concept.art.accent)
        report = asyncio.run(worker.playtest(package))
        assert set(report["exercised"]) == set(package.features)
        assert report["coins"] == (1 if variant == 2 else 0)


def test_originality_comparison_flags_recolors_shifted_music_and_exact_asset_reuse():
    graphic = {"digest": "first", "role": "player", "visual": "ffffffffffffffff", "silhouette": "123456789abcdef0"}
    recolor = {"digest": "second", "role": "player", "visual": "0123456789abcdef", "silhouette": "123456789abcdef1"}
    assert storage.asset_too_close(recolor, graphic)
    assert storage.asset_too_close({**graphic, "role": "prop"}, graphic)
    music = {"digest": "original samples", "role": "music", "phrase": [[2, 1], [-3, 2], [4, 1]]}
    assert storage.asset_too_close({**music, "digest": "transposed samples"}, music)
    historical = {"topology": [["land"]], "encounters": [["pickup"]], "assets": [graphic]}
    new_world = {"topology": [["water"]], "encounters": [["escort"]], "assets": [recolor]}
    with pytest.raises(storage.SimilarGame, match="resembles"):
        storage.check_novelty(new_world, historical, same_owner=False)


def due_now(job_id):
    with game_storage.game_db() as db:
        db.execute("UPDATE game_builds SET queued=? WHERE id=?", (time.time() - 1, job_id))


@pytest.mark.parametrize("failure_stage", ("design", "assets", "playtest", "package"))
def test_build_auto_continues_from_checkpoint(build_client, monkeypatch, failure_stage):
    counts = dict.fromkeys(("design", "assets", "playtest", "package"), 0)

    def hit(stage):
        counts[stage] += 1
        if stage == failure_stage and counts[stage] == 1:
            if stage == "design":
                raise AntigravityError("timeout", "Test deadline.")
            raise TimeoutError()

    class FakeAntigravity:
        def __init__(self, settings):
            pass

        async def generate(self, prompt, *, stage, schema):
            hit("design")
            return response(2).model_dump_json()

    original_assets, original_playtest, original_complete = worker.compile_assets, worker.playtest, storage.complete

    def assets(*args):
        hit("assets")
        return original_assets(*args)

    async def playtest(*args):
        hit("playtest")
        return await original_playtest(*args)

    def complete(*args):
        hit("package")
        return original_complete(*args)

    monkeypatch.setattr(worker, "AntigravityProvider", FakeAntigravity)
    monkeypatch.setattr(worker, "compile_assets", assets)
    monkeypatch.setattr(worker, "playtest", playtest)
    monkeypatch.setattr(storage, "complete", complete)
    job_id = create(build_client, "Make a bakery shop with inventory.", 1)
    path = f"/api/games/builds/{job_id}"
    queued(job_id)

    scheduled = build_client.get(path).json()
    assert scheduled["status"] == "queued" and scheduled["attempt"] == 2
    assert scheduled["automatic_retries"] == 1 and scheduled["retry_at"] > time.time()
    assert any("Auto-continue 1/2" in entry["text"] for entry in scheduled["events"])
    assert storage.claim("too-early") is None

    due_now(job_id)
    queued(job_id)
    ready = build_client.get(path).json()
    assert ready["status"] == "complete" and ready["automatic_retries"] == 1
    assert build_client.get(path + "/package").json()["build_id"] == job_id
    assert counts == {stage: 2 if stage == failure_stage else 1 for stage in counts}


def test_build_stops_after_retry_budget_and_honors_cancel(build_client, monkeypatch):
    class TimingOutProvider:
        def __init__(self, settings):
            pass

        async def generate(self, prompt, *, stage, schema):
            raise AntigravityError("timeout", "Test deadline.")

    monkeypatch.setattr(worker, "AntigravityProvider", TimingOutProvider)
    job_id = create(build_client, "Make a forest platformer.", 1)
    path = f"/api/games/builds/{job_id}"
    for retries in (1, 2):
        queued(job_id)
        scheduled = build_client.get(path).json()
        assert scheduled["status"] == "queued" and scheduled["automatic_retries"] == retries
        due_now(job_id)
    queued(job_id)
    failure = build_client.get(path).json()
    assert failure["status"] == "failed" and failure["error_code"] == "retries_exhausted"
    assert storage.claim("no-more") is None

    assert build_client.post(path + "/retry").status_code == 202
    queued(job_id)
    assert build_client.get(path).json()["automatic_retries"] == 1
    assert build_client.delete(path).status_code == 204
    due_now(job_id)
    assert storage.claim("cancelled") is None


def test_unsupported_build_does_not_repeat_the_provider_call(build_client, monkeypatch):
    class UnsupportedProvider:
        def __init__(self, settings):
            pass

        async def generate(self, prompt, *, stage, schema):
            plan = response(2)
            plan.unsupported = ["Freeform time travel"]
            return plan.model_dump_json()

    monkeypatch.setattr(worker, "AntigravityProvider", UnsupportedProvider)
    job_id = create(build_client, "Make an arcade game with freeform time travel.", 1)
    path = f"/api/games/builds/{job_id}"
    queued(job_id)
    failure = build_client.get(path).json()
    assert failure["status"] == "failed" and failure["error_code"] == "unsupported"
    assert failure["automatic_retries"] == 0
    assert build_client.post(path + "/retry").status_code == 422
    assert storage.claim("unsupported") is None


def test_worker_auto_continues_without_a_browser_request(build_client, monkeypatch):
    monkeypatch.setattr(storage, "AUTO_RETRY_DELAYS", (.05, .1))
    calls = 0

    class TransientProvider:
        def __init__(self, settings):
            pass

        async def generate(self, prompt, *, stage, schema):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise AntigravityError("transient", "Test unavailable.")
            return response(2).model_dump_json()

    monkeypatch.setattr(worker, "AntigravityProvider", TransientProvider)
    job_id = create(build_client, "Make a bakery shop with inventory.", 1)

    async def wait_for_worker():
        task = asyncio.create_task(worker.run_game_builds())
        try:
            async with asyncio.timeout(8):
                while True:
                    with game_storage.game_db() as db:
                        row = storage.row_for(db, job_id, "tester")
                    if row["state"] == "complete":
                        return row
                    assert row["state"] not in {"failed", "cancelled"}
                    await asyncio.sleep(.05)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    assert asyncio.run(wait_for_worker())["automatic_retries"] == 1
    assert calls == 2
