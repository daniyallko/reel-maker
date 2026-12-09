import asyncio
import json
import time

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app import game_storage, games
from app.config import Settings
from app.original_games import routes, storage, worker
from app.original_games.qa_runner import QAReport
from app.original_games.spec import BuildArtifact, ControlBinding, GameBlueprint, Package, QAControlAction, VisualCritique
from app.studio.antigravity import AntigravityError


SAMPLE_BLUEPRINT = GameBlueprint(
    title="Pulse Drift",
    premise="Pilot through asteroid belts.",
    objective="Survive waves.",
    genre="shooter",
    difficulty="normal",
    rendering_stack="canvas2d",
    camera_view="top-down",
    core_loop="Move, boost, shoot pulses.",
    visual_direction="Dark navy backdrop, luminous ship.",
    audio_direction="Synth bass and crisp blasters.",
    palette=["#0b132b", "#1c2541", "#5bc0be", "#f7b801", "#ffffff"],
    controls=[ControlBinding(label="Move", keys="WASD"), ControlBinding(label="Shoot", keys="Space")],
    qa_scenarios=[QAControlAction(action="click_center"), QAControlAction(action="key", key="Space", hold_ms=200)],
)

WORKING_HTML = """<!doctype html><html><body><canvas id="c" width="1280" height="720"></canvas><script>
const c = document.getElementById("c").getContext("2d");
c.fillStyle="#101820"; c.fillRect(0,0,1280,720);
window.addEventListener("keydown", () => { c.fillStyle="#5bc0be"; c.fillRect(200,200,80,80); });
</script></body></html>"""


@pytest.fixture
def build_client(tmp_path, monkeypatch):
    settings = Settings(_env_file=None, data_dir=tmp_path, game_studio_repair_rounds=2)
    for module in (routes, worker, game_storage, games):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    app = FastAPI()
    app.include_router(routes.router)
    app.include_router(games.router)

    @app.middleware("http")
    async def actor(request: Request, call_next):
        request.state.actor = request.headers.get("X-Test-Actor", "tester")
        return await call_next(request)

    return TestClient(app)


def create(client, brief, key, preference="auto"):
    res = client.post("/api/games/builds", json={"brief": brief, "request_key": f"{key:032x}", "preference": preference})
    assert res.status_code == 202
    return res.json()["id"]


def run_worker_once(job_id=None):
    lease = f"worker-{time.monotonic_ns()}"
    row = storage.claim(lease)
    assert row and (job_id is None or row["id"] == job_id)
    asyncio.run(worker.process(row, lease))


