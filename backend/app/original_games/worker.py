"""Autonomous HTML5 Game Studio background orchestrator: plan -> engineer workspace -> Playwright QA + visual critic."""
import asyncio
import errno
import json
import logging
import secrets
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

from app.config import get_settings
from app.studio.antigravity import AntigravityError, AntigravityProvider
from app.studio.reel_skills import skilled_prompt
from app.studio.terminal import terminal_context, terminal_event

from . import storage
from .bundler import bundle_game_html
from .qa_runner import verify_game_html
from .spec import BuildArtifact, BuildRequest, Contract, GameBlueprint, Package, QASummary, VisualCritique
from .studio_kit import prepare_game_workspace

logger = logging.getLogger(__name__)


class StaleRevisionError(RuntimeError):
    pass


class RevisionContext(Contract):
    draft_id: str
    base_revision: int
    instructions: str
    base_html: str


class BuildProgress(Contract):
    blueprint: GameBlueprint | None = None
    revision_context: RevisionContext | None = None
    repairs_used: int = 0


def _blueprint_prompt(request: BuildRequest, rev: RevisionContext | None) -> str:
    payload = {
        "brief": request.brief,
        "difficulty": request.difficulty,
        "genre_hint": request.preference,
        "world_hint": request.world,
    }
    if rev:
        payload["revision_instructions"] = rev.instructions
        heading = (
            "Plan a focused delta GameBlueprint update for this revision, preserving the existing core architecture, "
            "controls, and aesthetic while integrating the requested additions cleanly.\n"
        )
    else:
        heading = (
            "Design an extraordinary standalone browser game blueprint matching this request. "
            "Choose the best rendering_stack (canvas2d, webgl2, or threejs for 3D) and camera_view. "
            "Include vivid art direction, Web Audio sound/music cues, clear controls, and qa_scenarios.\n"
        )
    return skilled_prompt(
        "game_blueprint",
        heading + json.dumps(payload, ensure_ascii=False),
    )


def _studio_prompt(workspace: Path, blueprint: GameBlueprint, rev: RevisionContext | None, repair_note: str | None) -> str:
    lines = [
        f"You are engineering '{blueprint.title}' in workspace `{workspace}`.",
        "Read `blueprint.json`, `brief.txt`, `skills/CRAFT.md`, and inspect `kit/runtime-kit.js` (and `vendor/three.min.js` if present).",
    ]
    if rev:
        lines.append(
            f"IMPORTANT REVISION TASK: `src/index.html` holds the already-bundled working HTML5 game. Read `revision.txt` "
            f"({rev.instructions!r}) and surgically patch or refactor `src/index.html` so all working controls, HUD, audio, "
            "and gameplay stay intact while adding the requested improvements."
        )
    if repair_note:
        lines.append(
            "IMPORTANT QA REPAIR TURN: Inspect `.qa/qa-sheet.png` using read_file and fix EVERY issue listed below:\n"
            + repair_note
        )
    lines.append(
        "Author clean modular code under `src/` using classic `<script src='../kit/runtime-kit.js'></script>` and "
        f"`<script src='./game.js'></script>`, run `{sys.executable} qa/smoke_test.py src/index.html` (creating `qa-title.png` "
        "and `qa-active.png` in workspace), view your captured screenshots with `read_file` to judge art/HUD/contrast quality "
        "yourself, polish until it looks and plays like an indie release, write the `BuildArtifact` metadata to `artifact.json` "
        "in the workspace root, and emit the raw `BuildArtifact` JSON (with no surrounding prose or markdown fences)."
    )
    return skilled_prompt("game_studio", "\n\n".join(lines))


def _critic_prompt(blueprint: GameBlueprint, qa_snapshots: list[dict]) -> str:
    return skilled_prompt(
        "game_visual_critic",
        "Inspect the attached 2x2 gameplay contact sheet (~2 seconds of automated playtest across `01 Title`, `02 Start`, "
        "`03 Active`, `04 Restart / Late`, with labels placed in separate header strips above each 640x360 frame). "
        "Judge visual craft, silhouette readability, HUD contrast/non-clipping, responsive gameplay action across panels, "
        "and early-game alignment with the brief (do not penalize absence of late-game waves or bosses within this 2s capture). "
        "Set passed=true only if visual_craft >= 8, readability >= 8, gameplay_dynamism >= 8, all scores >= 7, and zero defects remain.\n"
        + json.dumps({
            "title": blueprint.title,
            "genre": blueprint.genre,
            "objective": blueprint.objective,
            "visual_direction": blueprint.visual_direction,
            "qa_snapshots": qa_snapshots,
        }, ensure_ascii=False),
    )


