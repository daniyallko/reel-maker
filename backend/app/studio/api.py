import asyncio
import json
import re
import subprocess
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.config import get_settings
from app.project_access import PROJECT_ID, ProjectGrant, can_stream, register_created_project, update_grant
from app.schemas import ProjectStatus
from app.studio.asset_library import (
    AssetCategory,
    AssetLibrary,
    AssetVersion,
    DerivativeKind,
    LookSettings,
    ProjectAsset,
    add_visual_asset,
    create_look_asset,
    load_asset_library,
    resolve_asset_file,
)
from app.studio.continuity import ContinuityReport, evaluate_shot_continuity, review_continuity_with_antigravity
from app.studio.audio import MUSIC_BY_STYLE, MUSIC_DIR
from app.studio.html_reel import (
    ReelDesign, ReelEdits, ReelExports, ReelNote, ReelNoteInput, add_note, editor_payload, frame_document,
    has_motion, load_timeline_source, read_edits, resolve_note, source_total_frames, write_json,
)
from app.studio.reel_stills import filmstrip
from app.studio.reel_timeline import (
    FPS,
    ReelClip,
    TimelineTrackItem,
    artifact_key,
    audio_revision,
    browser_audio,
    browser_audio_path,
    mixed_audio,
    resolve_clips,
    waveform,
)
from app.studio.schemas import StudioProjectSnapshot
from app.studio.jobs import StudioJobManager
from app.studio.sources import MAX_FILE_BYTES, MAX_TOTAL_BYTES
from app.studio.renderer import SFX_FILES
from app.studio.scene_revisions import SceneDraft, SceneRevisions, draft_shot_take_with_antigravity
from app.studio.shot_plan import (
    ShotDraftInput,
    ShotEventInput,
    ShotExtendInput,
    ShotLockInput,
    ShotPlan,
    ShotTakeInput,
    approve_shot_take,
    capture_take_preview,
    create_shot_take,
    extend_shot_take,
    load_shot_plan,
    restore_shot_take,
    set_shot_event_frame,
    set_shot_lock,
)
from app.studio.urls import sample_site_url
from app.studio.terminal import TerminalJournal, terminal_context
from app.studio.timebase import DIRECTED_TARGET_FRAMES
from app.studio.voice_auditions import (
    VoiceAuditionInput,
    VoiceAuditionManifest,
    approve_voice_line_take,
    audition_voice_line,
    load_voice_auditions,
    resolve_voice_take_audio,
)

router = APIRouter(prefix="/api/studio")
manager = StudioJobManager(get_settings())
exports = ReelExports(inline=manager.settings.studio_export_worker == "inline")
scene_revisions = SceneRevisions()
mix_lane = asyncio.Lock()
asset_lane = asyncio.Lock()
voice_lane = asyncio.Lock()


class StudioCreateRequest(BaseModel):
    url: str
    style: Literal["launch", "tech_launch", "deep_dive", "roast", "founder"] = "launch"
    voice: Literal["Charon", "Fenrir", "Puck", "Aoede"] = "Fenrir"
    quality_mode: Literal["strict", "draft"] = "strict"


class StudioCapabilities(BaseModel):
    provider: str
    public_search: bool
    attachments: bool


class StudioProjectSummary(BaseModel):
    id: str
    title: str
    status: ProjectStatus


class TimelineClip(ReelClip):
    offset: int
    duration: int | None = None
    picture_frames: list[int] = Field(default_factory=list)


class TimelineCaption(BaseModel):
    id: int
    start: float
    end: float
    text: str
    source_offset: float
    estimated: bool


class TimelineStill(BaseModel):
    frame: int
    url: str


