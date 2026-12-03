import os
import time

import pytest
from fastapi.testclient import TestClient

from app.main import app, settings
from app.studio import cleanup
from app.studio.export_queue import ExportQueue
from app.studio.reel_stills import filmstrip


REVISION = "a" * 20
OWNER = "b" * 32


def store(root, relative, timestamp):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fixture")
    os.utime(path, (timestamp, timestamp))
    return path


def test_cleanup_enforces_age_and_preserves_saved_and_resumable_artifacts(tmp_path, monkeypatch):
    now = 2_000_000_000
    monkeypatch.setattr(cleanup.time, "time", lambda: now)
    cutoff = now - cleanup.RETENTION_SECONDS
    old = [store(tmp_path, name, cutoff) for name in (
        f"saved/timeline-stills/{REVISION}/0.webp",
        f"saved/audio/score-{REVISION}.wav",
        f"saved/audio/waveform-{REVISION}.json",
        "saved/frames/frame-000001.png",
        f".studio-state/saved/exports/{REVISION}-{OWNER}.part.mp4",
        f".studio-state/saved/shot-previews/{REVISION}-opening.webp",
        f".studio-state/saved/image-clips/push-v1-{'e' * 64}.mp4",
        "saved/assets/badge/.asset-upload-deadbeef/original.png",
    )]
    retained = [store(tmp_path, name, cutoff - 1) for name in (
        "saved/output/studio-output.json",
        "saved/output/trailer.mp4",
        f"saved/output/video-{REVISION}.mp4",
        "saved/audio/narration.wav",
        f"saved/audio/mix-{REVISION}.wav",
        "saved/audit/frame-00-0.000.png",
        "saved/uploads/01-evidence.txt",
        "saved/reel-edits.json",
        "unfinished/frames/frame-000001.png",
        "unfinished/output/studio-output.json",
        ".studio-state/unfinished.json",
        f".studio-state/saved/exports/inputs/{'c' * 64}.wav",
        ".studio-state/saved/scene-draft/candidate.html",
        "saved/assets/badge/v1/original.png",
        "saved/audio/lines/shot-1-voice-saved.wav",
    )]
    retained.append(store(tmp_path, f"saved/timeline-stills/{REVISION}/1.webp", cutoff + 1))

    preview = cleanup.cleanup_storage(tmp_path)
    assert (preview.files, preview.bytes, preview.failures) == (8, 56, 0)
    assert all(path.is_file() for path in old)
    assert cleanup.cleanup_storage(tmp_path, apply=True) == preview
    assert not any(path.exists() for path in old)
    assert all(path.is_file() for path in retained)
    assert cleanup.cleanup_storage(tmp_path, apply=True).files == 0


def test_cleanup_preserves_active_export_attempt_and_ignores_symlinks(tmp_path):
    root = tmp_path / "data"
    cutoff = time.time() - cleanup.RETENTION_SECONDS - 1
    queue = ExportQueue(root / ".studio-state/exports.sqlite3")
    queue.enqueue("saved", REVISION, "{}")
    assert queue.claim("saved", REVISION, OWNER)
    live = store(root, f".studio-state/saved/exports/{REVISION}-{OWNER}.part.ass", cutoff)
    abandoned = store(root, f".studio-state/saved/exports/{REVISION}-{'d' * 32}.part.mp4", cutoff)
    outside = store(tmp_path, f"other/audio/score-{REVISION}.wav", cutoff)
    (root / "linked-project").symlink_to(outside.parent.parent, target_is_directory=True)
    (root / "saved").mkdir()
    (root / "saved/audio").symlink_to(outside.parent, target_is_directory=True)
    linked_file = root / f"saved/timeline-stills/{REVISION}/0.webp"
    linked_file.parent.mkdir(parents=True)
    linked_file.symlink_to(outside)

    assert cleanup.cleanup_storage(root, apply=True).files == 1
    assert live.is_file() and outside.is_file() and linked_file.is_symlink()
    assert not abandoned.exists()
    queue.finish("saved", REVISION, OWNER, "failed")
    assert cleanup.cleanup_storage(root, apply=True).files == 1
    assert not live.exists()


def test_backend_lifespan_sweeps_newly_eligible_files(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "studio_cleanup_enabled", True)
    monkeypatch.setattr(cleanup, "SWEEP_SECONDS", 0.02)
    age = time.time() - cleanup.RETENTION_SECONDS - 1
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        path = store(tmp_path, f"saved/timeline-stills/{REVISION}/0.webp", time.time())
        assert path.is_file()
        os.utime(path, (age, age))
        deadline = time.monotonic() + 3
        while path.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not path.exists()


@pytest.mark.asyncio
async def test_expired_thumbnail_is_regenerated_through_filmstrip(tmp_path):
    project = tmp_path / "saved"
    motion = store(tmp_path, "saved/motion.txt", time.time())
    motion.write_text("<html><head></head><body><script>window.seekTo = () => {};</script></body></html>",
                      encoding="utf-8")
    stills = await filmstrip(project, "original", [0])
    preview = tmp_path / stills[0]["url"].removeprefix("/media/")
    assert preview.is_file()
    age = time.time() - cleanup.RETENTION_SECONDS - 1
    os.utime(preview, (age, age))
    assert cleanup.cleanup_storage(tmp_path, apply=True).files == 1
    assert not preview.exists()
    assert await filmstrip(project, "original", [0]) == stills
    assert preview.is_file()
