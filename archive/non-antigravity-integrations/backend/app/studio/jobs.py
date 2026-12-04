import asyncio
import json
import logging
import re
import shutil
import time
import uuid
import zipfile
from contextlib import nullcontext
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.config import Settings
from app.events import EventBus
from app.schemas import ProjectStatus
from app.studio.generation_queue import GenerationQueue, LEASE_SECONDS
from app.studio.graph import build_studio_graph
from app.studio.antigravity import AntigravityProvider
from app.studio.html_reel import has_motion
from app.studio.reel_timeline import _atomic_file
from app.studio.providers import GeminiStudioProvider, MockStudioProvider
from app.studio.renderer import SAMPLE_OUTPUT, MotionRenderer
from app.studio.schemas import HarvestResult, SourceBundle, SourceCitation, StudioAsset, StudioOutput, StudioProjectSnapshot
from app.studio.sources import ingest_text, ingest_uploads
from app.studio.urls import validate_public_url
from app.studio.vision import VisionDirector, director_review_times
from app.studio.vision_providers import build_vision_router


@lru_cache(maxsize=8)
def _queue_at(path: Path) -> GenerationQueue:
    return GenerationQueue(path)


@lru_cache(maxsize=8)
def _job_lane(loop, capacity):
    return asyncio.Semaphore(capacity)


def _image_manifest(assets: list[StudioAsset]) -> str:
    if not assets:
        return ""
    labels = ", ".join(asset.label for asset in assets)
    return f"{len(assets)} source image{'s' if len(assets) != 1 else ''}: {labels}"


def _upload_citations(text: str, assets: list[StudioAsset]) -> list[SourceCitation]:
    citations = []
    if text:
        citations.append(SourceCitation(url="inline://uploads", title="Uploaded documents", claim=text[:240]))
    if assets:
        citations.append(SourceCitation(url="inline://images", title="Uploaded images", claim=_image_manifest(assets)))
    return citations


@dataclass
class StudioJob:
    id: str
    source_url: str
    style: str
    voice: str
    directory: Path
    events: EventBus
    created_at: float = field(default_factory=time.time)
    status: ProjectStatus = ProjectStatus.QUEUED
    source_bundle: SourceBundle | None = None
    source_title: str = ""
    quality_mode: str = "strict"
    assets: list[StudioAsset] = field(default_factory=list)
    output: StudioOutput | None = None
    error: str | None = None
    task: asyncio.Task | None = None
    resumable: bool = False
    ai_provider: str = ""
    ai_models: tuple[str, ...] = ()

    def snapshot(self) -> StudioProjectSnapshot:
        return StudioProjectSnapshot(
            id=self.id,
            can_resume=self.resumable and self.status in {ProjectStatus.FAILED, ProjectStatus.CANCELLED},
            can_cancel=self.task is not None and not self.task.done()
            and self.status in {ProjectStatus.QUEUED, ProjectStatus.RUNNING},
            status=self.status,
            source_url=self.source_url,
            source_title=self.source_title or self.source_url,
            style=self.style,
            voice=self.voice,
            quality_mode=self.quality_mode,
            created_at=self.created_at,
            assets=self.assets,
            events=self.events.events,
            output=self.output,
            error=self.error,
        )