def test_full_build_repair_loop_save_revise_and_publish(build_client, monkeypatch, tmp_path):
    studio_calls = 0
    qa_calls = 0

    class FakeProvider:
        def __init__(self, settings):
            pass

        async def generate(self, prompt, pictures=(), *, stage, schema):
            if stage == "game_blueprint":
                return SAMPLE_BLUEPRINT.model_dump_json()
            assert stage == "visual_review" and "game-visual-critic" in prompt
            assert len(pictures) == 1 and pictures[0].is_file()
            return VisualCritique(
                passed=True,
                scores={"visual_craft": 9, "readability": 9, "hud_and_ui": 8, "gameplay_dynamism": 9, "prompt_fidelity": 9},
                issues=[],
            ).model_dump_json()

        async def run_game_studio(self, prompt, workspace, *, stage, schema, timeout_seconds=None):
            nonlocal studio_calls
            studio_calls += 1
            (workspace / "dist").mkdir(exist_ok=True)
            (workspace / "dist" / "index.html").write_text(WORKING_HTML, encoding="utf-8")
            if studio_calls > 1:
                assert "FROZEN_CANVAS_TEST" in prompt or "revision" in prompt.lower()
            return BuildArtifact(
                entry_file="dist/index.html",
                title="Pulse Drift Deluxe" if studio_calls >= 3 else "Pulse Drift",
                premise=SAMPLE_BLUEPRINT.premise,
                objective=SAMPLE_BLUEPRINT.objective,
                genre="shooter",
                controls=SAMPLE_BLUEPRINT.controls,
            ).model_dump_json()

    async def fake_qa(html, work_dir, scenarios=None, deadline_seconds=45.0):
        nonlocal qa_calls
        qa_calls += 1
        sheet = work_dir / ".qa" / "qa-sheet.png"
        sheet.parent.mkdir(parents=True, exist_ok=True)
        sheet.write_bytes(b"png")
        thumb = "data:image/jpeg;base64," + ("A" * 40)
        if qa_calls == 1:
            return QAReport(passed=False, issues=["FROZEN_CANVAS_TEST: frame stayed static"], console_errors=0, canvas_changed=False, verified_frames=4, contact_sheet_path=sheet, thumbnail_data_url=thumb)
        return QAReport(passed=True, issues=[], console_errors=0, canvas_changed=True, verified_frames=4, contact_sheet_path=sheet, thumbnail_data_url=thumb)

    monkeypatch.setattr(worker, "AntigravityProvider", FakeProvider)
    monkeypatch.setattr(worker, "verify_game_html", fake_qa)

    job_id = create(build_client, "Make a fast neon asteroid shooter", 1, preference="shooter")
    assert build_client.get(f"/api/games/builds/{job_id}/package").status_code == 409
    run_worker_once(job_id)

    status = build_client.get(f"/api/games/builds/{job_id}").json()
    assert status["status"] == "complete", status
    assert studio_calls == 2 and qa_calls == 2
    pkg = Package.model_validate(build_client.get(f"/api/games/builds/{job_id}/package").json())
    assert pkg.version == 3 and pkg.qa_summary.repair_rounds == 1

    draft_id = build_client.post(f"/api/games/builds/{job_id}/save").json()["id"]
    rev = build_client.post(f"/api/games/original/drafts/{draft_id}/revise", json={
        "base_revision": 1, "instructions": "Add twin laser cannons and boss wave.", "request_key": "d" * 32,
    })
    assert rev.status_code == 202
    rev_id = rev.json()["id"]
    run_worker_once(rev_id)

    draft_data = build_client.get(f"/api/games/drafts/{draft_id}").json()
    assert draft_data["current"] == 2 and draft_data["game"]["title"] == "Pulse Drift Deluxe"
    listed = build_client.get("/api/games/drafts").json()["drafts"]
    assert listed[0]["id"] == draft_id
    assert listed[0]["thumbnail_url"].startswith("data:image/jpeg;base64,")
    assert listed[0]["genre"] == "shooter"
    status_data = build_client.get(f"/api/games/builds/{job_id}").json()
    assert not any(ev["stage"] == "visual_critic" for ev in status_data["events"])
    assert any(ev["stage"] == "visual_review" for ev in status_data["events"])

    share_id = build_client.post("/api/games/original/share", json={"draft": draft_id}).json()["id"]
    assert build_client.get(f"/api/games/published/{share_id}").json()["version"] == 3

    # Concurrent stale base_revision check
    stale_rev = build_client.post(f"/api/games/original/drafts/{draft_id}/revise", json={
        "base_revision": 1, "instructions": "Stale edit attempt.", "request_key": "e" * 32,
    })
    assert stale_rev.status_code == 409

    # Worker completion conflict check if draft moved between queue and complete()
    with game_storage.game_db() as db:
        db.execute("INSERT INTO game_builds(id, owner, request_key, state, brief, seed, queued, lease, lease_until) VALUES (?,?,?,?,?,?,?,?,?)",
                   ("racebuild2222222222222", "tester", "9" * 32, "running", "{}", "seed", 1, "l1", time.time() + 60))
    with pytest.raises(ValueError, match="concurrently"):
        storage.complete("racebuild2222222222222", "l1", "tester", pkg, {"draft_id": draft_id, "base_revision": 1})


def test_stale_v2_row_and_revision_conflict_return_clean_errors(build_client):
    with game_storage.game_db() as db:
        db.execute("INSERT INTO game_snapshots VALUES ('oldsnapshot22222222222', ?)", (json.dumps({"version": 2, "kind": "original", "title": "Old"}),))
        db.execute("INSERT INTO game_drafts VALUES ('olddraftid222222222222', 'tester', 'Old', 'original', 1, 1)")
        db.execute("INSERT INTO game_draft_versions VALUES ('olddraftid222222222222', 1, ?, 1)", (json.dumps({"version": 2, "kind": "original", "title": "Old"}),))

    assert build_client.get("/api/games/published/oldsnapshot22222222222").status_code == 404
    assert build_client.get("/api/games/drafts/olddraftid222222222222").status_code == 404
    assert build_client.post("/api/games/original/drafts/olddraftid222222222222/revise", json={
        "base_revision": 1, "instructions": "Upgrade game.", "request_key": "f" * 32,
    }).status_code == 404


