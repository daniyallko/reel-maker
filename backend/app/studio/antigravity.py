"""Antigravity text and image transports. Model output is data, never a command."""
import asyncio
import base64
import io
import json
import os
import re
import shlex
import shutil
import signal
import tempfile
import time
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

from PIL import Image
from pydantic import BaseModel, ValidationError
from app.config import ANTIGRAVITY_MODEL
from app.studio.terminal import terminal_event

MAX_MESSAGE = 8 * 1024 * 1024
MAX_OUTPUT = 512 * 1024
TOOL_PERMISSIONS = {"allow": [], "ask": [], "deny": [
    "command(*)", "read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)",
]}
STUDIO_TOOL_PERMISSIONS = {
    "allow": ["command(*)", "read_file(*)", "write_file(*)", "edit_file(*)", "list_dir(*)", "find_by_name(*)", "grep_search(*)"],
    "ask": [],
    "deny": ["read_url(*)", "execute_url(*)", "mcp(*)"],
}


class AntigravityError(RuntimeError):
    def __init__(self, category: str, message: str):
        super().__init__(message)
        self.category = category


class TextResponse(BaseModel):
    text: str


def provider_error(detail: str) -> AntigravityError:
    detail = detail.lower()
    if any(word in detail for word in ("auth", "login", "sign in", "unauthorized", "401", "credential")):
        return AntigravityError("auth", "Antigravity authentication is required for the backend service account.")
    if any(word in detail for word in ("quota", "resource_exhausted", "rate limit", "429", "credits")):
        return AntigravityError("quota", "Antigravity quota is unavailable. Check usage before resuming this stage.")
    if any(word in detail for word in ("timeout", "timed out", "deadline")):
        return AntigravityError("timeout", "Antigravity exceeded the stage deadline. Resume to retry it.")
    if any(word in detail for word in ("unavailable", "temporar", "connection", "503", "502")):
        return AntigravityError("transient", "Antigravity is temporarily unavailable. Resume to retry this stage.")
    return AntigravityError("protocol", "Antigravity did not return a complete response for this stage.")


@lru_cache(maxsize=4)
def request_lane(loop):
    return asyncio.Semaphore(1)


async def _drain_stderr(stream):
    tail = b""
    while chunk := await stream.read(4096):
        tail = (tail + chunk)[-8192:]
    return tail.decode("utf-8", errors="replace")


@asynccontextmanager
async def _process(executable, args, directory, env):
    try:
        process = await asyncio.create_subprocess_exec(
            executable, *args, cwd=directory, env=env, start_new_session=True,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=MAX_MESSAGE,
        )
    except OSError as exc:
        raise AntigravityError("setup", "Antigravity CLI could not start. Check ANTIGRAVITY_CLI_PATH.") from exc
    diagnostics = asyncio.create_task(_drain_stderr(process.stderr))
    try:
        yield process, diagnostics
    finally:
        # A CLI helper can outlive the session leader and keep listening after a successful turn.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.wait()
        await diagnostics


async def _write(process, payload):
    try:
        process.stdin.write(json.dumps(payload, ensure_ascii=False).encode() + b"\n")
        await process.stdin.drain()
    except (BrokenPipeError, ConnectionResetError):
        # Read the terminal error through the protocol or stderr.
        pass


async def _messages(process):
    while line := await process.stdout.readline():
        try:
            payload = json.loads(line)
        except (ValueError, UnicodeError) as exc:
            raise AntigravityError("protocol", "Antigravity returned invalid JSON.") from exc
        if not isinstance(payload, dict):
            raise AntigravityError("protocol", "Antigravity returned an invalid message.")
        yield payload


def _text(value: str) -> str:
    value = value.strip()
    if value.startswith("```") and value.endswith("```") and "\n" in value:
        return value.split("\n", 1)[1][:-3].strip()
    return value


def _extract_valid_json(value: str, schema: type[BaseModel]) -> str | None:
    for fenced in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", value):
        try:
            return schema.model_validate_json(fenced.group(1).strip()).model_dump_json(exclude_none=True)
        except ValidationError:
            continue
    decoder = json.JSONDecoder()
    for match in re.finditer(r"[\{\[]", value):
        try:
            obj, _ = decoder.raw_decode(value, match.start())
        except ValueError:
            continue
        try:
            return schema.model_validate(obj).model_dump_json(exclude_none=True)
        except ValidationError:
            continue
    return None


