"""Game builds are private until the owner saves or explicitly shares one."""
import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response

from app.config import get_settings
from app.game_storage import game_db
from app.games import owned_draft, owner
from app.studio.terminal import TerminalJournal

from . import storage
from .spec import BuildRequest, GameEdit, Package, PackageSource
from .worker import playtest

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
    return {"status": row["state"], "attempt": row["attempt"], "error": row["error"],
            "queued_at": row["queued"], "started_at": row["started"],
            "error_code": row["error_code"], "can_retry": storage.can_retry(row), "automatic_retries": row["automatic_retries"],
            "automatic_retry_limit": len(storage.AUTO_RETRY_DELAYS),
            "retry_at": row["queued"] if row["state"] == "queued" and row["error"] else None,
            "events": journal.read(f"build:{build_id}", max(0, after)), "draft": row["draft"]}


@router.get("/builds/{build_id}/package", response_model=Package)
def build_package(build_id: str, request: Request, response: Response):
    with game_db() as db:
        row = owned_build(db, build_id, owner(request))
    if row["state"] != "complete":
        raise HTTPException(409, "This game package is still being built.")
    response.headers["Cache-Control"] = "no-store"
    return Package.model_validate_json(row["package"])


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
        package = Package.model_validate_json(row["package"])
        draft_id, now = secrets.token_urlsafe(16), time.time()
        db.execute("INSERT INTO game_drafts VALUES (?,?,?,?,1,?)", (draft_id, actor, package.title, "original", now))
        db.execute("INSERT INTO game_draft_versions VALUES (?,1,?,?)", (draft_id, row["package"], now))
        db.execute("UPDATE game_builds SET draft=? WHERE id=?", (draft_id, build_id))
    return {"id": draft_id}


@router.put("/original/drafts/{draft_id}")
async def edit_build(draft_id: str, edit: GameEdit, request: Request):
    actor = owner(request)
    with game_db() as db:
        draft = owned_draft(db, draft_id, actor)
        if draft["kind"] != "original":
            raise HTTPException(404, "Original game draft not found.")
        if draft["current"] != edit.base_revision:
            raise HTTPException(409, "Reload the latest saved revision before editing.")
        previous = db.execute("SELECT spec FROM game_draft_versions WHERE draft=? AND revision=?",
                              (draft_id, draft["current"])).fetchone()[0]
    package = Package.model_validate_json(previous)
    if len(edit.room_guidance) != len(package.rooms) or len(edit.positions) != len(package.rooms):
        raise HTTPException(422, "Provide guidance and entity positions for each existing location.")
    package.title = edit.title
    package.objective = edit.objective
    package.sound = edit.sound
    package.accent = edit.accent
    package.music_volume = edit.music_volume
    package.keyboard_layout = edit.keyboard_layout
    positions_changed = False
    if edit.race_laps is not None:
        if package.race is None:
            raise HTTPException(422, "Lap counts apply to racing games.")
        positions_changed = package.race.laps != edit.race_laps
        package.race.laps = edit.race_laps
    for room, guidance, positions in zip(package.rooms, edit.room_guidance, edit.positions, strict=True):
        room.guidance = guidance
        if len(positions) != len(room.entities):
            raise HTTPException(422, "Provide a position for each entity in the location.")
        for entity, position in zip(room.entities, positions, strict=True):
            if position.x >= len(room.grid[0]) - 1 or room.grid[position.y][position.x] in "#^=":
                raise HTTPException(422, f"Place {entity.label} in an open tile.")
            positions_changed |= (entity.x, entity.y) != (position.x, position.y)
            entity.x, entity.y = position.x, position.y
    revised = package.model_dump_json()
    if revised == previous:
        return {"revision": edit.base_revision}
    if positions_changed:
        try:
            await playtest(package)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        current = owned_draft(db, draft_id, actor)
        if current["current"] != edit.base_revision:
            raise HTTPException(409, "This game changed during validation. Reload the latest revision.")
        now, revision = time.time(), edit.base_revision + 1
        db.execute("INSERT INTO game_draft_versions VALUES (?,?,?,?)", (draft_id, revision, revised, now))
        db.execute("UPDATE game_drafts SET current=?, updated=?, title=? WHERE id=?", (revision, now, package.title, draft_id))
    return {"revision": revision}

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
            spec = db.execute("SELECT spec FROM game_draft_versions WHERE draft=? AND revision=?",
                              (source.draft, draft["current"])).fetchone()[0]
            draft_id = source.draft
        else:
            row = owned_build(db, source.build, actor)
            if row["state"] != "complete":
                raise HTTPException(409, "Wait for the build to pass its playtest.")
            spec, draft_id = row["package"], row["draft"]
        share_id = secrets.token_urlsafe(16)
        db.execute("INSERT INTO game_snapshots VALUES (?,?)", (share_id, spec))
        db.execute("INSERT INTO game_share_owners VALUES (?,?,?,?,NULL)", (share_id, actor, draft_id, time.time()))
    return {"id": share_id}
