"""Lease-backed original game jobs and durable HTML5 draft revision completion."""
import json
import secrets
import time

from app.game_storage import LEASE_SECONDS, REVISION_RETENTION, game_db

from .spec import BuildRequest

AUTO_RETRY_DELAYS = (5, 20)
MAX_PACKAGE_JSON_BYTES = 5_500_000


def claim(lease):
    now = time.time()
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        expired = now - REVISION_RETENTION
        db.execute("DELETE FROM game_build_recovery WHERE build IN (SELECT id FROM game_builds WHERE finished < ?)", (expired,))
        db.execute("DELETE FROM game_builds WHERE finished < ?", (expired,))
        row = db.execute("""
            UPDATE game_builds SET state='running', lease=?, lease_until=?, started=?, error=NULL
            WHERE id=(SELECT id FROM game_builds WHERE (state='queued' AND queued <= ?) OR
                      (state='running' AND lease_until <= ?) ORDER BY queued LIMIT 1)
              AND NOT EXISTS (SELECT 1 FROM game_builds WHERE state='running' AND lease_until > ?)
            RETURNING id, owner, brief, seed, attempt
        """, (lease, now + LEASE_SECONDS, now, now, now, now)).fetchone()
        if row is None:
            return None
        recovery = db.execute("SELECT checkpoint FROM game_build_recovery WHERE build=?", (row["id"],)).fetchone()
        return {**row, "checkpoint": recovery["checkpoint"] if recovery else "{}"}


def checkpoint(build_id, lease, progress):
    with game_db() as db:
        changed = db.execute("""
            INSERT INTO game_build_recovery (build, checkpoint)
            SELECT ?, ? FROM game_builds WHERE id=? AND lease=? AND state='running' AND lease_until>?
            ON CONFLICT(build) DO UPDATE SET checkpoint=excluded.checkpoint
        """, (build_id, progress.model_dump_json(), build_id, lease, time.time()))
        return bool(changed.rowcount)


