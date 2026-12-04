import wave
from pathlib import Path

import httpx
import pytest

from app.events import EventBus
from app.main import app, dashboard, project_access, settings
from app.project_access import actor_id
from app.schemas import ProjectStatus
from app.studio.api import manager
from app.studio.html_reel import ReelEdits, read_edits, write_json
from app.studio.jobs import StudioJob
from app.studio.directed_reel import compose_film_html
from app.studio.providers import fallback_visuals
from app.studio.reel_timeline import RATE
from app.studio.schemas import ResolvedShotEvent, SourceCitation, StoryScene, StudioOutput, VerifiedClaim
from app.studio.shot_plan import CameraTreatment, ShotContinuityRule, ShotPlan, ShotSpec, ShotTake, save_shot_plan, set_shot_event_frame
from app.studio.voice_auditions import (
    apply_pronunciation_and_pauses,
    approve_voice_line_take,
    audition_voice_line,
    load_voice_auditions,
)


def _seed_voice_project(directory: Path) -> tuple[ShotPlan, StudioOutput]:
    directory.mkdir(parents=True, exist_ok=True)
    scenes = [
        StoryScene(
            id="shot-1",
            headline="Optical shutter",
            narration="Sensors track 240 Hz reliably.",
            visual_prompt="Optical",
            start=0.0,
            end=3.0,
            visual_type="generated_art",
            source_refs=[0],
            claims=[VerifiedClaim(id="c1", placement="narration", text="240 Hz", status="supported", reason="Matches spec.")],
        ),
        StoryScene(
            id="shot-2",
            headline="Fast lock",
            narration="Latency stays 14 ms.",
            visual_prompt="Lock",
            start=3.0,
            end=6.0,
            visual_type="generated_art",
            source_refs=[0],
            claims=[VerifiedClaim(id="c2", placement="narration", text="14 ms", status="supported", reason="Matches spec.")],
        ),
        StoryScene(
            id="shot-3",
            headline="Payoff",
            narration="Ready on day one.",
            visual_prompt="Payoff",
            start=6.0,
            end=9.0,
            visual_type="generated_art",
            source_refs=[0],
        ),
    ]
    sources = [SourceCitation(title="Spec", url="https://example.com", claim="240 Hz tracking and 14 ms latency.")]
    bodies = ["ctx.fillStyle = P.bg; ctx.fillRect(0, 0, W, H);" for _ in range(3)]
    plan = ShotPlan(
        title="Voice Study",
        style="launch",
        palette={"bg": "#0b1120", "surface": "#131c31", "ink": "#f8fafc", "muted": "#94a3b8", "accent": "#38bdf8"},
        sources=sources,
        claim_verification="verified",
        shots=[
            ShotSpec(
                shot_id=scene.id,
                purpose=["opening_reveal", "demonstration", "payoff"][i],
                duration_frames=90,
                headline=scene.headline,
                narration=scene.narration,
                source_refs=[0],
                claims=scene.claims,
                approved_take_id=f"take-{i + 1}-1",
                continuity=ShotContinuityRule(subject_track="sensor"),
                takes=[ShotTake(
                    take_id=f"take-{i + 1}-1",
                    source="initial",
                    status="approved",
                    duration_frames=90,
                    treatment=CameraTreatment(),
                    motion_body=bodies[i],
                )],
            )
            for i, scene in enumerate(scenes)
        ],
    )
    html = compose_film_html(plan, {"palette": plan.palette}, bodies)
    (directory / "motion.txt").write_text(html, encoding="utf-8")
    assets = fallback_visuals(plan, None, directory)
    (directory / "audio").mkdir(parents=True, exist_ok=True)
    # Seed distinct segment files and composite narration.wav (3s * 3 = 9s at 24kHz)
    segment_frames = 3 * RATE
    full_pcm = bytearray()
    for idx in range(3):
        seg = directory / "audio" / f"scene-{idx}.wav"
        data = bytes([10 + idx * 5, 0] * segment_frames)
        with wave.open(str(seg), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(RATE)
            wav.writeframes(data)
        full_pcm.extend(data)
    with wave.open(str(directory / "audio" / "narration.wav"), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(bytes(full_pcm))
    (directory / "audio" / "durations.json").write_text("[2.1, 1.9, 1.8]", encoding="utf-8")
    write_json(directory / "reel-edits.json", ReelEdits())
    output = StudioOutput(
        title="Voice Study",
        trailer_url="",
        thumbnail_url=assets[-1].url,
        preview_url="",
        duration=9.0,
        bpm=128,
        scenes=scenes,
        sources=sources,
        script="Voice Study",
        assets=assets,
    )
    write_json(directory / "studio-output.json", output)
    save_shot_plan(directory, plan)
    return plan, output


def test_silent_shot_can_open_and_retime_its_effect_cue(tmp_path: Path):
    plan, _ = _seed_voice_project(tmp_path)
    shot = plan.shots[1]
    shot.narration = ""
    shot.events = [ResolvedShotEvent(id="impact", frame=6, estimated=True, effect="pop")]
    save_shot_plan(tmp_path, plan)

    voice = load_voice_auditions(tmp_path).lines[1].takes[0]
    assert voice.text == "" and voice.label == "Intentional silence"
    updated, edits = set_shot_event_frame(tmp_path, shot.shot_id, "impact", 21, revision=0)
    cue, = updated.shots[1].events
    assert cue.frame == 21 and not cue.estimated
    assert cue.effect == "pop" and updated.total_frames == plan.total_frames
    assert edits.revision == 1
    with pytest.raises(ValueError, match="Reload the latest reel"):
        set_shot_event_frame(tmp_path, shot.shot_id, "impact", 20, revision=0)


def test_pronunciation_pause_and_local_piper_voice_audition(tmp_path: Path):
    spoken = apply_pronunciation_and_pauses(
        "Sensors track 240 Hz across the rig.",
        {"Hz": "hertz"},
        pause_ms=350,
    )
    assert "hertz" in spoken and "240" in spoken
    assert "..." in spoken or "," in spoken

    directory = tmp_path / "proj-piper-audition"
    plan, _ = _seed_voice_project(directory)

    # Audition shot-1 using real local Piper model (or verifies local Piper ONNX generates real WAV speech)
    manifest, take = audition_voice_line(
        directory,
        "shot-1",
        text="Sensors track 240 Hz cleanly.",
        pronunciation={"Hz": "hertz"},
        pause_ms=250,
        emphasis="measured",
        label="Measured hertz",
    )
    assert take.status == "draft"
    assert take.duration_seconds > 0.3
    wav_path = directory / take.relative_path
    assert wav_path.is_file()
    with wave.open(str(wav_path), "rb") as wav:
        assert wav.getnframes() > 0

    # Factual guard rejects dropping verified metric "240" from verified shot-1
    with pytest.raises(ValueError, match="240"):
        audition_voice_line(directory, "shot-1", text="Sensors track very cleanly.")

    # Approving candidate take updates shot-1 without altering shot-2 or shot-3 segments
    before_shot2 = (directory / "audio" / "scene-1.wav").read_bytes()
    edits = read_edits(directory)
    updated_plan, updated_manifest, updated_edits = approve_voice_line_take(
        directory, "shot-1", take.take_id, revision=edits.revision,
    )
    assert updated_plan.shots[0].narration == "Sensors track 240 Hz cleanly."
    assert (directory / "audio" / "scene-1.wav").read_bytes() == before_shot2
    assert (directory / "audio" / "scene-0.wav").read_bytes() == wav_path.read_bytes()
    assert load_voice_auditions(directory).lines[0].approved_take_id == take.take_id


@pytest.mark.asyncio
async def test_voice_audition_http_routes_and_access_control(tmp_path: Path, monkeypatch):
    project_id = "proj-voice-api"
    project_dir = tmp_path / project_id
    plan, output = _seed_voice_project(project_dir)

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

    owner_headers = {"X-Reel-Origin-Secret": "origin-secret", "X-Reel-Dashboard-Assertion": "owner"}
    viewer_headers = {"X-Reel-Origin-Secret": "origin-secret", "X-Reel-Dashboard-Assertion": "viewer"}

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            res = await client.post(
                f"/api/studio/projects/{project_id}/voice/lines/shot-2/audition",
                json={"text": "Latency stays 14 ms.", "pronunciation": {"ms": "milliseconds"}, "pause_ms": 200, "emphasis": "energized"},
                headers=owner_headers,
            )
            assert res.status_code == 200
            manifest = res.json()
            take_id = manifest["lines"][1]["takes"][-1]["take_id"]

            audio_res = await client.get(
                f"/api/studio/projects/{project_id}/voice/lines/shot-2/takes/{take_id}/audio",
                headers=owner_headers,
            )
            assert audio_res.status_code == 200
            assert audio_res.headers["content-type"].startswith("audio/wav")

            denied = await client.post(
                f"/api/studio/projects/{project_id}/voice/lines/shot-2/audition",
                json={"text": "Denied"},
                headers=viewer_headers,
            )
            assert denied.status_code == 404
            for private in ("assets", "continuity", "voice", f"voice/lines/shot-2/takes/{take_id}/audio"):
                assert (await client.get(f"/api/studio/projects/{project_id}/{private}", headers=viewer_headers)).status_code == 404
            viewer_edit = (await client.get(f"/api/studio/projects/{project_id}/edit", headers=viewer_headers)).json()
            assert viewer_edit["asset_library"] is None and viewer_edit["continuity"] is None
            assert all(take["take_id"] != take_id for line in viewer_edit["voice_auditions"]["lines"] for take in line["takes"])

            snap = (await client.get(f"/api/studio/projects/{project_id}/edit", headers=owner_headers)).json()
            app_res = await client.post(
                f"/api/studio/projects/{project_id}/voice/lines/shot-2/takes/{take_id}/approve?revision={snap['revision']}",
                headers=owner_headers,
            )
            assert app_res.status_code == 200
            assert app_res.json()["voice_auditions"]["lines"][1]["approved_take_id"] == take_id
    finally:
        manager.jobs.clear()