def test_auto_retry_from_checkpoint_on_transient_error(build_client, monkeypatch):
    attempts = 0

    class FlakyProvider:
        def __init__(self, settings): pass
        async def generate(self, prompt, pictures=(), *, stage, schema):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise AntigravityError("timeout", "Stage timed out.")
            return SAMPLE_BLUEPRINT.model_dump_json()
        async def run_game_studio(self, *a, **k):
            return ""

    monkeypatch.setattr(worker, "AntigravityProvider", FlakyProvider)
    job_id = create(build_client, "Test recovery", 7)
    run_worker_once(job_id)
    first = build_client.get(f"/api/games/builds/{job_id}").json()
    assert first["status"] == "queued" and first["automatic_retries"] == 1


def test_worker_repair_round_recovers_artifact_when_repair_returns_prose(build_client, monkeypatch):
    from pathlib import Path
    from app.original_games.qa_runner import QAReport

    studio_calls = 0

    class RepairProseProvider:
        def __init__(self, settings): pass
        async def generate(self, prompt, pictures=(), *, stage, schema):
            if stage == "visual_review":
                return VisualCritique(passed=True, scores={"visual_craft": 9, "readability": 9, "hud_and_ui": 9, "gameplay_dynamism": 9, "prompt_fidelity": 9}).model_dump_json()
            return SAMPLE_BLUEPRINT.model_dump_json()

        async def run_game_studio(self, prompt, workspace, *, stage, schema, timeout_seconds=None):
            nonlocal studio_calls
            studio_calls += 1
            (Path(workspace) / "src").mkdir(exist_ok=True)
            (Path(workspace) / "src" / "index.html").write_text("<html><body><canvas></canvas></body></html>", encoding="utf-8")
            if studio_calls == 1:
                art = BuildArtifact(
                    entry_file="src/index.html", title="Cavern Drift", premise="Escape.",
                    objective="Survive.", genre="shooter", controls=[ControlBinding(label="Move", keys="WASD")],
                )
                (Path(workspace) / "artifact.json").write_text(art.model_dump_json(), encoding="utf-8")
                return art.model_dump_json()
            raise ValueError("Antigravity returned output outside the stage schema at response (json_invalid).")

    qa_calls = 0

    async def fake_verify(html, workspace, scenarios=None):
        nonlocal qa_calls
        qa_calls += 1
        sheet = Path(workspace) / "qa-sheet.png"
        sheet.write_bytes(b"PNG")
        if qa_calls == 1:
            return QAReport(passed=False, issues=["Playwright QA aborted cleanly (TimeoutError)."], verified_frames=1, contact_sheet_path=sheet)
        return QAReport(passed=True, console_errors=0, canvas_changed=True, verified_frames=4, contact_sheet_path=sheet, thumbnail_data_url="data:image/jpeg;base64,AA==")

    monkeypatch.setattr(worker, "AntigravityProvider", RepairProseProvider)
    monkeypatch.setattr(worker, "verify_game_html", fake_verify)

    job_id = create(build_client, "Test repair prose fallback", 8)
    run_worker_once(job_id)
    done = build_client.get(f"/api/games/builds/{job_id}").json()
    assert done["status"] == "complete"
    assert studio_calls == 2 and qa_calls == 2