class EditorSnapshot(ReelEdits):
    can_edit: bool = True
    clips: list[TimelineClip]
    source_clips: list[ReelClip]
    tracks: list[TimelineTrackItem] = []
    total_frames: int
    fps: int = FPS
    max_total_frames: int = DIRECTED_TARGET_FRAMES
    captions: list[TimelineCaption]
    claim_verification: Literal["verified", "pending", "legacy_review"]
    audio_url: str
    stills: list[TimelineStill]
    shot_plan: ShotPlan | None = None
    asset_library: AssetLibrary | None = None
    continuity: ContinuityReport | None = None
    voice_auditions: VoiceAuditionManifest | None = None


class LookAssetInput(BaseModel):
    name: str
    look: LookSettings
    asset_id: str | None = None
    note: str = ""


class AssetMutationResponse(BaseModel):
    library: AssetLibrary
    asset: ProjectAsset
    version: AssetVersion


class ExportStatus(BaseModel):
    revision: str
    status: Literal["rendering", "complete", "failed"]
    error: str | None = None
    url: str | None = None


@router.get("/capabilities", response_model=StudioCapabilities)
def capabilities():
    return StudioCapabilities(provider="antigravity", public_search=True, attachments=True)


@router.get("/projects", response_model=list[StudioProjectSummary])
async def recent_projects(request: Request, limit: int = Query(default=20, ge=1, le=50),
                          offset: int = Query(default=0, ge=0)):
    def collect():
        actor = getattr(request.state, "actor", None)
        if actor is not None:
            ids = request.app.state.project_access.accessible_projects(actor, "studio", limit, offset)
        else:
            paths = (path for path in manager.settings.data_dir.iterdir()
                     if path.is_dir() and PROJECT_ID.fullmatch(path.name)
                     and ((path / "output" / "studio-output.json").is_file() or manager._request_path(path.name).is_file()))
            ordered = sorted(paths, key=lambda path: path.stat().st_mtime, reverse=True)
            ids = [path.name for path in ordered[offset:offset + limit]]
        projects = []
        for project_id in ids:
            try:
                job = manager.get(project_id)
            except (LookupError, OSError, ValueError):
                continue
            projects.append(StudioProjectSummary(id=job.id, title=job.output.title if job.output else job.source_title,
                                                 status=job.status))
        return projects

    return await asyncio.to_thread(collect)


def error(status: int, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail=message)


def editable_project(project_id: str):
    try:
        job = manager.get(project_id)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    if job.status != ProjectStatus.COMPLETE or not job.output or not has_motion(job.directory):
        raise error(409, "The HTML reel is not ready for this project.")
    return job


