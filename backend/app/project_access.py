"""Verified dashboard identity and persistent project access rules."""
import asyncio
import base64
import binascii
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Literal

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

PROJECT_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")
DASHBOARD_ASSERTION = "X-Reel-Dashboard-Assertion"
STUDIO_PROJECT = re.compile(r"/api/(?:(studio)/)?projects/([^/]+)(?:/(.*))?")
PUBLIC_MEDIA = re.compile(
    r"(?:timeline-stills/[a-f0-9]+/\d+\.webp"
    r"|audit/(?:frame-\d+-\d+(?:\.\d+)?\.png|contact-sheet\.png)"
    r"|(?:visuals|screenshots|harvest|output|video|derived)/[\w.@-]+\.(?:png|jpe?g|webp|mp4|webm)"
    r"|audio/narration\.wav)"
)
EDITOR_IMAGE = re.compile(r"uploads/\d{2}-[^/\\]+\.(?:png|jpe?g|webp)", re.IGNORECASE)


class ProjectGrant(BaseModel):
    subject: str = Field(min_length=1, max_length=256)
    role: Literal["viewer", "editor"]


def actor_id(issuer: str, subject: str) -> str:
    return hashlib.sha256(f"{issuer}\n{subject}".encode()).hexdigest()


def _decode(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


class DashboardIdentity:
    def __init__(self):
        self.cache: dict[str, tuple[float, dict]] = {}
        self.lock = asyncio.Lock()

    async def _keys(self, issuer: str, kid: str) -> dict:
        async with self.lock:
            now = time.monotonic()
            cached_until, keys = self.cache.get(issuer, (0, {}))
            if now < cached_until and (kid in keys or cached_until - now > 270):
                return keys
            async with httpx.AsyncClient(timeout=5, follow_redirects=False) as client:
                response = await client.get(f"{issuer}/cdn-cgi/access/certs")
                response.raise_for_status()
                keys = {item["kid"]: item for item in response.json()["keys"] if item.get("kty") == "RSA"}
            self.cache[issuer] = (now + 300, keys)
            return keys

    async def verify(self, assertion: str, issuer: str, audience: str) -> str | None:
        if not assertion or len(assertion) > 16384 or not re.fullmatch(r"https://[\w-]+\.cloudflareaccess\.com", issuer):
            return None
        try:
            head, body, signature = assertion.split(".")
            header = json.loads(_decode(head))
            claims = json.loads(_decode(body))
            if not isinstance(header, dict) or not isinstance(claims, dict):
                return None
            kid = header.get("kid")
            subject = claims.get("sub")
            exp, nbf = claims.get("exp"), claims.get("nbf", 0)
            now = time.time()
            audiences = claims.get("aud")
            if (header.get("alg") != "RS256" or not isinstance(kid, str) or claims.get("iss") != issuer
                    or not isinstance(subject, str) or not subject or not isinstance(audiences, list)
                    or audience not in audiences or type(exp) not in (int, float) or not exp > now
                    or type(nbf) not in (int, float) or not nbf <= now):
                return None
            key = (await self._keys(issuer, kid)).get(kid)
            if not key:
                return None
            public_key = rsa.RSAPublicNumbers(int.from_bytes(_decode(key["e"]), "big"),
                                             int.from_bytes(_decode(key["n"]), "big")).public_key()
            public_key.verify(_decode(signature), f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
            return actor_id(issuer, subject)
        except (ValueError, TypeError, KeyError, AttributeError, binascii.Error, InvalidSignature, httpx.HTTPError):
            return None


class ProjectAccess:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, pipeline TEXT NOT NULL, owner TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS grants (
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    actor TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('viewer', 'editor')),
                    PRIMARY KEY(project_id, actor)
                );
                CREATE TABLE IF NOT EXISTS work_usage (
                    actor TEXT NOT NULL, kind TEXT NOT NULL, window INTEGER NOT NULL, uses INTEGER NOT NULL,
                    PRIMARY KEY(actor, kind, window)
                );
            """)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def register(self, project_id: str, pipeline: str, owner: str):
        if not PROJECT_ID.fullmatch(project_id) or pipeline not in {"studio", "trailer"}:
            raise ValueError("Invalid project identity.")
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO projects (id, pipeline, owner) VALUES (?, ?, ?) ON CONFLICT(id) DO NOTHING",
                       (project_id, pipeline, owner))
            if db.execute("SELECT pipeline, owner FROM projects WHERE id = ?", (project_id,)).fetchone() != (pipeline, owner):
                raise ValueError("The project is already assigned.")

    def allows(self, project_id: str, actor: str, level: str, pipeline: str | None = None) -> bool:
        with closing(self.connect()) as db:
            row = db.execute("""
                SELECT p.pipeline, p.owner, g.role FROM projects AS p
                LEFT JOIN grants AS g ON p.id = g.project_id AND g.actor = ?
                WHERE p.id = ?
            """, (actor, project_id)).fetchone()
        if row is None or (pipeline is not None and row[0] != pipeline):
            return False
        return row[1] == actor or (level != "owner" and (row[2] == "editor" or level == "view" and row[2] == "viewer"))

    def set_grant(self, project_id: str, actor: str, role: str | None):
        with closing(self.connect()) as db, db:
            if role is None:
                db.execute("DELETE FROM grants WHERE project_id = ? AND actor = ?", (project_id, actor))
            else:
                db.execute("INSERT INTO grants VALUES (?, ?, ?) ON CONFLICT(project_id, actor) DO UPDATE SET role = excluded.role",
                           (project_id, actor, role))

    def consume(self, actor: str, kind: str, maximum: int, period: int) -> int:
        now = int(time.time())
        window = now // period
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM work_usage WHERE actor = ? AND kind = ? AND window < ?",
                       (actor, kind, window))
            result = db.execute("""
                INSERT INTO work_usage VALUES (?, ?, ?, 1)
                ON CONFLICT(actor, kind, window) DO UPDATE SET uses = uses + 1 WHERE uses < ?
            """, (actor, kind, window, maximum))
        return 0 if result.rowcount else (window + 1) * period - now

    def accessible_projects(self, actor: str, pipeline: str, limit: int, offset: int) -> list[str]:
        with closing(self.connect()) as db:
            rows = db.execute("""
                SELECT p.id FROM projects AS p
                LEFT JOIN grants AS g ON p.id = g.project_id AND g.actor = ?
                WHERE p.pipeline = ? AND (p.owner = ? OR g.actor IS NOT NULL)
                ORDER BY p.rowid DESC LIMIT ? OFFSET ?
            """, (actor, pipeline, actor, limit, offset)).fetchall()
        return [row[0] for row in rows]


async def register_created_project(request: Request, snapshot, pipeline: str):
    actor = getattr(request.state, "actor", None)
    if actor is not None:
        await asyncio.to_thread(request.app.state.project_access.register, snapshot.id, pipeline, actor)
    return snapshot


async def can_stream(request: Request, project_id: str, pipeline: str, level: str = "view") -> bool:
    actor = getattr(request.state, "actor", None)
    if actor is None:
        return True
    return await asyncio.to_thread(request.app.state.project_access.allows, project_id, actor, level, pipeline)


async def update_grant(request: Request, project_id: str, subject: str, role: str | None, pipeline: str):
    actor = getattr(request.state, "actor", None)
    if actor is None:
        raise HTTPException(status_code=404, detail="Project sharing is unavailable in this mode.")
    access = request.app.state.project_access
    if not await asyncio.to_thread(access.allows, project_id, actor, "owner", pipeline):
        raise HTTPException(status_code=404, detail="Project not found.")
    if not 1 <= len(subject) <= 256:
        raise HTTPException(status_code=422, detail="Invalid dashboard subject.")
    await asyncio.to_thread(access.set_grant, project_id, actor_id(request.state.access_issuer, subject), role)
