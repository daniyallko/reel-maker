import asyncio
import json

import pytest

from app.config import Settings
from app.original_games.spec import BuildArtifact
from app.studio.antigravity import AntigravityError, AntigravityProvider, STUDIO_TOOL_PERMISSIONS


def test_studio_tool_permissions_allow_local_tools_but_deny_network_urls():
    assert "command(*)" in STUDIO_TOOL_PERMISSIONS["allow"]
    assert "write_file(*)" in STUDIO_TOOL_PERMISSIONS["allow"]
    assert "read_file(*)" in STUDIO_TOOL_PERMISSIONS["allow"]
    assert "read_url(*)" in STUDIO_TOOL_PERMISSIONS["deny"]
    assert "execute_url(*)" in STUDIO_TOOL_PERMISSIONS["deny"]


def test_run_game_studio_invokes_auto_mode_and_parses_artifact(tmp_path, monkeypatch):
    seen_args = []

    class FakeProc:
        def __init__(self):
            self.pid = 99999
            self.returncode = 0
            self.stdin = self
            self.lines = iter([
                json.dumps({"event": "init", "init": {"model": "gemini-4-hydrogen-xhigh"}}).encode() + b"\n",
                json.dumps({"event": "step_update", "step_update": {"tool_name": "write_file", "state": "DONE"}}).encode() + b"\n",
                json.dumps({"event": "result", "result": {
                    "status": "SUCCESS",
                    "structured_output": {
                        "entry_file": "dist/index.html",
                        "title": "Pulse Grid",
                        "premise": "Survive vector waves.",
                        "objective": "Reach wave 5.",
                        "genre": "shooter",
                        "controls": [{"label": "Move", "keys": "WASD"}],
                        "implemented_features": ["Wave spawner"],
                        "self_test_notes": "Passed.",
                    },
                }}).encode() + b"\n",
            ])

        def write(self, _data):
            pass

        async def drain(self):
            pass

        def close(self):
            pass

        async def wait(self):
            return 0

        @property
        def stdout(self):
            return self

        async def readline(self):
            return next(self.lines, b"")

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def fake_process(exe, args, directory, env):
        seen_args.append((args, directory))
        async def diag():
            return ""
        yield FakeProc(), diag()

    monkeypatch.setattr("app.studio.antigravity._process", fake_process)
    provider = AntigravityProvider(Settings(_env_file=None, data_dir=tmp_path, antigravity_cli_path="/bin/true"))
    raw = asyncio.run(provider.run_game_studio("Build Pulse Grid", tmp_path, schema=BuildArtifact, timeout_seconds=120))
    parsed = BuildArtifact.model_validate_json(raw)
    assert parsed.title == "Pulse Grid"
    args, directory = seen_args[0]
    assert directory == str(tmp_path)
    assert "--mode" in args and args[args.index("--mode") + 1] == "auto"
    assert "--dangerously-skip-permissions" in args
    assert "--sandbox" not in args


def test_run_game_studio_blocks_network_tool_calls(tmp_path, monkeypatch):
    class NetToolProc:
        def __init__(self):
            self.pid = 99998
            self.stdin = self
            self.lines = iter([
                json.dumps({"event": "init", "init": {"model": "gemini-4-hydrogen-xhigh"}}).encode() + b"\n",
                json.dumps({"event": "step_update", "step_update": {"tool_name": "read_url", "state": "RUNNING"}}).encode() + b"\n",
            ])
        def write(self, _): pass
        async def drain(self): pass
        def close(self): pass
        async def wait(self): return 0
        @property
        def stdout(self): return self
        async def readline(self): return next(self.lines, b"")

    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def fake_process(*_a):
        async def diag(): return ""
        yield NetToolProc(), diag()

    monkeypatch.setattr("app.studio.antigravity._process", fake_process)
    provider = AntigravityProvider(Settings(_env_file=None, data_dir=tmp_path, antigravity_cli_path="/bin/true"))
    with pytest.raises(AntigravityError, match="read_url"):
        asyncio.run(provider.run_game_studio("Build", tmp_path, schema=BuildArtifact))


def test_run_game_studio_extracts_embedded_json_artifact_from_prose(tmp_path, monkeypatch):
    payload = {
        "entry_file": "src/index.html",
        "title": "Lumenrift",
        "premise": "Survive cavern swarms.",
        "objective": "Defeat wave 5.",
        "genre": "shooter",
        "controls": [{"label": "Move", "keys": "WASD"}],
        "implemented_features": ["Dash"],
        "self_test_notes": "Clean",
    }

    class FencedProc:
        def __init__(self):
            self.pid = 99997
            self.stdin = self
            self.lines = iter([
                json.dumps({"event": "init", "init": {"model": "gemini-4-hydrogen-xhigh"}}).encode() + b"\n",
                json.dumps({"event": "result", "result": {
                    "status": "SUCCESS",
                    "structured_output": None,
                    "response": "Fixed frame time bottleneck.\n```json\n" + json.dumps(payload) + "\n```",
                }}).encode() + b"\n",
            ])
        def write(self, _): pass
        async def drain(self): pass
        def close(self): pass
        async def wait(self): return 0
        @property
        def stdout(self): return self
        async def readline(self): return next(self.lines, b"")

    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def fake_process(*_a):
        async def diag(): return ""
        task = asyncio.create_task(diag())
        try:
            yield FencedProc(), task
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    monkeypatch.setattr("app.studio.antigravity._process", fake_process)
    provider = AntigravityProvider(Settings(_env_file=None, data_dir=tmp_path, antigravity_cli_path="/bin/true"))
    raw = asyncio.run(provider.run_game_studio("Fix", tmp_path, schema=BuildArtifact))
    parsed = BuildArtifact.model_validate_json(raw)
    assert parsed.title == "Lumenrift" and parsed.entry_file == "src/index.html"
