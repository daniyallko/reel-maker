"""Lease-backed original game jobs and persistent originality fingerprints."""
import json
import secrets
import time
from difflib import SequenceMatcher

from app.game_storage import LEASE_SECONDS, REVISION_RETENTION, game_db

from .racing import is_racing
from .spec import BuildRequest


AUTO_RETRY_DELAYS = (5, 20)


class SimilarGame(ValueError):
    pass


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

def submit(actor, spec):
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT id FROM game_builds WHERE owner=? AND request_key=?",
                              (actor, spec.request_key)).fetchone()
        if existing:
            return existing["id"]
        if db.execute("SELECT count(*) FROM game_builds WHERE owner=? AND state IN ('queued','running')", (actor,)).fetchone()[0] >= 3:
            raise OverflowError("You already have three game builds in progress.")
        if db.execute("SELECT count(*) FROM game_builds WHERE state IN ('queued','running')").fetchone()[0] >= 16:
            raise OverflowError("The game build queue is full.")
        build_id = secrets.token_urlsafe(16)
        db.execute("INSERT INTO game_builds(id, owner, request_key, state, brief, seed, queued) VALUES (?,?,?,'queued',?,?,?)",
                   (build_id, actor, spec.request_key, spec.model_dump_json(), secrets.token_hex(16), time.time()))
    return build_id


def row_for(db, build_id, actor):
    return db.execute("""
        SELECT b.*, coalesce(r.automatic_retries, 0) AS automatic_retries,
               coalesce(r.error_code, CASE WHEN b.state='failed' AND b.error LIKE 'This brief needs engine support for %'
                                           THEN 'unsupported' END) AS error_code
        FROM game_builds b LEFT JOIN game_build_recovery r ON r.build=b.id WHERE b.id=? AND b.owner=?
    """, (build_id, actor)).fetchone()


def cancel(build_id, actor):
    with game_db() as db:
        db.execute("""
            UPDATE game_builds SET state='cancelled', finished=?, lease=NULL, lease_until=NULL, error=NULL
            WHERE id=? AND owner=? AND state IN ('queued','running')
        """, (time.time(), build_id, actor))


def can_retry(row):
    if row["state"] not in {"failed", "cancelled"} or row["error_code"] == "unsupported_race":
        return False
    if row["error_code"] != "unsupported":
        return True
    return bool(row["brief"]) and is_racing(BuildRequest.model_validate_json(row["brief"]))


def retry(build_id, actor):
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = row_for(db, build_id, actor)
        if row is None or row["state"] not in {"failed", "cancelled"}:
            return False
        if not can_retry(row):
            raise ValueError("This game needs unsupported mechanics. Start a new build with a revised brief.")
        if db.execute("SELECT count(*) FROM game_builds WHERE owner=? AND state IN ('queued','running')", (actor,)).fetchone()[0] >= 3:
            raise OverflowError("You already have three game builds in progress.")
        if db.execute("SELECT count(*) FROM game_builds WHERE state IN ('queued','running')").fetchone()[0] >= 16:
            raise OverflowError("The game build queue is full.")
        db.execute("""
            UPDATE game_builds SET state='queued', attempt=attempt+1, queued=?, started=NULL, finished=NULL, error=NULL
            WHERE id=? AND owner=?
        """, (time.time(), build_id, actor))
        db.execute("""
            UPDATE game_build_recovery SET automatic_retries=0, error_code=NULL,
                checkpoint=json_set(checkpoint, '$.repairs_used', 0) WHERE build=?
        """, (build_id,))
        return True

def recent_worlds(actor):
    with game_db() as db:
        rows = db.execute("SELECT fingerprint FROM game_novelty WHERE owner=? ORDER BY created DESC LIMIT 5", (actor,)).fetchall()
    return [json.loads(row["fingerprint"])["encounters"] for row in rows]


def distance(a, b):
    return (int(a, 16) ^ int(b, 16)).bit_count()


def asset_too_close(asset, previous):
    if asset["digest"] == previous["digest"]:
        return True
    if asset["role"] != previous["role"]:
        return False
    if "visual" in asset:
        if distance(asset["visual"], previous["visual"]) <= 5:
            return True
        if asset["silhouette"] and previous["silhouette"]:
            return distance(asset["silhouette"], previous["silhouette"]) <= 5
        return False
    a = [tuple(n) for n in asset["phrase"]]
    b = [tuple(n) for n in previous["phrase"]]
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= .86


def check_novelty(current, previous, same_owner):
    if same_owner and (current["topology"] == previous["topology"] or current["encounters"] == previous["encounters"]):
        raise SimilarGame("The route or encounter sequence repeats a prior build. Design different challenges and room structure.")
    for asset in current["assets"]:
        if any(asset_too_close(asset, old) for old in previous["assets"]):
            raise SimilarGame(f"The generated {asset['role']} resembles a prior asset. Redesign its shape or musical phrase.")


def complete(build_id, lease, owner, package, fingerprints):
    # Reserve fingerprints and publish the verified package in one write transaction.
    package_json = package.model_dump_json()
    if len(package_json.encode()) > 1_800_000:
        raise ValueError("The original game package exceeded its asset budget.")
    current = json.loads(json.dumps(fingerprints))
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT 1 FROM game_builds WHERE id=? AND lease=? AND state='running' AND lease_until>?",
                         (build_id, lease, time.time())).fetchone()
        if row is None:
            return False
        for prior in db.execute("SELECT owner, fingerprint FROM game_novelty"):
            check_novelty(current, json.loads(prior["fingerprint"]), prior["owner"] == owner)
        now = time.time()
        db.execute("UPDATE game_build_recovery SET checkpoint='{}', error_code=NULL WHERE build=?", (build_id,))
        db.execute("INSERT INTO game_novelty VALUES (?,?,?,?)", (build_id, owner, now, json.dumps(current)))
        db.execute("""
            UPDATE game_builds SET state='complete', package=?, brief='', finished=?, lease=NULL, lease_until=NULL
            WHERE id=? AND lease=? AND state='running'
        """, (package_json, now, build_id, lease))
        return True