@router.get("/music/{track}")
def soundtrack(track: str):
    if track not in MUSIC_BY_STYLE.values():
        raise error(404, "Music track not found.")
    return FileResponse(MUSIC_DIR / track, media_type="audio/wav", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/sound/{effect}")
def sound_effect(effect: str):
    if effect not in SFX_FILES:
        raise error(404, "Sound effect not found.")
    return FileResponse(MUSIC_DIR / "sfx" / SFX_FILES[effect][0], media_type="audio/wav",
                        headers={"Cache-Control": "public, max-age=86400"})


@router.get("/projects/{project_id}/frame")
def reel_frame(project_id: str):
    html = frame_document(editable_project(project_id).directory)
    return HTMLResponse(html, headers={
        "Content-Security-Policy": "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; "
        "style-src 'unsafe-inline'; img-src 'self' data: blob:; font-src data:; "
        "media-src 'self' data: blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'",
        "Cache-Control": "private, no-cache",
    })


@router.get("/projects/{project_id}/edit", response_model=EditorSnapshot)
def reel_editor(project_id: str, request: Request):
    directory = editable_project(project_id).directory
    source = load_timeline_source(directory)
    edits = read_edits(directory)
    actor = getattr(request.state, "actor", None)
    payload = editor_payload(directory, source, edits)
    if actor is not None and not request.app.state.project_access.allows(project_id, actor, "edit", "studio"):
        shot_plan = payload.get("shot_plan")
        if isinstance(shot_plan, dict):
            shot_plan = {
                **shot_plan,
                "shots": [
                    {
                        **shot,
                        "takes": [t for t in shot.get("takes", []) if t.get("take_id") == shot.get("approved_take_id")],
                        "take_history": [],
                    }
                    for shot in shot_plan.get("shots", [])
                ],
            }
        voice_auditions = payload.get("voice_auditions")
        if isinstance(voice_auditions, dict):
            voice_auditions = {
                **voice_auditions,
                "lines": [
                    {
                        **line,
                        "takes": [t for t in line.get("takes", []) if t.get("take_id") == line.get("approved_take_id")],
                    }
                    for line in voice_auditions.get("lines", [])
                ],
            }
        payload.update(
            can_edit=False,
            notes=[],
            undo=[],
            redo=[],
            motion_history=[],
            shot_plan=shot_plan,
            voice_auditions=voice_auditions,
            asset_library=None,
            continuity=None,
        )
    return payload


@router.get("/projects/{project_id}/waveform")
def reel_waveform(project_id: str):
    return waveform(editable_project(project_id).directory)


@router.get("/projects/{project_id}/stills", response_model=list[TimelineStill])
async def reel_stills(project_id: str, frames: str, font: Literal["original", "sans", "serif", "mono"] = "original"):
    directory = editable_project(project_id).directory
    if not re.fullmatch(r"\d{1,4}(,\d{1,4}){0,35}", frames):
        raise error(422, "Request up to 36 frame numbers.")
    indices = sorted(set(map(int, frames.split(","))))
    if indices[-1] >= source_total_frames(load_timeline_source(directory)):
        raise error(422, "The requested frame is outside the reel.")
    return await filmstrip(directory, font, indices)


@router.get("/projects/{project_id}/mix/{revision}")
@router.head("/projects/{project_id}/mix/{revision}", include_in_schema=False)
async def reel_mix(project_id: str, revision: str, format: Literal["wav", "aac"] = "wav"):
    directory = editable_project(project_id).directory
    if not re.fullmatch(r"[\da-f]{20}", revision):
        raise error(404, "Audio mix not found.")
    path = directory / "audio" / f"mix-{revision}.wav"
    if not path.is_file():
        design = read_edits(directory).design
        source = load_timeline_source(directory)
        clips, total = resolve_clips(source, design)
        if audio_revision(directory, design, clips, source.score, source.score_version) != revision:
            raise error(404, "Audio mix not found.")
        async with mix_lane:
            path = await asyncio.to_thread(mixed_audio, directory, source, design, clips, total, revision)
    headers = {"Cache-Control": "private, max-age=31536000, immutable"}
    if format == "aac":
        encoded = browser_audio_path(path)
        try:
            if not encoded.is_file():
                async with mix_lane:
                    encoded = await asyncio.to_thread(browser_audio, path)
        except (OSError, subprocess.SubprocessError):
            return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, no-store"})
        return FileResponse(encoded, media_type="audio/mp4", headers=headers)
    return FileResponse(path, media_type="audio/wav", headers=headers)


@router.get("/projects/{project_id}/music-preview")
async def reel_music_preview(project_id: str, revision: int):
    directory = editable_project(project_id).directory
    stored = read_edits(directory)
    if stored.revision != revision:
        raise error(409, "Reload the latest edit before auditioning its score.")
    if stored.design.music == "none":
        raise error(422, "Choose a soundtrack to audition.")
    source = load_timeline_source(directory)
    clips, total = resolve_clips(source, stored.design)
    design = stored.design.model_copy(update={"voice_gain": 0, "music_gain": 0.6})
    key = artifact_key("audition-v1", audio_revision(directory, design, clips, source.score, source.score_version))
    async with mix_lane:
        path = await asyncio.to_thread(mixed_audio, directory, source, design, clips, total, key, music_only=True)
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, no-store"})


@router.put("/projects/{project_id}/edit", response_model=EditorSnapshot | ReelDesign)
async def save_reel_design(project_id: str, design: ReelDesign, request: Request, revision: int | None = None,
                           action: Literal["edit", "undo", "redo"] = "edit"):
    directory = editable_project(project_id).directory
    if revision is None and getattr(request.state, "actor", None) is not None:
        raise error(428, "Supply the current edit revision to save.")
    edits = read_edits(directory)
    if revision is not None and revision != edits.revision:
        raise error(409, "This reel changed in another tab. Reload to edit the latest version.")
    source = load_timeline_source(directory)
    if action != "edit":
        stack = edits.undo if action == "undo" else edits.redo
        if not stack or stack[-1] != design:
            raise error(409, "The edit history has changed. Reload the latest revision.")
    try:
        resolve_clips(source, design)
        if action == "undo":
            edits.undo.pop()
            edits.redo.append(edits.design)
        else:
            edits.undo = [*edits.undo[-19:], edits.design]
            if action == "redo":
                edits.redo.pop()
            else:
                edits.redo.clear()
        edits.design = design
        edits.revision += 1
        payload = editor_payload(directory, source, edits)
    except ValueError as exception:
        raise error(422, str(exception)) from exception
    write_json(directory / "reel-edits.json", edits)
    return payload if revision is not None else design


class ReelNoteStatus(BaseModel):
    status: Literal["open", "resolved"]


@router.patch("/projects/{project_id}/notes/{note_id}", response_model=ReelNote)
async def update_note(project_id: str, note_id: str, change: ReelNoteStatus):
    directory = editable_project(project_id).directory
    try:
        return resolve_note(directory, note_id, change.status)
    except LookupError as exception:
        raise error(404, str(exception)) from exception


@router.post("/projects/{project_id}/notes", status_code=201, response_model=ReelNote)
async def save_reel_note(project_id: str, note: ReelNoteInput):
    job = editable_project(project_id)
    try:
        return add_note(job.directory, job.output.duration, note)
    except ValueError as exception:
        raise error(422, str(exception)) from exception


@router.get("/projects/{project_id}/scene-draft", response_model=SceneDraft | None)
async def get_scene_draft(project_id: str):
    return scene_revisions.read(editable_project(project_id).directory)


@router.post("/projects/{project_id}/scene-draft", status_code=202, response_model=SceneDraft)
async def start_scene_draft(project_id: str, note_id: str, revision: int):
    job = editable_project(project_id)
    try:
        with terminal_context(job.directory.parent, project_id, f"edit-{uuid4().hex}"):
            return scene_revisions.start(job, manager.settings, note_id, revision)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except ValueError as exception:
        raise error(409, str(exception)) from exception


@router.get("/projects/{project_id}/scene-draft/{draft_id}/preview/{side}")
async def scene_draft_preview(project_id: str, draft_id: str, side: Literal["before", "after"]):
    try:
        path = scene_revisions.preview(editable_project(project_id).directory, draft_id, side)
        if not path.is_file():
            raise LookupError("Scene preview not found.")
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, no-store"})


@router.post("/projects/{project_id}/scene-draft/{draft_id}/apply", response_model=EditorSnapshot)
async def apply_scene_draft(project_id: str, draft_id: str, revision: int):
    directory = editable_project(project_id).directory
    try:
        edits = scene_revisions.apply(directory, draft_id, revision)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except ValueError as exception:
        raise error(409, str(exception)) from exception
    return editor_payload(directory, load_timeline_source(directory), edits)


@router.post("/projects/{project_id}/scene-draft/restore", response_model=EditorSnapshot)
async def restore_scene(project_id: str, revision: int):
    directory = editable_project(project_id).directory
    try:
        edits = scene_revisions.restore(directory, revision)
    except ValueError as exception:
        raise error(409, str(exception)) from exception
    return editor_payload(directory, load_timeline_source(directory), edits)


@router.get("/projects/{project_id}/shots", response_model=ShotPlan)
def get_shots(project_id: str):
    return load_shot_plan(editable_project(project_id).directory)


@router.patch("/projects/{project_id}/shots/{shot_id}/events/{event_id}", response_model=EditorSnapshot)
def update_shot_event(project_id: str, shot_id: str, event_id: str, body: ShotEventInput, revision: int):
    directory = editable_project(project_id).directory
    try:
        plan, edits = set_shot_event_frame(directory, shot_id, event_id, body.frame, revision)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except (ValueError, PermissionError) as exception:
        raise error(409, str(exception)) from exception
    return editor_payload(directory, plan, edits)


@router.post("/projects/{project_id}/shots/{shot_id}/takes", response_model=EditorSnapshot)
def add_shot_take(project_id: str, shot_id: str, body: ShotTakeInput, revision: int):
    directory = editable_project(project_id).directory
    try:
        plan, _take, edits = create_shot_take(
            directory,
            shot_id,
            revision=revision,
            treatment=body.treatment,
            duration_frames=body.duration_frames,
            label=body.label,
            note=body.note,
            asset_refs=body.asset_refs,
            look=body.look,
            approve=body.approve,
        )
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except (ValueError, PermissionError) as exception:
        raise error(409, str(exception)) from exception
    return editor_payload(directory, plan, edits)


@router.post("/projects/{project_id}/shots/{shot_id}/takes/{take_id}/approve", response_model=EditorSnapshot)
def approve_take(project_id: str, shot_id: str, take_id: str, revision: int):
    directory = editable_project(project_id).directory
    try:
        plan, edits = approve_shot_take(directory, shot_id, take_id, revision=revision)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except (ValueError, PermissionError) as exception:
        raise error(409, str(exception)) from exception
    return editor_payload(directory, plan, edits)


@router.post("/projects/{project_id}/shots/{shot_id}/restore", response_model=EditorSnapshot)
def restore_take(project_id: str, shot_id: str, revision: int):
    directory = editable_project(project_id).directory
    try:
        plan, edits = restore_shot_take(directory, shot_id, revision=revision)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except (ValueError, PermissionError) as exception:
        raise error(409, str(exception)) from exception
    return editor_payload(directory, plan, edits)


@router.post("/projects/{project_id}/shots/{shot_id}/lock", response_model=EditorSnapshot)
def lock_shot(project_id: str, shot_id: str, body: ShotLockInput, revision: int):
    directory = editable_project(project_id).directory
    try:
        plan, edits = set_shot_lock(directory, shot_id, body.locked, revision=revision)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except ValueError as exception:
        raise error(409, str(exception)) from exception
    return editor_payload(directory, plan, edits)


@router.post("/projects/{project_id}/shots/{shot_id}/draft", response_model=EditorSnapshot)
async def draft_shot_take(project_id: str, shot_id: str, body: ShotDraftInput, revision: int):
    job = editable_project(project_id)
    try:
        with terminal_context(job.directory.parent, project_id, f"edit-{uuid4().hex}"):
            plan, _take, edits = await draft_shot_take_with_antigravity(
                job, manager.settings, shot_id, body.note, revision=revision,
            )
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except (ValueError, PermissionError) as exception:
        raise error(409, str(exception)) from exception
    return editor_payload(job.directory, plan, edits)


@router.get("/projects/{project_id}/shots/{shot_id}/takes/{take_id}/preview/{side}")
async def shot_take_preview(project_id: str, shot_id: str, take_id: str, side: Literal["opening", "ending"]):
    directory = editable_project(project_id).directory
    try:
        path = await capture_take_preview(directory, shot_id, take_id, side)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except TimeoutError as exception:
        raise error(504, "The take preview timed out. Try again.") from exception
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.get("/projects/{project_id}/assets", response_model=AssetLibrary)
def get_project_assets(project_id: str):
    return load_asset_library(editable_project(project_id).directory)


@router.post("/projects/{project_id}/assets", response_model=AssetMutationResponse)
async def upload_project_asset(
    project_id: str,
    file: UploadFile = File(...),
    name: str = Form(...),
    category: AssetCategory = Form(default="product"),
    asset_id: str | None = Form(default=None),
    tags: str = Form(default=""),
    note: str = Form(default=""),
):
    directory = editable_project(project_id).directory
    max_bytes = max(1, manager.settings.studio_upload_mib) * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise error(422, f"Uploaded asset exceeds the {manager.settings.studio_upload_mib} MB upload limit.")
    tag_list = [item.strip() for item in tags.split(",") if item.strip()] if tags else []
    try:
        async with asset_lane:
            library, asset, version = await asyncio.to_thread(
                add_visual_asset, directory, name=name, category=category, content=data,
                filename=file.filename or "asset.png", asset_id=asset_id, note=note, tags=tag_list, max_bytes=max_bytes,
            )
    except (ValueError, subprocess.SubprocessError) as exception:
        if isinstance(exception, subprocess.SubprocessError):
            raise error(422, "The footage could not be processed within the studio limits.") from exception
        raise error(422, str(exception)) from exception
    return AssetMutationResponse(library=library, asset=asset, version=version)


@router.post("/projects/{project_id}/assets/looks", response_model=AssetMutationResponse)
async def save_project_look(project_id: str, body: LookAssetInput):
    directory = editable_project(project_id).directory
    try:
        async with asset_lane:
            library, asset, version = await asyncio.to_thread(
                create_look_asset, directory, name=body.name, look=body.look, asset_id=body.asset_id, note=body.note,
            )
    except ValueError as exception:
        raise error(422, str(exception)) from exception
    return AssetMutationResponse(library=library, asset=asset, version=version)


@router.get("/projects/{project_id}/assets/{asset_id}/versions/{version}/content")
def get_project_asset_content(
    project_id: str,
    asset_id: str,
    version: str,
    derivative: DerivativeKind = "original",
):
    directory = editable_project(project_id).directory
    try:
        path, media_type = resolve_asset_file(directory, asset_id, version, derivative=derivative)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.get("/projects/{project_id}/continuity", response_model=ContinuityReport)
def get_project_continuity(project_id: str):
    directory = editable_project(project_id).directory
    return evaluate_shot_continuity(directory)


@router.post("/projects/{project_id}/continuity/review", response_model=ContinuityReport)
async def review_project_continuity(project_id: str):
    job = editable_project(project_id)
    try:
        with terminal_context(job.directory.parent, project_id, f"edit-{uuid4().hex}"):
            return await review_continuity_with_antigravity(job, manager.settings)
    except ValueError as exception:
        raise error(422, str(exception)) from exception


@router.post("/projects/{project_id}/shots/{shot_id}/extend", response_model=EditorSnapshot)
def extend_shot(project_id: str, shot_id: str, body: ShotExtendInput, revision: int):
    directory = editable_project(project_id).directory
    try:
        plan, _take, edits = extend_shot_take(
            directory,
            shot_id,
            revision=revision,
            extra_frames=body.extra_frames,
            note=body.note,
        )
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except (ValueError, PermissionError) as exception:
        raise error(409, str(exception)) from exception
    return editor_payload(directory, plan, edits)


@router.get("/projects/{project_id}/voice", response_model=VoiceAuditionManifest)
def get_project_voice(project_id: str):
    return load_voice_auditions(editable_project(project_id).directory)


@router.post("/projects/{project_id}/voice/lines/{shot_id}/audition", response_model=VoiceAuditionManifest)
async def audition_project_voice_line(project_id: str, shot_id: str, body: VoiceAuditionInput):
    directory = editable_project(project_id).directory
    try:
        async with voice_lane:
            manifest, _take = await asyncio.to_thread(
                audition_voice_line, directory, shot_id, text=body.text, pronunciation=body.pronunciation,
                pause_ms=body.pause_ms, emphasis=body.emphasis, voice_scale=body.voice_scale, label=body.label,
            )
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except PermissionError as exception:
        raise error(409, str(exception)) from exception
    except ValueError as exception:
        raise error(422, str(exception)) from exception
    return manifest


@router.post("/projects/{project_id}/voice/lines/{shot_id}/takes/{take_id}/approve", response_model=EditorSnapshot)
async def approve_project_voice_line(project_id: str, shot_id: str, take_id: str, revision: int):
    directory = editable_project(project_id).directory
    try:
        plan, _manifest, edits = await asyncio.to_thread(
            approve_voice_line_take,
            directory,
            shot_id,
            take_id,
            revision=revision,
        )
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except (ValueError, PermissionError) as exception:
        raise error(409, str(exception)) from exception
    return editor_payload(directory, plan, edits)


@router.get("/projects/{project_id}/voice/lines/{shot_id}/takes/{take_id}/audio")
def get_project_voice_take_audio(project_id: str, shot_id: str, take_id: str):
    directory = editable_project(project_id).directory
    try:
        path = resolve_voice_take_audio(directory, shot_id, take_id)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.post("/projects/{project_id}/exports", status_code=202, response_model=ExportStatus, response_model_exclude_none=True)
async def export_reel(project_id: str, design: ReelDesign, request: Request, revision: int | None = None):
    directory = editable_project(project_id).directory
    if revision is None and getattr(request.state, "actor", None) is not None:
        raise error(428, "Supply the current edit revision to export.")
    if revision is not None:
        edits = read_edits(directory)
        if revision != edits.revision or design != edits.design:
            raise error(409, "Reload the latest reel before downloading.")
    return exports.start(directory, design, edited=revision is not None)


@router.get("/projects/{project_id}/exports/{revision}", response_model=ExportStatus, response_model_exclude_none=True)
def reel_export_status(project_id: str, revision: str):
    try:
        return exports.status(editable_project(project_id).directory, revision)
    except LookupError as exception:
        raise error(404, str(exception)) from exception


@router.get("/projects/{project_id}/exports/{revision}/video")
@router.head("/projects/{project_id}/exports/{revision}/video", include_in_schema=False)
def reel_export_file(project_id: str, revision: str):
    try:
        path = exports.path(editable_project(project_id).directory, revision)
        if not path.is_file():
            raise LookupError("Export not found")
        return FileResponse(path, media_type="video/mp4", filename=f"link2reel-{project_id}.mp4")
    except LookupError as exception:
        raise error(404, str(exception)) from exception


@router.post("/projects", status_code=202, response_model=StudioProjectSnapshot)
async def create_project(input: StudioCreateRequest, request: Request):
    try:
        snapshot = await manager.create(input.url, input.style, input.voice, quality_mode=input.quality_mode)
    except ValueError as exception:
        raise error(422, "Enter a valid public http or https URL.") from exception
    return await register_created_project(request, snapshot, "studio")


@router.post("/projects/inputs", status_code=202, response_model=StudioProjectSnapshot)
async def create_source_project(
    request: Request,
    source: str = Form(default=""),
    style: Literal["launch", "tech_launch", "deep_dive", "roast", "founder"] = Form(default="launch"),
    voice: Literal["Charon", "Fenrir", "Puck", "Aoede"] = Form(default="Fenrir"),
    quality_mode: Literal["strict", "draft"] = Form(default="strict"),
    files: list[UploadFile] | None = File(default=None),
    search_public: bool = Form(default=True),
):
    uploads = files or []
    if len(uploads) > 8:
        raise error(422, "Upload at most 8 files.")
    payload = []
    remaining = MAX_TOTAL_BYTES
    for upload in uploads:
        data = await upload.read(min(MAX_FILE_BYTES, remaining) + 1)
        if len(data) > MAX_FILE_BYTES:
            raise error(422, "Each uploaded file must be at most 10 MB.")
        if len(data) > remaining:
            raise error(422, "Uploaded files must total at most 30 MB.")
        remaining -= len(data)
        payload.append((upload.filename or "upload", upload.content_type or "application/octet-stream", data))
    try:
        snapshot = await manager.create_input(source, style, voice, payload, quality_mode, search_public=search_public)
    except ValueError as exception:
        raise error(422, str(exception)) from exception
    return await register_created_project(request, snapshot, "studio")


@router.post("/projects/sample", status_code=202, response_model=StudioProjectSnapshot)
async def create_sample(request: Request):
    return await register_created_project(request, await manager.create(sample_site_url(), "launch", "Fenrir", sample=True), "studio")


@router.get("/projects/{project_id}", response_model=StudioProjectSnapshot)
async def project(project_id: str, request: Request):
    try:
        snapshot = await asyncio.to_thread(lambda: manager.get(project_id).snapshot())
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    if not await can_stream(request, project_id, "studio", "edit"):
        snapshot.can_view_terminal = False
        snapshot.can_cancel = False
        snapshot.can_resume = False
    return snapshot


@router.post("/projects/{project_id}/resume", status_code=202, response_model=StudioProjectSnapshot)
async def resume_project(project_id: str, as_draft: bool = False):
    try:
        return manager.resume(project_id, as_draft=as_draft)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except ValueError as exception:
        raise error(409, str(exception)) from exception


@router.post("/projects/{project_id}/cancel", response_model=StudioProjectSnapshot)
async def cancel_project(project_id: str):
    try:
        return await manager.cancel(project_id)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    except ValueError as exception:
        raise error(409, str(exception)) from exception


@router.get("/projects/{project_id}/events")
async def project_events(project_id: str, request: Request):
    try:
        job = manager.get(project_id)
    except LookupError as exception:
        raise error(404, str(exception)) from exception
    try:
        after_id = max(0, int(request.headers.get("last-event-id") or request.query_params.get("after", "0")))
    except ValueError:
        after_id = 0

    async def stream():
        async for event in job.events.stream(after_id):
            if await request.is_disconnected() or not await can_stream(request, project_id, "studio"):
                return
            if event is None:
                yield ": projection booth heartbeat\n\n"
            else:
                yield f"id: {event.id}\ndata: {event.model_dump_json()}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/projects/{project_id}/terminal")
