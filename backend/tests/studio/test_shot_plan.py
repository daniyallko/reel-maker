from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from playwright.async_api import async_playwright

from app.main import app, dashboard, project_access, settings
from app.project_access import actor_id
from app.schemas import ProjectStatus
from app.studio.api import exports, manager
from app.studio.html_reel import (
    ReelDesign,
    ReelExports,
    editor_payload,
    frame_document,
    load_motion,
    mapped_motion,
    prepare_reel,
    read_edits,
    standalone_motion_document,
    write_json,
)
from app.studio.jobs import StudioJob
from app.studio.directed_reel import compose_film_html
from app.studio.motion import sanitize_motion_html
from app.studio.providers import fallback_visuals, mock_storyboard
from app.studio.schemas import SourceCitation, Storyboard, StoryScene, StudioAsset, StudioAudio, StudioOutput
from app.studio.shot_plan import (
    CameraKeyframe,
    CameraTreatment,
    ShotAssetRef,
    ShotContinuityRule,
    ShotPlan,
    ShotSpec,
    ShotTake,
    approve_shot_take,
    compile_shot_plan_html,
    create_shot_take,
    load_shot_plan,
    restore_shot_take,
    save_shot_plan,
    set_shot_lock,
)
from app.studio.urls import configure_offline_page, localize_motion_html


def _three_shot_fixture(tmp_path: Path):
    directory = tmp_path / "three-shot-demo"
    (directory / "audio").mkdir(parents=True)
    (directory / "visuals").mkdir(parents=True)
    (directory / "audio" / "narration.wav").write_bytes(_silence_wav(9.0))
    cover = directory / "visuals" / "cover.png"
    cover.write_bytes(b"png")

    shots = [
        ShotSpec(
            shot_id="shot-1",
            purpose="opening_reveal",
            duration_frames=90,
            headline="OPENING REVEAL",
            narration="Watch the chain engage.",
            visual_prompt="Close view of sprocket and chain.",
            asset_refs=[ShotAssetRef(asset_id="asset-sprocket", version="v1", role="primary", label="Sprocket diagram")],
            approved_take_id="take-1a",
            takes=[
                ShotTake(
                    take_id="take-1a",
                    created_at=100.0,
                    source="initial",
                    status="approved",
                    label="Original reveal",
                    duration_frames=90,
                    treatment=CameraTreatment(),
                    motion_body="ctx.fillStyle = P.accent; ctx.fillRect(140 + localT * 20, 620, 180, 140);",
                )
            ],
        ),
        ShotSpec(
            shot_id="shot-2",
            purpose="demonstration",
            duration_frames=90,
            headline="THE MECHANISM",
            narration="Teeth lift the link forward.",
            visual_prompt="Side cutaway of gear transfer.",
            asset_refs=[ShotAssetRef(asset_id="asset-gear", version="v1", role="subject", label="Gear asset")],
            approved_take_id="take-2a",
            takes=[
                ShotTake(
                    take_id="take-2a",
                    created_at=100.0,
                    source="initial",
                    status="approved",
                    label="Wide mechanism",
                    duration_frames=90,
                    treatment=CameraTreatment(),
                    motion_body="ctx.fillStyle = P.ink; ctx.fillRect(380, 720, 220, 160);",
                )
            ],
        ),
        ShotSpec(
            shot_id="shot-3",
            purpose="payoff",
            duration_frames=90,
            headline="CLEAN TRANSFER",
            narration="Torque holds across the climb.",
            visual_prompt="Full wheel spinning cleanly.",
            asset_refs=[ShotAssetRef(asset_id="asset-wheel", version="v1", role="primary", label="Wheel payoff")],
            approved_take_id="take-3a",
            takes=[
                ShotTake(
                    take_id="take-3a",
                    created_at=100.0,
                    source="initial",
                    status="approved",
                    label="Payoff framing",
                    duration_frames=90,
                    treatment=CameraTreatment(),
                    motion_body="ctx.fillStyle = P.accent; ctx.beginPath(); ctx.arc(540, 820, 120, 0, Math.PI * 2); ctx.fill();",
                )
            ],
        ),
    ]
    plan = ShotPlan(
        title="Three-Shot Drivetrain Study",
        style="deep_dive",
        voice="Fenrir",
        directed_motion=True,
        sources=[SourceCitation(url="inline://brief", title="Brief", claim="Sprocket engagement")],
        shots=shots,
    )
    save_shot_plan(directory, plan)
    html = sanitize_motion_html(compile_shot_plan_html(directory, plan))
    (directory / "motion.txt").write_text(html, encoding="utf-8")
    (directory / "audio" / "durations.json").write_text("[3.0, 3.0, 3.0]", encoding="utf-8")
    (directory / "audio" / "cues.json").write_text(
        '[{"start": 0.0, "end": 2.8, "text": "Watch the chain engage.", "estimated": false}, '
        '{"start": 3.0, "end": 5.8, "text": "Teeth lift the link forward.", "estimated": false}, '
        '{"start": 6.0, "end": 8.8, "text": "Torque holds across the climb.", "estimated": false}]',
        encoding="utf-8",
    )
    return directory, plan


