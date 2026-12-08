import asyncio
import hashlib
import hmac
from contextlib import asynccontextmanager
from functools import lru_cache

from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import router, settings
from app.admission import UploadBodyLimit
from app.games import router as game_router, run_game_revisions
from app.original_games.routes import router as original_game_router
from app.original_games.worker import run_game_builds
from app.project_access import DASHBOARD_ASSERTION, EDITOR_IMAGE, PUBLIC_MEDIA, STUDIO_PROJECT, DashboardIdentity, ProjectAccess
from app.studio.api import exports as studio_exports, manager as studio_manager, router as studio_router
from app.studio.api import scene_revisions
from app.studio.cleanup import run_storage_cleanup


@asynccontextmanager
async def lifespan(_app):
    workers = [asyncio.create_task(run_game_revisions()), asyncio.create_task(run_game_builds())]
    if settings.studio_recover_on_startup:
        workers.append(asyncio.create_task(studio_manager.recover_pending()))
    if studio_exports.inline:
        workers.append(asyncio.create_task(studio_exports.run_pending(settings.data_dir)))
    if settings.studio_cleanup_enabled:
        workers.append(asyncio.create_task(run_storage_cleanup(settings.data_dir)))
    try:
        yield
    finally:
        for worker in workers:
            worker.cancel()
        await scene_revisions.stop()
        await asyncio.gather(*workers, return_exceptions=True)


app = FastAPI(
    title="Prompt Arcade API",
    description="Build, validate, and publish original browser games and editable motion reels.",
    version="0.1.0",
    lifespan=lifespan,
)
dashboard = DashboardIdentity()


@lru_cache(maxsize=4)
def edit_lanes(loop):
    return tuple(asyncio.Lock() for _ in range(64))


@app.middleware("http")
async def serialize_studio_edits(request: Request, call_next):
    route = STUDIO_PROJECT.fullmatch(request.url.path.rstrip("/"))
    if route and route[1] and route[3] and request.method in {"POST", "PUT", "PATCH"}:
        action = route[3].split("/", 1)[0]
        if action in {"edit", "shots", "voice", "notes", "scene-draft", "exports"}:
            lanes = edit_lanes(asyncio.get_running_loop())
            async with lanes[hash(route[2]) % len(lanes)]:
                return await call_next(request)
    return await call_next(request)


@lru_cache(maxsize=4)
def project_access(path):
    return ProjectAccess(path)


def _public_actor(request: Request) -> str:
    ip = (request.headers.get("X-Reel-Client-Ip") or (request.client.host if request.client else "") or "anonymous").strip()
    return f"ip:{hashlib.sha256(ip.encode()).hexdigest()}"


def _requested_quota(method: str, path: str, route) -> tuple[str, int, int] | None:
    if method == "POST" and path in {"/api/projects", "/api/studio/projects"}:
        return ("generation", settings.generation_limit_hourly, 3600)
    if method == "POST" and (
        path in {"/api/games/improve", "/api/games/builds"}
        or (path.startswith("/api/games/builds/") and path.endswith("/retry"))
        or (path.startswith("/api/games/original/drafts/") and path.endswith("/revise"))
    ):
        return ("generation", settings.generation_limit_hourly, 3600)
    if (
        method == "POST"
        and (
            path in {"/api/games/document", "/api/games/publish", "/api/games/drafts", "/api/games/original/share"}
            or (path.startswith("/api/games/builds/") and path.endswith("/save"))
        )
    ) or (method == "PUT" and path.startswith("/api/games/drafts/")):
        return ("game-write", 30, 3600)
    if route:
        studio, project_id, action = route.groups()
        is_create = method == "POST" and action is None and project_id in ({"sample", "inputs"} if studio else {"sample"})
        if is_create or (
            method == "POST"
            and (
                action in {"resume", "scene-draft", "continuity/review"}
                or (action and action.startswith("shots/") and action.endswith("/draft"))
            )
        ):
            return ("generation", settings.generation_limit_hourly, 3600)
        if method == "POST" and action == "exports":
            return ("export", settings.export_limit_hourly, 3600)
        if method == "GET" and (action == "stills" or (action and "/preview/" in action and action.startswith("shots/"))):
            return ("stills", settings.stills_limit_minute, 60)
        if method == "POST" and studio and action and (
            action == "assets" or (action.startswith("voice/lines/") and action.endswith("/audition"))
        ):
            return ("studio-media", settings.generation_limit_hourly, 3600)
    return None


