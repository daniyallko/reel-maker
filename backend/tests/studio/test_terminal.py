import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.studio import api, terminal


@pytest.mark.asyncio
async def test_terminal_replays_redacted_events_and_rechecks_editor_access(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "manager", SimpleNamespace(
        settings=SimpleNamespace(data_dir=tmp_path), get=lambda _: object(),
    ))
    allowed = True

    async def can_stream(request, project_id, pipeline, level):
        assert (project_id, pipeline, level) == ("project", "studio", "edit")
        return allowed

    async def connected():
        return False

    monkeypatch.setattr(api, "can_stream", can_stream)
    with terminal.terminal_context(tmp_path, "project", "attempt-1"):
        await terminal.terminal_event("plan", "command", "agy --mode plan")
        await terminal.terminal_event("plan", "output", "\x1b[32mAuthorization: Bearer secret-value /home/editor/private\x1b[0m")
    with terminal.terminal_context(tmp_path, "other", "attempt-2"):
        await terminal.terminal_event("plan", "output", "Private other project")

    journal = terminal.TerminalJournal(tmp_path)
    first, second = journal.read("project", 0)
    request = SimpleNamespace(headers={"last-event-id": str(first["sequence"])}, query_params={}, is_disconnected=connected)
    response = await api.project_terminal("project", request)
    stream = response.body_iterator
    assert await anext(stream) == ": terminal connected\n\n"
    record = await anext(stream)
    assert record.startswith(f"id: {second['sequence']}\n")
    assert json.loads(record.partition("data: ")[2])["text"] == "[redacted] [path]"
    allowed = False
    with pytest.raises(StopAsyncIteration):
        await anext(stream)
    with pytest.raises(HTTPException) as denied:
        await api.project_terminal("project", request)
    assert denied.value.status_code == 404

    with journal.connect() as db:
        db.execute("UPDATE terminal_entries SET timestamp = 0 WHERE sequence = ?", (first["sequence"],))
    journal.expire()
    assert journal.history_expired("project", first["sequence"])
    assert journal.read("project", 0) == [second]
