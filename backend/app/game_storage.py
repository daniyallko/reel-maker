"""Durable game drafts, share ownership and optional revision jobs."""
import sqlite3
import time
from contextlib import contextmanager

from app.config import get_settings

LEASE_SECONDS = 30
REVISION_RETENTION = 24 * 3600


@contextmanager
def game_db():
    path = get_settings().data_dir / ".studio-state" / "games.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS game_snapshots (id TEXT PRIMARY KEY, spec TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS game_drafts (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL,
                current INTEGER NOT NULL, updated REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS game_drafts_owner ON game_drafts(owner, updated DESC);
            CREATE TABLE IF NOT EXISTS game_draft_versions (
                draft TEXT NOT NULL, revision INTEGER NOT NULL, spec TEXT NOT NULL, created REAL NOT NULL,
                PRIMARY KEY (draft, revision)
            );
            CREATE TABLE IF NOT EXISTS game_share_owners (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, draft TEXT, created REAL NOT NULL, revoked REAL
            );
            CREATE INDEX IF NOT EXISTS game_shares_owner ON game_share_owners(owner, created DESC);
            CREATE TABLE IF NOT EXISTS game_revision_jobs (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, state TEXT NOT NULL, input TEXT, output TEXT,
                error TEXT, queued REAL NOT NULL, started REAL, finished REAL, lease TEXT, lease_until REAL
            );
            CREATE TABLE IF NOT EXISTS game_builds (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, request_key TEXT NOT NULL, state TEXT NOT NULL,
                brief TEXT NOT NULL, seed TEXT NOT NULL, attempt INTEGER NOT NULL DEFAULT 1,
                queued REAL NOT NULL, started REAL, finished REAL, lease TEXT, lease_until REAL,
                error TEXT, package TEXT, draft TEXT, UNIQUE(owner, request_key)
            );
            CREATE INDEX IF NOT EXISTS game_builds_state ON game_builds(state, queued);
            CREATE TABLE IF NOT EXISTS game_build_recovery (
                build TEXT PRIMARY KEY, checkpoint TEXT NOT NULL DEFAULT '{}',
                automatic_retries INTEGER NOT NULL DEFAULT 0, error_code TEXT
            );
            CREATE TABLE IF NOT EXISTS game_novelty (
                build TEXT PRIMARY KEY, owner TEXT NOT NULL, created REAL NOT NULL, fingerprint TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS game_novelty_owner ON game_novelty(owner, created DESC);
        """)
        with connection:
            yield connection
    finally:
        connection.close()


def claim_revision(lease: str):
    now = time.time()
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM game_revision_jobs WHERE finished < ?", (now - REVISION_RETENTION,))
        return db.execute("""
            UPDATE game_revision_jobs SET state = 'running', lease = ?, lease_until = ?, started = ?
            WHERE id = (SELECT id FROM game_revision_jobs
                 WHERE state = 'queued' OR (state = 'running' AND lease_until <= ?)
                 ORDER BY queued LIMIT 1)
              AND NOT EXISTS (SELECT 1 FROM game_revision_jobs WHERE state = 'running' AND lease_until > ?)
            RETURNING id, input
        """, (lease, now + LEASE_SECONDS, now, now, now)).fetchone()


def extend_revision(job_id: str, lease: str) -> bool:
    now = time.time()
    with game_db() as db:
        return bool(db.execute("""
            UPDATE game_revision_jobs SET lease_until = ?
            WHERE id = ? AND lease = ? AND state = 'running' AND lease_until > ?
        """, (now + LEASE_SECONDS, job_id, lease, now)).rowcount)


def finish_revision(job_id: str, lease: str, state: str, *, output=None, error=None):
    with game_db() as db:
        if state == "queued":
            db.execute("""
                UPDATE game_revision_jobs SET state = 'queued', started = NULL, lease = NULL, lease_until = NULL
                WHERE id = ? AND lease = ? AND state = 'running'
            """, (job_id, lease))
        else:
            db.execute("""
                UPDATE game_revision_jobs SET state = ?, input = NULL, output = ?, error = ?, finished = ?,
                    lease = NULL, lease_until = NULL WHERE id = ? AND lease = ? AND state = 'running'
            """, (state, output, error, time.time(), job_id, lease))
