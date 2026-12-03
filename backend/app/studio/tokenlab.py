"""OpenAI-compatible requests for the single-provider studio."""
import asyncio
import base64
import io
import json
import re

import httpx
from PIL import Image

from app.studio.fallback_providers import KIMI_ENDPOINT, KIMI_MODEL

AMD_CHAT_ENDPOINT = "https://api.tokenlab.amd.com/v1/chat/completions"
AMD_TEXT_TIMEOUT_SECONDS = 100


class ModelAtCapacity(RuntimeError):
    pass


class StudioModelAPI:
    def __init__(self, settings):
        self.used_models: list[str] = []
        self.amd = settings.effective_studio_provider == "amd"
        if self.amd:
            self.label = "AMD TokenLab"
            self.endpoint = AMD_CHAT_ENDPOINT
            self.key = settings.amd_tokenlab_api_key
            self.text_model = settings.amd_tokenlab_text_model
            self.backup_text_model = settings.amd_tokenlab_backup_text_model
            self.vision_model = settings.amd_tokenlab_vision_model
        else:
            self.label = "Kimi"
            self.endpoint = KIMI_ENDPOINT
            self.key = settings.moonshot_api_key
            self.text_model = self.vision_model = KIMI_MODEL
            self.backup_text_model = ""

    async def generate(self, client, prompt, pictures=(), max_tokens=12000):
        model = self.vision_model if pictures else self.text_model
        alternate = self.backup_text_model if not pictures and self.backup_text_model != model else ""

        async def request(selected):
            if self.amd and not pictures:
                async with asyncio.timeout(AMD_TEXT_TIMEOUT_SECONDS):
                    return await ask(client, self.key, prompt, max_tokens=max_tokens,
                                     endpoint=self.endpoint, model=selected, label=self.label)
            return await ask(client, self.key, prompt, max_tokens=max_tokens, pictures=pictures,
                             endpoint=self.endpoint, model=selected, label=self.label)

        try:
            result = await request(model)
        except (ModelAtCapacity, TimeoutError) as error:
            if not alternate:
                if isinstance(error, TimeoutError) and self.amd and not pictures:
                    raise TimeoutError(f"{self.label} model {model} exceeded the text request deadline.") from error
                raise
            model = alternate
            try:
                result = await request(model)
            except TimeoutError as error:
                raise TimeoutError(f"{self.label} model {model} exceeded the text request deadline.") from error
            self.text_model = model
        if model not in self.used_models:
            self.used_models.append(model)
        return result


async def ask(
    client, key, prompt, picture=None, max_tokens=12000, *, pictures=(),
    endpoint=KIMI_ENDPOINT, model=KIMI_MODEL, label="Kimi",
):
    content = [{"type": "text", "text": prompt}]
    for path in ((picture,) if picture else pictures):
        with Image.open(path) as image:
            image.thumbnail((1080, 1920))
            buf = io.BytesIO()
            image.convert("RGB").save(buf, "JPEG", quality=84)
        data = base64.b64encode(buf.getvalue()).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + data}})
    request = {"model": model, "messages": [{"role": "user", "content": content}],
               "stream": True, "max_tokens": max_tokens}
    if endpoint == KIMI_ENDPOINT or (endpoint == AMD_CHAT_ENDPOINT and model == "Qwen3.8-27B"):
        request["reasoning_effort"] = "low"
    for attempt in range(2):
        chunks = []
        finish = None
        try:
            async with asyncio.timeout(600), client.stream(
                "POST", endpoint, json=request, headers={"Authorization": f"Bearer {key}"},
            ) as response:
                if response.status_code == 429 and endpoint == AMD_CHAT_ENDPOINT:
                    await response.aread()
                    try:
                        code = response.json().get("error", {}).get("code")
                    except (ValueError, AttributeError):
                        code = None
                    if code == "model_concurrency_rate_limit_exceeded":
                        raise ModelAtCapacity(f"{label} model {model} is at capacity.")
                if response.status_code == 429 and attempt == 0:
                    try:
                        retry_after = max(0, float(response.headers.get("retry-after", "3")))
                    except ValueError:
                        retry_after = 3
                    if retry_after <= 15:
                        await asyncio.sleep(retry_after)
                        continue
                if not response.is_success:
                    hint = {
                        401: "Check the API key.",
                        402: "Check the account credit balance.",
                        403: "Check account access and credits.",
                        404: f"Check that {model} is in the account's model list.",
                        429: "Check the account rate limit or remaining credits.",
                    }.get(response.status_code, f"Request failed for {model}.")
                    raise RuntimeError(f"{label} HTTP {response.status_code}. {hint}")
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    event = json.loads(payload)
                    if event.get("error"):
                        raise RuntimeError(f"{label} stream returned an error for {model}.")
                    for choice in event.get("choices", []):
                        chunks.append(choice.get("delta", {}).get("content") or "")
                        finish = choice.get("finish_reason") or finish
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise TimeoutError(f"{label} response timed out for {model}.") from exc
        except httpx.RequestError as exc:
            raise RuntimeError(f"{label} connection failed for {model}.") from exc
        result = "".join(chunks).strip()
        if finish != "stop" or not result:
            raise ValueError(f"Incomplete {label} response (finish_reason={finish}) for {model}.")
        return re.sub(r"^\s*```(?:html|json|javascript|js)?\s*|\s*```\s*$", "", result).strip()