def _silence_wav(seconds: float) -> bytes:
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(b"\x00\x00" * 2 * int(seconds * 24000))
    return buf.getvalue()


def test_shot_plan_preserves_legacy_motion_txt_compatibility(tmp_path: Path):
    board = mock_storyboard("launch", "Fenrir")
    assets = fallback_visuals(board, None, tmp_path)
    from app.studio.motion import fallback_motion_html

    html = fallback_motion_html(board, assets)
    (tmp_path / "audio").mkdir(parents=True)
    (tmp_path / "audio" / "narration.wav").write_bytes(_silence_wav(board.duration))
    audio = StudioAudio(
        voice_path=tmp_path / "audio" / "narration.wav",
        music_path=tmp_path / "audio" / "music.wav",
        captions_path=tmp_path / "audio" / "captions.ass",
        preview_url="/media/legacy/audio/narration.wav",
        durations=[2.0, 6.0, 8.0, 4.0],
    )
    prepare_reel(html, board, assets, audio, tmp_path, "draft")
    (tmp_path / "shot-plan.json").unlink()
    assert not (tmp_path / "shot-plan.json").exists()

    derived = load_shot_plan(tmp_path)
    assert derived.version == 1
    assert len(derived.shots) == len(board.scenes)
    assert derived.total_frames == 960
    assert [s.shot_id for s in derived.shots] == [scene.id for scene in board.scenes]
    assert all(shot.approved_take_id == shot.takes[0].take_id for shot in derived.shots)
    payload = editor_payload(tmp_path, derived, read_edits(tmp_path))
    assert payload["total_frames"] == 960
    assert len(payload["shot_plan"]["shots"]) == len(board.scenes)

    # Editing a legacy DOM motion.txt shot persists shot-plan.json and updates compiled HTML without losing other shots.
    updated_plan, candidate, edits = create_shot_take(
        tmp_path,
        board.scenes[1].id,
        revision=0,
        treatment=CameraTreatment(
            opening=CameraKeyframe(focus_x=0.4, focus_y=0.4, zoom=1.0, pan_x=-0.05, pan_y=0.0),
            ending=CameraKeyframe(focus_x=0.6, focus_y=0.55, zoom=1.3, pan_x=0.08, pan_y=-0.03),
            easing="ease_in_out",
        ),
        label="Legacy DOM framing lift",
        approve=True,
    )
    assert (tmp_path / "shot-plan.json").is_file()
    assert updated_plan.shots[1].approved_take_id == candidate.take_id
    assert updated_plan.shots[0].approved_take_id == derived.shots[0].approved_take_id
    assert "data-shot-camera-bridge" in load_motion(tmp_path)
    assert edits.revision == 1