@app.middleware("http")
async def verify_deployed_origin(request: Request, call_next):
    secret = settings.deploy_origin_secret
    if secret and request.url.path != "/api/health":
        supplied = request.headers.get("X-Reel-Origin-Secret", "")
        if not hmac.compare_digest(supplied.encode(), secret.encode()):
            return Response(status_code=403)
    path = request.url.path.rstrip("/")
    if path != "/api/health" and path.startswith(("/api/", "/media/")):
        route = STUDIO_PROJECT.fullmatch(path)
        quota = _requested_quota(request.method, path, route)
        if settings.project_access_enabled:
            issuer = (settings.access_team_domain or "").rstrip("/")
            audience = settings.access_audience
            if not (secret and issuer and audience):
                return Response(status_code=503)
            actor = await dashboard.verify(request.headers.get(DASHBOARD_ASSERTION, ""), issuer, audience)
            if actor is None:
                return Response(status_code=401)
            access = await asyncio.to_thread(project_access, settings.data_dir / ".studio-state" / "projects.sqlite3")
            request.app.state.project_access = access
            request.state.actor = actor
            request.state.access_issuer = issuer
            if route:
                studio, project_id, action = route.groups()
                is_create = request.method == "POST" and action is None and project_id in (
                    {"sample", "inputs"} if studio else {"sample"}
                )
                if not is_create:
                    level = ("owner" if action and action.startswith("grants") else
                             "edit" if studio and action and action.split("/", 1)[0] in {
                                 "scene-draft", "shots", "assets", "continuity", "voice", "music-preview", "terminal",
                             } else
                             "view" if request.method in {"GET", "HEAD"} else "edit")
                    if not await asyncio.to_thread(access.allows, project_id, actor, level, "studio" if studio else "trailer"):
                        return Response(status_code=404)
            elif path.startswith("/media/"):
                parts = request.url.path.split("/", 3)
                if len(parts) != 4:
                    return Response(status_code=404)
                _, _, project_id, relative = parts
                if PUBLIC_MEDIA.fullmatch(relative):
                    permitted = await asyncio.to_thread(access.allows, project_id, actor, "view")
                elif EDITOR_IMAGE.fullmatch(relative):
                    permitted = await asyncio.to_thread(access.allows, project_id, actor, "edit")
                else:
                    permitted = False
                if not permitted:
                    return Response(status_code=404)
            quota_actor = actor
        elif secret:
            quota_actor = _public_actor(request)
            request.state.public_actor = quota_actor
            access = await asyncio.to_thread(project_access, settings.data_dir / ".studio-state" / "projects.sqlite3")
        else:
            quota = None
            quota_actor = None
        if quota and quota_actor:
            retry_after = await asyncio.to_thread(access.consume, quota_actor, *quota)
            if retry_after:
                return JSONResponse({"detail": "Your project request limit has been reached. Try again later."},
                                    status_code=429, headers={"Retry-After": str(retry_after)})
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Length", "Content-Range"],
)
app.add_middleware(UploadBodyLimit, settings=settings)
app.include_router(router)
app.include_router(studio_router)
app.include_router(game_router)
app.include_router(original_game_router)
class ProjectMedia(StaticFiles):
    async def get_response(self, path, scope):
        if path.replace("\\", "/").split("/", 1)[0] == ".studio-state":
            return Response(status_code=404)
        return await super().get_response(path, scope)


app.mount("/media", ProjectMedia(directory=settings.data_dir), name="media")


@app.get("/")
def root():
    return {"name": "CUTLINE", "api": "/api/health"}
