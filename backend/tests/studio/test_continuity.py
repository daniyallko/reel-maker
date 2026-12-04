from pathlib import Path

import httpx
import pytest

from app.events import EventBus
from app.main import app, dashboard, project_access, settings
from app.project_access import actor_id
from app.schemas import ProjectStatus
from app.studio.api import manager
from app.studio.asset_library import LookSettings
from app.studio.continuity import ContinuityReport, continuity_review_times, evaluate_shot_continuity
from app.studio.html_reel import ReelDesign, ReelEdits, write_json
from app.studio.jobs import StudioJob
from app.studio.directed_reel import compose_film_html
from app.studio.providers import fallback_visuals
from app.studio.schemas import SourceCitation, StoryScene, StudioOutput, VerifiedClaim
from app.studio.shot_plan import (
    CameraKeyframe,
    CameraTreatment,
    ShotContinuityRule,
    ShotPlan,
    ShotSpec,
    ShotTake,
    save_shot_plan,
)


def _seed_continuity_project(directory: Path) -> tuple[ShotPlan, StudioOutput]:
    directory.mkdir(parents=True, exist_ok=True)
    scenes = [
        StoryScene(
            id="shot-1",
            headline="Runner enters",
            narration="Sensors lock 240 Hz motion across the track.",
            visual_prompt="Runner entering frame",
            start=0.0,
            end=3.0,
            visual_type="generated_art",
            source_refs=[0],
            claims=[VerifiedClaim(id="c1", placement="graphic", text="240 Hz", status="supported", reason="Matches spec.")],
        ),
        StoryScene(
            id="shot-2",
            headline="Match cut stride",
            narration="Optical shutter holds 14 ms precision.",
            visual_prompt="Stride close-up",
            start=3.0,
            end=6.0,
            visual_type="generated_art",
            source_refs=[0],
            claims=[VerifiedClaim(id="c2", placement="narration", text="14 ms", status="supported", reason="Matches spec.")],
        ),
        StoryScene(
            id="shot-3",
            headline="Finish tape",
            narration="Full telemetry finishes in 3.0 seconds.",
            visual_prompt="Finish line",
            start=6.0,
            end=9.0,
            visual_type="generated_art",
            source_refs=[0],
            claims=[VerifiedClaim(id="c3", placement="narration", text="3.0 seconds", status="supported", reason="Matches spec.")],
        ),
    ]
    sources = [SourceCitation(title="Lab spec", url="https://example.com/spec", claim="240 Hz motion, 14 ms shutter, 3.0 seconds.")]
    bodies = [
        "ctx.fillStyle = P.bg; ctx.fillRect(0, 0, W, H); ctx.fillStyle = P.accent; ctx.fillRect(140, 480, 780, 420);"
        for _ in range(3)
    ]
    plan = ShotPlan(
        title="Track Rig",
        style="launch",
        palette={"bg": "#0b1120", "surface": "#131c31", "ink": "#f8fafc", "muted": "#94a3b8", "accent": "#38bdf8"},
        sources=sources,
        claim_verification="verified",
        shots=[
            ShotSpec(
                shot_id="shot-1",
                purpose="opening_reveal",
                duration_frames=90,
                headline=scenes[0].headline,
                narration=scenes[0].narration,
                source_refs=[0],
                claims=scenes[0].claims,
                approved_take_id="t1",
                continuity=ShotContinuityRule(subject_track="runner", direction="left_to_right", eyeline="look_right"),
                takes=[ShotTake(
                    take_id="t1",
                    source="initial",
                    status="approved",
                    duration_frames=90,
                    treatment=CameraTreatment(opening=CameraKeyframe(focus_x=0.25, focus_y=0.5), ending=CameraKeyframe(focus_x=0.45, focus_y=0.5)),
                    look=LookSettings(name="Warm", temperature=0.8),
                    motion_body=bodies[0],
                )],
            ),
            ShotSpec(
                shot_id="shot-2",
                purpose="demonstration",
                duration_frames=90,
                headline=scenes[1].headline,
                narration=scenes[1].narration,
                source_refs=[0],
                claims=scenes[1].claims,
                approved_take_id="t2",
                continuity=ShotContinuityRule(subject_track="runner", direction="match_cut", eyeline="look_left"),
                takes=[ShotTake(
                    take_id="t2",
                    source="initial",
                    status="approved",
                    duration_frames=90,
                    treatment=CameraTreatment(opening=CameraKeyframe(focus_x=0.46, focus_y=0.5), ending=CameraKeyframe(focus_x=0.5, focus_y=0.5)),
                    look=LookSettings(name="Warm 2", temperature=0.6),
                    motion_body=bodies[1],
                )],
            ),
            ShotSpec(
                shot_id="shot-3",
                purpose="payoff",
                duration_frames=90,
                headline=scenes[2].headline,
                narration=scenes[2].narration,
                source_refs=[0],
                claims=scenes[2].claims,
                approved_take_id="t3",
                continuity=ShotContinuityRule(subject_track="runner", direction="left_to_right", eyeline="look_right"),
                takes=[ShotTake(
                    take_id="t3",
                    source="initial",
                    status="approved",
                    duration_frames=90,
                    treatment=CameraTreatment(opening=CameraKeyframe(focus_x=0.5, focus_y=0.5), ending=CameraKeyframe(focus_x=0.6, focus_y=0.5)),
                    look=LookSettings(name="Warm 3", temperature=0.5),
                    motion_body=bodies[2],
                )],
            ),
        ],
    )
    html = compose_film_html(plan, {"palette": plan.palette}, bodies)
    (directory / "motion.txt").write_text(html, encoding="utf-8")
    assets = fallback_visuals(plan, None, directory)
    output = StudioOutput(
        title="Track Rig",
        trailer_url="",
        thumbnail_url=assets[-1].url,
        preview_url="",
        duration=9.0,
        bpm=128,
        scenes=scenes,
        sources=sources,
        script="Track Rig",
        assets=assets,
    )
    (directory / "audio").mkdir(parents=True, exist_ok=True)
    (directory / "audio" / "narration.wav").write_bytes(
        b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\xc0]\x00\x00\x80\xbb\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
    )
    (directory / "audio" / "durations.json").write_text("[3.0, 3.0, 3.0]", encoding="utf-8")
    write_json(directory / "reel-edits.json", ReelEdits())
    write_json(directory / "studio-output.json", output)
    save_shot_plan(directory, plan)
    return plan, output


