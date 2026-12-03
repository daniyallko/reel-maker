import asyncio
import re
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel

from app.config import get_settings
from app.schemas import ProjectStatus
from app.studio.audio import MUSIC_BY_STYLE, MUSIC_DIR
from app.studio.html_reel import (
    ReelDesign, ReelExports, ReelNoteInput, add_note, editor_payload, frame_document,
    has_motion, load_board, read_edits, write_json,
)
from app.studio.reel_stills import filmstrip
from app.studio.reel_timeline import FPS, audio_revision, mixed_audio, resolve_clips, waveform
from app.studio.jobs import StudioJobManager
from app.studio.sources import MAX_FILE_BYTES
from app.studio.renderer import SFX_FILES
from app.studio.urls import sample_site_url

router = APIRouter(prefix="/api/studio")
manager = StudioJobManager(get_settings())
exports = ReelExports()
mix_lane = asyncio.Lock()


class StudioCreateRequest(BaseModel):
    url: str
    style: Literal["launch", "tech_launch", "deep_dive", "roast", "founder"] = "launch"
    voice: Literal["Charon", "Fenrir", "Puck", "Aoede"] = "Fenrir"
    quality_mode: Literal["strict", "draft"] = "strict"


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
        "Cache-Control": "private, max-age=300",
    })


@router.get("/projects/{project_id}/edit")
def reel_editor(project_id: str):
    directory = editable_project(project_id).directory
    board = load_board(directory)
    return editor_payload(directory, board, read_edits(directory))


@router.get("/projects/{project_id}/waveform")
def reel_waveform(project_id: str):
    return waveform(editable_project(project_id).directory)


@router.get("/projects/{project_id}/stills")
async def reel_stills(project_id: str, frames: str, font: Literal["original", "sans", "serif", "mono"] = "original"):
    directory = editable_project(project_id).directory
    if not re.fullmatch(r"\d{1,4}(,\d{1,4}){0,35}", frames):
        raise error(422, "Request up to 36 frame numbers.")
    indices = sorted(set(map(int, frames.split(","))))
    if indices[-1] >= round(load_board(directory).duration * FPS):
        raise error(422, "The requested frame is outside the reel.")
    return await filmstrip(directory, font, indices)


@router.get("/projects/{project_id}/mix/{revision}")
async def reel_mix(project_id: str, revision: str):
    directory = editable_project(project_id).directory
    if not re.fullmatch(r"[\da-f]{20}", revision):
        raise error(404, "Audio mix not found.")
    path = directory / "audio" / f"mix-{revision}.wav"
    if not path.is_file():
        design = read_edits(directory).design
        board = load_board(directory)
        clips, total = resolve_clips(board, design)
        if audio_revision(directory, design, clips) != revision:
            raise error(404, "Audio mix not found.")
        async with mix_lane:
            path = await asyncio.to_thread(mixed_audio, directory, board, design, clips, total, revision)
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.put("/projects/{project_id}/edit")
async def save_reel_design(project_id: str, design: ReelDesign, revision: int | None = None):
    directory = editable_project(project_id).directory
    edits = read_edits(directory)
    if revision is not None and revision != edits.revision:
        raise error(409, "This reel changed in another tab. Reload to edit the latest version.")
    board = load_board(directory)
    try:
        resolve_clips(board, design)
        edits.design = design
        edits.revision += 1
        payload = editor_payload(directory, board, edits)
    except ValueError as exception:
        raise error(422, str(exception)) from exception
    write_json(directory / "reel-edits.json", edits)
    return payload if revision is not None else design


@router.post("/projects/{project_id}/notes", status_code=201)
async def save_reel_note(project_id: str, note: ReelNoteInput):
    job = editable_project(project_id)
    try:
        return add_note(job.directory, job.output.duration, note)
    except ValueError as exception:
        raise error(422, str(exception)) from exception


@router.post("/projects/{project_id}/exports", status_code=202)
async def export_reel(project_id: str, design: ReelDesign, revision: int | None = None):
    directory = editable_project(project_id).directory
    if revision is not None:
        edits = read_edits(directory)
        if revision != edits.revision or design != edits.design:
            raise error(409, "Reload the latest reel before downloading.")
    return exports.start(directory, design, edited=revision is not None)


@router.get("/projects/{project_id}/exports/{revision}")
def reel_export_status(project_id: str, revision: str):
    try:
        return exports.status(editable_project(project_id).directory, revision)
    except LookupError as exception:
        raise error(404, str(exception)) from exception


@router.get("/projects/{project_id}/exports/{revision}/video")
def reel_export_file(project_id: str, revision: str):
    try:
        path = exports.path(editable_project(project_id).directory, revision)
        if not path.is_file():
            raise LookupError("Export not found")
        return FileResponse(path, media_type="video/mp4", filename=f"link2reel-{project_id}.mp4")
    except LookupError as exception:
        raise error(404, str(exception)) from exception


@router.post("/projects", status_code=202)
async def create_project(input: StudioCreateRequest):
    try:
        return await manager.create(input.url, input.style, input.voice, quality_mode=input.quality_mode)
    except ValueError as exception:
        raise error(422, "Enter a valid public http or https URL.") from exception


@router.post("/projects/inputs", status_code=202)
async def create_source_project(
    source: str = Form(default=""),
    style: Literal["launch", "tech_launch", "deep_dive", "roast", "founder"] = Form(default="launch"),
    voice: Literal["Charon", "Fenrir", "Puck", "Aoede"] = Form(default="Fenrir"),
    quality_mode: Literal["strict", "draft"] = Form(default="strict"),
    files: list[UploadFile] | None = File(default=None),
):
    uploads = files or []
    if len(uploads) > 8:
        raise error(422, "Upload at most 8 files.")
    payload = []
    for upload in uploads:
        data = await upload.read(MAX_FILE_BYTES + 1)
        payload.append((upload.filename or "upload", upload.content_type or "application/octet-stream", data))
    try:
        return await manager.create_input(source, style, voice, payload, quality_mode)
    except ValueError as exception:
        raise error(422, str(exception)) from exception


@router.post("/projects/sample", status_code=202)
async def create_sample():
    return await manager.create(sample_site_url(), "launch", "Fenrir", sample=True)


@router.get("/projects/{project_id}")
def project(project_id: str):
    try:
        return manager.get(project_id).snapshot()
    except LookupError as exception:
        raise error(404, str(exception)) from exception


@router.post("/projects/{project_id}/resume", status_code=202)
async def resume_project(project_id: str):
    try:
        return manager.resume(project_id)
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
        after_id = max(0, int(request.headers.get("last-event-id", "0")))
    except ValueError:
        after_id = 0

    async def stream():
        async for event in job.events.stream(after_id):
            if await request.is_disconnected():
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


@router.get("/projects/{project_id}/download")
def download(project_id: str):
    try:
        path = manager.press_kit_zip(project_id)
        return FileResponse(path, filename=f"link2reel-{project_id}.zip")
    except LookupError as exception:
        raise error(409, str(exception)) from exception