def test_take_lifecycle_isolates_adjacent_shots_and_enforces_lock(tmp_path: Path):
    directory, plan = _three_shot_fixture(tmp_path)
    original_shot1_take = plan.shots[0].approved_take_id
    original_shot3_take = plan.shots[2].approved_take_id

    treatment_b = CameraTreatment(
        opening=CameraKeyframe(focus_x=0.35, focus_y=0.45, zoom=1.0, pan_x=-0.08, pan_y=0.0),
        ending=CameraKeyframe(focus_x=0.55, focus_y=0.52, zoom=1.35, pan_x=0.10, pan_y=-0.04),
        easing="ease_in_out",
    )
    updated_plan, candidate, edits = create_shot_take(
        directory,
        "shot-2",
        revision=0,
        treatment=treatment_b,
        duration_frames=105,
        label="Closer pan & push",
    )
    assert candidate.status == "draft"
    assert updated_plan.shots[1].approved_take_id == "take-2a"
    assert len(updated_plan.shots[1].takes) == 2
    assert edits.revision == 1

    approved_plan, edits = approve_shot_take(directory, "shot-2", candidate.take_id, revision=edits.revision)
    assert approved_plan.shots[1].approved_take_id == candidate.take_id
    assert approved_plan.shots[1].duration_frames == 105
    assert approved_plan.total_frames == 285
    assert approved_plan.shots[0].approved_take_id == original_shot1_take
    assert approved_plan.shots[2].approved_take_id == original_shot3_take
    assert edits.motion_revision is not None

    # Locking shot-2 prevents modifying or restoring it.
    locked_plan, edits = set_shot_lock(directory, "shot-2", True, revision=edits.revision)
    assert locked_plan.shots[1].locked is True
    with pytest.raises(PermissionError, match="Unlock"):
        restore_shot_take(directory, "shot-2", revision=edits.revision)

    unlocked_plan, edits = set_shot_lock(directory, "shot-2", False, revision=edits.revision)
    assert unlocked_plan.shots[1].locked is False
    restored_plan, edits = restore_shot_take(directory, "shot-2", revision=edits.revision)
    assert restored_plan.shots[1].approved_take_id == "take-2a"
    assert restored_plan.shots[1].duration_frames == 90
    assert restored_plan.shots[0].approved_take_id == original_shot1_take
    assert restored_plan.shots[2].approved_take_id == original_shot3_take


@pytest.mark.asyncio
async def test_keyframed_camera_treatment_renders_distinct_opening_and_ending_frames(tmp_path: Path):
    directory, plan = _three_shot_fixture(tmp_path)
    treatment = CameraTreatment(
        opening=CameraKeyframe(focus_x=0.35, focus_y=0.45, zoom=1.0, pan_x=-0.12, pan_y=0.05),
        ending=CameraKeyframe(focus_x=0.55, focus_y=0.55, zoom=1.55, pan_x=0.12, pan_y=-0.06),
        easing="linear",
    )
    _, candidate, edits = create_shot_take(directory, "shot-2", revision=0, treatment=treatment, label="Keyframed zoom/pan")
    approved_plan, edits = approve_shot_take(directory, "shot-2", candidate.take_id, revision=edits.revision)
    html = load_motion(directory)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page(viewport={"width": 1080, "height": 1920})
        server = await configure_offline_page(page, directory)
        try:
            await page.set_content(localize_motion_html(html, directory, server.base_url), wait_until="load")
            await page.evaluate("window.seekTo(3.0)")
            opening_bytes = await page.screenshot()
            await page.evaluate("window.seekTo(4.5)")
            mid_bytes = await page.screenshot()
            await page.evaluate("window.seekTo(5.9)")
            ending_bytes = await page.screenshot()
            assert opening_bytes != mid_bytes
            assert mid_bytes != ending_bytes
            assert approved_plan.shots[1].approved_take_id == candidate.take_id
        finally:
            server.close()
            await browser.close()


