import asyncio
import sqlite3
import time
from collections.abc import AsyncIterator
from contextlib import closing
from pathlib import Path

from app.schemas import AgentStatusEvent


class EventBus:
    def __init__(self, project_id: str, journal: Path | None = None, *, terminal: bool = False):
        self.project_id = project_id
        self.journal = journal
        self._events = self._restore_events() if journal else []
        self._condition = asyncio.Condition()
        self._terminal = terminal

    def _connect(self):
        self.journal.parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(self.journal, timeout=5)

    def _restore_events(self):
        with closing(self._connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS project_events (
                    project_id TEXT NOT NULL, sequence INTEGER NOT NULL, event TEXT NOT NULL,
                    PRIMARY KEY(project_id, sequence)
                )
            """)
            rows = db.execute(
                "SELECT event FROM project_events WHERE project_id = ? ORDER BY sequence", (self.project_id,)
            ).fetchall()
        return [AgentStatusEvent.model_validate_json(event) for (event,) in rows]

    def _persist(self, event):
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO project_events VALUES (?, ?, ?)",
                       (self.project_id, event.id, event.model_dump_json()))

    @property
    def events(self) -> list[AgentStatusEvent]:
        return list(self._events)

    async def emit(
        self,
        agent: str,
        status: str,
        message: str,
        progress: float,
        **payload,
    ) -> AgentStatusEvent:
        assets = payload.pop("assets", None)
        event_payload = payload.pop("payload", None) or payload or None
        async with self._condition:
            event = AgentStatusEvent(
                id=len(self._events) + 1,
                project_id=self.project_id,
                agent=agent,
                status=status,
                message=message,
                progress=progress,
                timestamp=time.time(),
                assets=assets,
                payload=event_payload,
            )
            if self.journal:
                # Keep sequence allocation and storage ordered with other emits on this project.
                self._persist(event)
            self._events.append(event)
            self._condition.notify_all()
        return event

    async def close(self) -> None:
        async with self._condition:
            self._terminal = True
            self._condition.notify_all()

    async def stream(self, after_id: int = 0) -> AsyncIterator[AgentStatusEvent | None]:
        cursor = after_id
        while True:
            async with self._condition:
                while cursor >= len(self._events) and not self._terminal:
                    try:
                        await asyncio.wait_for(self._condition.wait(), timeout=15)
                    except TimeoutError:
                        break
                if cursor < len(self._events):
                    batch = self._events[cursor:]
                    cursor = len(self._events)
                elif self._terminal:
                    return
                else:
                    batch = None
            if batch is None:
                yield None
            else:
                for event in batch:
                    yield event
