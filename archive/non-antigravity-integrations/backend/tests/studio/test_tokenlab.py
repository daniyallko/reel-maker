import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from PIL import Image

from app.config import Settings
from app.schemas import ProjectStatus
from app.studio.jobs import StudioJobManager
from app.studio.tokenlab import AMD_CHAT_ENDPOINT, StudioModelAPI


@pytest.mark.asyncio
async def test_gated_amd_routes_text_and_images_to_the_configured_models(tmp_path):
    settings = Settings(
        _env_file=None, amd_tokenlab_api_key="amd-test", moonshot_api_key="moonshot-test",
        amd_tokenlab_text_model="test-text", amd_tokenlab_vision_model="test-vision",
    )
    picture = tmp_path / "review.png"
    Image.new("RGB", (16, 16), "#123456").save(picture)
    sent = []

    def respond(request):
        assert str(request.url) == AMD_CHAT_ENDPOINT
        assert request.headers["Authorization"] == "Bearer amd-test"
        sent.append(json.loads(request.content))
        event = {"choices": [{"delta": {"content": "OK"}, "finish_reason": "stop"}]}
        return httpx.Response(200, text=f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n")

    api = StudioModelAPI(settings)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert await api.generate(client, "Write a shot") == "OK"
        assert await api.generate(client, "Review this shot", [picture]) == "OK"
    assert [request["model"] for request in sent] == ["test-text", "test-vision"]
    assert "reasoning_effort" not in sent[0]
    assert sent[1]["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


@pytest.mark.asyncio
async def test_model_capacity_switches_models_within_tokenlab():
    settings = Settings(
        _env_file=None, amd_tokenlab_api_key="amd-test",
        amd_tokenlab_text_model="primary", amd_tokenlab_backup_text_model="backup",
    )
    models = []

    def respond(request):
        assert str(request.url) == AMD_CHAT_ENDPOINT
        model = json.loads(request.content)["model"]
        models.append(model)
        if model == "primary":
            return httpx.Response(429, json={"error": {"code": "model_concurrency_rate_limit_exceeded"}})
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\n')

    api = StudioModelAPI(settings)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        for prompt in ("Write the story", "Draw the scene"):
            assert await api.generate(client, prompt) == "ok"
    assert models == ["primary", "backup", "backup"]
    assert api.used_models == ["backup"]


@pytest.mark.asyncio
async def test_slow_amd_text_request_uses_the_same_endpoint_backup(monkeypatch):
    monkeypatch.setattr("app.studio.tokenlab.AMD_TEXT_TIMEOUT_SECONDS", 0.02)
    settings = Settings(_env_file=None, amd_tokenlab_api_key="amd-test",
                        amd_tokenlab_text_model="primary", amd_tokenlab_backup_text_model="backup")
    models = []

    async def respond(request):
        assert str(request.url) == AMD_CHAT_ENDPOINT
        model = json.loads(request.content)["model"]
        models.append(model)
        if model == "primary":
            await asyncio.sleep(1)
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\n')

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert await StudioModelAPI(settings).generate(client, "Describe motion") == "ok"
    assert models == ["primary", "backup"]


@pytest.mark.asyncio
async def test_amd_job_failure_stays_on_amd(tmp_path, monkeypatch):
    settings = Settings(
        _env_file=None, data_dir=tmp_path, amd_tokenlab_api_key="amd-test",
        gemini_api_key="gemini-test", moonshot_api_key="moonshot-test", kimi_only=True,
    )
    directed = AsyncMock(side_effect=RuntimeError("AMD TokenLab HTTP 401. Check the API key."))
    monkeypatch.setattr("app.studio.kimi_only.make_film", directed)
    alternate = AsyncMock()
    monkeypatch.setattr("app.studio.jobs.GeminiStudioProvider", alternate)

    manager = StudioJobManager(settings)
    project = await manager.create_input("How a bicycle chain moves", "deep_dive", "Fenrir", [])
    job = manager.get(project.id)
    await job.task
    directed.assert_awaited_once()
    alternate.assert_not_called()
    assert job.status == ProjectStatus.FAILED
    assert "401" in job.error
    second_manager = StudioJobManager(settings)
    restored = second_manager.get(project.id)
    assert restored.snapshot().can_resume
    assert restored.source_bundle.dom_copy == "How a bicycle chain moves"
    assert second_manager.resume(project.id).status == ProjectStatus.QUEUED
    await restored.task
    assert directed.await_count == 2
