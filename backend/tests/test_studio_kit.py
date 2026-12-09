import shutil
import subprocess

from app.original_games.spec import ControlBinding, GameBlueprint, QAControlAction
from app.original_games.studio_kit import prepare_game_workspace
from app.studio.reel_skills import STAGE_SKILLS, skilled_prompt


def sample_blueprint(stack="canvas2d"):
    return GameBlueprint(
        title="Neon Drift",
        premise="Drift around tight coastal hairpins.",
        objective="Win 2 laps.",
        genre="racing",
        difficulty="normal",
        rendering_stack=stack,
        camera_view="top-down",
        core_loop="Steer, handbrake drift, chain boost pads.",
        visual_direction="Twilight tarmac, glowing apex strips, dust trails.",
        audio_direction="Bass pulse synth and tire screech filtered noise.",
        palette=["#0c1220", "#1f2e47", "#ff8a4c", "#47d7ff", "#ffffff"],
        controls=[ControlBinding(label="Drive", keys="WASD / Arrows")],
        qa_scenarios=[QAControlAction(action="click_center"), QAControlAction(action="key", key="ArrowUp", hold_ms=400)],
    )


def test_workspace_preparation_copies_kit_skills_and_optional_threejs(tmp_path):
    ws = tmp_path / "ws"
    paths = prepare_game_workspace(ws, "Build a fast neon drift racer", sample_blueprint("threejs"))
    assert paths["blueprint"].is_file()
    assert paths["brief"].read_text(encoding="utf-8") == "Build a fast neon drift racer"
    assert paths["runtime_kit"].is_file()
    assert paths["craft_guide"].is_file()
    assert paths["smoke_helper"].is_file()
    assert (ws / "src").is_dir() and (ws / "dist").is_dir()
    if (paths["vendor_dir"] / "three.min.js").exists():
        assert (paths["vendor_dir"] / "three.min.js").stat().st_size > 100_000

    node = shutil.which("node")
    assert node is not None
    syntax = subprocess.run([node, "--check", str(paths["runtime_kit"])], capture_output=True, text=True, check=False)
    assert syntax.returncode == 0, syntax.stderr

    # Verify runtime-kit safeStorage works in a simulated opaque-origin thrown localStorage
    probe = subprocess.run(
        [
            node,
            "-e",
            (
                "const fs = require('node:fs');"
                "globalThis.window = { addEventListener() {}, postMessage() {} };"
                "Object.defineProperty(globalThis, 'localStorage', { get() { throw new Error('SecurityError'); } });"
                "eval(fs.readFileSync(" + repr(str(paths["runtime_kit"])) + ", 'utf8'));"
                "const s = globalThis.ArcadeKit.safeStorage('g');"
                "s.set('hi', 42);"
                "if (s.get('hi') !== 42) process.exit(1);"
                "const listeners = {};"
                "globalThis.addEventListener = (ev, fn) => { (listeners[ev] ||= []).push(fn); };"
                "const fakeCanvas = { getBoundingClientRect: () => ({ left:0, top:0, width:1280, height:720 }), width:1280, height:720, addEventListener() {}, focus() {} };"
                "const inp = globalThis.ArcadeKit.createInput(fakeCanvas);"
                "listeners.keydown.forEach((fn) => fn({ code: 'KeyD', preventDefault() {} }));"
                "if (!inp.isDown('KeyD')) process.exit(2);"
                "listeners.blur.forEach((fn) => fn());"
                "if (inp.isDown('KeyD')) process.exit(3);"
                "const aud = globalThis.ArcadeKit.createAudioEngine();"
                "listeners.message.forEach((fn) => fn({ data: { type: 'STUDIO_VOLUME', volume: 25 } }));"
                "if (aud.getVolume() !== 25) process.exit(4);"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr


def test_stage_skills_cleanly_mapped_without_legacy_original_keys():
    for removed in ("game_race_design", "game_scenario_design", "game_original_design"):
        assert removed not in STAGE_SKILLS
    assert "game-studio-html5" in skilled_prompt("game_studio", "Build test.")
    assert "game-blueprint" in skilled_prompt("game_blueprint", "Plan test.")
    assert "game-visual-critic" in skilled_prompt("game_visual_critic", "Review test.")
