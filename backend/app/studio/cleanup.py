"""Expire explicitly disposable Studio files inside the configured data directory."""
import asyncio
import logging
import re
import sqlite3
import stat
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from app.project_access import PROJECT_ID

RETENTION_SECONDS = 24 * 60 * 60
SWEEP_SECONDS = 15 * 60
EXPORT_PART = re.compile(r"([0-9a-f]{20})-([0-9a-f]{32})\.part\.(?:mp4|ass)")
TIMELINE_FRAME = re.compile(r"\d+\.webp")
TIMELINE_REVISION = re.compile(r"[0-9a-f]{20}")
AUDIO_CACHE = re.compile(r"(?:score-[0-9a-f]{20}\.wav|waveform-[0-9a-f]{20}\.json)")
RENDER_FRAME = re.compile(r"frame-\d{6}\.png")
SHOT_PREVIEW = re.compile(r"[0-9a-f]{20}-(?:opening|ending)\.webp")
IMAGE_CLIP = re.compile(r"(?:push-v1-[0-9a-f]{64}|tmp[a-z0-9_]{8})\.mp4")
ASSET_WORK = re.compile(r"\.asset-upload-[a-z0-9_]{8}")
logger = logging.getLogger(__name__)


@dataclass
class CleanupResult:
    files: int = 0
    bytes: int = 0
    failures: int = 0


def _entries(directory: Path):
    try:
        if stat.S_ISDIR(directory.lstat().st_mode):
            yield from directory.iterdir()
    except FileNotFoundError:
        return


def _directories(directory: Path, pattern):
    for path in _entries(directory):
        try:
            if pattern.fullmatch(path.name) and stat.S_ISDIR(path.lstat().st_mode):
                yield path
        except FileNotFoundError:
            continue


def _timeline_stills(project: Path):
    for revision in _directories(project / "timeline-stills", TIMELINE_REVISION):
        yield from (path for path in _entries(revision) if TIMELINE_FRAME.fullmatch(path.name))


def _complete_studio(project: Path) -> bool:
    output = project / "output"
    if output.is_symlink() or not _published_file(output / "studio-output.json"):
        return False
    return _published_file(output / "trailer.mp4") or _published_file(project / "motion.txt")


def _published_file(path: Path) -> bool:
    try:
        entry = path.lstat()
        return stat.S_ISREG(entry.st_mode) and entry.st_size > 0
    except FileNotFoundError:
        return False


def _export_parts(state: Path, now: float):
    queue = state / "exports.sqlite3"
    try:
        active = set()
        if queue.is_symlink():
            return
        if queue.is_file():
            with closing(sqlite3.connect(f"{queue.as_uri()}?mode=ro", uri=True)) as db:
                active.update(db.execute("""SELECT project, revision, owner FROM exports
                                          WHERE status='running' AND lease_until>?""", (now,)))
    except sqlite3.Error:
        logger.warning("Skipping partial exports because their queue could not be read.", exc_info=True)
        return
    for project in _directories(state, PROJECT_ID):
        for path in _entries(project / "exports"):
            match = EXPORT_PART.fullmatch(path.name)
            if match and (project.name, *match.groups()) not in active:
                yield path


def _candidates(root: Path, now: float):
    for project in _directories(root, PROJECT_ID):
        yield from _timeline_stills(project)
        for asset in _directories(project / "assets", PROJECT_ID):
            for staging in _directories(asset, ASSET_WORK):
                yield from _entries(staging)
        yield from (path for path in _entries(project / "audio") if AUDIO_CACHE.fullmatch(path.name))
        if _complete_studio(project):
            yield from (path for path in _entries(project / "frames") if RENDER_FRAME.fullmatch(path.name))
    state = root / ".studio-state"
    if not state.is_symlink():
        yield from _export_parts(state, now)
        for project in _directories(state, PROJECT_ID):
            yield from (path for path in _entries(project / "shot-previews") if SHOT_PREVIEW.fullmatch(path.name))
            yield from (path for path in _entries(project / "image-clips") if IMAGE_CLIP.fullmatch(path.name))


def _expire(root: Path, candidates, cutoff: float, apply: bool) -> CleanupResult:
    result = CleanupResult()
    for path in candidates:
        try:
            item = path.lstat()
            if not stat.S_ISREG(item.st_mode) or item.st_mtime > cutoff or not path.resolve().is_relative_to(root):
                continue
            if apply:
                path.unlink()
            result.files += 1
            result.bytes += item.st_size
        except FileNotFoundError:
            continue
        except OSError:
            result.failures += 1
            logger.warning("Could not expire Studio cache file %s", path.name, exc_info=True)
    return result


def cleanup_storage(root: Path, *, apply: bool = False) -> CleanupResult:
    root = root.resolve()
    now = time.time()
    return _expire(root, _candidates(root, now), now - RETENTION_SECONDS, apply)


def cleanup_stills(root: Path, days: int, apply: bool) -> CleanupResult:
    root = root.resolve()
    stills = (path for project in _directories(root, PROJECT_ID) for path in _timeline_stills(project))
    return _expire(root, stills, time.time() - days * RETENTION_SECONDS, apply)


async def run_storage_cleanup(root: Path):
    from app.studio.terminal import TerminalJournal

    while True:
        try:
            result = await asyncio.to_thread(cleanup_storage, root, apply=True)
            await asyncio.to_thread(TerminalJournal(root).expire)
            if result.files or result.failures:
                logger.info("Studio storage cleanup removed %d files (%d bytes), with %d failures",
                            result.files, result.bytes, result.failures)
        except OSError:
            logger.warning("Studio storage cleanup could not scan the data directory.", exc_info=True)
        await asyncio.sleep(SWEEP_SECONDS)
