import asyncio

import pytest

from app.config import Settings
from app.studio.generation_queue import GenerationQueue
from app.studio.jobs import StudioJobManager


def test_expired_lease_can_be_recovered_and_old_worker_cannot_finish(tmp_path, monkeypatch):
    now = 1000.0
    monkeypatch.setattr("app.studio.generation_queue.time.time", lambda: now)
    path = tmp_path / "queue.sqlite3"
    first = GenerationQueue(path)
    assert first.enqueue("example")
    assert first.claim("example", "old") == 0
    restarted = GenerationQueue(path)
    assert restarted.claim("example", "next") is None
    now += 50
    assert restarted.recoverable() == ["example"]
    assert restarted.claim("example", "next") == 50
    first.finish("example", "old", "complete")
    assert restarted.extend("example", "next")
    restarted.finish("example", "next", "complete")
    assert not first.enqueue("example")


@pytest.mark.asyncio
async def test_cancel_resume_and_reload_preserve_event_sequence(tmp_path, monkeypatch):
    first_phase = asyncio.Event()
    executions = 0

    async def produce(_settings, _directory, _brief, emit, *_args, **_kwargs):
        nonlocal executions
        executions += 1
        await emit("scriptwriter", "Running test generation.", 20)
        if executions == 1:
            first_phase.set()
            await asyncio.Event().wait()
        raise RuntimeError("Test stop after resume.")

    monkeypatch.setattr("app.studio.directed_reel.make_film", produce)
    settings = Settings(_env_file=None, data_dir=tmp_path, studio_ai_provider="antigravity")
    manager = StudioJobManager(settings)
    snapshot = await manager.create_input("Follow the bike chain.", "deep_dive", "Fenrir", [])
    await asyncio.wait_for(first_phase.wait(), 2)
    stopped = await manager.cancel(snapshot.id)
    assert stopped.status == "cancelled" and stopped.can_resume
    assert stopped.events[-1].status == "cancelled"

    restored = StudioJobManager(settings)
    interrupted = restored.get(snapshot.id).snapshot()
    assert interrupted.events[-1].id == stopped.events[-1].id
    restored.resume(snapshot.id)
    job = restored.get(snapshot.id)
    await job.task
    assert job.status == "failed"
    assert executions == 2
    assert [event.id for event in job.events.events] == list(range(1, len(job.events.events) + 1))
