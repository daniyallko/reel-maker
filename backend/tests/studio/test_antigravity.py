import json
import os
import signal
import sys

import pytest
from PIL import Image
from pydantic import BaseModel

from app.config import ANTIGRAVITY_MODEL, Settings
from app.schemas import ProjectStatus
from app.studio.antigravity import AntigravityError, AntigravityProvider
from app.studio.jobs import StudioJobManager


class Review(BaseModel):
    usable: bool


def launcher(tmp_path, script):
    path = tmp_path / "agy"
    path.write_text(f"#!{sys.executable}\n" + script, encoding="utf-8")
    path.chmod(0o700)
    return AntigravityProvider(Settings(_env_file=None, studio_ai_provider="antigravity",
                                        antigravity_cli_path=str(path), antigravity_timeout_seconds=1))


@pytest.mark.asyncio
async def test_text_provider_enforces_structured_output_without_passing_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("AMD_TOKENLAB_API_KEY", "backend-only")
    provider = launcher(tmp_path, """
import json, os, sys
assert "AMD_TOKENLAB_API_KEY" not in os.environ
assert "--sandbox" in sys.argv and "--disable-slash-commands" in sys.argv
assert sys.argv[sys.argv.index("--model")+1] == "gemini-4-hydrogen-xhigh"
event = json.loads(sys.stdin.readline())
assert event["event"] == "user" and event["message"]["content"].endswith("Assess this.")
assert "Do not call tools" in event["message"]["content"]
assert "Assess this." not in sys.argv
print(json.dumps({"event":"init","init":{"model":"gemini-4-hydrogen-xhigh"}}), flush=True)
print(json.dumps({"event":"result","result":{"status":"SUCCESS","structured_output":{"usable":True}}}), flush=True)
""")
    assert json.loads(await provider.generate("Assess this.", schema=Review)) == {"usable": True}


@pytest.mark.asyncio
async def test_headless_validates_json_response_when_structured_output_is_null(tmp_path):
    provider = launcher(tmp_path, """
import json, sys
sys.stdin.readline()
print(json.dumps({"event":"init","init":{"model":"gemini-4-hydrogen-xhigh"}}), flush=True)
print(json.dumps({"event":"result","result":{"status":"SUCCESS","structured_output":None,
                                           "response":json.dumps({"usable":True})}}), flush=True)
""")
    assert json.loads(await provider.generate("Assess this.", schema=Review)) == {"usable": True}


@pytest.mark.asyncio
async def test_headless_closes_input_and_cleans_up_the_group_after_the_leader_exits(tmp_path, monkeypatch):
    attempts = []
    kill_group = os.killpg

    def record_cleanup(group, sig):
        attempts.append(sig)
        kill_group(group, sig)

    monkeypatch.setattr("app.studio.antigravity.os.killpg", record_cleanup)
    provider = launcher(tmp_path, """
import json, sys
sys.stdin.readline()
assert sys.stdin.read() == ""
print(json.dumps({"event":"init","init":{"model":"gemini-4-hydrogen-xhigh"}}), flush=True)
print(json.dumps({"event":"result","result":{"status":"SUCCESS","structured_output":{"usable":True}}}), flush=True)
""")
    assert json.loads(await provider.generate("Review", schema=Review)) == {"usable": True}
    assert attempts == [signal.SIGKILL]


@pytest.mark.asyncio
async def test_motion_provider_uses_a_json_schema_for_plain_text(tmp_path):
    provider = launcher(tmp_path, """
import json, sys
schema = json.loads(sys.argv[sys.argv.index("--json-schema") + 1])
assert schema["properties"]["text"]["type"] == "string"
prompt = json.loads(sys.stdin.readline())["message"]["content"]
assert "Draw a ring." in prompt and "text field of the JSON response" in prompt
print(json.dumps({"event":"init","init":{"model":"gemini-4-hydrogen-xhigh"}}), flush=True)
print(json.dumps({"event": "result", "result": {
    "status": "SUCCESS", "structured_output": {"text": "ctx.stroke();"}
}}), flush=True)
""")
    assert await provider.generate("Draw a ring.", stage="motion_1") == "ctx.stroke();"