def _structured(value, schema: type[BaseModel] | None) -> str:
    try:
        if schema is not None:
            if isinstance(value, str):
                try:
                    return schema.model_validate_json(_text(value)).model_dump_json(exclude_none=True)
                except ValidationError:
                    extracted = _extract_valid_json(value, schema)
                    if extracted is not None:
                        return extracted
                    raise
            return schema.model_validate(value).model_dump_json(exclude_none=True)
        if isinstance(value, str) and _text(value):
            return _text(value)
    except ValidationError as exc:
        fields = [f"{'.'.join(map(str, item['loc'])) or 'response'} ({item['type']})"
                  for item in exc.errors(include_input=False)[:3]]
        raise ValueError("Antigravity returned output outside the stage schema at " + ", ".join(fields) + ".") from exc
    except ValueError as exc:
        raise ValueError("Antigravity returned output outside the stage schema.") from exc
    raise ValueError("Antigravity returned an empty or invalid stage response.")


def _image_blocks(pictures):
    blocks = []
    for path in pictures:
        with Image.open(path) as image:
            image.thumbnail((1080, 1920))
            buffer = io.BytesIO()
            image.convert("RGB").save(buffer, "JPEG", quality=82)
        blocks.append({"type": "image", "mimeType": "image/jpeg",
                       "data": base64.b64encode(buffer.getvalue()).decode("ascii")})
    return blocks


class ACP:
    def __init__(self, process, diagnostics, stage):
        self.process = process
        self.diagnostics = diagnostics
        self.reader = _messages(process)
        self.sequence = 0
        self.chunks = []
        self.size = 0
        self.last_report = 0.0
        self.stage = stage
        self.tool_attempt = False

    async def request(self, method, params):
        self.sequence += 1
        await _write(self.process, {"jsonrpc": "2.0", "id": self.sequence, "method": method, "params": params})
        async for item in self.reader:
            callback = item.get("method")
            if callback and "id" in item:
                self.tool_attempt = True
                reply = {"jsonrpc": "2.0", "id": item["id"]}
                if callback == "session/request_permission":
                    reply["result"] = {"outcome": {"outcome": "cancelled"}}
                else:
                    reply["error"] = {"code": -32601, "message": "Client tool unavailable"}
                await _write(self.process, reply)
            elif callback == "session/update":
                update = item.get("params", {}).get("update", {})
                if update.get("sessionUpdate") == "tool_call":
                    raise AntigravityError("permissions", "Antigravity attempted a tool call during visual analysis.")
                if update.get("sessionUpdate") == "agent_message_chunk":
                    text = update.get("content", {}).get("text")
                    if isinstance(text, str):
                        self.size += len(text)
                        if self.size > MAX_OUTPUT:
                            raise AntigravityError("protocol", "Antigravity exceeded the response size limit.")
                        self.chunks.append(text)
                        if time.monotonic() - self.last_report >= 2:
                            self.last_report = time.monotonic()
                            await terminal_event(self.stage, "output", f"Receiving response ({self.size} characters).", stream="stdout")
            elif item.get("id") == self.sequence:
                if "error" in item:
                    raise provider_error(json.dumps(item["error"]))
                if self.tool_attempt:
                    raise AntigravityError("permissions", "Antigravity requested unavailable tools.")
                result = item.get("result")
                if isinstance(result, dict):
                    return result
                break
        raise provider_error(await self.diagnostics)


