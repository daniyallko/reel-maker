from fastapi import FastAPI
from fastapi.responses import Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import router, settings
from app.studio.api import router as studio_router

app = FastAPI(title="CUTLINE", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Length", "Content-Range"],
)
app.include_router(router)
app.include_router(studio_router)
class ProjectMedia(StaticFiles):
    async def get_response(self, path, scope):
        if path.replace("\\", "/").split("/", 1)[0] == ".studio-state":
            return Response(status_code=404)
        return await super().get_response(path, scope)


app.mount("/media", ProjectMedia(directory=settings.data_dir), name="media")


@app.get("/")
def root():
    return {"name": "CUTLINE", "api": "/api/health"}
