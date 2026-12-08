import pytest
from pydantic import ValidationError

from app.config import Settings
from app.original_games.spec import (
    BuildArtifact,
    BuildRequest,
    ControlBinding,
    GameBlueprint,
    Package,
    QAControlAction,
    QASummary,
    ReviseRequest,
    VisualCritique,
)


def test_studio_settings_defaults():
    settings = Settings(_env_file=None)
    assert settings.game_studio_timeout_seconds == 900
    assert settings.game_studio_repair_rounds == 2


def test_build_request_accepts_expanded_preferences():
    for pref in ("auto", "platformer", "run-and-gun", "racing", "shooter", "roguelite", "puzzle", "3d", "deck", "idle"):
        req = BuildRequest(request_key="a" * 32, brief="Build a stylized game.", preference=pref)
        assert req.preference == pref


def test_html5_package_and_blueprint_contracts():
    blueprint = GameBlueprint(
        title="Orbital Drift",
        premise="Pilot a razor-sharp intercept craft through collapsing asteroid rings.",
        objective="Destroy 3 core relays and survive the swarm.",
        genre="shooter",
        difficulty="normal",
        rendering_stack="canvas2d",
        camera_view="top-down",
        core_loop="Thrust, drift around debris, chain thruster boosts, and fire rail shots.",
        visual_direction="Deep slate void, warm amber core glow, cyan shield arcs, crisp silhouette ship, minimal bottom HUD.",
        audio_direction="Driving synthwave bass pulse at 128 BPM with crisp railgun transients and bass impact thuds.",
        palette=["#0c1220", "#18243c", "#f4a261", "#48cae4", "#f8f9fa"],
        controls=[ControlBinding(label="Steer & Thrust", keys="WASD / Arrows"), ControlBinding(label="Fire Rail", keys="Space / Click")],
        qa_scenarios=[QAControlAction(action="click_center", hold_ms=150), QAControlAction(action="key", key="ArrowRight", hold_ms=350)],
    )
    assert blueprint.rendering_stack == "canvas2d"

    pkg = Package(
        build_id="a" * 22,
        title="Orbital Drift",
        premise=blueprint.premise,
        objective=blueprint.objective,
        genre="shooter",
        controls=blueprint.controls,
        html="<!doctype html><html><body><canvas id='c'></canvas>" + ("x" * 200) + "</body></html>",
        thumbnail_url="data:image/jpeg;base64," + ("A" * 32),
        qa_summary=QASummary(
            verified_frames=4,
            console_errors=0,
            canvas_changed=True,
            critic_scores={"visual_craft": 9, "readability": 8, "hud_and_ui": 8, "gameplay_dynamism": 9, "prompt_fidelity": 9},
            repair_rounds=0,
        ),
    )
    assert pkg.version == 3 and pkg.kind == "original"

    revise = ReviseRequest(base_revision=1, instructions="Add a boss wave.", request_key="b" * 32)
    assert revise.base_revision == 1

    critique = VisualCritique(
        passed=False,
        scores={"visual_craft": 6, "readability": 8, "hud_and_ui": 8, "gameplay_dynamism": 7, "prompt_fidelity": 8},
        issues=["Player ship lacks thrust trail."],
    )
    assert not critique.passed

    with pytest.raises(ValidationError):
        Package.model_validate({
            "version": 2, "kind": "original", "build_id": "a" * 22,
            "title": "Legacy", "premise": "Old", "objective": "Old",
            "features": [], "timer_seconds": None, "difficulty": "normal",
            "rooms": [], "assets": [], "accent": "#ffffff",
        })