class StudioJobManager:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.jobs: dict[str, StudioJob] = {}

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex[:12]

    def get(self, project_id: str) -> StudioJob:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", project_id):
            raise LookupError("Project not found")
        if project_id not in self.jobs:
            self._restore(project_id)
        return self.jobs[project_id]

    def _request_path(self, project_id: str) -> Path:
        return self.settings.data_dir / ".studio-state" / f"{project_id}.json"

    def _events(self, project_id: str, *, terminal=False) -> EventBus:
        return EventBus(project_id, self.settings.data_dir / ".studio-state" / "events.sqlite3", terminal=terminal)

    def _queue(self) -> GenerationQueue:
        return _queue_at(self.settings.data_dir / ".studio-state" / "generation.sqlite3")

    async def _capture_source(self, job: StudioJob, checkpoint: bool) -> HarvestResult:
        from app.studio.harvest import harvest

        path = self._request_path(job.id).parent / job.id / "capture.json"
        if checkpoint and path.is_file():
            result = HarvestResult.model_validate_json(path.read_text(encoding="utf-8"))
            if all(item.is_file() for item in [*result.screenshots, *(asset.local_path for asset in result.assets)]):
                return result
        result = await harvest(job.source_url, job.directory, record_scroll=False)
        if checkpoint:
            payload = result.model_dump(mode="json")
            payload["assets"] = [
                {**asset.model_dump(mode="json"), "local_path": str(asset.local_path)} for asset in result.assets
            ]
            payload["screenshots"] = [str(picture) for picture in result.screenshots]
            _atomic_file(path, lambda pending: pending.write_text(json.dumps(payload), encoding="utf-8"))
        return result

    def _save_request(self, job: StudioJob) -> None:
        if not job.resumable:
            return
        bundle = job.source_bundle
        request = {"source_url": job.source_url, "source_title": job.source_title, "style": job.style,
                   "voice": job.voice, "quality_mode": job.quality_mode, "created_at": job.created_at,
                   "error": job.error, "status": job.status.value,
                   "ai_provider": job.ai_provider, "ai_models": job.ai_models}
        if bundle:
            request["bundle"] = {
                **bundle.model_dump(mode="json"),
                "assets": [{**asset.model_dump(), "local_path": str(asset.local_path.relative_to(job.directory))}
                           for asset in bundle.assets],
                "image_paths": [str(path.relative_to(job.directory)) for path in bundle.image_paths],
                "citations": [{**source.model_dump(), "content": source.content} for source in bundle.citations],
            }
        _atomic_file(self._request_path(job.id), lambda path: path.write_text(json.dumps(request), encoding="utf-8"))

    def _restore_pending(self, project_id: str, directory: Path) -> StudioJob:
        request_path = self._request_path(project_id)
        if not request_path.is_file():
            raise LookupError("Project not found")
        request = json.loads(request_path.read_text(encoding="utf-8"))
        bundle = request.pop("bundle", None)
        if bundle is not None:
            bundle["image_paths"] = [directory / path for path in bundle["image_paths"]]
            for asset in bundle["assets"]:
                asset["local_path"] = directory / asset["local_path"]
            bundle = SourceBundle.model_validate(bundle)
        reason = request.pop("error") or "Generation was interrupted. Resume to reuse completed work."
        status = ProjectStatus.CANCELLED if request.pop("status", None) == "cancelled" else ProjectStatus.FAILED
        request["ai_models"] = tuple(request.get("ai_models") or ())
        return StudioJob(id=project_id, directory=directory, events=self._events(project_id), status=status,
                         source_bundle=bundle, assets=bundle.assets.copy() if bundle else [], error=reason,
                         resumable=True, **request)

    def resume(self, project_id: str, *, as_draft=False) -> StudioProjectSnapshot:
        job = self.get(project_id)
        if not job.resumable or job.status not in {ProjectStatus.FAILED, ProjectStatus.CANCELLED}:
            raise ValueError("This project cannot be resumed.")
        if as_draft:
            job.quality_mode = "draft"
        job.error = None
        job.events = self._events(project_id)
        self._start(job, False)
        return job.snapshot()

    async def cancel(self, project_id: str) -> StudioProjectSnapshot:
        job = self.get(project_id)
        if job.status not in {ProjectStatus.QUEUED, ProjectStatus.RUNNING} or job.task is None or job.task.done():
            raise ValueError("This project has no running generation to cancel.")
        job.status = ProjectStatus.CANCELLED
        job.error = "Generation cancelled."
        job.task.cancel()
        try:
            await job.task
        except asyncio.CancelledError:
            pass
        if job.resumable:
            self._queue().finish(job.id, None, "cancelled")
        self._save_request(job)
        await job.events.emit("pipeline", "cancelled", job.error, 100, can_resume=job.resumable)
        await job.events.close()
        return job.snapshot()

    def _start(self, job: StudioJob, sample: bool):
        if not job.ai_provider:
            job.ai_provider = self.settings.effective_studio_provider
            if job.ai_provider == "antigravity":
                job.ai_models = AntigravityProvider(self.settings).models
        if job.resumable and not self._queue().enqueue(job.id):
            raise ValueError("This project is already queued or running.")
        job.status = ProjectStatus.QUEUED
        self._save_request(job)
        self._schedule(job, sample)

    def _schedule(self, job, sample=False):
        self.jobs[job.id] = job
        work = self._run(job, sample) if sample else self._run_queued(job)
        job.task = asyncio.create_task(work, name=f"link2reel-{job.id}")

    async def _run_queued(self, job):
        async with _job_lane(asyncio.get_running_loop(), self.settings.studio_active_generations):
            queue = self._queue()
            lease = uuid.uuid4().hex
            wait = queue.claim(job.id, lease)
            if wait is None:
                return
            running = asyncio.current_task()

            async def heartbeat():
                while True:
                    await asyncio.sleep(LEASE_SECONDS / 3)
                    if not queue.extend(job.id, lease):
                        running.cancel()
                        return

            renew = asyncio.create_task(heartbeat())
            try:
                await job.events.emit("scheduler", "running", "Generation started.", 0, queue_seconds=round(wait, 3))
                await self._run(job, False)
            finally:
                renew.cancel()
                await asyncio.gather(renew, return_exceptions=True)
                if job.status in {ProjectStatus.COMPLETE, ProjectStatus.FAILED, ProjectStatus.CANCELLED}:
                    queue.finish(job.id, lease, job.status.value)

    async def recover_pending(self):
        queue = self._queue()
        while True:
            for project_id in queue.recoverable():
                current = self.jobs.get(project_id)
                if current and current.task and not current.task.done():
                    continue
                try:
                    self._restore(project_id)
                except (LookupError, OSError, ValueError):
                    lease = uuid.uuid4().hex
                    if queue.claim(project_id, lease) is not None:
                        queue.finish(project_id, lease, "failed")
                    continue
                job = self.jobs[project_id]
                if job.status == ProjectStatus.COMPLETE:
                    lease = uuid.uuid4().hex
                    if queue.claim(project_id, lease) is not None:
                        queue.finish(project_id, lease, "complete")
                    continue
                job.error = None
                job.status = ProjectStatus.QUEUED
                self._schedule(job)
            await asyncio.sleep(10)

    def _restore(self, project_id: str) -> None:
        directory = self.settings.data_dir / project_id
        output_path = directory / "output" / "studio-output.json"
        if not output_path.exists():
            self.jobs[project_id] = self._restore_pending(project_id, directory)
            return
        output = StudioOutput.model_validate_json(output_path.read_text())
        if not output.html_url and has_motion(directory):
            output = output.model_copy(update={"html_url": f"/project/play/?id={project_id}"})
        source_url = output.source_url or (output.sources[0].url if output.sources else "")
        job = StudioJob(
            id=project_id,
            source_url=source_url,
            style=output.style,
            voice=output.voice,
            directory=directory,
            source_title=output.title,
            quality_mode=output.quality_mode,
            events=self._events(project_id, terminal=True),
            status=ProjectStatus.COMPLETE,
            output=output,
        )
        self.jobs[project_id] = job

    async def create(self, url: str, style: str, voice: str, sample: bool = False, quality_mode: str = "strict") -> StudioProjectSnapshot:
        source_url = "https://daniyal.pro" if sample else await validate_public_url(url)
        project_id = self.new_id()
        directory = self.settings.data_dir / project_id
        directory.mkdir(parents=True, exist_ok=False)
        job = StudioJob(
            id=project_id,
            source_url=source_url,
            style=style,
            voice=voice,
            directory=directory,
            source_title="Mohd Daniyal — Production AI in Motion" if sample else source_url,
            quality_mode=quality_mode,
            events=self._events(project_id),
            resumable=not sample,
        )
        logging.getLogger(__name__).info("Creating LINK2REEL project %s for %s", project_id, source_url)
        self._start(job, sample)
        return job.snapshot()

    async def create_input(self, source: str, style: str, voice: str, files: list[tuple[str, str, bytes]],
                           quality_mode: str = "strict", *, search_public=True) -> StudioProjectSnapshot:
        project_id = self.new_id()
        directory = self.settings.data_dir / project_id
        directory.mkdir(parents=True, exist_ok=False)
        try:
            return await self._create_input(project_id, directory, source.strip(), style, voice, files, quality_mode,
                                            search_public)
        except (Exception, asyncio.CancelledError):
            await asyncio.to_thread(shutil.rmtree, directory, True)
            raise

    async def _create_input(self, project_id, directory, source, style, voice, files, quality_mode, search_public):
        parsing = asyncio.create_task(asyncio.to_thread(ingest_uploads, files, directory))
        try:
            uploaded_text, uploaded_assets, image_paths = await asyncio.shield(parsing)
        except asyncio.CancelledError:
            await asyncio.gather(parsing, return_exceptions=True)
            raise
        is_url = source.lower().startswith(("http://", "https://"))
        if is_url:
            source_url = await validate_public_url(source)
            bundle = SourceBundle(
                kind="mixed" if files else "url",
                title=source_url,
                source_url=source_url,
                dom_copy=uploaded_text,
                palette=[],
                fonts=[],
                assets=uploaded_assets,
                citations=_upload_citations(uploaded_text, uploaded_assets),
                image_paths=image_paths,
                scroll_video=Path(),
            )
        else:
            text = source or uploaded_text
            if not text and not uploaded_assets:
                raise ValueError("Enter a topic, description, URL, or source file.")
            bundle = ingest_text(text or Path(files[0][0]).stem, title=None if source else Path(files[0][0]).stem)
            combined = "\n\n".join(part for part in (source, uploaded_text) if part).strip() or _image_manifest(uploaded_assets)
            citations = [*_upload_citations(uploaded_text, uploaded_assets), *bundle.citations]
            bundle = bundle.model_copy(update={
                "kind": "mixed" if files else "text",
                "dom_copy": combined,
                "user_description": source,
                "assets": uploaded_assets,
                "image_paths": image_paths,
                "citations": citations,
            })
        if self.settings.effective_studio_provider in {"amd", "kimi", "antigravity"}:
            bundle.citations = [
                citation.model_copy(update={"content": uploaded_text if citation.url == "inline://uploads"
                                             else (source or uploaded_text) if citation.url == "inline://text" else ""})
                for citation in bundle.citations
            ]
        bundle.search_public = search_public
        job = StudioJob(
            id=project_id,
            source_url=bundle.source_url,
            source_bundle=bundle,
            source_title=bundle.title,
            quality_mode=quality_mode,
            style=style,
            voice=voice,
            directory=directory,
            events=self._events(project_id),
            resumable=True,
        )
        logging.getLogger(__name__).info("Creating LINK2REEL project %s for %s", project_id, bundle.source_url)
        self._start(job, False)
        return job.snapshot()

    async def _run(self, job: StudioJob, sample: bool) -> None:
        job.status = ProjectStatus.RUNNING
        started = time.monotonic()
        event_offset = len(job.events.events)
        selected = job.ai_provider or self.settings.effective_studio_provider
        try:
            if sample and (SAMPLE_OUTPUT / "sample.json").exists():
                output = await self._replay_sample(job)
            elif selected in {"amd", "kimi", "antigravity"} and not sample:
                from app.studio.kimi_only import make_film
                bundle = job.source_bundle
                if selected == "kimi" and (not bundle or not bundle.dom_copy or bundle.kind != "text"):
                    raise ValueError("Kimi-only mode currently accepts a text brief.")
                brief = bundle.dom_copy if bundle else ""
                citations = list(bundle.citations) if bundle else []
                images = list(bundle.image_paths) if bundle else []
                if bundle:
                    job.assets = bundle.assets.copy()
                if job.source_url.startswith(("https://", "http://")):
                    await job.events.emit("harvester", "running", "Capturing source text and design references.", 10)
                    captured = await self._capture_source(job, checkpoint=selected == "antigravity")
                    brief = "\n\n".join(filter(None, [brief[:8000], f"{captured.title}\n{captured.dom_copy[:9500]}"]))
                    citations.append(SourceCitation(
                        url=captured.source_url, title=captured.title or captured.source_url,
                        claim=captured.dom_copy[:280] or "Website design reference",
                        content=captured.dom_copy,
                    ))
                    images.extend(captured.screenshots)
                    job.assets.extend(captured.assets)
                async def progress(stage, message, value):
                    await job.events.emit(stage, "running", message, value)
                settings = self.settings.model_copy(update={"studio_ai_provider": selected})
                provider = None
                if selected == "antigravity":
                    provider = AntigravityProvider(settings)
                    if job.ai_models:
                        provider.models = job.ai_models
                budget = asyncio.timeout(settings.antigravity_job_seconds) if provider else nullcontext()
                try:
                    async with budget:
                        output = await make_film(
                            settings, job.directory, brief, progress, job.style, citations,
                            job.quality_mode, job.voice, reference_images=images, source_url=job.source_url, provider=provider,
                            search_description=bundle.user_description if bundle else "",
                            search_public=bundle.search_public if bundle else True,
                        )
                except TimeoutError as exception:
                    if provider:
                        raise RuntimeError("The Antigravity reel reached its overall deadline. Resume to reuse completed stages.") from exception
                    raise
            else:
                provider = MockStudioProvider() if sample else GeminiStudioProvider(self.settings.gemini_api_key or "", settings=self.settings)
                graph = build_studio_graph(
                    provider,
                    MotionRenderer(),
                    None if sample else VisionDirector(provider.client, router=build_vision_router(self.settings, provider.client)),
                    sample=sample,
                )
                result = await graph.ainvoke({
                    "project_id": job.id,
                    "project_dir": job.directory,
                    "source_url": job.source_url,
                    "source_bundle": job.source_bundle,
                    "style": job.style,
                    "voice": job.voice,
                    "quality_mode": job.quality_mode,
                    "events": job.events,
                })
                job.assets = result["assets"]
                output = result["output"]
            job.output = output
            job.status = ProjectStatus.COMPLETE
            if job.resumable:
                self._request_path(job.id).unlink(missing_ok=True)
            await job.events.emit("premiere", "complete", "Your motion reel is ready.", 100, payload={"output": output.model_dump()})
        except Exception as error:
            message = str(error) or type(error).__name__
            job.status = ProjectStatus.FAILED
            job.error = message
            try:
                self._save_request(job)
            except OSError:
                logging.getLogger(__name__).warning("Could not checkpoint project %s", job.id)
            await job.events.emit("pipeline", "failed", message, 100, can_resume=job.resumable)
        finally:
            events = job.events.events[event_offset:]
            if events:
                origin = events[0].timestamp
                try:
                    timing = {
                        "status": job.status.value, "total_seconds": round(time.monotonic() - started, 3),
                        "first_event_id": events[0].id,
                        "events": [{"stage": event.agent, "elapsed_seconds": round(event.timestamp - origin, 3)}
                                   for event in events],
                    }
                    (job.directory / "generation-timing.json").write_text(json.dumps(timing, indent=2), encoding="utf-8")
                    with (job.directory / "generation-attempts.jsonl").open("a", encoding="utf-8") as log:
                        log.write(json.dumps(timing) + "\n")
                except OSError:
                    logging.getLogger(__name__).warning("Could not save timings for project %s", job.id)
            if job.status != ProjectStatus.CANCELLED:
                await job.events.close()

    async def _replay_sample(self, job: StudioJob) -> StudioOutput:
        import json
        payload = json.loads((SAMPLE_OUTPUT / "sample.json").read_text())
        output = StudioOutput.model_validate(payload["output"])
        assets: list[StudioAsset] = []
        for data in payload["assets"]:
            relative = data["url"].removeprefix("/media/sample-output/")
            destination = job.directory / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(shutil.copy2, SAMPLE_OUTPUT / relative, destination)
            assets.append(StudioAsset(**{**data, "url": f"/media/{job.id}/{relative}", "local_path": destination}))
        critique_path = job.directory / "audit" / "contact-sheet.png"
        critique_path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(shutil.copy2, SAMPLE_OUTPUT / "audit" / "contact-sheet.png", critique_path)
        if not any(asset.id == "critique" for asset in assets):
            assets.append(StudioAsset(id="critique", kind="critique", label="Director contact sheet", url=f"/media/{job.id}/audit/contact-sheet.png", mime_type="image/png", local_path=critique_path))
        visual_assets = [asset for asset in assets if asset.id.startswith("scene-") or asset.kind == "thumbnail"]
        visual_ids = {asset.id for asset in visual_assets}
        source_assets = [asset for asset in assets if asset.kind != "critique" and asset.id not in visual_ids]
        critique_assets = [asset for asset in assets if asset.kind == "critique"]
        web_count = sum(source.url.startswith(("http://", "https://")) for source in output.sources)
        inline_count = len(output.sources) - web_count
        review_count = len(director_review_times(output))
        await job.events.emit("harvester", "complete", "Portfolio captures and CV evidence loaded.", 20, assets=source_assets)
        await job.events.emit("researcher", "complete", f"{len(output.sources)} citations indexed ({web_count} web, {inline_count} inline).", 24)
        await job.events.emit("scriptwriter", "complete", f"Storyboard locked at {output.duration:g} seconds.", 42)
        await job.events.emit("nano_visuals", "complete", f"{len(visual_assets)} scene and cover visuals rendered.", 58, assets=visual_assets)
        await job.events.emit("voice_studio", "complete", "Narration aligned to scene timings; captions are scene-bounded estimates.", 60, payload={"preview_url": f"/media/{job.id}/audio/narration.wav"})
        await job.events.emit("motion_coder", "complete", "Every frame is locked to seekTo(t).", 72)
        await job.events.emit("vision_director", "complete", f"{review_count} director stills packaged for offline review.", 84, assets=critique_assets)
        await job.events.emit("renderer", "running", "Loading the pre-baked 30fps motion reel…", 92)

        output_dir = job.directory / "output"
        audio_dir = job.directory / "audio"
        output_dir.mkdir(parents=True, exist_ok=True)
        audio_dir.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(shutil.copy2, SAMPLE_OUTPUT / "trailer.mp4", output_dir / "trailer.mp4")
        await asyncio.to_thread(shutil.copy2, SAMPLE_OUTPUT / "visuals" / "thumbnail-03.png", output_dir / "thumbnail.png")
        await asyncio.to_thread(shutil.copy2, SAMPLE_OUTPUT / "audio" / "narration.wav", audio_dir / "narration.wav")
        output = output.model_copy(update={
            "trailer_url": f"/media/{job.id}/output/trailer.mp4",
            "thumbnail_url": f"/media/{job.id}/output/thumbnail.png",
            "preview_url": f"/media/{job.id}/audio/narration.wav",
        })
        job.assets = assets
        await asyncio.sleep(0.2)
        await job.events.emit("renderer", "complete", "Final motion reel exported.", 96)
        await job.events.emit("qa_critic", "complete", "Projection approved.", 100)
        return output

    def press_kit_zip(self, project_id: str) -> Path:
        job = self.get(project_id)
        if job.status != ProjectStatus.COMPLETE or not job.output:
            raise LookupError("Press kit is not ready")
        if not (job.directory / "output" / "trailer.mp4").is_file():
            raise LookupError("Use Download video to export the HTML reel.")
        path = job.directory / "output" / "link2reel-press-kit.zip"
        thumbnail_relative = job.output.thumbnail_url.removeprefix(f"/media/{job.id}/")
        thumbnail_path = job.directory / thumbnail_relative
        if not thumbnail_path.exists():
            thumbnail_path = job.directory / "output" / "thumbnail.png"
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(job.directory / "output" / "trailer.mp4", "trailer.mp4")
            archive.write(thumbnail_path, "thumbnail.png")
            archive.writestr("script.txt", job.output.script)
            archive.writestr("sources.json", __import__("json").dumps([source.model_dump() for source in job.output.sources], indent=2))
        return path