def schedule_retry(build_id, lease, error):
    now = time.time()
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""
            SELECT coalesce(r.automatic_retries, 0) AS retries
            FROM game_builds b LEFT JOIN game_build_recovery r ON r.build=b.id
            WHERE b.id=? AND b.lease=? AND b.state='running' AND b.lease_until>?
        """, (build_id, lease, now)).fetchone()
        if row is None or row["retries"] >= len(AUTO_RETRY_DELAYS):
            return False
        retries = row["retries"] + 1
        delay = AUTO_RETRY_DELAYS[retries - 1]
        db.execute("""
            INSERT INTO game_build_recovery (build, automatic_retries) VALUES (?, ?)
            ON CONFLICT(build) DO UPDATE SET automatic_retries=excluded.automatic_retries, error_code=NULL
        """, (build_id, retries))
        db.execute("""
            UPDATE game_builds SET state='queued', attempt=attempt+1, queued=?, started=NULL,
                finished=NULL, lease=NULL, lease_until=NULL, error=? WHERE id=?
        """, (now + delay, error, build_id))
        return retries, delay


def renew(build_id, lease):
    now = time.time()
    with game_db() as db:
        return bool(db.execute("""
            UPDATE game_builds SET lease_until=? WHERE id=? AND lease=? AND state='running' AND lease_until > ?
        """, (now + LEASE_SECONDS, build_id, lease, now)).rowcount)


def finish(build_id, lease, state, error=None, error_code=None):
    now = time.time()
    with game_db() as db:
        changed = db.execute("""
            UPDATE game_builds SET state=?, finished=?, lease=NULL, lease_until=NULL, error=?,
                started=CASE WHEN ?='queued' THEN NULL ELSE started END
            WHERE id=? AND lease=? AND state='running' AND lease_until>?
        """, (state, None if state == "queued" else now, error, state, build_id, lease, now))
        if changed.rowcount and error_code:
            db.execute("""
                INSERT INTO game_build_recovery (build, error_code) VALUES (?, ?)
                ON CONFLICT(build) DO UPDATE SET error_code=excluded.error_code
            """, (build_id, error_code))


def _check_queue_capacity(db, actor):
    if db.execute("SELECT count(*) FROM game_builds WHERE owner=? AND state IN ('queued','running')", (actor,)).fetchone()[0] >= 3:
        raise OverflowError("You already have three game builds in progress.")
    if db.execute("SELECT count(*) FROM game_builds WHERE state IN ('queued','running')").fetchone()[0] >= 16:
        raise OverflowError("The game build queue is full.")


def submit(actor, spec: BuildRequest):
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT id FROM game_builds WHERE owner=? AND request_key=?",
                              (actor, spec.request_key)).fetchone()
        if existing:
            return existing["id"]
        _check_queue_capacity(db, actor)
        build_id = secrets.token_urlsafe(16)
        db.execute("INSERT INTO game_builds(id, owner, request_key, state, brief, seed, queued) VALUES (?,?,?,'queued',?,?,?)",
                   (build_id, actor, spec.request_key, spec.model_dump_json(), secrets.token_hex(16), time.time()))
    return build_id


def submit_revision(actor: str, draft_id: str, request_key: str,
                    spec: BuildRequest, initial_checkpoint_json: str) -> str:
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT id FROM game_builds WHERE owner=? AND request_key=?", (actor, request_key)).fetchone()
        if existing:
            return existing["id"]
        _check_queue_capacity(db, actor)
        build_id = secrets.token_urlsafe(16)
        now = time.time()
        db.execute("INSERT INTO game_builds(id, owner, request_key, state, brief, seed, queued, draft) VALUES (?,?,?,'queued',?,?,?,?)",
                   (build_id, actor, request_key, spec.model_dump_json(), secrets.token_hex(16), now, draft_id))
        db.execute("INSERT INTO game_build_recovery (build, checkpoint) VALUES (?, ?)", (build_id, initial_checkpoint_json))
    return build_id


def row_for(db, build_id, actor):
    return db.execute("""
        SELECT b.*, coalesce(r.automatic_retries, 0) AS automatic_retries, r.error_code AS error_code
        FROM game_builds b LEFT JOIN game_build_recovery r ON r.build=b.id WHERE b.id=? AND b.owner=?
    """, (build_id, actor)).fetchone()


def cancel(build_id, actor):
    with game_db() as db:
        db.execute("""
            UPDATE game_builds SET state='cancelled', finished=?, lease=NULL, lease_until=NULL, error=NULL
            WHERE id=? AND owner=? AND state IN ('queued','running')
        """, (time.time(), build_id, actor))


def is_revision_current(draft_id: str, owner: str, base_revision: int) -> bool:
    with game_db() as db:
        row = db.execute("SELECT current FROM game_drafts WHERE id=? AND owner=?", (draft_id, owner)).fetchone()
        return row is not None and row["current"] == base_revision


def can_retry(row):
    return row["state"] in {"failed", "cancelled"} and row["error_code"] != "stale_revision"


def retry(build_id, actor):
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = row_for(db, build_id, actor)
        if row is None or row["state"] not in {"failed", "cancelled"}:
            return False
        if row["error_code"] == "stale_revision":
            raise ValueError("Reload the latest saved revision before retrying changes.")
        _check_queue_capacity(db, actor)
        db.execute("""
            UPDATE game_builds SET state='queued', attempt=attempt+1, queued=?, started=NULL, finished=NULL, error=NULL
            WHERE id=? AND owner=?
        """, (time.time(), build_id, actor))
        db.execute("""
            UPDATE game_build_recovery SET automatic_retries=0, error_code=NULL,
                checkpoint=json_set(checkpoint, '$.repairs_used', 0) WHERE build=?
        """, (build_id,))
        return True


def complete(build_id, lease, owner, package, revision_context=None):
    package_json = package.model_dump_json()
    if len(package_json.encode("utf-8")) > MAX_PACKAGE_JSON_BYTES:
        raise ValueError("The compiled HTML5 game package exceeded its 5.5 MB storage budget.")
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT 1 FROM game_builds WHERE id=? AND lease=? AND state='running' AND lease_until>?",
                         (build_id, lease, time.time())).fetchone()
        if row is None:
            return False
        now = time.time()
        draft_id = None
        if revision_context:
            draft = db.execute("SELECT current FROM game_drafts WHERE id=? AND owner=?",
                               (revision_context["draft_id"], owner)).fetchone()
            if draft is None or draft["current"] != revision_context["base_revision"]:
                raise ValueError("Draft was modified concurrently while this AI revision was building.")
            draft_id = revision_context["draft_id"]
            next_revision = draft["current"] + 1
            db.execute("INSERT INTO game_draft_versions VALUES (?,?,?,?)", (draft_id, next_revision, package_json, now))
            db.execute("UPDATE game_drafts SET current=?, updated=?, title=? WHERE id=?",
                       (next_revision, now, package.title, draft_id))
        db.execute("UPDATE game_build_recovery SET checkpoint='{}', error_code=NULL WHERE build=?", (build_id,))
        db.execute("""
            UPDATE game_builds SET state='complete', package=?, brief='', finished=?, lease=NULL, lease_until=NULL,
                draft=coalesce(?, draft)
            WHERE id=? AND lease=? AND state='running'
        """, (package_json, now, draft_id, build_id, lease))
        return True