def test_continuity_detects_direction_match_cut_and_temperature_jumps(tmp_path: Path):
    directory = tmp_path / "proj-cont-warn"
    plan, _ = _seed_continuity_project(directory)

    # Clean baseline passes and produces opening/midpoint/ending/cut timestamps
    baseline = evaluate_shot_continuity(directory, plan)
    assert baseline.passed is True
    assert len(baseline.pairs) == 2
    times = continuity_review_times(plan)
    assert 0.0 in times and 2.967 in times and 3.0 in times and 6.0 in times

    # Break travel direction, match-cut focus continuity, eyeline, and temperature carry
    broken = plan.model_copy(deep=True)
    broken.shots[1].continuity = ShotContinuityRule(subject_track="runner", direction="right_to_left", eyeline="look_right")
    broken.shots[1].takes[0].treatment.opening = CameraKeyframe(focus_x=0.88, focus_y=0.85)
    broken.shots[1].takes[0].look = LookSettings(name="Ice", temperature=-0.9)
    broken.shots[2].continuity = ShotContinuityRule(subject_track="runner", direction="match_cut", eyeline="look_right")
    broken.shots[2].takes[0].treatment.opening = CameraKeyframe(focus_x=0.15, focus_y=0.2)

    report = evaluate_shot_continuity(directory, broken)
    codes = {finding.code for finding in report.findings}
    assert "direction_reversal" in codes
    assert "match_cut_focus_gap" in codes
    assert "palette_temperature_jump" in codes
    assert "eyeline_gap" in codes


