import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.studio import export_queue
from app.studio.export_queue import ExportQueue
from app.studio.html_reel import ReelDesign, ReelExports, write_json
from app.studio.providers import mock_storyboard


def test_expired_export_is_reclaimed_and_only_current_worker_can_publish(tmp_path, monkeypatch):
    now = 100
    monkeypatch.setattr(export_queue.time, "time", lambda: now)
    first = ExportQueue(tmp_path / "exports.sqlite3")
    assert not first.worker_ready()
    first.heartbeat()
    assert first.worker_ready()
    first.enqueue("project", "revision", "original")
    assert first.claim("project", "revision", "stopped") == ("original", 100, None)
    first.enqueue("project", "revision", "different")
    assert first.pending() == []
    now += export_queue.LEASE_SECONDS + 1
    second = ExportQueue(first.path)
    assert not second.worker_ready()
    assert second.pending() == [("project", "revision")]
    assert second.claim("project", "revision", "replacement") == ("original", 100, "stopped")
    draft = tmp_path / "temp.mp4"
    draft.write_bytes(b"validated output")
    target = tmp_path / "output.mp4"
    assert not first.renew("project", "revision", "stopped")
    assert not first.finish("project", "revision", "stopped", "complete", draft=draft, destination=target)
    assert not target.exists()
    assert second.finish("project", "revision", "replacement", "complete", draft=draft, destination=target)
    assert target.read_bytes() == b"validated output"
    assert first.status("project", "revision") == ("complete", None)


@pytest.mark.asyncio
async def test_external_worker_renders_pinned_inputs_after_api_object_is_gone(tmp_path, monkeypatch):
    directory = tmp_path / "project"
    voice = directory / "audio/narration.wav"
    voice.parent.mkdir(parents=True)
    voice.write_bytes(b"old voice")
    motion = directory / "motion.txt"
    motion.write_text("<html><head></head><body>old motion</body></html>", encoding="utf-8")
    write_json(directory / "storyboard.json", mock_storyboard("launch", "Fenrir"))
    (directory / "audio/durations.json").write_text("[1,1,1,1,1,1]")

    async def encode(html, _directory, _board, command):
        assert "old motion" in html
        assert Path(command[command.index("-i", command.index("-i") + 1) + 1]).read_bytes() == b"old voice"
        Path(command[-1]).write_bytes(b"old render")

    monkeypatch.setattr("app.studio.html_reel.stream_motion_to_ffmpeg", encode)
    monkeypatch.setattr("app.studio.html_reel.verify_studio_video", lambda _path: SimpleNamespace(valid=True))
    revision = ReelExports(inline=False).start(directory, ReelDesign(music="none"))["revision"]
    motion.write_text("new motion", encoding="utf-8")
    voice.write_bytes(b"new voice")
    worker = ReelExports(inline=False)
    task = asyncio.create_task(worker.run_pending(tmp_path))
    try:
        async with asyncio.timeout(5):
            while worker.status(directory, revision)["status"] == "rendering":
                await asyncio.sleep(0.02)
        assert worker.status(directory, revision)["status"] == "complete"
        assert worker.path(directory, revision).read_bytes() == b"old render"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