def test_worker_triggers_repair_on_initial_schema_error_and_ignores_corrupt_manifest(build_client, monkeypatch):
    from pathlib import Path
    from app.original_games.qa_runner import QAReport

    studio_calls = 0

    class SchemaSlipProvider:
        def __init__(self, settings): pass
        async def generate(self, prompt, pictures=(), *, stage, schema):
            if stage == "visual_review":
                return VisualCritique(passed=True, scores={"visual_craft": 9, "readability": 9, "hud_and_ui": 9, "gameplay_dynamism": 9, "prompt_fidelity": 9}).model_dump_json()
            return SAMPLE_BLUEPRINT.model_dump_json()

        async def run_game_studio(self, prompt, workspace, *, stage, schema, timeout_seconds=None):
            nonlocal studio_calls
            studio_calls += 1
            (Path(workspace) / "src").mkdir(exist_ok=True)
            (Path(workspace) / "src" / "index.html").write_text("<html><body><canvas></canvas></body></html>", encoding="utf-8")
            if studio_calls == 1:
                raise ValueError("Antigravity returned output outside the stage schema.")
            if studio_calls == 2:
                return BuildArtifact(
                    entry_file="src/index.html", title="Recovered V1", premise="Survive.",
                    objective="Win.", genre="shooter", controls=[ControlBinding(label="Move", keys="WASD")],
                ).model_dump_json()
            # Corrupt artifact.json on repair round should fall back cleanly to last_artifact instead of crashing
            (Path(workspace) / "artifact.json").write_text("{corrupt", encoding="utf-8")
            raise ValueError("Antigravity returned output outside the stage schema.")

    qa_calls = 0

    async def fake_verify(html, workspace, scenarios=None):
        nonlocal qa_calls
        qa_calls += 1
        sheet = Path(workspace) / "qa-sheet.png"
        sheet.write_bytes(b"PNG")
        if qa_calls == 1:
            return QAReport(passed=False, issues=["Frozen frame."], verified_frames=4, contact_sheet_path=sheet)
        return QAReport(passed=True, console_errors=0, canvas_changed=True, verified_frames=4, contact_sheet_path=sheet, thumbnail_data_url="data:image/jpeg;base64,AA==")

    monkeypatch.setattr(worker, "AntigravityProvider", SchemaSlipProvider)
    monkeypatch.setattr(worker, "verify_game_html", fake_verify)

    job_id = create(build_client, "Test initial schema slip + corrupt manifest recovery", 9)
    run_worker_once(job_id)
    done = build_client.get(f"/api/games/builds/{job_id}").json()
    assert done["status"] == "complete", done["error"]
    assert studio_calls == 3 and qa_calls == 2


def test_worker_aborts_stale_revision_before_invoking_studio_and_disables_retry(build_client, monkeypatch):
    def fake_provider(_settings):
        raise AssertionError("AntigravityProvider should not run when draft revision is already stale")

    job_id = create(build_client, "Build initial draft", 10)
    # Run initial happy build using monkeypatched provider cleanly
    run_count = 0
    class OnePassProvider:
        def __init__(self, settings): pass
        async def generate(self, prompt, pictures=(), *, stage, schema):
            if stage == "visual_review":
                return VisualCritique(passed=True, scores={"visual_craft": 9, "readability": 9, "hud_and_ui": 9, "gameplay_dynamism": 9, "prompt_fidelity": 9}).model_dump_json()
            return SAMPLE_BLUEPRINT.model_dump_json()
        async def run_game_studio(self, prompt, workspace, *, stage, schema, timeout_seconds=None):
            from pathlib import Path
            nonlocal run_count
            run_count += 1
            (Path(workspace) / "src").mkdir(exist_ok=True)
            (Path(workspace) / "src" / "index.html").write_text("<html><body><canvas></canvas></body></html>", encoding="utf-8")
            return BuildArtifact(
                entry_file="src/index.html", title="Race Base", premise="Escape.", objective="Survive.",
                genre="shooter", controls=[ControlBinding(label="Move", keys="WASD")],
            ).model_dump_json()

    from app.original_games.qa_runner import QAReport
    async def ok_verify(html, workspace, scenarios=None):
        from pathlib import Path
        sheet = Path(workspace) / "qa-sheet.png"
        sheet.write_bytes(b"PNG")
        return QAReport(passed=True, console_errors=0, canvas_changed=True, verified_frames=4, contact_sheet_path=sheet, thumbnail_data_url="data:image/jpeg;base64,AA==")

    monkeypatch.setattr(worker, "AntigravityProvider", OnePassProvider)
    monkeypatch.setattr(worker, "verify_game_html", ok_verify)
    run_worker_once(job_id)
    draft_id = build_client.post(f"/api/games/builds/{job_id}/save").json()["id"]

    # Queue revision against base_revision=1, then simulate concurrent update advancing draft to current=2
    rev_id = build_client.post(f"/api/games/original/drafts/{draft_id}/revise", json={
        "base_revision": 1, "instructions": "Will become stale.", "request_key": "8" * 32,
    }).json()["id"]
    with game_storage.game_db() as db:
        db.execute("UPDATE game_drafts SET current=2 WHERE id=?", (draft_id,))

    monkeypatch.setattr(worker, "AntigravityProvider", fake_provider)
    run_worker_once(rev_id)
    stale_status = build_client.get(f"/api/games/builds/{rev_id}").json()
    assert stale_status["status"] == "failed"
    assert stale_status["can_retry"] is False
    assert build_client.post(f"/api/games/builds/{rev_id}/retry", json={}).status_code == 422