async def project_terminal(project_id: str, request: Request):
    if not await can_stream(request, project_id, "studio", "edit"):
        raise error(404, "Project log not found.")
    try:
        manager.get(project_id)
    except LookupError as exception:
        raise error(404, "Project log not found.") from exception
    journal = TerminalJournal(manager.settings.data_dir)
    try:
        cursor = max(0, int(request.headers.get("last-event-id") or request.query_params.get("after", "0")))
    except ValueError:
        cursor = 0

    async def stream(after):
        yield ": terminal connected\n\n"
        if after and await asyncio.to_thread(journal.history_expired, project_id, after):
            yield "event: gap\ndata: {}\n\n"
        idle = 0
        while not await request.is_disconnected():
            if not await can_stream(request, project_id, "studio", "edit"):
                return
            entries = await asyncio.to_thread(journal.read, project_id, after)
            if entries:
                idle = 0
                for entry in entries:
                    after = entry["sequence"]
                    yield f"id: {after}\ndata: {json.dumps(entry, ensure_ascii=False)}\n\n"
            else:
                idle += 1
                if idle % 15 == 0:
                    yield ": terminal heartbeat\n\n"
                await asyncio.sleep(1)

    return StreamingResponse(stream(cursor), media_type="text/event-stream",
                             headers={"Cache-Control": "private, no-cache, no-transform", "X-Accel-Buffering": "no"})


@router.put("/projects/{project_id}/grants")
async def grant_project(project_id: str, grant: ProjectGrant, request: Request):
    await update_grant(request, project_id, grant.subject, grant.role, "studio")
    return {"status": "granted"}


@router.delete("/projects/{project_id}/grants/{subject}")
async def revoke_project(project_id: str, subject: str, request: Request):
    await update_grant(request, project_id, subject, None, "studio")
    return {"status": "revoked"}


@router.get("/projects/{project_id}/download")
def download(project_id: str):
    try:
        path = manager.press_kit_zip(project_id)
        return FileResponse(path, filename=f"link2reel-{project_id}.zip")
    except LookupError as exception:
        raise error(409, str(exception)) from exception