@pytest.mark.asyncio
async def test_three_shot_api_workflow_previews_parity_and_export(tmp_path: Path, monkeypatch):
    from app.events import EventBus

    directory, plan = _three_shot_fixture(tmp_path)
    project_id = "three-shot-demo"
    output = StudioOutput(
        html_url=f"/project/play/?id={project_id}",
        trailer_url="",
        thumbnail_url=f"/media/{project_id}/visuals/cover.png",
        preview_url=f"/media/{project_id}/audio/narration.wav",
        title=plan.title,
        duration=plan.duration,
        bpm=plan.bpm,
        scenes=plan.to_scenes(),
        sources=plan.sources,
        script="\n\n".join(f"{s.headline}\n{s.narration}" for s in plan.shots),
        style=plan.style,
        voice=plan.voice,
        quality_mode="draft",
        production_provider="Antigravity CLI",
    )
    write_json(directory / "output" / "studio-output.json", output)

    ai_calls = []
    monkeypatch.setattr(
        "app.studio.antigravity.AntigravityProvider.generate",
        lambda *args, **kwargs: ai_calls.append((args, kwargs)),
    )

    original_dir = manager.settings.data_dir
    manager.settings.data_dir = tmp_path
    manager.jobs.clear()
    manager.jobs[project_id] = StudioJob(
        id=project_id,
        source_url="inline://brief",
        style=plan.style,
        voice=plan.voice,
        directory=directory,
        events=EventBus(project_id),
        status=ProjectStatus.COMPLETE,
        output=output,
    )
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            initial = await client.get(f"/api/studio/projects/{project_id}/edit")
            assert initial.status_code == 200
            init_data = initial.json()
            assert len(init_data["shot_plan"]["shots"]) == 3
            assert init_data["total_frames"] == 270
            shot1_take = init_data["shot_plan"]["shots"][0]["approved_take_id"]
            shot3_take = init_data["shot_plan"]["shots"][2]["approved_take_id"]

            # Create a second candidate take on shot-2 without changing the approved take yet.
            resp = await client.post(
                f"/api/studio/projects/{project_id}/shots/shot-2/takes?revision={init_data['revision']}",
                json={
                    "label": "Tight push-in",
                    "duration_frames": 105,
                    "treatment": {
                        "opening": {"focus_x": 0.4, "focus_y": 0.45, "zoom": 1.0, "pan_x": -0.05, "pan_y": 0.0},
                        "ending": {"focus_x": 0.52, "focus_y": 0.5, "zoom": 1.45, "pan_x": 0.08, "pan_y": -0.04},
                        "easing": "ease_in_out",
                        "accent_lift": 0.1,
                    },
                },
            )
            assert resp.status_code == 200
            after_draft = resp.json()
            shot2 = after_draft["shot_plan"]["shots"][1]
            assert len(shot2["takes"]) == 2
            assert shot2["approved_take_id"] == "take-2a"
            take2_id = shot2["takes"][1]["take_id"]

            # Compare opening & ending previews of both takes (zero AI calls).
            p1_open = await client.get(f"/api/studio/projects/{project_id}/shots/shot-2/takes/take-2a/preview/opening")
            p2_open = await client.get(f"/api/studio/projects/{project_id}/shots/shot-2/takes/{take2_id}/preview/opening")
            p2_end = await client.get(f"/api/studio/projects/{project_id}/shots/shot-2/takes/{take2_id}/preview/ending")
            assert p1_open.status_code == 200 and p2_open.status_code == 200 and p2_end.status_code == 200
            assert p1_open.content != p2_end.content
            assert p2_open.content != p2_end.content

            # Approve take 2 on shot-2.
            approved_resp = await client.post(
                f"/api/studio/projects/{project_id}/shots/shot-2/takes/{take2_id}/approve?revision={after_draft['revision']}"
            )
            assert approved_resp.status_code == 200
            approved = approved_resp.json()
            assert approved["shot_plan"]["shots"][1]["approved_take_id"] == take2_id
            assert approved["shot_plan"]["shots"][0]["approved_take_id"] == shot1_take
            assert approved["shot_plan"]["shots"][2]["approved_take_id"] == shot3_take
            assert approved["total_frames"] == 285
            assert [c["offset"] for c in approved["clips"]] == [0, 90, 195]

            # Reload editor and verify persistence + cut/caption parity with standalone document.
            reloaded = (await client.get(f"/api/studio/projects/{project_id}/edit")).json()
            assert reloaded["shot_plan"]["shots"][1]["approved_take_id"] == take2_id
            assert reloaded["shot_plan"]["shots"][0]["approved_take_id"] == shot1_take
            assert reloaded["shot_plan"]["shots"][2]["approved_take_id"] == shot3_take

            standalone_html = standalone_motion_document(directory, ReelDesign.model_validate(reloaded["design"]))
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch()
                page = await browser.new_page(viewport={"width": 1080, "height": 1920})
                server = await configure_offline_page(page, directory)
                try:
                    await page.set_content(localize_motion_html(standalone_html, directory, server.base_url), wait_until="load")
                    for check_frame in (0, 90, 195):
                        await page.evaluate("t => window.seekTo(t)", check_frame / 30)
                        cap = await page.locator("#reel-caption-layer").inner_text()
                        edit_time = check_frame / 30
                        expected_cap = next(
                            (c["text"] for c in reloaded["captions"] if c["start"] <= edit_time < c["end"]),
                            "",
                        )
                        assert cap.strip() == expected_cap
                finally:
                    server.close()
                    await browser.close()

            # Verify explicit export pins the approved motion_revision & shot_plan.
            captured_export = {}

            async def fake_stream(html_doc, _dir, board_obj, command):
                captured_export["html"] = html_doc
                captured_export["duration"] = board_obj.duration
                Path(command[-1]).write_bytes(b"mp4-fixture")

            monkeypatch.setattr("app.studio.html_reel.stream_motion_to_ffmpeg", fake_stream)
            monkeypatch.setattr("app.studio.html_reel.verify_studio_video", lambda *_a, **_kw: SimpleNamespace(valid=True))
            exp = await client.post(
                f"/api/studio/projects/{project_id}/exports?revision={reloaded['revision']}",
                json=reloaded["design"],
            )
            assert exp.status_code == 202
            rev = exp.json()["revision"]
            if (str(directory), rev) in exports.tasks:
                await exports.tasks[(str(directory), rev)]
            status = (await client.get(f"/api/studio/projects/{project_id}/exports/{rev}")).json()
            assert status["status"] == "complete"
            assert captured_export["duration"] == pytest.approx(285 / 30)
            assert "1.45" in captured_export["html"]
            assert ai_calls == []
    finally:
        manager.settings.data_dir = original_dir
        manager.jobs.clear()


