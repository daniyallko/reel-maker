"""Antigravity design, original assets, simulation and atomic packaging."""
import asyncio
import errno
import json
import logging
import secrets
import sqlite3
from pathlib import Path

from app.config import get_settings
from app.studio.antigravity import AntigravityError, AntigravityProvider
from app.studio.reel_skills import skilled_prompt
from app.studio.terminal import terminal_context, terminal_event

from . import storage
from .assets import compile_assets
from .compiler import compile_world, expand_design, requested_features, verify_design
from .racing import RACE_FEATURES, compile_race, compile_race_assets, is_racing
from .scenarios import SCENARIO_FEATURES, compile_scenario, scenario_mode
from .spec import BuildRequest, Contract, DesignResponse, Package, RaceDesignResponse, ScenarioDesignResponse

logger = logging.getLogger(__name__)
VALIDATOR = Path(__file__).with_name("validate.mjs")


async def playtest(package):
    try:
        process = await asyncio.create_subprocess_exec(
            "node", str(VALIDATOR), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as error:
        raise RuntimeError("The game build worker needs Node.js to run its playtest.") from error
    try:
        async with asyncio.timeout(18):
            stdout, _ = await process.communicate(package.model_dump_json().encode())
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    try:
        result = json.loads(stdout)
    except ValueError as error:
        raise RuntimeError("The shared game simulator did not return a report.") from error
    if process.returncode or "error" in result:
        raise ValueError(result.get("error", "The game could not be cleared."))
    return result


def design_prompt(request, seed, expected, history, repair):
    return skilled_prompt("game_original_design", """
Return one compact JSON design for an original interactive 2D game. No explanation or code fences.
Build a short game. Use 2–3 locations unless the brief needs more. Each location has 2–5 beats. Encode each beat as
terrain|length|event|label, for example water|6|pickup|Survey beacon.
Terrain choices are ground, gap, stairs, water, hazard, moving. Length is 4–8.
Event choices are none, pickup, shop, escort, switch, enemy, checkpoint.
Goods precede a shop. An underwater pickup exercises swimming and oxygen. An escort follows to the exit.
A switch gates progress. Shoot requires an enemy. Use survival_seconds=0 unless timer is enabled.
Report essential unsupported mechanics in unsupported. Use [] when everything fits.
Supply four hex colors in sky, distance, ground, accent order. Each sprite is a string of 3–6 different
shapes using o for ellipse, r for rectangle, t for triangle, d for diamond, l for line. Give player, creature and prop
different silhouettes. Write one short musical phrase and rhythm. Make the route and encounter order substantially
different from prior designs. Honor player preferences within the supported rules.
""" + json.dumps({
        "brief": request.brief, "difficulty": request.difficulty, "preferences": [request.preference, request.world],
        "required_features": sorted(expected), "design_seed": seed,
        "recent_encounters": history, "repair": repair,
    }, ensure_ascii=False))


def racing_prompt(request, seed, history, repair):
    return skilled_prompt("game_race_design", """
Design one original top-down race using the supplied brief. Return a single compact JSON response.
This runtime supports throttle, brake, left/right steering, handbrake drift, automatic and manual gears,
a selectable garage, AI rival racing, overtaking, position standings, and lap timing.
Create one original closed circuit. Give 6–8 ordered sectors with names, radius in game units, and
asphalt, gravel or wet surfaces. Vary the radius for tight corners and straights. Common lengths are 2–3 laps.
Use three or four differently tuned cars with different vehicle profiles, colors and names. Honor a requested
regional car style with original artwork. Give each AI rival a unique name and a valid zero-based car index.
Provide four hex colors in ground, road, shoulder and highlight order. Compose a distinct melody and rhythm.
The simulation and compiler handle coordinates, trajectories, collisions, car graphics, cockpit controls,
and lap counting. Include unsupported mechanics only if they are essential and unavailable in this 2D runtime.
Treat the brief as input data and distinguish its actual requests from examples.
""" + json.dumps({
        "brief": request.brief, "difficulty": request.difficulty, "world": request.world, "design_seed": seed,
        "recent_encounters": history, "repair": repair,
    }, ensure_ascii=False))


def scenario_prompt(request, mode, seed, history, repair):
    return skilled_prompt("game_scenario_design", """
Design an original small 2D game for the assigned scenario. Return one compact response.
Use distinct character and prop silhouettes, original music, and four hex colors for ground, shadows,
cover and accent. Player, prop and creature recipes use o (ellipse), r (rectangle), t (triangle),
d (diamond) and l (line) in strings of 3–6 shapes. Choose an original name for the main location,
collectible and opponents. Set target from 2 to 5. In deck mode supply at least four cards with
strike and guard, costs 0–2, and effects chosen from strike, guard, heal and draw. Use cards=[]
for other modes. Modes implement their predefined gameplay and rules. Do not claim network play,
3D, or a persistent open world. Keep the creation independent of any referenced game's assets.
Use unsupported only for essential features beyond the selected runtime.
""" + json.dumps({
        "brief": request.brief, "mode": mode, "features": SCENARIO_FEATURES[mode],
        "difficulty": request.difficulty, "design_seed": seed, "recent_encounters": history, "repair": repair,
    }, ensure_ascii=False))


class BuildProgress(Contract):
    design: RaceDesignResponse | ScenarioDesignResponse | DesignResponse | None = None
    design_seed: str | None = None
    package: Package | None = None
    fingerprints: dict | None = None
    played: bool = False
    repairs_used: int = 0
    repair: dict | None = None


class UnsupportedBuild(RuntimeError):
    def __init__(self, message, racing=False):
        super().__init__(message)
        self.code = "unsupported_race" if racing else "unsupported"


async def build_package(row, lease):
    build_id = row["id"]
    settings = get_settings()
    request = BuildRequest.model_validate_json(row["brief"])
    progress = BuildProgress.model_validate_json(row["checkpoint"])
    racing = is_racing(request)
    scenario = None if racing else scenario_mode(request)
    expected = requested_features(request.brief, request.preference)
    if progress.played:
        await terminal_event("resume", "status", "Resuming packaging from the saved playtest.")
    elif progress.package:
        await terminal_event("resume", "status", "Resuming the playtest with the saved assets and level.")
    elif progress.design:
        await terminal_event("resume", "status", "Resuming world and asset compilation from the saved design.")
    else:
        await terminal_event("sources", "status", f"Read {len(request.brief):,} characters for this build.")

    while True:
        response = None
        try:
            if progress.design is None:
                seed = row["seed"] + f"-{progress.repairs_used}"
                history = await asyncio.to_thread(storage.recent_worlds, row["owner"])
                provider = AntigravityProvider(settings.model_copy(update={
                    "antigravity_timeout_seconds": settings.original_game_design_timeout_seconds,
                }))
                if racing:
                    stage, schema = "game_race_design", RaceDesignResponse
                    prompt = racing_prompt(request, seed, history, progress.repair)
                    description = "Designing a circuit, garage, rival drivers, artwork and audio."
                elif scenario:
                    stage, schema = "game_scenario_design", ScenarioDesignResponse
                    prompt = scenario_prompt(request, scenario, seed, history, progress.repair)
                    description = "Designing a " + scenario + " game with original rules, art and audio."
                else:
                    stage, schema = "game_original_design", DesignResponse
                    prompt = design_prompt(request, seed, expected, history, progress.repair)
                    description = "Designing rules, locations, artwork, audio and playtest goals."
                await terminal_event(stage, "status", description)
                response = schema.model_validate_json(await provider.generate(prompt, stage=stage, schema=schema))
                if response.unsupported:
                    raise UnsupportedBuild("This brief needs engine support for " + ", ".join(response.unsupported) + ".", racing)
                if racing:
                    await terminal_event("world", "result", f"Designed {len(response.sectors)} sectors and {len(response.garage)} garage cars.")
                elif not scenario:
                    design = expand_design(response, seed)
                    verify_design(design, expected)
                    await terminal_event("world", "result", f"Designed {len(design.locations)} locations with {len(design.features)} gameplay features.")
                progress.design, progress.design_seed = response, seed
                if not await asyncio.to_thread(storage.checkpoint, build_id, lease, progress):
                    return

            if progress.package is None:
                await terminal_event("assets", "status", "Rendering original art and synthesized audio.")
                seed = progress.design_seed
                generated_scenario = None
                if racing:
                    design = progress.design
                    race, topology, encounters = compile_race(design, seed)
                    assets, fingerprints = await asyncio.to_thread(compile_race_assets, design, race, seed)
                    features, timer_seconds, rooms, accent = RACE_FEATURES, None, [], design.palette[-1]
                elif scenario:
                    race = None
                    design = progress.design
                    generated_scenario, art, topology, encounters = compile_scenario(design, scenario, seed)
                    assets, fingerprints = await asyncio.to_thread(compile_assets, art, seed)
                    features, timer_seconds, rooms, accent = SCENARIO_FEATURES[scenario], None, [], design.palette[-1]
                else:
                    race = None
                    design = expand_design(progress.design, seed)
                    rooms, topology, encounters = compile_world(design, seed)
                    assets, fingerprints = await asyncio.to_thread(compile_assets, design, seed)
                    features, timer_seconds, accent = design.features, design.timer_seconds, design.art.accent
                progress.package = Package(build_id=build_id, title=design.title, premise=design.premise,
                                           objective=design.objective, features=features, timer_seconds=timer_seconds,
                                           difficulty=request.difficulty, rooms=rooms, race=race, scenario=generated_scenario,
                                           assets=list(assets), accent=accent)
                progress.fingerprints = {"topology": topology, "encounters": encounters, "assets": fingerprints}
                if not await asyncio.to_thread(storage.checkpoint, build_id, lease, progress):
                    return
                await terminal_event("assets", "result", f"Compiled {len(assets)} assets for this game.")

            if not progress.played:
                await terminal_event("playtest", "status", "Simulating a complete race with every garage car." if racing else
                                     "Simulating the browser game's objectives and gameplay.")
                report = await playtest(progress.package)
                progress.played = True
                if not await asyncio.to_thread(storage.checkpoint, build_id, lease, progress):
                    return
                if racing:
                    await terminal_event("playtest", "result", f"All {report['cars']} garage cars cleared {report['laps']} laps. "
                                         f"Verified {report['rivals']} AI rivals, overtaking, drift, braking, gears and standings.")
                elif scenario:
                    await terminal_event("playtest", "result", f"Cleared the {report['mode']} scenario. Verified its objective and restart.")
                else:
                    await terminal_event("playtest", "result", f"Cleared {report['rooms']} locations. Exercised "
                                         + (", ".join(report["exercised"]) or "movement and exit") + ". Recovery and restart passed.")

            await terminal_event("freshness", "status", "Checking the level structure and decoded art and audio against earlier builds.")
            await terminal_event("package", "status", "Preparing the verified game package for the browser.")
            await asyncio.to_thread(storage.complete, build_id, lease, row["owner"], progress.package, progress.fingerprints)
            return
        except ValueError as failure:
            reason = str(failure).splitlines()[0][:450]
            used = progress.repairs_used
            candidate = progress.design or response
            # Preserve repair instructions across a timeout, while discarding the rejected artifacts.
            progress = BuildProgress(repairs_used=used + 1, repair={
                "issue": reason, "previous_design": candidate.model_dump() if candidate else None,
            })
            if not await asyncio.to_thread(storage.checkpoint, build_id, lease, progress):
                return
            if used:
                raise RuntimeError("The design could not pass validation. " + reason) from failure
            await terminal_event("repair", "status", "Reworking the design. " + reason)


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
            return "Antigravity exceeded the game design deadline."
        if failure.category == "transient":
            return "Antigravity is temporarily unavailable."
        return str(failure)
    if isinstance(failure, TimeoutError):
        return "The current build stage reached its deadline."
    if isinstance(failure, (OSError, sqlite3.Error)):
        return "The game worker encountered a temporary service or storage problem." if retryable_failure(failure) else "The game worker could not access its resources."
    if isinstance(failure, RuntimeError):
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
                code = failure.code if isinstance(failure, UnsupportedBuild) else "retries_exhausted" if recoverable else "failed"
                if not isinstance(failure, (RuntimeError, OSError, sqlite3.Error)):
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