async def build_package(row, lease):
    build_id = row["id"]
    settings = get_settings()
    request = BuildRequest.model_validate_json(row["brief"])
    progress = BuildProgress.model_validate_json(row["checkpoint"])
    rev = progress.revision_context

    if rev:
        if not await asyncio.to_thread(storage.is_revision_current, rev.draft_id, row["owner"], rev.base_revision):
            raise StaleRevisionError("Draft was modified concurrently before this revision started; reload the latest revision and try again.")
        await terminal_event("sources", "status", f"Preparing AI revision #{rev.base_revision + 1}: {rev.instructions[:140]}")
    else:
        await terminal_event("sources", "status", f"Read {len(request.brief):,} characters for this game brief.")

    blueprint_provider = AntigravityProvider(settings.model_copy(update={
        "antigravity_timeout_seconds": settings.original_game_design_timeout_seconds,
    }))
    studio_provider = AntigravityProvider(settings)

    if progress.blueprint is None:
        await terminal_event("game_blueprint", "status", "Planning game architecture, mechanics, visuals, and audio.")
        raw_blueprint = await blueprint_provider.generate(
            _blueprint_prompt(request, rev),
            stage="game_blueprint",
            schema=GameBlueprint,
        )
        progress.blueprint = GameBlueprint.model_validate_json(raw_blueprint)
        if not await asyncio.to_thread(storage.checkpoint, build_id, lease, progress):
            return
        await terminal_event(
            "game_blueprint",
            "result",
            f"Planned {progress.blueprint.genre} ({progress.blueprint.rendering_stack} / {progress.blueprint.camera_view}).",
        )

    blueprint = progress.blueprint
    workspace = Path(tempfile.mkdtemp(prefix=f"game-studio-{build_id[:8]}-"))
    try:
        prepare_game_workspace(
            workspace,
            request.brief,
            blueprint,
            existing_html=rev.base_html if rev else None,
            revision_instructions=rev.instructions if rev else None,
        )
        repair_note: str | None = None
        last_artifact: BuildArtifact | None = None
        max_rounds = settings.game_studio_repair_rounds

        for attempt in range(max_rounds + 1):
            await terminal_event(
                "repair" if attempt else "game_studio",
                "status",
                "Fixing QA and visual critic findings in workspace." if attempt else "Engineering game code and running in-workspace tests.",
            )
            artifact: BuildArtifact | None = None
            try:
                artifact = BuildArtifact.model_validate_json(await studio_provider.run_game_studio(
                    _studio_prompt(workspace, blueprint, rev, repair_note),
                    workspace,
                    stage="repair" if attempt else "game_studio",
                    schema=BuildArtifact,
                    timeout_seconds=settings.game_studio_timeout_seconds,
                ))
            except ValueError as schema_err:
                manifest = workspace / "artifact.json"
                if manifest.is_file():
                    try:
                        artifact = BuildArtifact.model_validate_json(manifest.read_text(encoding="utf-8"))
                    except ValueError:
                        artifact = None
                if artifact is None:
                    artifact = last_artifact
                if artifact is None:
                    if attempt >= max_rounds:
                        raise
                    await terminal_event("repair", "status", f"BuildArtifact validation failed ({schema_err}). Scheduling repair pass.")
                    repair_note = f"Final output failed BuildArtifact schema validation: {schema_err}. Write valid `artifact.json` and emit matching raw JSON."
                    continue
            last_artifact = artifact

            await terminal_event("package", "status", "Bundling self-contained HTML5 package and CSP guards.")
            try:
                bundled_html = await asyncio.to_thread(bundle_game_html, workspace, artifact.entry_file)
            except ValueError as bundle_err:
                if attempt >= max_rounds:
                    raise RuntimeError(f"Bundling failed after repairs: {bundle_err}") from bundle_err
                repair_note = f"Bundling failed: {bundle_err}"
                continue

            await terminal_event("playtest", "status", "Running independent sandboxed Playwright behavioral verification.")
            qa_report = await verify_game_html(bundled_html, workspace, scenarios=blueprint.qa_scenarios)
            if not qa_report.passed:
                summary = "; ".join(qa_report.issues[:5])
                if attempt >= max_rounds:
                    raise RuntimeError(f"Playwright verification failed: {summary}")
                await terminal_event("repair", "status", f"Playwright found issues ({summary[:180]}). Scheduling polish pass.")
                repair_note = "Playwright QA failures:\n- " + "\n- ".join(qa_report.issues)
                continue

            await terminal_event("visual_review", "status", "Reviewing gameplay contact sheet with multimodal visual critic.")
            critique = VisualCritique.model_validate_json(await blueprint_provider.generate(
                _critic_prompt(blueprint, qa_report.qa_snapshots),
                pictures=(qa_report.contact_sheet_path,),
                stage="visual_review",
                schema=VisualCritique,
            ))
            scores = critique.scores
            accepted = (
                critique.passed
                and all(score >= 7 for score in scores.values())
                and min(scores["visual_craft"], scores["readability"], scores["gameplay_dynamism"]) >= 8
            )
            if not accepted:
                detail = "; ".join(critique.issues[:5]) or f"Scores below threshold: {scores}"
                if attempt >= max_rounds:
                    raise RuntimeError(f"Visual critic did not approve build: {detail}")
                await terminal_event("repair", "status", f"Visual critic requested polish ({detail[:180]}).")
                repair_note = f"Visual critic scores: {scores}\nIssues:\n- " + "\n- ".join(critique.issues)
                continue

            await terminal_event("playtest", "result", f"Playwright QA & visual critic passed (scores={scores}).")
            package = Package(
                build_id=build_id,
                title=artifact.title,
                premise=artifact.premise,
                objective=artifact.objective,
                genre=artifact.genre,
                controls=artifact.controls,
                html=bundled_html,
                thumbnail_url=qa_report.thumbnail_data_url,
                qa_summary=QASummary(
                    verified_frames=qa_report.verified_frames,
                    console_errors=qa_report.console_errors,
                    canvas_changed=qa_report.canvas_changed,
                    critic_scores=scores,
                    repair_rounds=attempt,
                ),
            )
            await terminal_event("package", "status", "Saving verified HTML5 game package.")
            await asyncio.to_thread(
                storage.complete,
                build_id,
                lease,
                row["owner"],
                package,
                rev.model_dump() if rev else None,
            )
            return
    finally:
        await asyncio.to_thread(shutil.rmtree, workspace, True)