def test_continuity_enforces_factual_claim_and_citation_retention(tmp_path: Path):
    directory = tmp_path / "proj-cont-facts"
    plan, _ = _seed_continuity_project(directory)

    # Drop numeric metric "240" (word cue index 2) from first shot caption overlay
    edits = ReelEdits(design=ReelDesign(caption_text={2: "fast"}))
    write_json(directory / "reel-edits.json", edits)
    failing = evaluate_shot_continuity(directory, plan, edits)
    assert failing.passed is False
    assert failing.factual_status == "pending"
    assert any(item.code == "factual_overlay_missing" and item.severity == "error" for item in failing.findings)

    # Retaining the metric restores passing continuity status
    edits_ok = ReelEdits(design=ReelDesign(caption_text={2: "240"}))
    write_json(directory / "reel-edits.json", edits_ok)
    passing = evaluate_shot_continuity(directory, plan, edits_ok)
    assert passing.passed is True


@pytest.mark.asyncio
async def test_continuity_routes_and_antigravity_review_persistence(tmp_path: Path, monkeypatch):
    project_id = "proj-cont-api"
    project_dir = tmp_path / project_id
    plan, output = _seed_continuity_project(project_dir)

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "deploy_origin_secret", "origin-secret")
    monkeypatch.setattr(settings, "access_team_domain", "https://team.cloudflareaccess.com")
    monkeypatch.setattr(settings, "access_audience", "aud")

    async def fake_verify(assertion, issuer, audience):
        return actor_id(issuer, assertion) if assertion in {"owner", "viewer"} else None

    monkeypatch.setattr(dashboard, "verify", fake_verify)
    store = project_access(tmp_path / ".studio-state" / "projects.sqlite3")
    store.register(project_id, "studio", actor_id(settings.access_team_domain, "owner"))
    store.set_grant(project_id, actor_id(settings.access_team_domain, "viewer"), "viewer")

    manager.jobs.clear()
    manager.jobs[project_id] = StudioJob(
        id=project_id,
        source_url="inline://brief",
        style=plan.style,
        voice=plan.voice,
        directory=project_dir,
        events=EventBus(project_id),
        status=ProjectStatus.COMPLETE,
        output=output,
    )

    from app.studio import continuity as continuity_mod

    async def fake_sheet(directory_arg: Path, html: str, review_times: list[float]) -> Path:
        out = directory_arg / "audit" / "continuity-sheet.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"PNG")
        return out

    async def fake_director(settings_arg, sheet_path: Path, plan_arg: ShotPlan, report_arg: ContinuityReport) -> tuple[str, list[dict]]:
        return (
            "Match cut stride aligns well with 240 Hz overlay intact.",
            [{"code": "director_note", "severity": "info", "shot_ids": ["shot-1", "shot-2"], "message": "Smooth flow across cut 1.", "suggestion": ""}],
        )

    monkeypatch.setattr(continuity_mod, "_capture_continuity_sheet", fake_sheet)
    monkeypatch.setattr(continuity_mod, "_ask_antigravity_continuity", fake_director)

    owner_headers = {"X-Reel-Origin-Secret": "origin-secret", "X-Reel-Dashboard-Assertion": "owner"}
    viewer_headers = {"X-Reel-Origin-Secret": "origin-secret", "X-Reel-Dashboard-Assertion": "viewer"}

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            viewer_get = await client.get(f"/api/studio/projects/{project_id}/continuity", headers=viewer_headers)
            assert viewer_get.status_code == 404
            initial = await client.get(f"/api/studio/projects/{project_id}/continuity", headers=owner_headers)
            assert initial.json()["passed"] is True

            viewer_post = await client.post(f"/api/studio/projects/{project_id}/continuity/review", headers=viewer_headers)
            assert viewer_post.status_code == 404

            owner_post = await client.post(f"/api/studio/projects/{project_id}/continuity/review", headers=owner_headers)
            assert owner_post.status_code == 200
            reviewed = owner_post.json()
            assert "240 Hz overlay intact" in reviewed["director_review"]

            reloaded = await client.get(f"/api/studio/projects/{project_id}/continuity", headers=owner_headers)
            assert "240 Hz overlay intact" in reloaded.json()["director_review"]
    finally:
        manager.jobs.clear()
