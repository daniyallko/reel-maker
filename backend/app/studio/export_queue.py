"""Durable export requests and fenced publication on a shared local filesystem."""
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

LEASE_SECONDS = 45
WORKER_HEARTBEAT_SECONDS = 10


class ExportQueue:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS exports (
                    project TEXT NOT NULL, revision TEXT NOT NULL, request TEXT NOT NULL,
                    status TEXT NOT NULL, queued_at REAL NOT NULL, error TEXT,
                    owner TEXT, lease_until REAL, attempts INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(project, revision)
                )
            """)
            db.execute("CREATE TABLE IF NOT EXISTS export_worker (id INTEGER PRIMARY KEY CHECK (id = 1), seen_at REAL NOT NULL)")

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            yield db

    def enqueue(self, project: str, revision: str, request: str):
        with self._transaction() as db:
            db.execute("""
                INSERT INTO exports(project, revision, request, status, queued_at)
                VALUES (?, ?, ?, 'queued', ?)
                ON CONFLICT(project, revision) DO UPDATE
                SET status = 'queued', queued_at = excluded.queued_at, error = NULL,
                    owner = NULL, lease_until = NULL, attempts = 0
                WHERE exports.status IN ('failed', 'complete')
            """, (project, revision, request, time.time()))

    def status(self, project: str, revision: str):
        with self._transaction() as db:
            return db.execute("SELECT status, error FROM exports WHERE project=? AND revision=?",
                              (project, revision)).fetchone()

    def heartbeat(self):
        with self._transaction() as db:
            db.execute("INSERT INTO export_worker VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET seen_at=excluded.seen_at",
                       (time.time(),))

    def worker_ready(self) -> bool:
        with self._transaction() as db:
            row = db.execute("SELECT seen_at FROM export_worker WHERE id=1").fetchone()
        return bool(row and 0 <= time.time() - row[0] < 3 * WORKER_HEARTBEAT_SECONDS)

    def pending(self, limit=20):
        with self._transaction() as db:
            return db.execute("""
                SELECT project, revision FROM exports
                WHERE status='queued' OR (status='running' AND lease_until<=?)
                ORDER BY queued_at LIMIT ?
            """, (time.time(), limit)).fetchall()

    def claim(self, project: str, revision: str, owner: str):
        now = time.time()
        with self._transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT owner FROM exports WHERE project=? AND revision=?",
                                  (project, revision)).fetchone()
            db.execute("""
                UPDATE exports SET status='failed', owner=NULL, lease_until=NULL,
                    error='The render worker stopped repeatedly. Try downloading this edit again.'
                WHERE project=? AND revision=? AND status='running' AND lease_until<=? AND attempts>=3
            """, (project, revision, now))
            claimed = db.execute("""
                UPDATE exports SET status='running', owner=?, lease_until=?, attempts=attempts+1
                WHERE project=? AND revision=? AND (status='queued' OR (status='running' AND lease_until<=?))
                RETURNING request, queued_at
            """, (owner, now + LEASE_SECONDS, project, revision, now)).fetchone()
            return (*claimed, previous[0]) if claimed else None

    def renew(self, project: str, revision: str, owner: str) -> bool:
        now = time.time()
        with self._transaction() as db:
            result = db.execute("""
                UPDATE exports SET lease_until=? WHERE project=? AND revision=? AND status='running'
                AND owner=? AND lease_until>?
            """, (now + LEASE_SECONDS, project, revision, owner, now))
        return bool(result.rowcount)

    def finish(self, project: str, revision: str, owner: str, status: str, *, error=None,
               draft: Path | None = None, destination: Path | None = None) -> bool:
        with self._transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            result = db.execute("""
                UPDATE exports SET status=?, error=?, owner=NULL, lease_until=NULL
                WHERE project=? AND revision=? AND status='running' AND owner=? AND lease_until>?
            """, (status, error, project, revision, owner, time.time()))
            if not result.rowcount:
                return False
            if draft is not None and destination is not None:
                draft.replace(destination)
            return True