@pytest.mark.asyncio
async def test_viewer_cannot_access_shot_mutations_or_draft_takes(tmp_path: Path, monkeypatch):
    from app.events import EventBus

    directory, plan = _three_shot_fixture(tmp_path)
    project_id = "access-shot"
    output = StudioOutput(
        html_url=f"/project/play/?id={project_id}",
        trailer_url="",
        thumbnail_url=f"/media/{project_id}/visuals/cover.png",
        preview_url=f"/media/{project_id}/audio/narration.wav",
        title=plan.title,
        duration=plan.duration,
        bpm=plan.bpm,
        scenes=plan.to_scenes(),
        sources=plan.sources,
        script="Script",
        style=plan.style,
        voice=plan.voice,
    )
    write_json(directory / "output" / "studio-output.json", output)
    create_shot_take(
        directory,
        "shot-2",
        revision=0,
        treatment=CameraTreatment(ending=CameraKeyframe(zoom=1.4)),
        label="Draft only",
    )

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
        directory=directory,
        events=EventBus(project_id),
        status=ProjectStatus.COMPLETE,
        output=output,
    )
    try:
        headers_owner = {"X-Reel-Origin-Secret": "origin-secret", "X-Reel-Dashboard-Assertion": "owner"}
        headers_viewer = {"X-Reel-Origin-Secret": "origin-secret", "X-Reel-Dashboard-Assertion": "viewer"}
        import httpx

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            owner_edit = await client.get(f"/api/studio/projects/{project_id}/edit", headers=headers_owner)
            viewer_edit = await client.get(f"/api/studio/projects/{project_id}/edit", headers=headers_viewer)
            assert owner_edit.status_code == 200 and viewer_edit.status_code == 200
            assert len(owner_edit.json()["shot_plan"]["shots"][1]["takes"]) == 2
            assert len(viewer_edit.json()["shot_plan"]["shots"][1]["takes"]) == 1
            assert viewer_edit.json()["shot_plan"]["shots"][1]["takes"][0]["take_id"] == "take-2a"
            assert (await client.get(f"/api/studio/projects/{project_id}/shots", headers=headers_viewer)).status_code == 404
            assert (
                await client.post(
                    f"/api/studio/projects/{project_id}/shots/shot-2/lock?revision=1",
                    headers=headers_viewer,
                    json={"locked": True},
                )
            ).status_code == 404
    finally:
        manager.jobs.clear()


