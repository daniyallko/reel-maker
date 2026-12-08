"""Limit request bodies before multipart parsing allocates project resources."""
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from app.project_access import STUDIO_PROJECT


class UploadBodyLimit:
    def __init__(self, app, settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in {"POST", "PUT"}:
            return await self.app(scope, receive, send)
        path = scope["path"].rstrip("/")
        project = STUDIO_PROJECT.fullmatch(path)
        if project and project[1] and project[3] == "assets":
            limit = self.settings.studio_upload_mib * 1024 * 1024 + 64 * 1024
        elif path == "/api/studio/projects/inputs":
            limit = self.settings.studio_upload_mib * 1024 * 1024
        elif path == "/api/games/document":
            limit = 10 * 1024 * 1024 + 64 * 1024
        elif path in {"/api/games/builds", "/api/games/improve"} or (
            path.startswith("/api/games/original/drafts/") and path.endswith("/revise")
        ):
            limit = 128 * 1024
        elif (
            path in {"/api/games/publish", "/api/games/drafts", "/api/games/original/share"}
            or path.startswith("/api/games/drafts/")
            or (path.startswith("/api/games/builds/") and path.endswith(("/save", "/retry")))
        ):
            limit = 96 * 1024
        elif path == "/api/projects":
            limit = self.settings.trailer_upload_mib * 1024 * 1024
        else:
            return await self.app(scope, receive, send)
        message = "The total upload exceeds this studio's request limit."
        length = Headers(scope=scope).get("content-length")
        if length is not None:
            try:
                declared = int(length)
            except ValueError:
                declared = -1
            if declared < 0 or declared > limit:
                return await JSONResponse({"detail": message}, status_code=413)(scope, receive, send)
        received = 0
        exceeded = False

        async def bounded_receive():
            nonlocal received, exceeded
            event = await receive()
            received += len(event.get("body", b""))
            if received > limit:
                exceeded = True
                raise HTTPException(status_code=413, detail=message)
            return event

        async def respond(event):
            if not exceeded:
                await send(event)
            elif event["type"] == "http.response.start":
                # Multipart parsing can replace exceptions raised while reading the body.
                await JSONResponse({"detail": message}, status_code=413)(scope, receive, send)

        return await self.app(scope, bounded_receive, respond)