@pytest.mark.asyncio
async def test_acp_sends_read_only_data_and_collects_only_agent_message(tmp_path):
    image = tmp_path / "review.png"
    Image.new("RGB", (4, 4), "yellow").save(image)
    provider = launcher(tmp_path, """
import base64, json, sys
assert "acp" in sys.argv and "--sandbox" in sys.argv
for command in sys.stdin:
    event = json.loads(command)
    method = event["method"]
    if method == "initialize":
        result = {"protocolVersion":1,"agentCapabilities":{"promptCapabilities":{"image":True}}}
    elif method == "session/new":
        assert event["params"]["mcpServers"] == []
        result = {"sessionId":"s", "configOptions":[
            {"category":"model","id":"model","currentValue":"gemini-4-hydrogen"},
            {"category":"thought_level","id":"thought_level","currentValue":"high"},
        ]}
    elif method == "session/set_config_option":
        assert event["params"]["configId"] == "thought_level" and event["params"]["value"] == "xhigh"
        result = {"configOptions":[
            {"category":"model","id":"model","currentValue":"gemini-4-hydrogen"},
            {"category":"thought_level","id":"thought_level","currentValue":"xhigh"},
        ]}
    else:
        text, image = event["params"]["prompt"]
        assert text["type"] == "text"
        assert "Use no tools" in text["text"]
        assert image["type"] == "image" and base64.b64decode(image["data"]).startswith(b"\\xff\\xd8")
        print(json.dumps({"jsonrpc":"2.0","method":"session/update","params":{"update":{
            "sessionUpdate":"agent_message_chunk","content":{"type":"text","text":json.dumps({"usable":True})}}}}), flush=True)
        result = {"stopReason":"end_turn"}
    print(json.dumps({"jsonrpc":"2.0","id":event["id"],"result":result}), flush=True)
""")
    assert json.loads(await provider.generate("Review", (image,), stage="visual_review", schema=Review)) == {"usable": True}


@pytest.mark.asyncio
async def test_terminal_quota_failure_excludes_raw_diagnostics(tmp_path):
    provider = launcher(tmp_path, """
import json, sys
sys.stdin.readline()
print(json.dumps({"event":"result","result":{"status":"ERROR","error":"429 quota account-private"}}))
sys.exit(3)
""")
    with pytest.raises(AntigravityError, match="quota") as error:
        await provider.generate("Review", schema=Review)
    assert error.value.category == "quota"
    assert "account-private" not in str(error.value)


@pytest.mark.asyncio
async def test_headless_tool_calls_fail_without_echoing_arguments(tmp_path):
    provider = launcher(tmp_path, """
import json, sys
sys.stdin.readline()
print(json.dumps({"event":"init","init":{"model":"gemini-4-hydrogen-xhigh"}}), flush=True)
print(json.dumps({"event":"step_update","step_update":{
    "step_type":"tool", "tool_name":"run_command", "tool_info":{"parameters":{"private":"private-command"}},
}}), flush=True)
""")
    with pytest.raises(AntigravityError, match="run_command") as error:
        await provider.generate("Draw a ring.", stage="motion_recipe_batch_1")
    assert error.value.category == "permissions"
    assert "private-command" not in str(error.value)


@pytest.mark.asyncio
async def test_resume_pins_the_antigravity_provider_and_models(tmp_path, monkeypatch):
    calls = []

    async def failed_stage(settings, *_args, provider=None, **_kwargs):
        calls.append((settings.effective_studio_provider, provider.models))
        raise AntigravityError("quota", "Temporary Antigravity quota failure.")

    monkeypatch.setattr("app.studio.directed_reel.make_film", failed_stage)
    settings = Settings(
        _env_file=None, data_dir=tmp_path, studio_ai_provider="antigravity",
        antigravity_text_model="fast", antigravity_director_model="director", antigravity_vision_model="vision",
        amd_tokenlab_api_key="present-but-unused",
    )
    manager = StudioJobManager(settings)
    project = await manager.create_input("An abstract story about a ring", "deep_dive", "Fenrir", [])
    job = manager.get(project.id)
    await job.task
    assert job.snapshot().can_resume
    assert job.status == ProjectStatus.FAILED
    restarted = StudioJobManager(settings.model_copy(update={"studio_ai_provider": "amd", "antigravity_text_model": ""}))
    restarted.resume(project.id)
    await restarted.get(project.id).task
    assert calls == [("antigravity", (ANTIGRAVITY_MODEL,) * 3)] * 2
