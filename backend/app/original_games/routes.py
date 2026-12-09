"""Game builds are private until the owner saves or explicitly shares one."""
import json
import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import ValidationError

from app.config import get_settings
from app.game_storage import game_db
from app.games import owned_draft, owner
from app.studio.terminal import TerminalJournal

from . import storage
from .spec import BuildRequest, Package, PackageSource, ReviseRequest
from .worker import BuildProgress, RevisionContext

router = APIRouter(prefix="/api/games", tags=["original-games"])


def owned_build(db, build_id, actor):
    row = storage.row_for(db, build_id, actor)
    if row is None:
        raise HTTPException(404, "Game build not found or expired.")
    return row


@router.post("/builds", status_code=202)
def create_build(spec: BuildRequest, request: Request):
    try:
        return {"id": storage.submit(owner(request), spec)}
    except OverflowError as error:
        raise HTTPException(429, str(error)) from error


@router.get("/builds/{build_id}")
def build_status(build_id: str, request: Request, response: Response, after: int = 0):
    with game_db() as db:
        row = owned_build(db, build_id, owner(request))
    journal = TerminalJournal(get_settings().data_dir)
    response.headers["Cache-Control"] = "no-store"
    return {
        "status": row["state"], "attempt": row["attempt"], "error": row["error"],
        "queued_at": row["queued"], "started_at": row["started"],
        "error_code": row["error_code"], "can_retry": storage.can_retry(row),
        "automatic_retries": row["automatic_retries"],
        "automatic_retry_limit": len(storage.AUTO_RETRY_DELAYS),
        "retry_at": row["queued"] if row["state"] == "queued" and row["error"] else None,
        "events": journal.read(f"build:{build_id}", max(0, after)), "draft": row["draft"],
    }


@router.get("/builds/{build_id}/package", response_model=Package)
def build_package(build_id: str, request: Request, response: Response):
    with game_db() as db:
        row = owned_build(db, build_id, owner(request))
    if row["state"] != "complete":
        raise HTTPException(409, "This game package is still being built.")
    response.headers["Cache-Control"] = "no-store"
    try:
        return Package.model_validate_json(row["package"])
    except ValidationError as error:
        raise HTTPException(404, "Game build uses an earlier incompatible format.") from error


@router.delete("/builds/{build_id}", status_code=204)
def cancel_build(build_id: str, request: Request):
    actor = owner(request)
    with game_db() as db:
        owned_build(db, build_id, actor)
    storage.cancel(build_id, actor)


@router.post("/builds/{build_id}/retry", status_code=202)
def retry_build(build_id: str, request: Request):
    actor = owner(request)
    with game_db() as db:
        owned_build(db, build_id, actor)
    try:
        changed = storage.retry(build_id, actor)
    except OverflowError as error:
        raise HTTPException(429, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if not changed:
        raise HTTPException(409, "This build is already running or ready.")
    return {"id": build_id}


@router.post("/builds/{build_id}/save", status_code=201)
def save_build(build_id: str, request: Request):
    actor = owner(request)
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = owned_build(db, build_id, actor)
        if row["state"] != "complete":
            raise HTTPException(409, "Wait for the build to pass its playtest.")
        if row["draft"]:
            return {"id": row["draft"]}
        if db.execute("SELECT count(*) FROM game_drafts WHERE owner=?", (actor,)).fetchone()[0] >= 100:
            raise HTTPException(429, "This library already contains 100 game drafts.")
        try:
            package = Package.model_validate_json(row["package"])
        except ValidationError as error:
            raise HTTPException(404, "Game build uses an earlier incompatible format.") from error
        draft_id, now = secrets.token_urlsafe(16), time.time()
        db.execute("INSERT INTO game_drafts VALUES (?,?,?,?,1,?)", (draft_id, actor, package.title, "original", now))
        db.execute("INSERT INTO game_draft_versions VALUES (?,1,?,?)", (draft_id, row["package"], now))
        db.execute("UPDATE game_builds SET draft=? WHERE id=?", (draft_id, build_id))
    return {"id": draft_id}


@router.post("/original/drafts/{draft_id}/revise", status_code=202)
def revise_build(draft_id: str, body: ReviseRequest, request: Request):
    actor = owner(request)
    with game_db() as db:
        draft = owned_draft(db, draft_id, actor)
        if draft["kind"] != "original":
            raise HTTPException(404, "Original game draft not found.")
        if draft["current"] != body.base_revision:
            raise HTTPException(409, "Reload the latest saved revision before requesting changes.")
        prev_row = db.execute("SELECT spec FROM game_draft_versions WHERE draft=? AND revision=?",
                              (draft_id, draft["current"])).fetchone()
        if prev_row is None:
            raise HTTPException(404, "Game revision not found.")
        previous = prev_row[0]
    try:
        package = Package.model_validate_json(previous)
    except ValidationError as error:
        raise HTTPException(404, "Game draft uses an earlier incompatible format.") from error

    req = BuildRequest(
        request_key=body.request_key,
        brief=f"Revise '{package.title}' ({package.genre}): {body.instructions}",
        preference="auto",
    )
    checkpoint = BuildProgress(
        revision_context=RevisionContext(
            draft_id=draft_id,
            base_revision=body.base_revision,
            instructions=body.instructions,
            base_html=package.html,
        ),
    )
    try:
        build_id = storage.submit_revision(
            actor, draft_id, body.request_key, req, checkpoint.model_dump_json()
        )
    except OverflowError as error:
        raise HTTPException(429, str(error)) from error
    return {"id": build_id}


@router.post("/original/share", status_code=201)
def publish_original(source: PackageSource, request: Request):
    actor = owner(request)
    if bool(source.build) == bool(source.draft):
        raise HTTPException(422, "Choose one verified build or saved draft.")
    with game_db() as db:
        if source.draft:
            draft = owned_draft(db, source.draft, actor)
            if draft["kind"] != "original":
                raise HTTPException(404, "Original game draft not found.")
            spec_row = db.execute("SELECT spec FROM game_draft_versions WHERE draft=? AND revision=?",
                                  (source.draft, draft["current"])).fetchone()
            if spec_row is None:
                raise HTTPException(404, "Game revision not found.")
            spec = spec_row[0]
            draft_id = source.draft
        else:
            row = owned_build(db, source.build, actor)
            if row["state"] != "complete":
                raise HTTPException(409, "Wait for the build to pass its playtest.")
            spec, draft_id = row["package"], row["draft"]
        try:
            Package.model_validate_json(spec)
        except ValidationError as error:
            raise HTTPException(404, "Game uses an earlier incompatible format.") from error
        share_id = secrets.token_urlsafe(16)
        db.execute("INSERT INTO game_snapshots VALUES (?,?)", (share_id, spec))
        db.execute("INSERT INTO game_share_owners VALUES (?,?,?,?,NULL)", (share_id, actor, draft_id, time.time()))
    return {"id": share_id}