@pytest.mark.asyncio
async def test_antigravity_draft_take_respects_lock_and_keeps_approved_until_accepted(tmp_path: Path, monkeypatch):
    from app.events import EventBus
    from app.studio.scene_revisions import SceneRevisionPlan, SceneTreatment

    directory, plan = _three_shot_fixture(tmp_path)
    project_id = "agy-shot-draft"
    output = StudioOutput(
        html_url=f"/project/play/?id={project_id}",
        trailer_url="",
        thumbnail_url=f"/media/{project_id}/visuals/cover.png",
        preview_url=f"/media/{project_id}/audio/narration.wav",
        title=plan.title,
        duration=plan.duration,
        bpm=plan.bpm,
        scenes=plan.to_scenes(),
        sources=plan.sources,
        script="Script",
        style=plan.style,
        voice=plan.voice,
        production_provider="Antigravity CLI",
    )
    write_json(directory / "output" / "studio-output.json", output)

    async def fake_generate(_provider, prompt, pictures=(), *, stage, schema):
        assert "shot-2" in prompt
        return SceneRevisionPlan(
            treatment=SceneTreatment(
                opening=CameraKeyframe(focus_x=0.35, focus_y=0.4, zoom=1.02, pan_x=-0.04),
                ending=CameraKeyframe(focus_x=0.55, focus_y=0.52, zoom=1.35, pan_x=0.06),
                easing="ease_in_out",
            )
        ).model_dump_json()

    monkeypatch.setattr("app.studio.scene_revisions.AntigravityProvider.generate", fake_generate)

    original_dir = manager.settings.data_dir
    manager.settings.data_dir = tmp_path
    manager.jobs.clear()
    manager.jobs[project_id] = StudioJob(
        id=project_id,
        source_url="inline://brief",
        style=plan.style,
        voice=plan.voice,
        directory=directory,
        events=EventBus(project_id),
        status=ProjectStatus.COMPLETE,
        output=output,
    )
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                f"/api/studio/projects/{project_id}/shots/shot-2/draft?revision=0",
                json={"note": "Push into the gear teeth"},
            )
            assert resp.status_code == 200
            data = resp.json()
            shot2 = data["shot_plan"]["shots"][1]
            assert len(shot2["takes"]) == 2
            assert shot2["approved_take_id"] == "take-2a"
            assert shot2["takes"][1]["source"] == "antigravity"
            assert shot2["takes"][1]["treatment"]["ending"]["zoom"] == pytest.approx(1.35)

            locked = await client.post(
                f"/api/studio/projects/{project_id}/shots/shot-2/lock?revision={data['revision']}",
                json={"locked": True},
            )
            assert locked.status_code == 200
            blocked = await client.post(
                f"/api/studio/projects/{project_id}/shots/shot-2/draft?revision={locked.json()['revision']}",
                json={"note": "Another try"},
            )
            assert blocked.status_code == 409
    finally:
        manager.settings.data_dir = original_dir
        manager.jobs.clear()