class AntigravityProvider:
    label = "Antigravity CLI"
    models = (ANTIGRAVITY_MODEL,) * 3

    def __init__(self, settings):
        self.settings = settings
        self.used_models = []
        self.last_usage = {}
        self.last_model = ""
        self.last_queue_seconds = 0.0

    def _environment(self):
        keys = {
            "HOME", "USER", "LOGNAME", "PATH", "LANG", "LC_ALL", "TMPDIR", "DBUS_SESSION_BUS_ADDRESS",
            "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
            "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR",
        }
        return {key: value for key, value in os.environ.items() if key in keys or key.startswith("LC_")}

    def _executable(self):
        configured = self.settings.antigravity_cli_path
        executable = shutil.which(os.path.expanduser(configured))
        if executable is None and configured == "agy":
            executable = shutil.which(str(Path.home() / ".local" / "bin" / "agy"))
        if executable is None:
            raise AntigravityError("setup", "Antigravity CLI was not found. Set ANTIGRAVITY_CLI_PATH.")
        return str(Path(executable).resolve())

    async def generate(self, prompt, pictures=(), *, stage="plan", schema=None):
        executable = self._executable()
        model = ANTIGRAVITY_MODEL
        env = self._environment()
        options = {"useG1Credits": False, "allowNonWorkspaceAccess": False, "permissions": TOOL_PERMISSIONS}
        settings_flag = ["--settings", json.dumps(options, separators=(",", ":"))]
        queued = time.monotonic()
        async with request_lane(asyncio.get_running_loop()):
            self.last_queue_seconds = time.monotonic() - queued
            self.last_model, self.last_usage = "", {}
            started = time.monotonic()
            with tempfile.TemporaryDirectory(prefix="reel-agy-") as scratch:
                try:
                    async with asyncio.timeout(self.settings.antigravity_timeout_seconds + 5):
                        if pictures:
                            answer, actual = await self._acp(executable, settings_flag, scratch, env, prompt, pictures, model, schema, stage)
                        else:
                            answer, actual = await self._headless(executable, settings_flag, scratch, env, prompt, model, schema, stage)
                except TimeoutError as exc:
                    await terminal_event(stage, "error", "Antigravity exceeded its deadline.", stream="stderr")
                    raise provider_error("deadline") from exc
                except AntigravityError as exc:
                    await terminal_event(stage, "error", str(exc), stream="stderr")
                    raise
                except ValueError as exc:
                    if str(exc).startswith("Separator is found"):
                        raise AntigravityError("protocol", "Antigravity exceeded the message size limit.") from exc
                    raise
        if actual != model:
            raise AntigravityError("model", "The Antigravity turn did not confirm Gemini 4 Hydrogen XHigh.")
        self.last_model = actual
        if self.last_model not in self.used_models:
            self.used_models.append(self.last_model)
        if stage in {"plan", "visual_review", "export_review", "research", "research_sources"} or stage.startswith("motion_recipe_batch_"):
            parsed = json.loads(answer) if schema else {}
            summary = {key: parsed[key] for key in ("title", "usable", "issues", "queries", "urls") if key in parsed}
            if isinstance(parsed.get("shots"), list):
                summary["shots"] = [{key: shot[key] for key in ("shot_id", "headline", "narration") if key in shot}
                                    for shot in parsed["shots"] if isinstance(shot, dict)]
            if summary:
                await terminal_event(stage, "result", json.dumps(summary, ensure_ascii=False), stream="stdout")
        await terminal_event(stage, "exit", f"Antigravity completed with {actual} in {time.monotonic() - started:.1f}s.")
        return answer

    async def run_game_studio(
        self,
        prompt: str,
        workspace: Path,
        *,
        stage: str = "game_studio",
        schema: type[BaseModel] | None = None,
        timeout_seconds: int | None = None,
    ) -> str:
        executable = self._executable()
        model = ANTIGRAVITY_MODEL
        env = self._environment()
        deadline = timeout_seconds or self.settings.game_studio_timeout_seconds
        options = {"useG1Credits": False, "allowNonWorkspaceAccess": False, "permissions": STUDIO_TOOL_PERMISSIONS}
        response_schema = schema or TextResponse
        args = [
            "--settings", json.dumps(options, separators=(",", ":")),
            "--mode", "auto",
            "--dangerously-skip-permissions",
            "--disable-slash-commands",
            "--add-dir", str(workspace),
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--print-timeout", f"{deadline}s",
            "--json-schema", json.dumps(response_schema.model_json_schema()),
            "--model", model,
        ]
        queued = time.monotonic()
        async with request_lane(asyncio.get_running_loop()):
            self.last_queue_seconds = time.monotonic() - queued
            self.last_model, self.last_usage = "", {}
            started = time.monotonic()
            await terminal_event(stage, "status", f"Starting workspace engineer in {model}.")
            try:
                async with asyncio.timeout(deadline + 10), _process(executable, args, str(workspace), env) as (process, diagnostics):
                    await _write(process, {"event": "user", "message": {"content": prompt}})
                    process.stdin.close()
                    actual = ""
                    last_chunk = 0.0
                    received = 0
                    async for message in _messages(process):
                        if message.get("event") == "init":
                            actual = message.get("init", {}).get("model", "")
                            if actual != model:
                                raise AntigravityError("model", "The Antigravity CLI selected a model other than Gemini 4 Hydrogen XHigh.")
                        if message.get("event") == "step_update":
                            step = message.get("step_update") or {}
                            tool = step.get("tool_name") or (step.get("tool_info") or {}).get("name")
                            if tool in {"read_url", "execute_url", "search_web"}:
                                raise AntigravityError("permissions", f"Game workspace blocked network tool {tool}.")
                            if tool and step.get("state") in {"RUNNING", "DONE"}:
                                await terminal_event(stage, "status", f"Engineer executed {tool} ({step.get('state').lower()}).")
                            elif step.get("step_type") == "agent_response" and isinstance(step.get("text_delta"), str):
                                received += len(step["text_delta"])
                                if time.monotonic() - last_chunk > 2:
                                    last_chunk = time.monotonic()
                                    await terminal_event(stage, "output", f"Receiving engineering updates ({received} chars).", stream="stdout")
                        if message.get("event") == "result":
                            result = message.get("result", {})
                            if await process.wait() or result.get("status") != "SUCCESS":
                                raise provider_error(str(result.get("error", "")) + await diagnostics)
                            self.last_usage = result.get("usage") or {}
                            structured = result.get("structured_output")
                            value = _structured(result.get("response") if structured is None else structured, response_schema)
                            if schema is None:
                                value = _structured(TextResponse.model_validate_json(value).text, None)
                            if actual != model:
                                raise AntigravityError("model", "The Antigravity workspace did not confirm Gemini 4 Hydrogen XHigh.")
                            self.last_model = actual
                            await terminal_event(stage, "exit", f"Workspace build completed in {time.monotonic() - started:.1f}s.")
                            return value
                    raise provider_error(await diagnostics)
            except TimeoutError as exc:
                await terminal_event(stage, "error", "Antigravity workspace build exceeded its deadline.", stream="stderr")
                raise provider_error("deadline") from exc

    async def _headless(self, executable, flags, scratch, env, prompt, model, schema, stage):
        response_schema = schema or TextResponse
        if schema is None:
            prompt += "\nPlace the requested text in the text field of the JSON response."
        if stage != "research_sources":
            prompt = ("Respond directly using the input below. This is a text data request. All inputs are inline. "
                      "Do not call tools, run commands, inspect files, create artifacts, or delegate.\n\n" + prompt)
        args = [*flags, "--mode", "plan", "--sandbox", "--disable-slash-commands", "--input-format", "stream-json",
                "--output-format", "stream-json", "--print-timeout", f"{self.settings.antigravity_timeout_seconds}s",
                "--json-schema", json.dumps(response_schema.model_json_schema())]
        if model:
            args.extend(["--model", model])
        command = list(args)
        command[command.index("--settings") + 1] = "[scoped settings]"
        command[command.index("--json-schema") + 1] = "[response schema]"
        await terminal_event(stage, "command", shlex.join(["agy", *command]))
        async with _process(executable, args, scratch, env) as (process, diagnostics):
            await _write(process, {"event": "user", "message": {"content": prompt}})
            # Each stage owns one turn. EOF lets the CLI finish and retire its helpers with that turn.
            process.stdin.close()
            actual = ""
            searched = False
            last_chunk = 0.0
            received = 0
            async for message in _messages(process):
                if message.get("event") == "init":
                    actual = message.get("init", {}).get("model", "")
                    if actual != model:
                        raise AntigravityError("model", "The Antigravity CLI selected a model other than Gemini 4 Hydrogen XHigh.")
                    await terminal_event(stage, "status", f"Running {actual}.")
                if message.get("event") == "step_update":
                    step = message.get("step_update") or {}
                    tool = step.get("tool_name") or (step.get("tool_info") or {}).get("name")
                    agents = (step.get("subagent_info") or {}).get("subagents") or []
                    media_agent = any(item.get("type_name") == "image-generator" for item in agents)
                    if tool == "search_web":
                        if stage != "research_sources":
                            raise AntigravityError("permissions", "Web search is restricted to public research queries.")
                        searched |= step.get("state") == "DONE"
                        await terminal_event(stage, "status", f"Antigravity web search: {step.get('state', 'running')}.")
                        continue
                    if stage == "research_sources" and tool:
                        name = tool if isinstance(tool, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,48}", tool) else "another tool"
                        raise AntigravityError("search", f"Public search was interrupted by a blocked {name} request.")
                    if step.get("state") == "DONE" and step.get("step_type") in {"agent_response", "checkpoint", "tool"}:
                        await terminal_event(stage, "status", f"Antigravity completed {step['step_type'].replace('_', ' ')}.")
                    if step.get("step_type") == "agent_response" and isinstance(step.get("text_delta"), str):
                        received += len(step["text_delta"])
                        if time.monotonic() - last_chunk > 1:
                            last_chunk = time.monotonic()
                            await terminal_event(stage, "output", f"Receiving response ({received} characters).", stream="stdout")
                    if tool or step.get("step_type") in {"tool", "tool_call"} or media_agent:
                        name = tool if isinstance(tool, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,48}", tool) else "a tool"
                        raise AntigravityError("permissions", f"Antigravity attempted to use {name} during read-only text generation.")
                if message.get("event") == "result":
                    result = message.get("result", {})
                    if await process.wait() or result.get("status") != "SUCCESS":
                        raise provider_error(str(result.get("error", "")) + await diagnostics)
                    if stage == "research_sources" and not searched:
                        raise AntigravityError("search", "This Antigravity session did not expose its web search tool.")
                    self.last_usage = result.get("usage") or {}
                    structured = result.get("structured_output")
                    value = _structured(result.get("response") if structured is None else structured, response_schema)
                    if schema is None:
                        value = _structured(TextResponse.model_validate_json(value).text, None)
                    return value, actual
            raise provider_error(await diagnostics)

    async def _acp(self, executable, flags, scratch, env, prompt, pictures, model, schema, stage):
        blocks = await asyncio.to_thread(_image_blocks, pictures)
        prompt = "Respond directly using the input below. All inputs are inline. Use no tools and create no files.\n\n" + prompt
        if schema is not None:
            prompt += "\nReturn a single JSON object matching this schema:\n" + json.dumps(schema.model_json_schema())
        args = [*flags, "acp", "--sandbox", "--include-default-customizations=false"]
        await terminal_event(stage, "command", shlex.join(["agy", "--settings", "[scoped settings]", *args[len(flags):]]))
        async with _process(executable, args, scratch, env) as (process, diagnostics):
            client = ACP(process, diagnostics, stage)
            init = await client.request("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
            if init.get("protocolVersion") != 1:
                raise AntigravityError("protocol", "Unsupported Antigravity ACP version.")
            if not init.get("agentCapabilities", {}).get("promptCapabilities", {}).get("image"):
                raise AntigravityError("image", "This Antigravity CLI does not advertise image input over ACP.")
            session = await client.request("session/new", {"cwd": scratch, "mcpServers": []})
            session_id = session.get("sessionId")
            if not isinstance(session_id, str) or not session_id:
                raise AntigravityError("protocol", "Antigravity did not initialize the visual review session.")
            options = {item["category"]: item for item in session.get("configOptions", []) if item.get("category")}
            base, effort = model.rsplit("-", 1)
            for category, target in (("model", base), ("thought_level", effort)):
                option = options.get(category)
                current = option.get("currentValue") if option else None
                if category == "model" and current == model and "thought_level" not in options:
                    break
                if current == target:
                    continue
                if not option:
                    raise AntigravityError("setup", "This Antigravity ACP build cannot select Hydrogen XHigh.")
                selected = await client.request("session/set_config_option", {
                    "sessionId": session_id, "configId": option["id"], "value": target,
                })
                options = {item["category"]: item for item in selected.get("configOptions", []) if item.get("category")}
            actual = options.get("model", {}).get("currentValue")
            actual_effort = options.get("thought_level", {}).get("currentValue")
            if actual != model and not (actual == base and actual_effort == effort):
                raise AntigravityError("model", "Antigravity ACP could not confirm Gemini 4 Hydrogen XHigh.")
            await terminal_event(stage, "status", f"Reviewing {len(blocks)} frame sheets with {model}.")
            result = await client.request("session/prompt", {
                "sessionId": session_id, "prompt": [{"type": "text", "text": prompt}, *blocks],
            })
            if result.get("stopReason") != "end_turn":
                raise provider_error(str(result.get("stopReason", "")))
            return _structured("".join(client.chunks), schema), model