def retryable_failure(failure):
    if isinstance(failure, AntigravityError):
        return failure.category in {"timeout", "deadline", "transient", "protocol"}
    if isinstance(failure, sqlite3.OperationalError):
        return (getattr(failure, "sqlite_errorcode", 0) & 255) in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}
    if isinstance(failure, OSError):
        return isinstance(failure, (TimeoutError, ConnectionError)) or failure.errno in {errno.EAGAIN, errno.EBUSY, errno.EIO, errno.ETIMEDOUT}
    return False


def failure_message(failure):
    if isinstance(failure, AntigravityError):
        if failure.category in {"timeout", "deadline"}:
            return "Antigravity exceeded the studio build deadline."
        if failure.category == "transient":
            return "Antigravity is temporarily unavailable."
        return str(failure)
    if isinstance(failure, TimeoutError):
        return "The current build stage reached its deadline."
    if isinstance(failure, (OSError, sqlite3.Error)):
        return "The game worker encountered a temporary service or storage problem." if retryable_failure(failure) else "The game worker could not access its resources."
    if isinstance(failure, (RuntimeError, ValueError)):
        return str(failure) or "The game worker could not finish this build."
    return "The game worker could not finish this build."


async def process(row, lease):
    build_id = row["id"]
    root = get_settings().data_dir
    with terminal_context(root, f"build:{build_id}", lease):
        task = asyncio.create_task(build_package(row, lease))
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=1)
                if not task.done() and not await asyncio.to_thread(storage.renew, build_id, lease):
                    return
            await task
        except asyncio.CancelledError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await asyncio.to_thread(storage.finish, build_id, lease, "queued")
            raise
        except Exception as failure:
            message = failure_message(failure)
            recoverable = retryable_failure(failure)
            retry = await asyncio.to_thread(storage.schedule_retry, build_id, lease, message) if recoverable else None
            if retry:
                count, delay = retry
                await terminal_event("resume", "status", f"{message} Auto-continue {count}/{len(storage.AUTO_RETRY_DELAYS)} in {delay}s.")
            else:
                code = "stale_revision" if isinstance(failure, StaleRevisionError) else ("retries_exhausted" if recoverable else "failed")
                if not isinstance(failure, (RuntimeError, ValueError, OSError, sqlite3.Error)):
                    logger.exception("Unexpected original game build failure")
                if await asyncio.to_thread(storage.finish, build_id, lease, "failed", message, code):
                    await terminal_event("build", "error", message, stream="stderr")
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def run_game_builds():
    while True:
        lease = secrets.token_hex(16)
        try:
            row = await asyncio.to_thread(storage.claim, lease)
            if row is None:
                await asyncio.sleep(.75)
                continue
            await process(row, lease)
        except (OSError, sqlite3.Error):
            logger.exception("Original game storage is unavailable")
            await asyncio.sleep(3)
