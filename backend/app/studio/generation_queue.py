"""Persist generation admission and processing leases on a single host."""
import sqlite3
import time
from contextlib import closing
from pathlib import Path

LEASE_SECONDS = 45


class GenerationQueue:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS generation_jobs (
                    project_id TEXT PRIMARY KEY, state TEXT NOT NULL, attempt INTEGER NOT NULL DEFAULT 0,
                    queued_at REAL NOT NULL, lease TEXT, lease_until REAL
                )
            """)

    def _connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def enqueue(self, project_id: str) -> bool:
        now = time.time()
        with closing(self._connect()) as db, db:
            changed = db.execute("""
                INSERT INTO generation_jobs(project_id, state, queued_at) VALUES (?, 'queued', ?)
                ON CONFLICT(project_id) DO UPDATE SET state = 'queued', queued_at = excluded.queued_at,
                    lease = NULL, lease_until = NULL
                WHERE state IN ('queued', 'failed', 'cancelled') OR (state = 'running' AND lease_until <= ?)
            """, (project_id, now, now))
        return bool(changed.rowcount)

    def claim(self, project_id: str, lease: str) -> float | None:
        now = time.time()
        with closing(self._connect()) as db, db:
            row = db.execute("""
                UPDATE generation_jobs SET state = 'running', lease = ?, lease_until = ?, attempt = attempt + 1
                WHERE project_id = ? AND (state = 'queued' OR (state = 'running' AND lease_until <= ?))
                RETURNING queued_at
            """, (lease, now + LEASE_SECONDS, project_id, now)).fetchone()
        return None if row is None else max(0.0, now - row[0])

    def extend(self, project_id: str, lease: str) -> bool:
        now = time.time()
        with closing(self._connect()) as db, db:
            changed = db.execute("""
                UPDATE generation_jobs SET lease_until = ?
                WHERE project_id = ? AND lease = ? AND state = 'running' AND lease_until > ?
            """, (now + LEASE_SECONDS, project_id, lease, now))
        return bool(changed.rowcount)

    def finish(self, project_id: str, lease: str | None, state: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute("""
                UPDATE generation_jobs SET state = ?, lease = NULL, lease_until = NULL
                WHERE project_id = ? AND lease IS ? AND state IN ('queued', 'running')
            """, (state, project_id, lease))

    def recoverable(self) -> list[str]:
        with closing(self._connect()) as db:
            rows = db.execute("""
                SELECT project_id FROM generation_jobs
                WHERE state = 'queued' OR (state = 'running' AND lease_until <= ?)
                ORDER BY queued_at LIMIT 100
            """, (time.time(),)).fetchall()
        return [row[0] for row in rows]
