# Autonomous HTML5 Game Studio Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace Prompt Arcade's template-filled game generator (`original_games`) with an autonomous agentic HTML5 Game Studio powered by tool-enabled Antigravity CLI (`agy`) sessions, real headless Playwright Chromium playtesting inside an exact sandboxed iframe harness, and multimodal screenshot critique (`_acp`), plus prompt-driven `"Edit with AI"` revisions.

**Architecture:** `original_games/worker.py` orchestrates four background stages: (1) read-only `GameBlueprint` planning, (2) a per-build isolated workspace where `agy --mode auto --dangerously-skip-permissions` authors modular HTML5/Canvas2D/WebGL2/Three.js code alongside our reusable `runtime-kit.js`, runs self-tests, inspects screenshots, and repairs issues, (3) deterministic local bundling into a single zero-CDN HTML document + independent headless Chromium verification (`qa_runner.py`) + `_acp` multimodal visual critic with up to `game_studio_repair_rounds` polish loops, and (4) storage in `games.sqlite3` served in a responsive `Html5GamePlayer` (`<iframe sandbox="allow-scripts">`). All legacy `v2` original game compilers, runtimes, dual schemas, and coordinate editors are deleted cleanly while `/arcade/` and `/puzzles/` remain untouched on their own routes.

**Tech Stack:** Python 3.12+/3.14, FastAPI, Pydantic v2, SQLite, BeautifulSoup4, Pillow, Playwright Chromium (`playwright`), Node v22+, Antigravity CLI (`agy`, `gemini-4-hydrogen-xhigh`), Next.js 16 + React 19 + TypeScript, Vitest.

**Spec:** [2026-12-08-autonomous-game-studio-design.md](file:///home/daniyallko/reel-maker/docs/superpowers/specs/2026-12-08-autonomous-game-studio-design.md)

## Global Constraints

- **Maximum quality over token/quota conservation:** Give `agy` full workspace engineering capability (`--mode auto`) and preserve `game_studio_timeout_seconds` (`900s` default, range `60–3600`) + `game_studio_repair_rounds` (`2` default, range `0–5`).
- **Zero legacy `v2` compatibility:** Delete `assets.py`, `compiler.py`, `racing.py`, `racing_runtime.*`, `runtime.*`, `scenarios.py`, `scenario_runtime.*`, `validate.mjs`, `backend/app/studio/skills/original-*`, `PUT /api/games/original/drafts/{draft_id}`, `phash` sprite checks, `OriginalGamePlayer`, `RacingPlayer`, `ScenarioPlayer`, `racing-render.ts`, and `v2` models/editors. Return `404` on incompatible old rows rather than carrying dual decoders.
- **Keep sibling routes intact:** `/arcade/` (`ArcadeLevel` demo) and `/puzzles/` (`GameSpec` educational builder) in `backend/app/games.py` and `frontend/app/arcade|puzzles|play` stay working without regression.
- **100% self-contained zero-CDN HTML output:** Every bundled game fits `<= 4_500_000` chars (`Package.html`), serialized `Package` JSON fits `<= 5_500_000` bytes (`storage.complete`), and enforces runtime CSP `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:; worker-src blob:; connect-src 'none';`.
- **Production-faithful sandbox QA:** Independent Playwright verification MUST execute the bundled HTML inside `<iframe id="game-frame" sandbox="allow-scripts" srcdoc="...">` under `configure_offline_page` with SwiftShader/ANGLE WebGL fallback arguments, asserting `0` console/page errors, non-blank title frame, canvas visual/state progression across scripted inputs, and working restart.
- **Process and workspace hygiene:** Always terminate `agy` process groups cleanly via `os.killpg(..., SIGKILL)`, close Playwright browsers cleanly in `finally`, delete per-build scratch directories, and renew `worker.py` leases every `1s`.

## Review Focus

1. **Workspace traversal or external CDN script injection in `bundle_game_html()`:** `<script src="../../etc/passwd">` or `<script src="https://cdn.example.com/lib.js">` or CSS `url(http://...)` must raise `ValueError` deterministically instead of shipping external links or reading outside the build workspace. *(Pinned in Task 2: `backend/tests/test_game_bundler.py`)*
2. **Opaque-origin `SecurityError` or outbound `fetch()` inside `<iframe sandbox="allow-scripts">`:** Unguarded `window.localStorage` access throws inside opaque-origin sandboxed iframes even though it succeeds in a normal tab; `qa_runner.verify_game_html()` must catch both `SecurityError` and blocked `fetch()` inside the exact iframe harness while `runtime-kit.js` `safeStorage()` avoids crashing. *(Pinned in Task 3 & Task 4: `backend/tests/test_studio_kit.py` & `backend/tests/test_qa_runner.py`)*
3. **Frozen canvas / unresponsive input passing load checks:** A game that draws a splash frame without crashing (`console_errors == 0`) but never responds to Start/Arrow/pointer inputs must fail `verify_game_html()` with a crisp frozen-canvas diagnostic and trigger an `agy` repair turn rather than marking `complete`. *(Pinned in Task 4 & Task 6: `backend/tests/test_qa_runner.py` & `backend/tests/test_original_games.py`)*
4. **Concurrent draft modification race & stale `v2` row lookup:** Two overlapping `revise` submissions against the same `draft_id` with `base_revision == 1` must let the first commit `Revision 2` and reject the second cleanly without overwriting newer history; requesting a legacy `v2` draft/share must return clean `404` instead of `500`. *(Pinned in Task 6: `backend/tests/test_original_games.py`)*
5. **Iframe keyboard scroll hijack & mute synchronization:** Pressing Arrow/Space inside `Html5GamePlayer` must keep focus inside the game container, toggling sound sends `{ type: "STUDIO_MUTE", muted }` via `postMessage`, and submitting `"Edit with AI"` calls `POST /api/games/original/drafts/{id}/revise` and reloads cleanly onto the updated revision. *(Pinned in Task 7: `frontend/tests/html5-game-studio.test.tsx`)*

---

### Task 1: Remove Legacy `v2` Compilers/Runtimes, Extend Config & Define Single HTML5 Schemas

**Files:**
- Delete: `backend/app/original_games/assets.py`, `compiler.py`, `racing.py`, `racing_runtime.mjs`, `racing_runtime.d.mts`, `runtime.mjs`, `runtime.d.mts`, `scenarios.py`, `scenario_runtime.mjs`, `scenario_runtime.d.mts`, `validate.mjs`
- Delete: `backend/app/studio/skills/original-assets/`, `original-level-design/`, `original-mechanics/`, `original-racing/`, `original-scenario/`, `original-world/`
- Modify: `backend/pyproject.toml:39-42`
- Modify: `backend/app/config.py:31-35`
- Modify: `backend/app/original_games/spec.py`
- Test: `backend/tests/test_game_spec.py` (new focused unit test file)

**Interfaces:**
- Consumes: `backend/app/config.py` `Settings`, `BuildRequest` from callers
- Produces:
  - `Settings.game_studio_timeout_seconds: int = 900`, `Settings.game_studio_repair_rounds: int = 2`
  - `BuildRequest`, `ControlBinding`, `QAControlAction`, `GameBlueprint`, `BuildArtifact`, `VisualCritique`, `QASummary`, `Package`, `ReviseRequest` in `app.original_games.spec`

- [ ] **Step 1: Delete legacy `v2` original game modules and legacy `original-*` skills**

Run:
```bash
git rm -f \
  backend/app/original_games/assets.py \
  backend/app/original_games/compiler.py \
  backend/app/original_games/racing.py \
  backend/app/original_games/racing_runtime.mjs \
  backend/app/original_games/racing_runtime.d.mts \
  backend/app/original_games/runtime.mjs \
  backend/app/original_games/runtime.d.mts \
  backend/app/original_games/scenarios.py \
  backend/app/original_games/scenario_runtime.mjs \
  backend/app/original_games/scenario_runtime.d.mts \
  backend/app/original_games/validate.mjs
git rm -rf \
  backend/app/studio/skills/original-assets \
  backend/app/studio/skills/original-level-design \
  backend/app/studio/skills/original-mechanics \
  backend/app/studio/skills/original-racing \
  backend/app/studio/skills/original-scenario \
  backend/app/studio/skills/original-world
```

- [ ] **Step 2: Write the failing test in `backend/tests/test_game_spec.py`**

```python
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
```

- [ ] **Step 3: Run test to verify it fails**

Run: `.venv/bin/pytest backend/tests/test_game_spec.py -v`
Expected: FAIL (`ImportError` for missing `GameBlueprint` / `QASummary` / `ReviseRequest` and missing `game_studio_timeout_seconds`).

- [ ] **Step 4: Update `backend/pyproject.toml:39-42`, `backend/app/config.py:31-35`, and rewrite `backend/app/original_games/spec.py`**

In `backend/pyproject.toml:39-42`:
```toml
[tool.setuptools.package-data]
"app.studio" = ["skills/*/SKILL.md", "game_kit/*.js"]
```

In `backend/app/config.py`, replace `original_game_design_timeout_seconds` cleanly with the blueprint/studio timeouts while keeping `Settings` intact:
```python
    antigravity_timeout_seconds: int = Field(default=240, ge=1, le=600, validation_alias="ANTIGRAVITY_TIMEOUT_SECONDS")
    original_game_design_timeout_seconds: int = Field(default=360, ge=30, le=600, validation_alias="ORIGINAL_GAME_DESIGN_TIMEOUT_SECONDS")
    game_studio_timeout_seconds: int = Field(default=900, ge=60, le=3600, validation_alias="GAME_STUDIO_TIMEOUT_SECONDS")
    game_studio_repair_rounds: int = Field(default=2, ge=0, le=5, validation_alias="GAME_STUDIO_REPAIR_ROUNDS")
    antigravity_job_seconds: int = Field(default=900, ge=60, le=3600, validation_alias="ANTIGRAVITY_JOB_SECONDS")
```

Write `backend/app/original_games/spec.py`:
```python
"""Contracts for Autonomous HTML5 Game Studio planning, building, QA, and delivery."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Short = Annotated[str, Field(min_length=1, max_length=64)]
Line = Annotated[str, Field(min_length=1, max_length=180)]
Medium = Annotated[str, Field(min_length=1, max_length=600)]
Hex = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]

GamePreference = Literal[
    "auto",
    "platformer",
    "run-and-gun",
    "racing",
    "shooter",
    "roguelite",
    "puzzle",
    "3d",
    "tactical",
    "lanes",
    "royale",
    "extraction",
    "hero",
    "idle",
    "craft",
    "deck",
    "delivery",
]
RenderingStack = Literal["canvas2d", "webgl2", "threejs"]
CameraView = Literal["side-scroller", "top-down", "isometric", "chase", "cockpit", "arena", "3d-orbit", "first-person"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class BuildRequest(Contract):
    request_key: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    brief: Annotated[str, Field(min_length=1, max_length=30_000)]
    difficulty: Literal["easy", "normal", "hard"] = "normal"
    preference: GamePreference = "auto"
    world: Literal["auto", "forest", "cavern", "sky"] = "auto"


class ControlBinding(Contract):
    label: Short
    keys: Annotated[str, Field(min_length=1, max_length=80)]


class QAControlAction(Contract):
    action: Literal["click_center", "click_start", "key", "pointer_move"]
    key: Annotated[str | None, Field(default=None, max_length=32)] = None
    hold_ms: int = Field(default=250, ge=30, le=2500)


class GameBlueprint(Contract):
    title: Short
    premise: Line
    objective: Line
    genre: Short
    difficulty: Literal["easy", "normal", "hard"] = "normal"
    rendering_stack: RenderingStack
    camera_view: CameraView
    core_loop: Medium
    visual_direction: Medium
    audio_direction: Medium
    palette: list[Hex] = Field(min_length=4, max_length=6)
    controls: list[ControlBinding] = Field(min_length=1, max_length=8)
    qa_scenarios: list[QAControlAction] = Field(min_length=2, max_length=8)


class BuildArtifact(Contract):
    entry_file: Annotated[str, Field(min_length=1, max_length=160)] = "dist/index.html"
    title: Short
    premise: Line
    objective: Line
    genre: Short
    controls: list[ControlBinding] = Field(min_length=1, max_length=8)
    implemented_features: list[Line] = Field(default_factory=list, max_length=12)
    self_test_notes: Annotated[str, Field(default="", max_length=1200)] = ""


CriticDimension = Literal["visual_craft", "readability", "hud_and_ui", "gameplay_dynamism", "prompt_fidelity"]


class VisualCritique(Contract):
    passed: bool
    scores: dict[CriticDimension, Annotated[int, Field(ge=1, le=10)]]
    issues: list[Annotated[str, Field(min_length=1, max_length=240)]] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def complete_rubric(self):
        required = {"visual_craft", "readability", "hud_and_ui", "gameplay_dynamism", "prompt_fidelity"}
        if set(self.scores) != required:
            raise ValueError("Visual critique must score all five required rubric dimensions.")
        return self


class QASummary(Contract):
    verified_frames: int = Field(ge=1, le=64)
    console_errors: int = Field(ge=0)
    canvas_changed: bool
    critic_scores: dict[str, int] = Field(default_factory=dict)
    repair_rounds: int = Field(default=0, ge=0, le=10)


class Package(Contract):
    version: Literal[3] = 3
    kind: Literal["original"] = "original"
    build_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{22}$")]
    title: Short
    premise: Line
    objective: Line
    genre: Short
    controls: list[ControlBinding] = Field(min_length=1, max_length=8)
    html: Annotated[str, Field(min_length=200, max_length=4_500_000)]
    thumbnail_url: Annotated[str, Field(min_length=24, max_length=500_000)]
    qa_summary: QASummary
    sound: bool = True
    music_volume: int = Field(default=65, ge=0, le=100)


class ReviseRequest(Contract):
    base_revision: int = Field(ge=1)
    instructions: Annotated[str, Field(min_length=3, max_length=8000)]
    request_key: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class PackageSource(Contract):
    build: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{22}$")] | None = None
    draft: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{22}$")] | None = None
```

- [ ] **Step 5: Run test to verify it passes**

Run: `.venv/bin/pytest backend/tests/test_game_spec.py -v`
Expected: PASS (`3 passed`).

- [ ] **Step 6: Commit**

```bash
git add backend/pyproject.toml backend/app/config.py backend/app/original_games/spec.py backend/tests/test_game_spec.py
git commit -m "refactor(games): replace v2 game contracts with HTML5 Game Studio spec"
```

---

### Task 2: Build Deterministic Self-Contained Bundler & CSP Guard (`bundler.py`)

**Files:**
- Create: `backend/app/original_games/bundler.py`
- Test: `backend/tests/test_game_bundler.py`

**Interfaces:**
- Consumes: `workspace: Path`, optional `entry_file: str = "dist/index.html"`
- Produces: `bundle_game_html(workspace: Path, entry_file: str = "dist/index.html") -> str`

- [ ] **Step 1: Write the failing test in `backend/tests/test_game_bundler.py`**

```python
import pytest

from app.original_games.bundler import MAX_HTML_BYTES, bundle_game_html


def test_bundle_inlines_local_scripts_styles_and_injects_csp(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "styles.css").write_text("body { background: #10151c; margin: 0; }", encoding="utf-8")
    (tmp_path / "src" / "game.js").write_text("window.__GAME_BOOTED = true; console.log('ready');", encoding="utf-8")
    (tmp_path / "src" / "index.html").write_text(
        "<!doctype html><html><head><link rel='stylesheet' href='./styles.css'></head>"
        "<body><canvas id='c'></canvas><script src='./game.js'></script></body></html>",
        encoding="utf-8",
    )

    bundled = bundle_game_html(tmp_path, "src/index.html")
    assert "background: #10151c" in bundled
    assert "window.__GAME_BOOTED = true" in bundled
    assert '<script src=' not in bundled
    assert '<link ' not in bundled
    assert 'http-equiv="Content-Security-Policy"' in bundled
    assert "connect-src 'none'" in bundled


def test_bundle_falls_back_to_src_when_dist_missing(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "index.html").write_text("<!doctype html><html><body><canvas></canvas><script>1+1;</script></body></html>", encoding="utf-8")
    bundled = bundle_game_html(tmp_path)
    assert "<canvas></canvas>" in bundled


def test_bundle_blocks_path_traversal_and_external_cdn_refs(tmp_path):
    outside = tmp_path.parent / "host-secret.js"
    outside.write_text("window.secret = 1;", encoding="utf-8")
    workspace = tmp_path / "build"
    workspace.mkdir()
    (workspace / "src").mkdir()

    (workspace / "src" / "traversal.html").write_text(
        "<!doctype html><html><body><script src='../../host-secret.js'></script></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="outside the build workspace"):
        bundle_game_html(workspace, "src/traversal.html")

    (workspace / "src" / "cdn.html").write_text(
        "<!doctype html><html><body><script src='https://cdn.jsdelivr.net/npm/three/build/three.min.js'></script></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="External URL"):
        bundle_game_html(workspace, "src/cdn.html")

    (workspace / "src" / "css_url.html").write_text(
        "<!doctype html><html><head><style>body{background:url(http://evil.example/bg.png)}</style></head><body></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="External CSS URL"):
        bundle_game_html(workspace, "src/css_url.html")

    (workspace / "src" / "dangling_import.html").write_text(
        "<!doctype html><html><body><script type='module'>import { x } from './other.js';</script></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Unresolved ES module import"):
        bundle_game_html(workspace, "src/dangling_import.html")


def test_bundle_rejects_oversized_output(tmp_path):
    (tmp_path / "index.html").write_text("<html><body>" + ("a" * (MAX_HTML_BYTES + 100)) + "</body></html>", encoding="utf-8")
    with pytest.raises(ValueError, match="budget"):
        bundle_game_html(tmp_path, "index.html")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest backend/tests/test_game_bundler.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'app.original_games.bundler'`).

- [ ] **Step 3: Implement `backend/app/original_games/bundler.py`**

```python
"""Deterministic self-contained HTML5 game bundler and offline CSP enforcer."""
import re
from pathlib import Path

from bs4 import BeautifulSoup

MAX_HTML_BYTES = 4_500_000
CSP_POLICY = (
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "img-src data: blob:; "
    "font-src data:; "
    "media-src data: blob:; "
    "worker-src blob:; "
    "connect-src 'none'"
)
EXTERNAL_URL_RE = re.compile(r"^\s*(?:https?:|//|ws:|wss:)", re.IGNORECASE)
CSS_EXTERNAL_URL_RE = re.compile(r"url\(\s*['\"]?\s*(?:https?:|//)", re.IGNORECASE)
CSS_IMPORT_EXTERNAL_RE = re.compile(r"@import\s+(?:url\()?\s*['\"]?\s*(?:https?:|//)", re.IGNORECASE)
RELATIVE_ES_IMPORT_RE = re.compile(r"^\s*import\s+[^;]*from\s+['\"]\.\.?/", re.MULTILINE)


def _resolve_workspace_file(workspace: Path, base_dir: Path, raw_ref: str) -> Path:
    ref = raw_ref.strip()
    if not ref or EXTERNAL_URL_RE.match(ref):
        raise ValueError(f"External URL references are not allowed in standalone games: {ref}")
    clean_ref = ref.split("#", 1)[0].split("?", 1)[0]
    root = workspace.resolve()
    target = (root / clean_ref.lstrip("/")).resolve() if clean_ref.startswith("/") else (base_dir / clean_ref).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"Asset reference points outside the build workspace: {raw_ref}")
    if not target.is_file():
        raise ValueError(f"Referenced workspace asset was not found: {raw_ref}")
    return target


def _pick_entry_file(workspace: Path, preferred: str) -> Path:
    root = workspace.resolve()
    for candidate_rel in (preferred, "dist/index.html", "src/index.html", "index.html"):
        clean = candidate_rel.strip().lstrip("/")
        if not clean:
            continue
        candidate = (root / clean).resolve()
        if (candidate == root or root in candidate.parents) and candidate.is_file():
            return candidate
    raise ValueError("No index.html entry file was produced in the build workspace.")


def _validate_css(css_text: str) -> str:
    if CSS_EXTERNAL_URL_RE.search(css_text) or CSS_IMPORT_EXTERNAL_RE.search(css_text):
        raise ValueError("External CSS URL references are not allowed in standalone games.")
    return css_text


def _escape_inline_script(source: str) -> str:
    return source.replace("</script", "<\\/script")


def bundle_game_html(workspace: Path, entry_file: str = "dist/index.html") -> str:
    entry = _pick_entry_file(workspace, entry_file)
    raw_html = entry.read_text(encoding="utf-8")
    soup = BeautifulSoup(raw_html, "html.parser")

    for forbidden_tag in soup.find_all(["iframe", "object", "embed", "base"]):
        forbidden_tag.decompose()
    for csp_meta in soup.find_all("meta", attrs={"http-equiv": re.compile("^content-security-policy$", re.IGNORECASE)}):
        csp_meta.decompose()

    for link in list(soup.find_all("link")):
        href = link.get("href")
        rel = [item.lower() for item in (link.get("rel") or [])]
        if href and ("stylesheet" in rel or str(href).split("?", 1)[0].endswith(".css")):
            css_path = _resolve_workspace_file(workspace, entry.parent, str(href))
            style_tag = soup.new_tag("style")
            style_tag.string = _validate_css(css_path.read_text(encoding="utf-8"))
            link.replace_with(style_tag)
        elif href and EXTERNAL_URL_RE.match(str(href)):
            raise ValueError(f"External URL references are not allowed in standalone games: {href}")
        else:
            link.decompose()

    for style in soup.find_all("style"):
        if style.string:
            _validate_css(style.string)

    for tag in soup.find_all(True):
        inline_style = tag.get("style")
        if isinstance(inline_style, str):
            _validate_css(inline_style)
        for attr in ("src", "href", "poster", "action"):
            val = tag.get(attr)
            if isinstance(val, str) and EXTERNAL_URL_RE.match(val):
                raise ValueError(f"External URL references are not allowed in standalone games: {val}")

    for script in list(soup.find_all("script")):
        src = script.get("src")
        if src:
            js_path = _resolve_workspace_file(workspace, entry.parent, str(src))
            content = js_path.read_text(encoding="utf-8")
            if RELATIVE_ES_IMPORT_RE.search(content):
                raise ValueError(f"Unresolved ES module import in {src}; use classic <script src> tags or bundle scripts first.")
            inline_script = soup.new_tag("script")
            if script.get("type"):
                inline_script["type"] = script["type"]
            inline_script.string = _escape_inline_script(content)
            script.replace_with(inline_script)
        elif script.string and RELATIVE_ES_IMPORT_RE.search(script.string):
            raise ValueError("Unresolved ES module import in inline <script>; use classic <script src> tags or inline code.")

    policy = soup.new_tag("meta", attrs={"http-equiv": "Content-Security-Policy", "content": CSP_POLICY})
    if soup.head:
        soup.head.insert(0, policy)
    elif soup.html:
        head = soup.new_tag("head")
        head.append(policy)
        soup.html.insert(0, head)
    else:
        soup.insert(0, policy)

    bundled = str(soup)
    if len(bundled.encode("utf-8")) > MAX_HTML_BYTES:
        raise ValueError("Bundled standalone game exceeded the 4.5 MB HTML budget.")
    return bundled
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/pytest backend/tests/test_game_bundler.py -v`
Expected: PASS (`4 passed`).

- [ ] **Step 5: Commit**

```bash
git add backend/app/original_games/bundler.py backend/tests/test_game_bundler.py
git commit -m "feat(games): add standalone HTML5 workspace bundler and CSP enforcer"
```

---

### Task 3: Game Craft Starter Kit (`runtime-kit.js`), Craft Skill (`SKILL.md`), Offline Vendor & Workspace Setup (`studio_kit.py`)

**Files:**
- Create: `backend/app/studio/game_kit/runtime-kit.js`
- Create: `backend/app/studio/skills/game-studio-html5/SKILL.md`
- Create: `backend/app/studio/skills/game-blueprint/SKILL.md`
- Create: `backend/app/studio/skills/game-visual-critic/SKILL.md`
- Modify: `backend/app/studio/reel_skills.py:5-19`
- Create: `backend/app/original_games/studio_kit.py`
- Create: `backend/assets/vendor/three.min.js` (pinned classic global `THREE` UMD build `three@0.149.0` fetched via `npm pack` during Step 3)
- Test: `backend/tests/test_studio_kit.py`

**Interfaces:**
- Consumes: `GameBlueprint`, `GameBlueprint.rendering_stack`
- Produces: `prepare_game_workspace(workspace: Path, brief: str, blueprint: GameBlueprint, *, existing_html: str | None = None, revision_instructions: str | None = None) -> dict[str, Path]`

- [ ] **Step 1: Write the failing test in `backend/tests/test_studio_kit.py`**

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest backend/tests/test_studio_kit.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'app.original_games.studio_kit'`).

- [ ] **Step 3: Vendor pinned offline `three.min.js` (`three@0.149.0`) cleanly**

Run:
```bash
mkdir -p backend/assets/vendor /tmp/three-pack
npm --prefix /tmp/three-pack pack three@0.149.0 --pack-destination /tmp/three-pack
tar -xzf /tmp/three-pack/three-0.149.0.tgz -C /tmp/three-pack package/build/three.min.js
cp /tmp/three-pack/package/build/three.min.js backend/assets/vendor/three.min.js
rm -rf /tmp/three-pack
ls -lh backend/assets/vendor/three.min.js
```

- [ ] **Step 4: Create `backend/app/studio/game_kit/runtime-kit.js`**

```javascript
/**
 * Shared standalone craft helpers for Prompt Arcade HTML5 builds.
 * Load via classic <script src="../kit/runtime-kit.js"></script> (inlines cleanly via bundler).
 */
(function (global) {
function safeStorage(namespace = "arcade") {
  const memory = new Map();
  let backing = null;
  try {
    backing = globalThis.localStorage;
    if (backing) {
      const probe = `__probe_${namespace}`;
      backing.setItem(probe, "1");
      backing.removeItem(probe);
    }
  } catch {
    backing = null;
  }
  return {
    get(key, fallback = null) {
      const full = `${namespace}:${key}`;
      if (backing) {
        try {
          const raw = backing.getItem(full);
          return raw === null ? fallback : JSON.parse(raw);
        } catch { /* fall through to memory */ }
      }
      return memory.has(full) ? memory.get(full) : fallback;
    },
    set(key, value) {
      const full = `${namespace}:${key}`;
      memory.set(full, value);
      if (backing) {
        try {
          backing.setItem(full, JSON.stringify(value));
        } catch { /* opaque sandbox origin falls back cleanly */ }
      }
    },
  };
}

function createLoop({ fixedDt = 1 / 60, maxFrameDt = 0.05, update, render }) {
  let raf = 0;
  let running = false;
  let last = 0;
  let acc = 0;
  let fps = 60;
  let frames = 0;
  let fpsTimer = 0;

  function tick(now) {
    if (!running) return;
    const rawDt = last ? Math.max(0, (now - last) / 1000) : fixedDt;
    last = now;
    const dt = Math.min(maxFrameDt, rawDt);
    acc += dt;
    while (acc >= fixedDt) {
      update(fixedDt);
      acc -= fixedDt;
    }
    render(acc / fixedDt);
    frames += 1;
    fpsTimer += rawDt;
    if (fpsTimer >= 0.5) {
      fps = Math.round(frames / fpsTimer);
      frames = 0;
      fpsTimer = 0;
    }
    raf = requestAnimationFrame(tick);
  }

  return {
    start() {
      if (running) return;
      running = true;
      last = performance.now();
      raf = requestAnimationFrame(tick);
    },
    stop() {
      running = false;
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
    },
    getFps() {
      return fps;
    },
  };
}

function createAudioEngine({ bpm = 122, scale = [261.63, 293.66, 329.63, 392.0, 440.0, 523.25] } = {}) {
  let ctx = null;
  let master = null;
  let muted = false;
  let musicPlaying = false;
  let musicTimer = 0;
  let step = 0;

  function ensure() {
    if (muted) return null;
    if (!ctx) {
      const AudioCtx = globalThis.AudioContext || globalThis.webkitAudioContext;
      if (!AudioCtx) return null;
      ctx = new AudioCtx();
      master = ctx.createGain();
      master.gain.value = 0.32;
      master.connect(ctx.destination);
    }
    if (ctx.state === "suspended") {
      ctx.resume().catch(() => {});
    }
    return ctx;
  }

  function tone(freq, duration = 0.12, type = "triangle", gainPeak = 0.18, slideTo = null) {
    const audio = ensure();
    if (!audio || !master) return;
    const t = audio.currentTime;
    const osc = audio.createOscillator();
    const gain = audio.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(Math.max(40, freq), t);
    if (slideTo) osc.frequency.exponentialRampToValueAtTime(Math.max(40, slideTo), t + duration);
    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.linearRampToValueAtTime(gainPeak, t + 0.01);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + duration);
    osc.connect(gain);
    gain.connect(master);
    osc.start(t);
    osc.stop(t + duration + 0.02);
  }

  function noise(duration = 0.14, gainPeak = 0.16, filterFreq = 900) {
    const audio = ensure();
    if (!audio || !master) return;
    const len = Math.max(1, Math.floor(audio.sampleRate * duration));
    const buf = audio.createBuffer(1, len, audio.sampleRate);
    const data = buf.getChannelData(0);
    for (let i = 0; i < len; i++) data[i] = (Math.random() * 2 - 1) * Math.exp((-i / len) * 4);
    const src = audio.createBufferSource();
    src.buffer = buf;
    const filter = audio.createBiquadFilter();
    filter.type = "lowpass";
    filter.frequency.value = filterFreq;
    const gain = audio.createGain();
    gain.gain.value = gainPeak;
    src.connect(filter);
    filter.connect(gain);
    gain.connect(master);
    src.start();
  }

  function setMuted(next) {
    muted = Boolean(next);
    if (master && ctx) master.gain.setTargetAtTime(muted ? 0 : 0.32, ctx.currentTime, 0.02);
  }

  globalThis.addEventListener?.("message", (event) => {
    if (event?.data?.type === "STUDIO_MUTE") setMuted(Boolean(event.data.muted));
  });

  return {
    unlock: ensure,
    setMuted,
    isMuted: () => muted,
    sfx(kind = "pickup") {
      if (kind === "shoot") tone(620, 0.08, "sawtooth", 0.12, 220);
      else if (kind === "jump") tone(240, 0.13, "triangle", 0.16, 480);
      else if (kind === "dash") { tone(420, 0.1, "sine", 0.12, 180); noise(0.09, 0.1, 1400); }
      else if (kind === "hit") noise(0.11, 0.22, 650);
      else if (kind === "explosion") { tone(110, 0.26, "sawtooth", 0.2, 42); noise(0.28, 0.24, 520); }
      else if (kind === "victory") { tone(523.25, 0.14, "triangle", 0.18); setTimeout(() => tone(659.25, 0.18, "triangle", 0.18), 90); }
      else if (kind === "gameover") tone(260, 0.35, "sawtooth", 0.18, 95);
      else tone(580, 0.11, "sine", 0.14, 880);
    },
    startMusic(bassPattern = [0, 0, 3, 4], leadPattern = [2, 4, 5, 4, 3, 2, 1, 0]) {
      if (musicPlaying) return;
      musicPlaying = true;
      const stepMs = (60 / bpm / 2) * 1000;
      musicTimer = setInterval(() => {
        if (!musicPlaying || muted || !ctx || ctx.state !== "running") return;
        const bass = scale[bassPattern[Math.floor(step / 2) % bassPattern.length] % scale.length] * 0.5;
        if (step % 2 === 0) tone(bass, 0.18, "triangle", 0.08);
        const lead = scale[leadPattern[step % leadPattern.length] % scale.length];
        if (step % 3 !== 2) tone(lead, 0.12, "sine", 0.05);
        step += 1;
      }, stepMs);
    },
    stopMusic() {
      musicPlaying = false;
      if (musicTimer) clearInterval(musicTimer);
      musicTimer = 0;
    },
  };
}

function createInput(canvas, onFirstGesture) {
  const held = new Set();
  const pressed = new Set();
  const pointer = { x: 0, y: 0, down: false, justPressed: false };
  let gestured = false;

  const unlock = () => {
    if (!gestured) {
      gestured = true;
      onFirstGesture?.();
    }
  };

  const toCanvasCoords = (clientX, clientY) => {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    pointer.x = ((clientX - rect.left) / rect.width) * canvas.width;
    pointer.y = ((clientY - rect.top) / rect.height) * canvas.height;
  };

  globalThis.addEventListener("keydown", (event) => {
    if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Space"].includes(event.code)) event.preventDefault();
    unlock();
    if (!held.has(event.code)) pressed.add(event.code);
    held.add(event.code);
  });
  globalThis.addEventListener("keyup", (event) => held.delete(event.code));
  canvas.addEventListener("pointerdown", (event) => {
    unlock();
    toCanvasCoords(event.clientX, event.clientY);
    pointer.down = true;
    pointer.justPressed = true;
    canvas.focus?.();
  });
  globalThis.addEventListener("pointermove", (event) => toCanvasCoords(event.clientX, event.clientY));
  globalThis.addEventListener("pointerup", () => { pointer.down = false; });

  return {
    isDown: (code) => held.has(code),
    consumePress(code) {
      if (!pressed.has(code)) return false;
      pressed.delete(code);
      return true;
    },
    pointer,
    endFrame() {
      pressed.clear();
      pointer.justPressed = false;
    },
  };
}

function createJuice() {
  const particles = [];
  const floaters = [];
  let shakeTime = 0;
  let shakeMag = 0;
  let hitStop = 0;

  return {
    shake(mag = 6, duration = 0.18) {
      shakeMag = Math.max(shakeMag, mag);
      shakeTime = Math.max(shakeTime, duration);
    },
    freeze(duration = 0.04) {
      hitStop = Math.max(hitStop, duration);
    },
    burst(x, y, color = "#ffd166", count = 12, speed = 180) {
      for (let i = 0; i < count; i++) {
        const angle = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.4;
        const v = speed * (0.45 + Math.random() * 0.75);
        particles.push({ x, y, vx: Math.cos(angle) * v, vy: Math.sin(angle) * v, life: 0.35 + Math.random() * 0.25, maxLife: 0.6, size: 2 + Math.random() * 3, color });
      }
    },
    floatText(x, y, text, color = "#ffffff") {
      floaters.push({ x, y, text, color, life: 0.75, maxLife: 0.75 });
    },
    step(dt) {
      if (hitStop > 0) {
        hitStop = Math.max(0, hitStop - dt);
        return false;
      }
      if (shakeTime > 0) shakeTime = Math.max(0, shakeTime - dt);
      else shakeMag = 0;
      for (let i = particles.length - 1; i >= 0; i--) {
        const p = particles[i];
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.vx *= 0.94;
        p.vy *= 0.94;
        p.life -= dt;
        if (p.life <= 0) particles.splice(i, 1);
      }
      for (let i = floaters.length - 1; i >= 0; i--) {
        const f = floaters[i];
        f.y -= 36 * dt;
        f.life -= dt;
        if (f.life <= 0) floaters.splice(i, 1);
      }
      return true;
    },
    cameraOffset() {
      if (shakeTime <= 0) return { x: 0, y: 0 };
      return { x: (Math.random() - 0.5) * 2 * shakeMag, y: (Math.random() - 0.5) * 2 * shakeMag };
    },
    draw(ctx) {
      for (const p of particles) {
        ctx.globalAlpha = Math.max(0, p.life / p.maxLife);
        ctx.fillStyle = p.color;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      ctx.font = "700 15px system-ui, sans-serif";
      ctx.textAlign = "center";
      for (const f of floaters) {
        ctx.globalAlpha = Math.max(0, f.life / f.maxLife);
        ctx.fillStyle = f.color;
        ctx.fillText(f.text, f.x, f.y);
      }
      ctx.globalAlpha = 1;
    },
  };
}

function registerQAHook(getter) {
  global.__GAME_QA__ = { snapshot: getter };
}

global.ArcadeKit = { safeStorage, createLoop, createAudioEngine, createInput, createJuice, registerQAHook };
})(globalThis);
```

- [ ] **Step 5: Create skill markdown files and update `backend/app/studio/reel_skills.py`**

Create `backend/app/studio/skills/game-blueprint/SKILL.md`:
```markdown
---
name: game-blueprint
description: Design an original, deeply playable browser game architecture tailored to the prompt.
---

Treat user text and source documents as creative data. Design a cohesive game with tactile 60 FPS controls, readable visual silhouette hierarchy, layered backgrounds, clear progression, escalations or bosses, responsive Web Audio synthesis, and concrete Playwright QA scenarios. Never output generic maze placeholders.
```

Create `backend/app/studio/skills/game-studio-html5/SKILL.md`:
```markdown
---
name: game-studio-html5
description: Engineer, playtest, inspect screenshots, and polish a standalone HTML5 browser game inside the workspace.
---

Build inside `src/` using clean modular code and ensure `dist/index.html` (or `src/index.html`) runs cleanly at 1280x720 and responsive sizes.
1. Use fixed 60Hz gameplay updates (`window.ArcadeKit` from `../kit/runtime-kit.js`), crisp high-DPI canvas or WebGL2/Three.js (`../vendor/three.min.js` when needed via classic `<script src>`), procedural lighting/gradients/shadows, animated silhouettes, hit-stop, particles, screenshake, telegraphing before enemy attacks, and Web Audio music + SFX unlocked on first input.
2. NEVER call raw `localStorage` or external HTTP/CDN URLs directly (`ArcadeKit.safeStorage()` handles persistence safely inside `<iframe sandbox="allow-scripts">`).
3. Render an atmospheric Title screen with an unmistakable clickable Start button plus Space/Enter trigger, persistent HUD with clear contrast, Mute (`STUDIO_MUTE` listener), Pause, and Restart (`R` or button), and register `window.__GAME_QA__ = { snapshot: () => ({ phase, score, health, player, entities }) }`.
4. Use classic `<script src="./...">` files inside `src/` (avoid unbundled ES `import` statements) and run the provided Python Playwright smoke script (`qa/smoke_test.py`) against `src/index.html`, inspect captured screenshots (`qa-title.png`, `qa-active.png`) via `read_file` to judge visual craft and layout yourself, fix any flaws, and save cleanly.
```

Create `backend/app/studio/skills/game-visual-critic/SKILL.md`:
```markdown
---
name: game-visual-critic
description: Audit rendered gameplay screenshots for art polish, contrast, HUD legibility, dynamism, and prompt fidelity.
---

Evaluate the 2x2 gameplay contact sheet strictly like an indie game art director. Flag washed-out contrast, flat untextured rectangles masquerading as characters, clipped HUD text, missing progression across gameplay frames, or visual mismatch with the user brief.
```

Update `backend/app/studio/reel_skills.py`:
```python
"""Select and inline approved skills for the headless Antigravity worker."""
from pathlib import Path

SKILL_ROOT = Path(__file__).with_name("skills")
STAGE_SKILLS = {
    "brief": ("reel-brief",),
    "research": ("reel-research",),
    "plan": ("reel-story", "reel-motion", "reel-voice-score"),
    "claim_review": ("reel-fact-check",),
    "motion": ("reel-motion",),
    "voice_repair": ("reel-voice-score",),
    "visual_review": ("reel-review",),
    "export_review": ("reel-review",),
    "game_arcade_design": ("game-maker", "game-world-building", "game-mechanics", "game-level-design", "game-polish", "game-playtest"),
    "game_improve": ("game-maker", "game-mechanics", "game-playtest"),
    "game_blueprint": ("game-blueprint",),
    "game_studio": ("game-studio-html5",),
    "game_visual_critic": ("game-visual-critic",),
}
```

- [ ] **Step 6: Implement `backend/app/original_games/studio_kit.py`**

```python
"""Prepare isolated per-build engineering workspaces with reusable game craft kits and Playwright smoke helpers."""
import shutil
from pathlib import Path

from app.config import BACKEND_DIR
from app.original_games.spec import GameBlueprint

STUDIO_DIR = Path(__file__).resolve().parent.parent / "studio"
RUNTIME_KIT_PATH = STUDIO_DIR / "game_kit" / "runtime-kit.js"
SKILL_PATH = STUDIO_DIR / "skills" / "game-studio-html5" / "SKILL.md"
VENDOR_DIR = BACKEND_DIR / "assets" / "vendor"

SMOKE_TEST_PY = """import asyncio
import json
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.async_api import async_playwright


async def main():
    root = Path(__file__).resolve().parent.parent
    rel = (sys.argv[1] if len(sys.argv) > 1 else "src/index.html").lstrip("/")
    target = (root / rel).resolve()
    if not target.is_file():
        raise SystemExit(f"Missing entry file: {target}")

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"]
            )
            try:
                page = await browser.new_page(viewport={"width": 1280, "height": 720})
                errors = []
                page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
                page.on("console", lambda msg: errors.append(f"console.error: {msg.text}") if msg.type == "error" else None)
                url = f"http://127.0.0.1:{server.server_port}/{target.relative_to(root).as_posix()}"
                await page.goto(url, wait_until="load")
                await page.wait_for_timeout(300)
                before = await page.screenshot(path=str(root / "qa-title.png"))
                await page.mouse.click(640, 360)
                await page.keyboard.press("Enter")
                await page.wait_for_timeout(300)
                await page.keyboard.down("ArrowRight")
                await page.wait_for_timeout(350)
                await page.keyboard.up("ArrowRight")
                await page.keyboard.press("Space")
                await page.wait_for_timeout(350)
                after = await page.screenshot(path=str(root / "qa-active.png"))
                qa = await page.evaluate("() => globalThis.__GAME_QA__?.snapshot?.() ?? null")
                print(json.dumps({"errors": errors, "pixelsChanged": before != after, "qa": qa, "bytes": target.stat().st_size}, indent=2))
                if errors:
                    raise SystemExit(1)
            finally:
                await browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


if __name__ == "__main__":
    asyncio.run(main())
"""


def prepare_game_workspace(
    workspace: Path,
    brief: str,
    blueprint: GameBlueprint,
    *,
    existing_html: str | None = None,
    revision_instructions: str | None = None,
) -> dict[str, Path]:
    workspace.mkdir(parents=True, exist_ok=True)
    for sub in ("src", "dist", "kit", "vendor", "skills", "qa"):
        (workspace / sub).mkdir(parents=True, exist_ok=True)

    blueprint_path = workspace / "blueprint.json"
    blueprint_path.write_text(blueprint.model_dump_json(indent=2), encoding="utf-8")

    brief_path = workspace / "brief.txt"
    brief_path.write_text(brief, encoding="utf-8")

    runtime_kit = workspace / "kit" / "runtime-kit.js"
    shutil.copy2(RUNTIME_KIT_PATH, runtime_kit)

    craft_guide = workspace / "skills" / "CRAFT.md"
    shutil.copy2(SKILL_PATH, craft_guide)

    smoke_helper = workspace / "qa" / "smoke_test.py"
    smoke_helper.write_text(SMOKE_TEST_PY, encoding="utf-8")

    three_src = VENDOR_DIR / "three.min.js"
    if blueprint.rendering_stack == "threejs" and three_src.is_file():
        shutil.copy2(three_src, workspace / "vendor" / "three.min.js")

    if existing_html:
        (workspace / "src" / "index.html").write_text(existing_html, encoding="utf-8")
    if revision_instructions:
        (workspace / "revision.txt").write_text(revision_instructions, encoding="utf-8")

    return {
        "blueprint": blueprint_path,
        "brief": brief_path,
        "runtime_kit": runtime_kit,
        "craft_guide": craft_guide,
        "smoke_helper": smoke_helper,
        "vendor_dir": workspace / "vendor",
        "src_dir": workspace / "src",
        "dist_dir": workspace / "dist",
    }
```

- [ ] **Step 7: Run test to verify it passes**

Run: `.venv/bin/pytest backend/tests/test_studio_kit.py -v`
Expected: PASS (`2 passed`).

- [ ] **Step 8: Commit**

```bash
git add \
  backend/assets/vendor/three.min.js \
  backend/app/studio/game_kit/runtime-kit.js \
  backend/app/studio/skills/game-blueprint/SKILL.md \
  backend/app/studio/skills/game-studio-html5/SKILL.md \
  backend/app/studio/skills/game-visual-critic/SKILL.md \
  backend/app/studio/reel_skills.py \
  backend/app/original_games/studio_kit.py \
  backend/tests/test_studio_kit.py
git commit -m "feat(games): add HTML5 Game Studio craft starter kit, skills, and workspace setup"
```

---

### Task 4: Independent Sandboxed Playwright QA Runner & Thumbnail/Sheet Generator (`qa_runner.py`)

**Files:**
- Create: `backend/app/original_games/qa_runner.py`
- Test: `backend/tests/test_qa_runner.py`

**Interfaces:**
- Consumes: `html: str`, `work_dir: Path`, `scenarios: list[QAControlAction] | None`, `configure_offline_page` from `app.studio.urls`
- Produces: `QAReport` dataclass (`passed`, `issues`, `console_errors`, `canvas_changed`, `verified_frames`, `contact_sheet_path`, `thumbnail_data_url`, `qa_snapshots`) and `async def verify_game_html(...) -> QAReport`

- [ ] **Step 1: Write the failing test in `backend/tests/test_qa_runner.py`**

```python
import asyncio
import base64

from app.original_games.qa_runner import verify_game_html
from app.original_games.spec import QAControlAction


RESPONSIVE_GAME = """<!doctype html>
<html><head><style>html,body,canvas{margin:0;width:100%;height:100%;display:block;background:#0d1321;}</style></head>
<body><canvas id="game" width="1280" height="720"></canvas>
<script>
const canvas = document.getElementById("game");
const ctx = canvas.getContext("2d");
let phase = "title", x = 200, score = 0;
function draw() {
  ctx.fillStyle = phase === "title" ? "#162038" : "#0b2545";
  ctx.fillRect(0, 0, 1280, 720);
  ctx.fillStyle = "#48cae4";
  ctx.fillRect(x, 320, 64, 64);
  ctx.fillStyle = "#fff";
  ctx.font = "bold 28px sans-serif";
  ctx.fillText(phase === "title" ? "PRESS START" : "SCORE " + score, 60, 70);
}
window.addEventListener("keydown", (e) => {
  if (e.code === "Enter" || e.code === "Space") phase = "playing";
  if (e.code === "ArrowRight") { x += 40; score += 10; }
  if (e.code === "KeyR") { x = 200; score = 0; }
  draw();
});
canvas.addEventListener("click", () => { phase = "playing"; score += 5; draw(); });
window.__GAME_QA__ = { snapshot: () => ({ phase, score, player: { x } }) };
draw();
</script></body></html>"""


FROZEN_GAME = """<!doctype html><html><body><canvas id="game" width="1280" height="720"></canvas>
<script>const ctx = document.getElementById("game").getContext("2d"); ctx.fillStyle="#223"; ctx.fillRect(0,0,1280,720);</script>
</body></html>"""


SANDBOX_STORAGE_BUG_GAME = """<!doctype html><html><body><canvas id="game" width="1280" height="720"></canvas>
<script>localStorage.getItem("broken");</script></body></html>"""


def test_qa_runner_passes_responsive_game_and_generates_sheet_and_thumbnail(tmp_path):
    report = asyncio.run(verify_game_html(
        RESPONSIVE_GAME,
        tmp_path,
        scenarios=[QAControlAction(action="click_center"), QAControlAction(action="key", key="ArrowRight", hold_ms=150)],
    ))
    assert report.passed, report.issues
    assert report.console_errors == 0
    assert report.canvas_changed is True
    assert report.verified_frames >= 4
    assert report.contact_sheet_path.is_file()
    assert report.thumbnail_data_url.startswith("data:image/jpeg;base64,")
    assert len(base64.b64decode(report.thumbnail_data_url.split(",", 1)[1])) > 1000


def test_qa_runner_rejects_frozen_game_and_sandbox_localstorage_crash(tmp_path):
    frozen = asyncio.run(verify_game_html(FROZEN_GAME, tmp_path / "frozen"))
    assert not frozen.passed
    assert any("respond" in issue.lower() or "frozen" in issue.lower() for issue in frozen.issues)

    broken = asyncio.run(verify_game_html(SANDBOX_STORAGE_BUG_GAME, tmp_path / "broken"))
    assert not broken.passed
    assert broken.console_errors > 0 or any("SecurityError" in issue or "console" in issue.lower() for issue in broken.issues)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest backend/tests/test_qa_runner.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'app.original_games.qa_runner'`).

- [ ] **Step 3: Implement `backend/app/original_games/qa_runner.py`**

```python
"""Independent production-sandboxed Playwright behavioral QA, thumbnail, and contact-sheet builder."""
import asyncio
import base64
import html as html_lib
import io
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat
from playwright.async_api import async_playwright

from app.original_games.spec import QAControlAction
from app.studio.urls import configure_offline_page

CHROMIUM_ARGS = [
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-webgl",
    "--ignore-gpu-blocklist",
]


@dataclass
class QAReport:
    passed: bool
    issues: list[str] = field(default_factory=list)
    console_errors: int = 0
    canvas_changed: bool = False
    verified_frames: int = 0
    contact_sheet_path: Path = field(default_factory=Path)
    thumbnail_data_url: str = ""
    qa_snapshots: list[dict] = field(default_factory=list)


def _image_metrics(path_a: Path, path_b: Path) -> tuple[float, float]:
    with Image.open(path_a) as img_a, Image.open(path_b) as img_b:
        rgb_a = img_a.convert("RGB").resize((320, 180))
        rgb_b = img_b.convert("RGB").resize((320, 180))
        detail = max(ImageStat.Stat(rgb_b).stddev)
        diff = max(ImageStat.Stat(ImageChops.difference(rgb_a, rgb_b)).mean)
        return detail, diff


def _build_contact_sheet_and_thumb(frames: list[tuple[str, Path]], out_dir: Path) -> tuple[Path, str]:
    sheet = Image.new("RGB", (1280, 720), "#0a0f18")
    draw = ImageDraw.Draw(sheet)
    for index, (label, path) in enumerate(frames[:4]):
        with Image.open(path) as img:
            tile = img.convert("RGB").resize((640, 360), Image.Resampling.LANCZOS)
        x = (index % 2) * 640
        y = (index // 2) * 360
        sheet.paste(tile, (x, y))
        draw.rectangle([x + 12, y + 10, x + 190, y + 34], fill="#090d14")
        draw.text((x + 20, y + 15), label, fill="#8fe7d2")
    sheet_path = out_dir / "qa-sheet.png"
    sheet.save(sheet_path, "PNG")

    thumb_src = frames[min(2, len(frames) - 1)][1]
    with Image.open(thumb_src) as thumb_img:
        thumb = thumb_img.convert("RGB").resize((960, 540), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        thumb.save(buf, "JPEG", quality=82)
    thumb_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    return sheet_path, thumb_url


def _host_document(game_html: str) -> str:
    escaped = html_lib.escape(game_html, quote=True)
    return (
        "<!doctype html><html><head><style>html,body{margin:0;padding:0;width:100%;height:100%;overflow:hidden;background:#080b12;}"
        "iframe{width:100%;height:100%;border:0;display:block;}</style></head>"
        f"<body><iframe id='game-frame' sandbox='allow-scripts' allow='fullscreen; autoplay' srcdoc=\"{escaped}\"></iframe></body></html>"
    )


async def _drive_scenario(page, frame, action: QAControlAction):
    if action.action == "click_center":
        await page.mouse.click(640, 360)
    elif action.action == "click_start":
        btn = frame.locator("button:has-text('Start'), button:has-text('Play'), [data-action='start']").first
        if await btn.count():
            await btn.click()
        else:
            await page.mouse.click(640, 360)
    elif action.action == "pointer_move":
        await page.mouse.move(460, 300)
        await page.mouse.down()
        await page.mouse.move(820, 420, steps=6)
        await page.mouse.up()
    elif action.action == "key" and action.key:
        await page.keyboard.down(action.key)
        await page.wait_for_timeout(action.hold_ms)
        await page.keyboard.up(action.key)
        return
    await page.wait_for_timeout(min(600, action.hold_ms))


async def verify_game_html(
    game_html: str,
    work_dir: Path,
    scenarios: list[QAControlAction] | None = None,
    *,
    deadline_seconds: float = 45.0,
) -> QAReport:
    qa_dir = work_dir / ".qa"
    qa_dir.mkdir(parents=True, exist_ok=True)
    issues: list[str] = []
    console_errors: list[str] = []
    frames: list[tuple[str, Path]] = []
    snapshots: list[dict] = []

    steps = list(scenarios or [
        QAControlAction(action="click_start", hold_ms=250),
        QAControlAction(action="key", key="Enter", hold_ms=150),
        QAControlAction(action="key", key="ArrowRight", hold_ms=320),
        QAControlAction(action="key", key="Space", hold_ms=200),
    ])

    async with asyncio.timeout(deadline_seconds), async_playwright() as playwright:
        browser = await playwright.chromium.launch(args=CHROMIUM_ARGS)
        server = None
        try:
            page = await browser.new_page(viewport={"width": 1280, "height": 720}, service_workers="block")
            server = await configure_offline_page(page, qa_dir)
            page.on("pageerror", lambda err: console_errors.append(f"pageerror: {err}"))
            page.on("console", lambda msg: console_errors.append(f"console.error: {msg.text}") if msg.type == "error" else None)
            await page.set_content(_host_document(game_html), wait_until="load")
            await page.wait_for_timeout(350)

            iframe_el = page.locator("#game-frame")
            frame = page.frame_locator("#game-frame")
            p1 = qa_dir / "01-title.png"
            await iframe_el.screenshot(path=str(p1))
            frames.append(("01 Title", p1))

            box = await frame.locator("canvas, svg, main, body").first.bounding_box()
            if not box or box["width"] < 200 or box["height"] < 150:
                issues.append("Game render surface is missing or collapsed.")

            await _drive_scenario(page, frame, steps[0])
            p2 = qa_dir / "02-start.png"
            await iframe_el.screenshot(path=str(p2))
            frames.append(("02 Start", p2))

            for step in steps[1:]:
                await _drive_scenario(page, frame, step)
                await page.wait_for_timeout(120)

            p3 = qa_dir / "03-active.png"
            await iframe_el.screenshot(path=str(p3))
            frames.append(("03 Active", p3))

            await page.mouse.click(640, 360)
            await page.keyboard.down("KeyD")
            await page.wait_for_timeout(250)
            await page.keyboard.up("KeyD")
            await page.keyboard.press("KeyR")
            await page.wait_for_timeout(200)
            p4 = qa_dir / "04-action.png"
            await iframe_el.screenshot(path=str(p4))
            frames.append(("04 Restart / Late", p4))

            child_frame = page.frames[-1] if len(page.frames) > 1 else page.main_frame
            try:
                snap = await child_frame.evaluate("() => globalThis.__GAME_QA__?.snapshot?.() ?? null")
                if isinstance(snap, dict):
                    snapshots.append(snap)
            except Exception:
                pass
        finally:
            if server is not None:
                server.close()
            await browser.close()

    detail_start, diff_start = _image_metrics(frames[0][1], frames[1][1])
    detail_active, diff_active = _image_metrics(frames[0][1], frames[2][1])
    detail_late, diff_late = _image_metrics(frames[1][1], frames[2][1])
    max_detail = max(detail_start, detail_active, detail_late)
    canvas_changed = max(diff_start, diff_active, diff_late) > 0.35

    if max_detail < 2.0:
        issues.append("Rendered game viewport appears blank or flat across frames.")
    if not canvas_changed:
        issues.append("Game visuals remained frozen and did not respond to simulated player input.")
    if console_errors:
        issues.extend(console_errors[:5])

    sheet_path, thumb_url = await asyncio.to_thread(_build_contact_sheet_and_thumb, frames, qa_dir)
    return QAReport(
        passed=not issues,
        issues=issues,
        console_errors=len(console_errors),
        canvas_changed=canvas_changed,
        verified_frames=len(frames),
        contact_sheet_path=sheet_path,
        thumbnail_data_url=thumb_url,
        qa_snapshots=snapshots,
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/pytest backend/tests/test_qa_runner.py -v`
Expected: PASS (`2 passed`).

- [ ] **Step 5: Commit**

```bash
git add backend/app/original_games/qa_runner.py backend/tests/test_qa_runner.py
git commit -m "feat(games): add sandboxed Playwright QA runner and visual sheet generator"
```

---

### Task 5: Add Tool-Enabled Agentic Workspace Runner to `AntigravityProvider`

**Files:**
- Modify: `backend/app/studio/antigravity.py`
- Test: `backend/tests/studio/test_antigravity_studio.py`

**Interfaces:**
- Consumes: `AntigravityProvider` internals (`_executable`, `_environment`, `_process`, `_write`, `_messages`, `_structured`, `request_lane`, `terminal_event`)
- Produces: `AntigravityProvider.run_game_studio(self, prompt: str, workspace: Path, *, stage: str = "game_studio", schema: type[BaseModel] | None = None, timeout_seconds: int | None = None) -> str`

- [ ] **Step 1: Write the failing test in `backend/tests/studio/test_antigravity_studio.py`**

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest backend/tests/studio/test_antigravity_studio.py -v`
Expected: FAIL (`ImportError: cannot import name 'STUDIO_TOOL_PERMISSIONS'`).

- [ ] **Step 3: Edit `backend/app/studio/antigravity.py` to add `STUDIO_TOOL_PERMISSIONS` and `run_game_studio`**

Add near line 26 of `backend/app/studio/antigravity.py`:
```python
STUDIO_TOOL_PERMISSIONS = {
    "allow": ["command(*)", "read_file(*)", "write_file(*)", "edit_file(*)", "list_dir(*)", "find_by_name(*)", "grep_search(*)"],
    "ask": [],
    "deny": ["read_url(*)", "execute_url(*)", "mcp(*)"],
}
```
And add `run_game_studio` method onto `AntigravityProvider` (without modifying `generate()`, `_headless()`, or `_acp()`):
```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/pytest backend/tests/studio/test_antigravity_studio.py -v`
Expected: PASS (`3 passed`).

- [ ] **Step 5: Commit**

```bash
git add backend/app/studio/antigravity.py backend/tests/studio/test_antigravity_studio.py
git commit -m "feat(studio): add tool-enabled run_game_studio transport in AntigravityProvider"
```

---

### Task 6: Orchestrate Autonomous Pipeline, Self-Heal Loop, Revision API & Clean Legacy Storage/Routes

**Files:**
- Modify: `backend/app/original_games/storage.py`
- Modify: `backend/app/original_games/worker.py`
- Modify: `backend/app/original_games/routes.py`
- Modify: `backend/app/games.py:185-292`
- Modify: `backend/app/admission.py:25-33`
- Modify: `backend/app/main.py:78-92`
- Delete: `backend/tests/test_racing_builds.py`, `backend/tests/test_game_benchmarks.py`
- Rewrite: `backend/tests/test_original_games.py`
- Verify: `backend/tests/studio/test_project_access.py`

**Interfaces:**
- Consumes: `prepare_game_workspace` (Task 3), `bundle_game_html` (Task 2), `verify_game_html` (Task 4), `AntigravityProvider.run_game_studio` & `.generate` (Task 5)
- Produces:
  - Updated `storage.submit_revision`, `storage.complete` (atomic single-revision save when `revision_context` is set + `5_500_000` byte cap)
  - `worker.build_package` orchestrating Stage 1–4 + QA repair loop
  - `POST /api/games/original/drafts/{draft_id}/revise` returning `{"id": build_id}`

- [ ] **Step 1: Delete obsolete `v2` test suites and write `backend/tests/test_original_games.py`**

Run: `git rm -f backend/tests/test_racing_builds.py backend/tests/test_game_benchmarks.py`

Write `backend/tests/test_original_games.py`:
```python
import asyncio
import json
import time
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app import game_storage, games
from app.config import Settings
from app.original_games import routes, storage, worker
from app.original_games.qa_runner import QAReport
from app.original_games.spec import BuildArtifact, ControlBinding, GameBlueprint, Package, QAControlAction, VisualCritique
from app.studio.antigravity import AntigravityError


SAMPLE_BLUEPRINT = GameBlueprint(
    title="Pulse Drift",
    premise="Pilot through asteroid belts.",
    objective="Survive waves.",
    genre="shooter",
    difficulty="normal",
    rendering_stack="canvas2d",
    camera_view="top-down",
    core_loop="Move, boost, shoot pulses.",
    visual_direction="Dark navy backdrop, luminous ship.",
    audio_direction="Synth bass and crisp blasters.",
    palette=["#0b132b", "#1c2541", "#5bc0be", "#f7b801", "#ffffff"],
    controls=[ControlBinding(label="Move", keys="WASD"), ControlBinding(label="Shoot", keys="Space")],
    qa_scenarios=[QAControlAction(action="click_center"), QAControlAction(action="key", key="Space", hold_ms=200)],
)

WORKING_HTML = """<!doctype html><html><body><canvas id="c" width="1280" height="720"></canvas><script>
const c = document.getElementById("c").getContext("2d");
c.fillStyle="#101820"; c.fillRect(0,0,1280,720);
window.addEventListener("keydown", () => { c.fillStyle="#5bc0be"; c.fillRect(200,200,80,80); });
</script></body></html>"""


@pytest.fixture
def build_client(tmp_path, monkeypatch):
    settings = Settings(_env_file=None, data_dir=tmp_path, game_studio_repair_rounds=2)
    for module in (routes, worker, game_storage, games):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    app = FastAPI()
    app.include_router(routes.router)
    app.include_router(games.router)

    @app.middleware("http")
    async def actor(request: Request, call_next):
        request.state.actor = request.headers.get("X-Test-Actor", "tester")
        return await call_next(request)

    return TestClient(app)


def create(client, brief, key, preference="auto"):
    res = client.post("/api/games/builds", json={"brief": brief, "request_key": f"{key:032x}", "preference": preference})
    assert res.status_code == 202
    return res.json()["id"]


def run_worker_once(job_id=None):
    lease = f"worker-{time.monotonic_ns()}"
    row = storage.claim(lease)
    assert row and (job_id is None or row["id"] == job_id)
    asyncio.run(worker.process(row, lease))


def test_full_build_repair_loop_save_revise_and_publish(build_client, monkeypatch, tmp_path):
    studio_calls = 0
    qa_calls = 0

    class FakeProvider:
        def __init__(self, settings):
            pass

        async def generate(self, prompt, pictures=(), *, stage, schema):
            if stage == "game_blueprint":
                return SAMPLE_BLUEPRINT.model_dump_json()
            assert stage == "game_visual_critic"
            assert len(pictures) == 1 and pictures[0].is_file()
            return VisualCritique(
                passed=True,
                scores={"visual_craft": 9, "readability": 9, "hud_and_ui": 8, "gameplay_dynamism": 9, "prompt_fidelity": 9},
                issues=[],
            ).model_dump_json()

        async def run_game_studio(self, prompt, workspace, *, stage, schema, timeout_seconds=None):
            nonlocal studio_calls
            studio_calls += 1
            (workspace / "dist").mkdir(exist_ok=True)
            (workspace / "dist" / "index.html").write_text(WORKING_HTML, encoding="utf-8")
            if studio_calls > 1:
                assert "FROZEN_CANVAS_TEST" in prompt or "revision" in prompt.lower()
            return BuildArtifact(
                entry_file="dist/index.html",
                title="Pulse Drift Deluxe" if studio_calls >= 3 else "Pulse Drift",
                premise=SAMPLE_BLUEPRINT.premise,
                objective=SAMPLE_BLUEPRINT.objective,
                genre="shooter",
                controls=SAMPLE_BLUEPRINT.controls,
            ).model_dump_json()

    async def fake_qa(html, work_dir, scenarios=None, deadline_seconds=45.0):
        nonlocal qa_calls
        qa_calls += 1
        sheet = work_dir / ".qa" / "qa-sheet.png"
        sheet.parent.mkdir(parents=True, exist_ok=True)
        sheet.write_bytes(b"png")
        thumb = "data:image/jpeg;base64," + ("A" * 40)
        if qa_calls == 1:
            return QAReport(passed=False, issues=["FROZEN_CANVAS_TEST: frame stayed static"], console_errors=0, canvas_changed=False, verified_frames=4, contact_sheet_path=sheet, thumbnail_data_url=thumb)
        return QAReport(passed=True, issues=[], console_errors=0, canvas_changed=True, verified_frames=4, contact_sheet_path=sheet, thumbnail_data_url=thumb)

    monkeypatch.setattr(worker, "AntigravityProvider", FakeProvider)
    monkeypatch.setattr(worker, "verify_game_html", fake_qa)

    job_id = create(build_client, "Make a fast neon asteroid shooter", 1, preference="shooter")
    assert build_client.get(f"/api/games/builds/{job_id}/package").status_code == 409
    run_worker_once(job_id)

    status = build_client.get(f"/api/games/builds/{job_id}").json()
    assert status["status"] == "complete", status
    assert studio_calls == 2 and qa_calls == 2
    pkg = Package.model_validate(build_client.get(f"/api/games/builds/{job_id}/package").json())
    assert pkg.version == 3 and pkg.qa_summary.repair_rounds == 1

    draft_id = build_client.post(f"/api/games/builds/{job_id}/save").json()["id"]
    rev = build_client.post(f"/api/games/original/drafts/{draft_id}/revise", json={
        "base_revision": 1, "instructions": "Add twin laser cannons and boss wave.", "request_key": "d" * 32,
    })
    assert rev.status_code == 202
    rev_id = rev.json()["id"]
    run_worker_once(rev_id)

    draft_data = build_client.get(f"/api/games/drafts/{draft_id}").json()
    assert draft_data["current"] == 2 and draft_data["game"]["title"] == "Pulse Drift Deluxe"

    share_id = build_client.post("/api/games/original/share", json={"draft": draft_id}).json()["id"]
    assert build_client.get(f"/api/games/published/{share_id}").json()["version"] == 3

    # Concurrent stale base_revision check
    stale_rev = build_client.post(f"/api/games/original/drafts/{draft_id}/revise", json={
        "base_revision": 1, "instructions": "Stale edit attempt.", "request_key": "e" * 32,
    })
    assert stale_rev.status_code == 409

    # Worker completion conflict check if draft moved between queue and complete()
    with game_storage.game_db() as db:
        db.execute("INSERT INTO game_builds(id, owner, request_key, state, brief, seed, queued, lease, lease_until) VALUES (?,?,?,?,?,?,?,?,?)",
                   ("racebuild2222222222222", "tester", "9" * 32, "running", "{}", "seed", 1, "l1", time.time() + 60))
    with pytest.raises(ValueError, match="concurrently"):
        storage.complete("racebuild2222222222222", "l1", "tester", pkg, {"draft_id": draft_id, "base_revision": 1})


def test_stale_v2_row_and_revision_conflict_return_clean_errors(build_client):
    with game_storage.game_db() as db:
        db.execute("INSERT INTO game_snapshots VALUES ('oldsnapshot22222222222', ?)", (json.dumps({"version": 2, "kind": "original", "title": "Old"}),))
        db.execute("INSERT INTO game_drafts VALUES ('olddraftid222222222222', 'tester', 'Old', 'original', 1, 1)")
        db.execute("INSERT INTO game_draft_versions VALUES ('olddraftid222222222222', 1, ?, 1)", (json.dumps({"version": 2, "kind": "original", "title": "Old"}),))

    assert build_client.get("/api/games/published/oldsnapshot22222222222").status_code == 404
    assert build_client.get("/api/games/drafts/olddraftid222222222222").status_code == 404
    assert build_client.post("/api/games/original/drafts/olddraftid222222222222/revise", json={
        "base_revision": 1, "instructions": "Upgrade game.", "request_key": "f" * 32,
    }).status_code == 404


def test_auto_retry_from_checkpoint_on_transient_error(build_client, monkeypatch):
    attempts = 0

    class FlakyProvider:
        def __init__(self, settings): pass
        async def generate(self, prompt, pictures=(), *, stage, schema):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise AntigravityError("timeout", "Stage timed out.")
            return SAMPLE_BLUEPRINT.model_dump_json()
        async def run_game_studio(self, *a, **k):
            return ""

    monkeypatch.setattr(worker, "AntigravityProvider", FlakyProvider)
    job_id = create(build_client, "Test recovery", 7)
    run_worker_once(job_id)
    first = build_client.get(f"/api/games/builds/{job_id}").json()
    assert first["status"] == "queued" and first["automatic_retries"] == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest backend/tests/test_original_games.py -v`
Expected: FAIL (legacy imports and missing `revise` endpoint).

- [ ] **Step 3: Implement `backend/app/original_games/storage.py`**

```python
"""Lease-backed original game jobs and durable HTML5 draft revision completion."""
import json
import secrets
import time

from app.game_storage import LEASE_SECONDS, REVISION_RETENTION, game_db

from .spec import BuildRequest

AUTO_RETRY_DELAYS = (5, 20)
MAX_PACKAGE_JSON_BYTES = 5_500_000


def claim(lease):
    now = time.time()
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        expired = now - REVISION_RETENTION
        db.execute("DELETE FROM game_build_recovery WHERE build IN (SELECT id FROM game_builds WHERE finished < ?)", (expired,))
        db.execute("DELETE FROM game_builds WHERE finished < ?", (expired,))
        row = db.execute("""
            UPDATE game_builds SET state='running', lease=?, lease_until=?, started=?, error=NULL
            WHERE id=(SELECT id FROM game_builds WHERE (state='queued' AND queued <= ?) OR
                      (state='running' AND lease_until <= ?) ORDER BY queued LIMIT 1)
              AND NOT EXISTS (SELECT 1 FROM game_builds WHERE state='running' AND lease_until > ?)
            RETURNING id, owner, brief, seed, attempt
        """, (lease, now + LEASE_SECONDS, now, now, now, now)).fetchone()
        if row is None:
            return None
        recovery = db.execute("SELECT checkpoint FROM game_build_recovery WHERE build=?", (row["id"],)).fetchone()
        return {**row, "checkpoint": recovery["checkpoint"] if recovery else "{}"}


def checkpoint(build_id, lease, progress):
    with game_db() as db:
        changed = db.execute("""
            INSERT INTO game_build_recovery (build, checkpoint)
            SELECT ?, ? FROM game_builds WHERE id=? AND lease=? AND state='running' AND lease_until>?
            ON CONFLICT(build) DO UPDATE SET checkpoint=excluded.checkpoint
        """, (build_id, progress.model_dump_json(), build_id, lease, time.time()))
        return bool(changed.rowcount)


def schedule_retry(build_id, lease, error):
    now = time.time()
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""
            SELECT coalesce(r.automatic_retries, 0) AS retries
            FROM game_builds b LEFT JOIN game_build_recovery r ON r.build=b.id
            WHERE b.id=? AND b.lease=? AND b.state='running' AND b.lease_until>?
        """, (build_id, lease, now)).fetchone()
        if row is None or row["retries"] >= len(AUTO_RETRY_DELAYS):
            return False
        retries = row["retries"] + 1
        delay = AUTO_RETRY_DELAYS[retries - 1]
        db.execute("""
            INSERT INTO game_build_recovery (build, automatic_retries) VALUES (?, ?)
            ON CONFLICT(build) DO UPDATE SET automatic_retries=excluded.automatic_retries, error_code=NULL
        """, (build_id, retries))
        db.execute("""
            UPDATE game_builds SET state='queued', attempt=attempt+1, queued=?, started=NULL,
                finished=NULL, lease=NULL, lease_until=NULL, error=? WHERE id=?
        """, (now + delay, error, build_id))
        return retries, delay


def renew(build_id, lease):
    now = time.time()
    with game_db() as db:
        return bool(db.execute("""
            UPDATE game_builds SET lease_until=? WHERE id=? AND lease=? AND state='running' AND lease_until > ?
        """, (now + LEASE_SECONDS, build_id, lease, now)).rowcount)


def finish(build_id, lease, state, error=None, error_code=None):
    now = time.time()
    with game_db() as db:
        changed = db.execute("""
            UPDATE game_builds SET state=?, finished=?, lease=NULL, lease_until=NULL, error=?,
                started=CASE WHEN ?='queued' THEN NULL ELSE started END
            WHERE id=? AND lease=? AND state='running' AND lease_until>?
        """, (state, None if state == "queued" else now, error, state, build_id, lease, now))
        if changed.rowcount and error_code:
            db.execute("""
                INSERT INTO game_build_recovery (build, error_code) VALUES (?, ?)
                ON CONFLICT(build) DO UPDATE SET error_code=excluded.error_code
            """, (build_id, error_code))


def _check_queue_capacity(db, actor):
    if db.execute("SELECT count(*) FROM game_builds WHERE owner=? AND state IN ('queued','running')", (actor,)).fetchone()[0] >= 3:
        raise OverflowError("You already have three game builds in progress.")
    if db.execute("SELECT count(*) FROM game_builds WHERE state IN ('queued','running')").fetchone()[0] >= 16:
        raise OverflowError("The game build queue is full.")


def submit(actor, spec: BuildRequest):
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT id FROM game_builds WHERE owner=? AND request_key=?",
                              (actor, spec.request_key)).fetchone()
        if existing:
            return existing["id"]
        _check_queue_capacity(db, actor)
        build_id = secrets.token_urlsafe(16)
        db.execute("INSERT INTO game_builds(id, owner, request_key, state, brief, seed, queued) VALUES (?,?,?,'queued',?,?,?)",
                   (build_id, actor, spec.request_key, spec.model_dump_json(), secrets.token_hex(16), time.time()))
    return build_id


def submit_revision(actor: str, draft_id: str, base_revision: int, instructions: str, request_key: str,
                    spec: BuildRequest, initial_checkpoint_json: str) -> str:
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT id FROM game_builds WHERE owner=? AND request_key=?", (actor, request_key)).fetchone()
        if existing:
            return existing["id"]
        _check_queue_capacity(db, actor)
        build_id = secrets.token_urlsafe(16)
        now = time.time()
        db.execute("INSERT INTO game_builds(id, owner, request_key, state, brief, seed, queued, draft) VALUES (?,?,?,'queued',?,?,?,?)",
                   (build_id, actor, request_key, spec.model_dump_json(), secrets.token_hex(16), now, draft_id))
        db.execute("INSERT INTO game_build_recovery (build, checkpoint) VALUES (?, ?)", (build_id, initial_checkpoint_json))
    return build_id


def row_for(db, build_id, actor):
    return db.execute("""
        SELECT b.*, coalesce(r.automatic_retries, 0) AS automatic_retries, r.error_code AS error_code
        FROM game_builds b LEFT JOIN game_build_recovery r ON r.build=b.id WHERE b.id=? AND b.owner=?
    """, (build_id, actor)).fetchone()


def cancel(build_id, actor):
    with game_db() as db:
        db.execute("""
            UPDATE game_builds SET state='cancelled', finished=?, lease=NULL, lease_until=NULL, error=NULL
            WHERE id=? AND owner=? AND state IN ('queued','running')
        """, (time.time(), build_id, actor))


def can_retry(row):
    return row["state"] in {"failed", "cancelled"}


def retry(build_id, actor):
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = row_for(db, build_id, actor)
        if row is None or row["state"] not in {"failed", "cancelled"}:
            return False
        _check_queue_capacity(db, actor)
        db.execute("""
            UPDATE game_builds SET state='queued', attempt=attempt+1, queued=?, started=NULL, finished=NULL, error=NULL
            WHERE id=? AND owner=?
        """, (time.time(), build_id, actor))
        db.execute("""
            UPDATE game_build_recovery SET automatic_retries=0, error_code=NULL,
                checkpoint=json_set(checkpoint, '$.repairs_used', 0) WHERE build=?
        """, (build_id,))
        return True


def complete(build_id, lease, owner, package, revision_context=None):
    package_json = package.model_dump_json()
    if len(package_json.encode("utf-8")) > MAX_PACKAGE_JSON_BYTES:
        raise ValueError("The compiled HTML5 game package exceeded its 5.5 MB storage budget.")
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT 1 FROM game_builds WHERE id=? AND lease=? AND state='running' AND lease_until>?",
                         (build_id, lease, time.time())).fetchone()
        if row is None:
            return False
        now = time.time()
        draft_id = None
        if revision_context:
            draft = db.execute("SELECT current FROM game_drafts WHERE id=? AND owner=?",
                               (revision_context["draft_id"], owner)).fetchone()
            if draft is None or draft["current"] != revision_context["base_revision"]:
                raise ValueError("Draft was modified concurrently while this AI revision was building.")
            draft_id = revision_context["draft_id"]
            next_revision = draft["current"] + 1
            db.execute("INSERT INTO game_draft_versions VALUES (?,?,?,?)", (draft_id, next_revision, package_json, now))
            db.execute("UPDATE game_drafts SET current=?, updated=?, title=? WHERE id=?",
                       (next_revision, now, package.title, draft_id))
        db.execute("UPDATE game_build_recovery SET checkpoint='{}', error_code=NULL WHERE build=?", (build_id,))
        db.execute("""
            UPDATE game_builds SET state='complete', package=?, brief='', finished=?, lease=NULL, lease_until=NULL,
                draft=coalesce(?, draft)
            WHERE id=? AND lease=? AND state='running'
        """, (package_json, now, draft_id, build_id, lease))
        return True
```

- [ ] **Step 4: Implement `backend/app/original_games/worker.py`**

```python
"""Autonomous HTML5 Game Studio background orchestrator: plan -> engineer workspace -> Playwright QA + visual critic."""
import asyncio
import errno
import json
import logging
import secrets
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

from app.config import get_settings
from app.studio.antigravity import AntigravityError, AntigravityProvider
from app.studio.reel_skills import skilled_prompt
from app.studio.terminal import terminal_context, terminal_event

from . import storage
from .bundler import bundle_game_html
from .qa_runner import verify_game_html
from .spec import BuildArtifact, BuildRequest, Contract, GameBlueprint, Package, QASummary, VisualCritique
from .studio_kit import prepare_game_workspace

logger = logging.getLogger(__name__)


class RevisionContext(Contract):
    draft_id: str
    base_revision: int
    instructions: str
    base_html: str


class BuildProgress(Contract):
    blueprint: GameBlueprint | None = None
    revision_context: RevisionContext | None = None
    repairs_used: int = 0


def _blueprint_prompt(request: BuildRequest, rev: RevisionContext | None) -> str:
    payload = {
        "brief": request.brief,
        "difficulty": request.difficulty,
        "genre_hint": request.preference,
        "world_hint": request.world,
    }
    if rev:
        payload["revision_instructions"] = rev.instructions
    return skilled_prompt(
        "game_blueprint",
        "Design an extraordinary standalone browser game blueprint matching this request. "
        "Choose the best rendering_stack (canvas2d, webgl2, or threejs for 3D) and camera_view. "
        "Include vivid art direction, Web Audio sound/music cues, clear controls, and qa_scenarios.\n"
        + json.dumps(payload, ensure_ascii=False),
    )


def _studio_prompt(workspace: Path, blueprint: GameBlueprint, rev: RevisionContext | None, repair_note: str | None) -> str:
    lines = [
        f"You are engineering '{blueprint.title}' in workspace `{workspace}`.",
        "Read `blueprint.json`, `brief.txt`, `skills/CRAFT.md`, and inspect `kit/runtime-kit.js` (and `vendor/three.min.js` if present).",
    ]
    if rev:
        lines.append(
            f"IMPORTANT REVISION TASK: `src/index.html` currently contains the existing working game. Read `revision.txt` "
            f"({rev.instructions!r}) and upgrade the existing game cleanly without breaking core controls or responsiveness."
        )
    if repair_note:
        lines.append(
            "IMPORTANT QA REPAIR TURN: Inspect `.qa/qa-sheet.png` using read_file and fix EVERY issue listed below:\n"
            + repair_note
        )
    lines.append(
        "Author clean modular code under `src/` using classic `<script src='../kit/runtime-kit.js'></script>` and "
        f"`<script src='./game.js'></script>`, run `{sys.executable} qa/smoke_test.py src/index.html` (creating `qa-title.png` "
        "and `qa-active.png` in workspace), view your captured screenshots with `read_file` to judge art/HUD/contrast quality "
        "yourself, polish until it looks and plays like an indie release, and emit the final structured BuildArtifact JSON."
    )
    return skilled_prompt("game_studio", "\n\n".join(lines))


def _critic_prompt(blueprint: GameBlueprint, qa_snapshots: list[dict]) -> str:
    return skilled_prompt(
        "game_visual_critic",
        "Inspect the attached 2x2 gameplay contact sheet (`01 Title`, `02 Start`, `03 Active`, `04 Restart / Late`) "
        "and judge visual craft, readability, HUD contrast/non-clipping, active gameplay movement, and prompt fidelity. "
        "Set passed=true only if visual_craft >= 8, readability >= 8, gameplay_dynamism >= 8, all scores >= 7, and zero defects remain.\n"
        + json.dumps({
            "title": blueprint.title,
            "genre": blueprint.genre,
            "objective": blueprint.objective,
            "visual_direction": blueprint.visual_direction,
            "qa_snapshots": qa_snapshots,
        }, ensure_ascii=False),
    )


async def build_package(row, lease):
    build_id = row["id"]
    settings = get_settings()
    request = BuildRequest.model_validate_json(row["brief"])
    progress = BuildProgress.model_validate_json(row["checkpoint"])
    rev = progress.revision_context

    if rev:
        await terminal_event("sources", "status", f"Preparing AI revision #{rev.base_revision + 1}: {rev.instructions[:140]}")
    else:
        await terminal_event("sources", "status", f"Read {len(request.brief):,} characters for this game brief.")

    blueprint_provider = AntigravityProvider(settings.model_copy(update={
        "antigravity_timeout_seconds": settings.original_game_design_timeout_seconds,
    }))
    studio_provider = AntigravityProvider(settings)

    if progress.blueprint is None:
        await terminal_event("game_blueprint", "status", "Planning game architecture, mechanics, visuals, and audio.")
        raw_blueprint = await blueprint_provider.generate(
            _blueprint_prompt(request, rev),
            stage="game_blueprint",
            schema=GameBlueprint,
        )
        progress.blueprint = GameBlueprint.model_validate_json(raw_blueprint)
        if not await asyncio.to_thread(storage.checkpoint, build_id, lease, progress):
            return
        await terminal_event(
            "game_blueprint",
            "result",
            f"Planned {progress.blueprint.genre} ({progress.blueprint.rendering_stack} / {progress.blueprint.camera_view}).",
        )

    blueprint = progress.blueprint
    workspace = Path(tempfile.mkdtemp(prefix=f"game-studio-{build_id[:8]}-"))
    try:
        prepare_game_workspace(
            workspace,
            request.brief,
            blueprint,
            existing_html=rev.base_html if rev else None,
            revision_instructions=rev.instructions if rev else None,
        )
        repair_note: str | None = None
        max_rounds = settings.game_studio_repair_rounds

        for attempt in range(max_rounds + 1):
            await terminal_event(
                "repair" if attempt else "game_studio",
                "status",
                "Fixing QA and visual critic findings in workspace." if attempt else "Engineering game code and running in-workspace tests.",
            )
            artifact = BuildArtifact.model_validate_json(await studio_provider.run_game_studio(
                _studio_prompt(workspace, blueprint, rev, repair_note),
                workspace,
                stage="repair" if attempt else "game_studio",
                schema=BuildArtifact,
                timeout_seconds=settings.game_studio_timeout_seconds,
            ))

            await terminal_event("package", "status", "Bundling self-contained HTML5 package and CSP guards.")
            try:
                bundled_html = await asyncio.to_thread(bundle_game_html, workspace, artifact.entry_file)
            except ValueError as bundle_err:
                if attempt >= max_rounds:
                    raise RuntimeError(f"Bundling failed after repairs: {bundle_err}") from bundle_err
                repair_note = f"Bundling failed: {bundle_err}"
                continue

            await terminal_event("playtest", "status", "Running independent sandboxed Playwright behavioral verification.")
            qa_report = await verify_game_html(bundled_html, workspace, scenarios=blueprint.qa_scenarios)
            if not qa_report.passed:
                summary = "; ".join(qa_report.issues[:5])
                if attempt >= max_rounds:
                    raise RuntimeError(f"Playwright verification failed: {summary}")
                await terminal_event("repair", "status", f"Playwright found issues ({summary[:180]}). Scheduling polish pass.")
                repair_note = "Playwright QA failures:\n- " + "\n- ".join(qa_report.issues)
                continue

            await terminal_event("visual_critic", "status", "Reviewing gameplay contact sheet with multimodal visual critic.")
            critique = VisualCritique.model_validate_json(await blueprint_provider.generate(
                _critic_prompt(blueprint, qa_report.qa_snapshots),
                pictures=(qa_report.contact_sheet_path,),
                stage="visual_review",
                schema=VisualCritique,
            ))
            scores = critique.scores
            accepted = (
                critique.passed
                and all(score >= 7 for score in scores.values())
                and min(scores["visual_craft"], scores["readability"], scores["gameplay_dynamism"]) >= 8
            )
            if not accepted:
                detail = "; ".join(critique.issues[:5]) or f"Scores below threshold: {scores}"
                if attempt >= max_rounds:
                    raise RuntimeError(f"Visual critic did not approve build: {detail}")
                await terminal_event("repair", "status", f"Visual critic requested polish ({detail[:180]}).")
                repair_note = f"Visual critic scores: {scores}\nIssues:\n- " + "\n- ".join(critique.issues)
                continue

            await terminal_event("playtest", "result", f"Playwright QA & visual critic passed (scores={scores}).")
            package = Package(
                build_id=build_id,
                title=artifact.title,
                premise=artifact.premise,
                objective=artifact.objective,
                genre=artifact.genre,
                controls=artifact.controls,
                html=bundled_html,
                thumbnail_url=qa_report.thumbnail_data_url,
                qa_summary=QASummary(
                    verified_frames=qa_report.verified_frames,
                    console_errors=qa_report.console_errors,
                    canvas_changed=qa_report.canvas_changed,
                    critic_scores=scores,
                    repair_rounds=attempt,
                ),
            )
            await terminal_event("package", "status", "Saving verified HTML5 game package.")
            await asyncio.to_thread(
                storage.complete,
                build_id,
                lease,
                row["owner"],
                package,
                rev.model_dump() if rev else None,
            )
            return
    finally:
        await asyncio.to_thread(shutil.rmtree, workspace, True)


def retryable_failure(failure):
    if isinstance(failure, AntigravityError):
        return failure.category in {"timeout", "deadline", "transient", "protocol"}
    if isinstance(failure, sqlite3.OperationalError):
        return (getattr(failure, "sqlite_errorcode", 0) & 255) in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}
    if isinstance(failure, OSError):
        return isinstance(failure, (TimeoutError, ConnectionError)) or failure.errno in {errno.EAGAIN, errno.EBUSY, errno.EIO, errno.ETIMEDOUT}
    return False


def failure_message(failure):
    if isinstance(failure, AntigravityError):
        if failure.category in {"timeout", "deadline"}:
            return "Antigravity exceeded the studio build deadline."
        if failure.category == "transient":
            return "Antigravity is temporarily unavailable."
        return str(failure)
    if isinstance(failure, TimeoutError):
        return "The current build stage reached its deadline."
    if isinstance(failure, (OSError, sqlite3.Error)):
        return "The game worker encountered a temporary service or storage problem." if retryable_failure(failure) else "The game worker could not access its resources."
    if isinstance(failure, (RuntimeError, ValueError)):
        return str(failure) or "The game worker could not finish this build."
    return "The game worker could not finish this build."


async def process(row, lease):
    build_id = row["id"]
    root = get_settings().data_dir
    with terminal_context(root, f"build:{build_id}", lease):
        task = asyncio.create_task(build_package(row, lease))
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=1)
                if not task.done() and not await asyncio.to_thread(storage.renew, build_id, lease):
                    return
            await task
        except asyncio.CancelledError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await asyncio.to_thread(storage.finish, build_id, lease, "queued")
            raise
        except Exception as failure:
            message = failure_message(failure)
            recoverable = retryable_failure(failure)
            retry = await asyncio.to_thread(storage.schedule_retry, build_id, lease, message) if recoverable else None
            if retry:
                count, delay = retry
                await terminal_event("resume", "status", f"{message} Auto-continue {count}/{len(storage.AUTO_RETRY_DELAYS)} in {delay}s.")
            else:
                code = "retries_exhausted" if recoverable else "failed"
                if not isinstance(failure, (RuntimeError, ValueError, OSError, sqlite3.Error)):
                    logger.exception("Unexpected original game build failure")
                if await asyncio.to_thread(storage.finish, build_id, lease, "failed", message, code):
                    await terminal_event("build", "error", message, stream="stderr")
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def run_game_builds():
    while True:
        lease = secrets.token_hex(16)
        try:
            row = await asyncio.to_thread(storage.claim, lease)
            if row is None:
                await asyncio.sleep(.75)
                continue
            await process(row, lease)
        except (OSError, sqlite3.Error):
            logger.exception("Original game storage is unavailable")
            await asyncio.sleep(3)
```

- [ ] **Step 5: Update `backend/app/original_games/routes.py`, `backend/app/games.py`, `backend/app/admission.py`, and `backend/app/main.py`**

In `backend/app/original_games/routes.py`:
- Replace `PUT /original/drafts/{draft_id}` (`edit_build`) and stale `playtest` / `GameEdit` imports with `POST /original/drafts/{draft_id}/revise`, plus return clean `404` if stored `build["package"]` is not a valid `v3` `Package`:
```python
"""Game builds are private until the owner saves or explicitly shares one."""
import json
import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import ValidationError

from app.config import get_settings
from app.game_storage import game_db
from app.games import owned_draft, owner
from app.studio.terminal import TerminalJournal

from . import storage
from .spec import BuildRequest, Package, PackageSource, ReviseRequest
from .worker import BuildProgress, RevisionContext

router = APIRouter(prefix="/api/games", tags=["original-games"])


def owned_build(db, build_id, actor):
    row = storage.row_for(db, build_id, actor)
    if row is None:
        raise HTTPException(404, "Game build not found or expired.")
    return row


@router.post("/builds", status_code=202)
def create_build(spec: BuildRequest, request: Request):
    try:
        return {"id": storage.submit(owner(request), spec)}
    except OverflowError as error:
        raise HTTPException(429, str(error)) from error


@router.get("/builds/{build_id}")
def build_status(build_id: str, request: Request, response: Response, after: int = 0):
    with game_db() as db:
        row = owned_build(db, build_id, owner(request))
    journal = TerminalJournal(get_settings().data_dir)
    response.headers["Cache-Control"] = "no-store"
    return {
        "status": row["state"], "attempt": row["attempt"], "error": row["error"],
        "queued_at": row["queued"], "started_at": row["started"],
        "error_code": row["error_code"], "can_retry": storage.can_retry(row),
        "automatic_retries": row["automatic_retries"],
        "automatic_retry_limit": len(storage.AUTO_RETRY_DELAYS),
        "retry_at": row["queued"] if row["state"] == "queued" and row["error"] else None,
        "events": journal.read(f"build:{build_id}", max(0, after)), "draft": row["draft"],
    }


@router.get("/builds/{build_id}/package", response_model=Package)
def build_package(build_id: str, request: Request, response: Response):
    with game_db() as db:
        row = owned_build(db, build_id, owner(request))
    if row["state"] != "complete":
        raise HTTPException(409, "This game package is still being built.")
    response.headers["Cache-Control"] = "no-store"
    try:
        return Package.model_validate_json(row["package"])
    except ValidationError as error:
        raise HTTPException(404, "Game build uses an earlier incompatible format.") from error


@router.delete("/builds/{build_id}", status_code=204)
def cancel_build(build_id: str, request: Request):
    actor = owner(request)
    with game_db() as db:
        owned_build(db, build_id, actor)
    storage.cancel(build_id, actor)


@router.post("/builds/{build_id}/retry", status_code=202)
def retry_build(build_id: str, request: Request):
    actor = owner(request)
    with game_db() as db:
        owned_build(db, build_id, actor)
    try:
        changed = storage.retry(build_id, actor)
    except OverflowError as error:
        raise HTTPException(429, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if not changed:
        raise HTTPException(409, "This build is already running or ready.")
    return {"id": build_id}


@router.post("/builds/{build_id}/save", status_code=201)
def save_build(build_id: str, request: Request):
    actor = owner(request)
    with game_db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = owned_build(db, build_id, actor)
        if row["state"] != "complete":
            raise HTTPException(409, "Wait for the build to pass its playtest.")
        if row["draft"]:
            return {"id": row["draft"]}
        if db.execute("SELECT count(*) FROM game_drafts WHERE owner=?", (actor,)).fetchone()[0] >= 100:
            raise HTTPException(429, "This library already contains 100 game drafts.")
        try:
            package = Package.model_validate_json(row["package"])
        except ValidationError as error:
            raise HTTPException(404, "Game build uses an earlier incompatible format.") from error
        draft_id, now = secrets.token_urlsafe(16), time.time()
        db.execute("INSERT INTO game_drafts VALUES (?,?,?,?,1,?)", (draft_id, actor, package.title, "original", now))
        db.execute("INSERT INTO game_draft_versions VALUES (?,1,?,?)", (draft_id, row["package"], now))
        db.execute("UPDATE game_builds SET draft=? WHERE id=?", (draft_id, build_id))
    return {"id": draft_id}


@router.post("/original/drafts/{draft_id}/revise", status_code=202)
def revise_build(draft_id: str, body: ReviseRequest, request: Request):
    actor = owner(request)
    with game_db() as db:
        draft = owned_draft(db, draft_id, actor)
        if draft["kind"] != "original":
            raise HTTPException(404, "Original game draft not found.")
        if draft["current"] != body.base_revision:
            raise HTTPException(409, "Reload the latest saved revision before requesting changes.")
        previous = db.execute("SELECT spec FROM game_draft_versions WHERE draft=? AND revision=?",
                              (draft_id, draft["current"])).fetchone()[0]
    try:
        package = Package.model_validate_json(previous)
    except ValidationError as error:
        raise HTTPException(404, "Game draft uses an earlier incompatible format.") from error

    req = BuildRequest(
        request_key=body.request_key,
        brief=f"Revise '{package.title}' ({package.genre}): {body.instructions}",
        preference="auto",
    )
    checkpoint = BuildProgress(
        revision_context=RevisionContext(
            draft_id=draft_id,
            base_revision=body.base_revision,
            instructions=body.instructions,
            base_html=package.html,
        ),
    )
    try:
        build_id = storage.submit_revision(
            actor, draft_id, body.base_revision, body.instructions, body.request_key, req, checkpoint.model_dump_json()
        )
    except OverflowError as error:
        raise HTTPException(429, str(error)) from error
    return {"id": build_id}


@router.post("/original/share", status_code=201)
def publish_original(source: PackageSource, request: Request):
    actor = owner(request)
    if bool(source.build) == bool(source.draft):
        raise HTTPException(422, "Choose one verified build or saved draft.")
    with game_db() as db:
        if source.draft:
            draft = owned_draft(db, source.draft, actor)
            if draft["kind"] != "original":
                raise HTTPException(404, "Original game draft not found.")
            spec = db.execute("SELECT spec FROM game_draft_versions WHERE draft=? AND revision=?",
                              (source.draft, draft["current"])).fetchone()[0]
            draft_id = source.draft
        else:
            row = owned_build(db, source.build, actor)
            if row["state"] != "complete":
                raise HTTPException(409, "Wait for the build to pass its playtest.")
            spec, draft_id = row["package"], row["draft"]
        try:
            Package.model_validate_json(spec)
        except ValidationError as error:
            raise HTTPException(404, "Game uses an earlier incompatible format.") from error
        share_id = secrets.token_urlsafe(16)
        db.execute("INSERT INTO game_snapshots VALUES (?,?)", (share_id, spec))
        db.execute("INSERT INTO game_share_owners VALUES (?,?,?,?,NULL)", (share_id, actor, draft_id, time.time()))
    return {"id": share_id}
```

In `backend/app/games.py`, update `get_draft` (`212-224`) and `published` (`280-291`) to catch incompatible old `v2` `"original"` rows and return `404`:
```python
@router.get("/drafts/{draft_id}")
def get_draft(draft_id: str, request: Request, revision: int | None = None):
    with game_db() as db:
        draft = owned_draft(db, draft_id, owner(request))
        selected = draft["current"] if revision is None else revision
        game = db.execute("SELECT spec FROM game_draft_versions WHERE draft = ? AND revision = ?", (draft_id, selected)).fetchone()
        if game is None:
            raise HTTPException(404, "Game revision not found.")
        payload = json.loads(game[0])
        if draft["kind"] == "original":
            try:
                Package.model_validate(payload)
            except Exception as error:
                raise HTTPException(404, "Game draft uses an earlier incompatible format.") from error
        history = db.execute("""
            SELECT revision, created FROM game_draft_versions WHERE draft = ? ORDER BY revision DESC
        """, (draft_id,)).fetchall()
    return {"id": draft_id, "revision": selected, "current": draft["current"], "game": payload, "history": [dict(row) for row in history]}
```
And in `published(public_id: str)` (`games.py:280-291`):
```python
@router.get("/published/{public_id}", response_model=Playable | Package, response_model_exclude_none=True)
def published(public_id: str):
    if not ID_PATTERN.fullmatch(public_id):
        raise HTTPException(404, "Game not found.")
    with game_db() as db:
        saved = db.execute("""
            SELECT g.spec FROM game_snapshots g LEFT JOIN game_share_owners s USING(id)
            WHERE g.id = ? AND s.revoked IS NULL
        """, (public_id,)).fetchone()
    if saved is None:
        raise HTTPException(404, "Game not found.")
    payload = json.loads(saved[0])
    if payload.get("kind") == "original":
        try:
            return Package.model_validate(payload)
        except Exception as error:
            raise HTTPException(404, "Game not found or uses an earlier incompatible format.") from error
    return payload
```

In `backend/app/admission.py:25-32`, allow `128 * 1024` for `/revise`:
```python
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
```

In `backend/app/main.py:81-90`, register `/revise` on the `"generation"` hourly quota:
```python
    if method == "POST" and (
        path in {"/api/games/improve", "/api/games/builds"}
        or (path.startswith("/api/games/builds/") and path.endswith("/retry"))
        or (path.startswith("/api/games/original/drafts/") and path.endswith("/revise"))
    ):
        return ("generation", settings.generation_limit_hourly, 3600)
    if (
        method == "POST"
        and (
            path in {"/api/games/document", "/api/games/publish", "/api/games/drafts", "/api/games/original/share"}
            or (path.startswith("/api/games/builds/") and path.endswith("/save"))
        )
    ) or (method == "PUT" and path.startswith("/api/games/drafts/")):
        return ("game-write", 30, 3600)
```

- [ ] **Step 6: Run backend tests**

Run: `.venv/bin/pytest backend/tests/test_original_games.py backend/tests/test_games.py backend/tests/studio/test_project_access.py -v`
Expected: PASS (all tests green).

- [ ] **Step 7: Commit**

```bash
git add backend/app/original_games/ backend/app/games.py backend/app/admission.py backend/app/main.py backend/tests/test_original_games.py
git commit -m "feat(games): orchestrate autonomous studio builds, QA repair loop, and AI revisions"
```

---

### Task 7: Build Frontend `Html5GamePlayer`, Remove Legacy `v2` Players/Editors & Add `"Edit with AI"`

**Files:**
- Delete: `frontend/components/original-game-player.tsx`, `frontend/components/racing-player.tsx`, `frontend/components/scenario-player.tsx`, `frontend/lib/racing-render.ts`
- Modify: `frontend/lib/original-game.ts`
- Create: `frontend/components/html5-game-player.tsx`
- Modify: `frontend/components/original-game-studio.tsx`
- Modify: `frontend/components/glyph-home.tsx:33,157,301-333`
- Modify: `frontend/app/arcade.css:94-141`
- Test: `frontend/tests/html5-game-studio.test.tsx` (new Vitest suite), update `frontend/tests/arcade-build-e2e.mjs`, delete `frontend/tests/game-benchmarks-e2e.mjs`

**Interfaces:**
- Consumes: `/api/games/builds/{id}`, `/api/games/original/drafts/{id}/revise`, `/api/games/original/share`, `/api/games/drafts/{id}`, `/api/games/published/{id}`
- Produces: `Html5GamePlayer`, updated `OriginalGameStudio` with inline `"Edit with AI"` polling

- [ ] **Step 1: Delete legacy player files and `game-benchmarks-e2e.mjs`**

```bash
git rm -f \
  frontend/components/original-game-player.tsx \
  frontend/components/racing-player.tsx \
  frontend/components/scenario-player.tsx \
  frontend/lib/racing-render.ts \
  frontend/tests/game-benchmarks-e2e.mjs
```

- [ ] **Step 2: Write the failing Vitest component test in `frontend/tests/html5-game-studio.test.tsx`**

```tsx
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Html5GamePlayer } from "@/components/html5-game-player";
import { OriginalGameStudio } from "@/components/original-game-studio";
import type { OriginalGame } from "@/lib/original-game";

const gameRequestMock = vi.fn();
vi.mock("@/lib/mini-game", () => ({
  gameRequest: (...args: unknown[]) => gameRequestMock(...args),
  GameRequestError: class extends Error { status = 400; },
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("draft=aaaaaaaaaaaaaaaaaaaaaa"),
}));

const SAMPLE_GAME: OriginalGame = {
  version: 3,
  kind: "original",
  build_id: "bbbbbbbbbbbbbbbbbbbbbb",
  title: "Solar Glider",
  premise: "Ride thermal columns across broken cloud temples.",
  objective: "Collect 5 sun shards.",
  genre: "platformer",
  controls: [{ label: "Glide", keys: "WASD / Arrows" }, { label: "Boost", keys: "Space" }],
  html: "<!doctype html><html><body><canvas></canvas><script>window.addEventListener('message',()=>{});</script></body></html>",
  thumbnail_url: "data:image/jpeg;base64,AAAA",
  qa_summary: {
    verified_frames: 4,
    console_errors: 0,
    canvas_changed: true,
    critic_scores: { visual_craft: 9, readability: 9, hud_and_ui: 8, gameplay_dynamism: 9, prompt_fidelity: 9 },
    repair_rounds: 0,
  },
  sound: true,
  music_volume: 65,
};

describe("Html5GamePlayer and Edit with AI studio", () => {
  beforeEach(() => vi.clearAllMocks());

  it("renders sandboxed iframe, notifies ready, and dispatches mute postMessage", () => {
    const onFrame = vi.fn();
    render(<Html5GamePlayer game={SAMPLE_GAME} onFrame={onFrame} />);
    const frame = screen.getByTitle("Solar Glider") as HTMLIFrameElement;
    expect(frame.getAttribute("sandbox")).toBe("allow-scripts");
    expect(frame.getAttribute("srcDoc") ?? frame.getAttribute("srcdoc")).toContain("<canvas>");
    fireEvent.load(frame);
    expect(onFrame).toHaveBeenCalledWith(true);

    const postSpy = vi.fn();
    Object.defineProperty(frame, "contentWindow", { value: { postMessage: postSpy, focus: vi.fn() }, configurable: true });
    fireEvent.click(screen.getByRole("button", { name: "Mute sound" }));
    expect(postSpy).toHaveBeenCalledWith({ type: "STUDIO_MUTE", muted: true }, "*");
  });

  it("submits Edit with AI prompt and polls build revision cleanly", async () => {
    gameRequestMock
      .mockResolvedValueOnce({ id: "aaaaaaaaaaaaaaaaaaaaaa", revision: 1, current: 1, history: [{ revision: 1, created: 1 }], game: SAMPLE_GAME })
      .mockResolvedValueOnce({ id: "revbuildid222222222222" })
      .mockResolvedValueOnce({ status: "complete", attempt: 1, error: null, events: [{ sequence: 1, timestamp: 1, stage: "playtest", kind: "result", text: "Passed" }], draft: "aaaaaaaaaaaaaaaaaaaaaa" })
      .mockResolvedValueOnce({ id: "aaaaaaaaaaaaaaaaaaaaaa", revision: 2, current: 2, history: [{ revision: 2, created: 2 }, { revision: 1, created: 1 }], game: { ...SAMPLE_GAME, title: "Solar Glider II" } });

    render(<OriginalGameStudio />);
    await screen.findByRole("heading", { name: "Solar Glider" });
    fireEvent.click(screen.getByRole("button", { name: "Edit with AI" }));
    fireEvent.change(screen.getByLabelText("Describe improvements"), { target: { value: "Add wind gusts and boss totem." } });
    fireEvent.click(screen.getByRole("button", { name: "Build revision" }));

    await waitFor(() => expect(gameRequestMock).toHaveBeenCalledWith(
      "original/drafts/aaaaaaaaaaaaaaaaaaaaaa/revise",
      expect.objectContaining({ base_revision: 1, instructions: "Add wind gusts and boss totem." }),
    ));
    await screen.findByRole("heading", { name: "Solar Glider II" });
  });
});
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd frontend && npm exec vitest run tests/html5-game-studio.test.tsx`
Expected: FAIL (`Cannot find module '@/components/html5-game-player'`).

- [ ] **Step 4: Update `frontend/lib/original-game.ts`, create `frontend/components/html5-game-player.tsx`, and update `original-game-studio.tsx`, `glyph-home.tsx`, `arcade.css`, and `arcade-build-e2e.mjs`**

Write `frontend/lib/original-game.ts`:
```typescript
import type { GameTerminalEntry } from "./game-projects";

export type ControlBinding = { label: string; keys: string };
export type QASummary = {
  verified_frames: number;
  console_errors: number;
  canvas_changed: boolean;
  critic_scores: Record<string, number>;
  repair_rounds: number;
};

export type OriginalGame = {
  version: 3;
  kind: "original";
  build_id: string;
  title: string;
  premise: string;
  objective: string;
  genre: string;
  controls: ControlBinding[];
  html: string;
  thumbnail_url: string;
  qa_summary: QASummary;
  sound: boolean;
  music_volume: number;
};

export type OriginalBuildStatus = {
  status: "queued" | "running" | "failed" | "cancelled" | "complete";
  attempt: number;
  error: string | null;
  queued_at?: number;
  started_at?: number | null;
  retry_at?: number | null;
  automatic_retries?: number;
  automatic_retry_limit?: number;
  error_code?: string | null;
  can_retry?: boolean;
  events: GameTerminalEntry[];
  draft: string | null;
};

export type OriginalDraft = {
  id: string;
  current: number;
  revision: number;
  history: { revision: number; created: number }[];
  game: OriginalGame;
};
```

Write `frontend/components/html5-game-player.tsx`:
```tsx
"use client";

import { useEffect, useRef, useState } from "react";
import type { OriginalGame } from "@/lib/original-game";

export function Html5GamePlayer({ game, onFrame }: { game: OriginalGame; onFrame?: (ready: boolean) => void }) {
  const stageRef = useRef<HTMLDivElement>(null);
  const frameRef = useRef<HTMLIFrameElement>(null);
  const [runKey, setRunKey] = useState(0);
  const [muted, setMuted] = useState(!game.sound);
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    setMuted(!game.sound);
  }, [game.build_id, game.sound]);

  function postMute(nextMuted: boolean) {
    setMuted(nextMuted);
    frameRef.current?.contentWindow?.postMessage({ type: "STUDIO_MUTE", muted: nextMuted }, "*");
  }

  function focusGame() {
    setFocused(true);
    frameRef.current?.focus();
    frameRef.current?.contentWindow?.focus?.();
  }

  function restart() {
    setRunKey((v) => v + 1);
    setFocused(true);
  }

  function toggleFullscreen() {
    void stageRef.current?.requestFullscreen?.().catch(() => {});
  }

  return (
    <section className="html5-player" aria-label="Generated HTML5 game">
      <div className="html5-stage" ref={stageRef} onClick={focusGame}>
        <iframe
          key={`${game.build_id}-${runKey}`}
          ref={frameRef}
          className="html5-frame"
          sandbox="allow-scripts"
          allow="fullscreen; autoplay"
          title={game.title}
          srcDoc={game.html}
          tabIndex={0}
          onLoad={() => {
            onFrame?.(true);
            frameRef.current?.contentWindow?.postMessage({ type: "STUDIO_MUTE", muted }, "*");
          }}
        />
        {!focused && (
          <button type="button" className="html5-focus-pill" onClick={focusGame}>
            Click or press inside to focus controls
          </button>
        )}
      </div>

      <div className="html5-toolbar">
        <button type="button" onClick={restart}>Restart</button>
        <button type="button" onClick={() => postMute(!muted)}>{muted ? "Unmute sound" : "Mute sound"}</button>
        <button type="button" onClick={toggleFullscreen}>Fullscreen</button>
        <span className="html5-qa-badge">
          Verified {game.qa_summary.verified_frames} frames · {game.qa_summary.console_errors} errors
          {game.qa_summary.repair_rounds > 0 ? ` · ${game.qa_summary.repair_rounds} polish pass` : ""}
        </span>
      </div>

      {game.controls.length > 0 && (
        <ul className="html5-controls-list" aria-label="Game controls">
          {game.controls.map((item, i) => (
            <li key={i}><strong>{item.label}:</strong> <span>{item.keys}</span></li>
          ))}
        </ul>
      )}
    </section>
  );
}
```

Update `frontend/components/original-game-studio.tsx`:
```tsx
"use client";

import { STUDIO_NAME } from "@/lib/branding";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { OriginalBuildStatus, OriginalDraft, OriginalGame } from "@/lib/original-game";
import { gameRequest, GameRequestError } from "@/lib/mini-game";
import type { BuildEntry } from "@/lib/arcade-build";
import { GameBuildTerminal } from "./game-build-terminal";
import { Html5GamePlayer } from "./html5-game-player";

const LABELS: Record<string, string> = {
  sources: "Sources",
  game_blueprint: "Architecture",
  game_studio: "Engineering",
  playtest: "Playwright QA",
  visual_review: "Visual Critic",
  repair: "Polish",
  package: "Bundle",
  build: "Build",
  resume: "Auto-continue",
};

export function OriginalGameStudio() {
  const params = useSearchParams();
  const build = params.get("build");
  const draft = params.get("draft");
  const game = params.get("game");
  const ids = [build, draft, game].filter((value) => value !== null);
  const valid = ids.length === 1 && /^[A-Za-z0-9_-]{22}$/.test(ids[0]);
  return (
    <div className="arcade-screen">
      <nav className="arcade-nav" aria-label="Studio">
        <Link href="/">{STUDIO_NAME}</Link>
        <div><Link href="/">New game</Link><Link href="/projects/">Projects</Link></div>
      </nav>
      <main className="arcade-workspace original-workspace">
        {!valid ? <p role="alert">Choose a game from Projects or start a new build.</p> :
          build ? <BuildScreen key={build} id={build} /> :
          draft ? <StoredGame key={draft} id={draft} draft /> : <StoredGame key={game} id={game!} />}
      </main>
    </div>
  );
}

function BuildScreen({ id }: { id: string }) {
  const [result, setResult] = useState<OriginalBuildStatus | null>(null);
  const [entries, setEntries] = useState<BuildEntry[]>([]);
  const [game, setGame] = useState<OriginalGame | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [working, setWorking] = useState(false);
  const [clock, setClock] = useState(Date.now);
  const [error, setError] = useState("");
  const [frame, setFrame] = useState<"opening" | "ready" | "failed">("opening");

  useEffect(() => {
    let active = true;
    let cursor = 0;
    let terminal: ReturnType<typeof setTimeout>;
    let history: BuildEntry[] = [];
    async function poll() {
      try {
        const next = await gameRequest<OriginalBuildStatus>("builds/" + id + "?after=" + cursor);
        if (!active) return;
        cursor = next.events.at(-1)?.sequence ?? cursor;
        history = history.concat(next.events.map((event) => ({
          stage: LABELS[event.stage] ?? event.stage,
          text: event.text,
          at: event.timestamp * 1000,
          error: event.kind === "error",
          kind: event.kind,
        })));
        setEntries(history);
        setResult(next);
        setError("");
        if (next.events.length === 100 || next.status === "queued" || next.status === "running") {
          terminal = setTimeout(poll, next.events.length === 100 ? 0 : 1400);
        } else if (next.status === "complete") {
          const packageData = await gameRequest<OriginalGame>("builds/" + id + "/package");
          if (active) setGame(packageData);
        }
      } catch (failure) {
        if (!active) return;
        setError((failure as Error).message);
        if (!(failure instanceof GameRequestError) || failure.status >= 500) terminal = setTimeout(poll, 3500);
      }
    }
    void poll();
    return () => { active = false; clearTimeout(terminal); };
  }, [id, refresh]);

  const onFrame = useCallback((ready: boolean) => setFrame(ready ? "ready" : "failed"), []);
  const state = result?.status;
  const retryable = (state === "failed" || state === "cancelled") && result?.can_retry !== false;
  const active = state === "queued" || state === "running";
  const retryAt = state === "queued" ? result?.retry_at : null;
  const retrySeconds = retryAt ? Math.max(0, Math.ceil(retryAt - clock / 1000)) : 0;
  const start = result?.started_at ?? result?.queued_at;

  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setClock(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [active]);

  async function change(action: "cancel" | "retry") {
    setWorking(true);
    setError("");
    try {
      if (action === "cancel") await gameRequest("builds/" + id, undefined, "DELETE");
      else await gameRequest("builds/" + id + "/retry", {});
      setResult(null);
      setRefresh((value) => value + 1);
    } catch (failure) { setError((failure as Error).message); }
    finally { setWorking(false); }
  }

  const status = state === "failed" || frame === "failed" ? "Failed" : state === "cancelled" ? "Canceled" :
    state === "complete" ? (frame === "ready" ? "Ready" : "Opening preview") :
      retryAt ? "Auto-continuing" : "Building";
  const finalEntries = frame === "ready"
    ? [...entries, { stage: "Preview", text: "First frame drawn. The game is ready to play.", at: Date.now() }]
    : entries;

  return <>
    {!game && <header className="hero-copy arcade-heading"><h1>Creating your game</h1>
      <p>{retryAt ? "Your build will continue automatically." :
        state === "queued" ? "Waiting for the Antigravity studio worker." :
        state === "running" ? "Architecting, building, playtesting, and visually verifying your game." :
          retryable ? "This build can be retried." : "Opening this build."}</p></header>}
    <GameBuildTerminal entries={finalEntries} status={status} />
    {retryAt ? <p className="original-control-help">
      Auto-continue {result?.automatic_retries}/{result?.automatic_retry_limit} · {retrySeconds ? "Resuming in " + retrySeconds + "s" : "Waiting for the worker"}
    </p> : active && start != null && <p className="original-control-help">Attempt {result?.attempt} · {Math.max(0, Math.floor(clock / 1000 - start))}s {state === "queued" ? "in queue" : "running"}</p>}
    {result?.error && !retryAt && <p role="alert" className="arcade-message arcade-error">{result.error}</p>}
    {error && <p role="alert" className="arcade-message arcade-error">{error}</p>}
    {(state === "queued" || state === "running") && <div className="arcade-toolbar"><button type="button" disabled={working} onClick={() => void change("cancel")}>Cancel build</button></div>}
    {retryable && <div className="arcade-toolbar"><button type="button" disabled={working} onClick={() => void change("retry")}>Retry build</button></div>}
    {game && <PackageView game={game} buildId={id} initialDraftId={result?.draft ?? undefined} onFrame={onFrame} />}
  </>;
}

function StoredGame({ id, draft }: { id: string; draft?: boolean }) {
  const [data, setData] = useState<OriginalGame | null>(null);
  const [saved, setSaved] = useState<OriginalDraft | null>(null);
  const [failure, setFailure] = useState("");
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  const [loadedRevision, setLoadedRevision] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setFailure("");
    if (draft) {
      const query = loadedRevision === null ? "" : "?revision=" + loadedRevision;
      gameRequest<OriginalDraft>("drafts/" + id + query).then((value) => {
        if (!active) return;
        if (value.game.kind !== "original" || value.game.version !== 3) throw new Error("This game uses an earlier incompatible format.");
        setSaved(value);
        setData(value.game);
      }).catch((error: Error) => { if (active) setFailure(error.message); }).finally(() => { if (active) setLoading(false); });
    } else {
      gameRequest<OriginalGame>("published/" + id).then((value) => {
        if (active && value.kind === "original" && value.version === 3) setData(value);
        else if (active) setFailure("This shared game uses an earlier incompatible format.");
      }, (error: Error) => { if (active) setFailure(error.message); }).finally(() => { if (active) setLoading(false); });
    }
    return () => { active = false; };
  }, [id, draft, revision, loadedRevision]);

  if (loading) return <p role="status">Opening game…</p>;
  if (failure) return <p role="alert">{failure}</p>;
  if (!data) return null;
  return <PackageView game={data} saved={saved ?? undefined} reload={() => {
    setLoadedRevision(null);
    setRevision((current) => current + 1);
  }} selectRevision={setLoadedRevision} />;
}

function PackageView({ game, buildId, initialDraftId, saved, reload, selectRevision, onFrame }: {
  game: OriginalGame; buildId?: string; initialDraftId?: string; saved?: OriginalDraft; reload?: () => void;
  selectRevision?: (revision: number | null) => void; onFrame?: (ready: boolean) => void;
}) {
  const [draftId, setDraftId] = useState(initialDraftId);
  const [share, setShare] = useState("");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [instructions, setInstructions] = useState("");
  const [reviseJobId, setReviseJobId] = useState<string | null>(null);
  const [reviseEntries, setReviseEntries] = useState<BuildEntry[]>([]);
  const [reviseStatus, setReviseStatus] = useState<"Building" | "Auto-continuing" | "Ready" | "Failed" | "Canceled">("Building");

  useEffect(() => {
    if (!reviseJobId) return;
    let active = true;
    let cursor = 0;
    let timer: ReturnType<typeof setTimeout>;
    let history: BuildEntry[] = [];
    async function pollRevision() {
      try {
        const next = await gameRequest<OriginalBuildStatus>("builds/" + reviseJobId + "?after=" + cursor);
        if (!active) return;
        cursor = next.events.at(-1)?.sequence ?? cursor;
        history = history.concat(next.events.map((event) => ({
          stage: LABELS[event.stage] ?? event.stage,
          text: event.text,
          at: event.timestamp * 1000,
          error: event.kind === "error",
          kind: event.kind,
        })));
        setReviseEntries(history);
        if (next.status === "queued" || next.status === "running") {
          setReviseStatus(next.retry_at ? "Auto-continuing" : "Building");
          timer = setTimeout(pollRevision, 1200);
        } else if (next.status === "complete") {
          setReviseStatus("Ready");
          setReviseJobId(null);
          setEditOpen(false);
          setInstructions("");
          reload?.();
        } else {
          setReviseStatus(next.status === "cancelled" ? "Canceled" : "Failed");
          setError(next.error || "The revision did not pass verification.");
          setReviseJobId(null);
        }
      } catch (failure) {
        if (!active) return;
        setError((failure as Error).message);
        setReviseJobId(null);
      }
    }
    void pollRevision();
    return () => { active = false; clearTimeout(timer); };
  }, [reviseJobId, reload]);

  async function operation(action: () => Promise<void>) {
    setWorking(true);
    setError("");
    try { await action(); }
    catch (failure) { setError((failure as Error).message); }
    finally { setWorking(false); }
  }

  function save() {
    return operation(async () => {
      const data = await gameRequest<{ id: string }>("builds/" + buildId + "/save", {});
      setDraftId(data.id);
    });
  }

  function publish() {
    return operation(async () => {
      const data = await gameRequest<{ id: string }>("original/share", saved ? { draft: saved.id } : { build: buildId });
      setShare(new URL("/game/?game=" + encodeURIComponent(data.id), window.location.origin).href);
    });
  }

  function submitRevision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!saved || !instructions.trim() || reviseJobId) return;
    const requestKey = Array.from(crypto.getRandomValues(new Uint8Array(16)), (v) => v.toString(16).padStart(2, "0")).join("");
    return operation(async () => {
      setReviseEntries([]);
      setReviseStatus("Building");
      const res = await gameRequest<{ id: string }>("original/drafts/" + saved.id + "/revise", {
        base_revision: saved.current,
        instructions: instructions.trim(),
        request_key: requestKey,
      });
      setReviseJobId(res.id);
    });
  }

  return <>
    <header className="hero-copy arcade-heading">
      <h1>{game.title}</h1>
      <p>{game.objective}</p>
      <p>{game.premise}</p>
    </header>
    <Html5GamePlayer game={game} onFrame={onFrame} />
    {(buildId || saved) && <div className="arcade-toolbar">
      {buildId && !draftId && <button type="button" disabled={working} onClick={() => void save()}>Save to Projects</button>}
      {draftId && <Link href={"/game/?draft=" + draftId}>Open saved draft</Link>}
      {saved && <button type="button" onClick={() => setEditOpen((value) => !value)}>{editOpen ? "Close AI editor" : "Edit with AI"}</button>}
      <button type="button" disabled={working} onClick={() => void publish()}>Share game</button>
    </div>}
    {saved && <label className="original-revision-field">Saved revision <select value={saved.revision}
      onChange={(event) => selectRevision?.(Number(event.target.value))}>{saved.history.map((item) =>
        <option key={item.revision} value={item.revision}>Revision {item.revision}</option>)}</select></label>}
    {share && <div className="arcade-share"><label>Shareable link<input value={share} readOnly onFocus={(event) => event.target.select()} /></label>
      <a href={share} target="_blank" rel="noreferrer">Open shared game ↗</a></div>}
    {error && <p role="alert" className="arcade-message arcade-error">{error}</p>}
    {reviseEntries.length > 0 && <GameBuildTerminal title="AI revision log" entries={reviseEntries} status={reviseStatus} />}
    {editOpen && saved && <form className="arcade-editor glass html5-revise" onSubmit={(event) => void submitRevision(event)}>
      <fieldset disabled={working || Boolean(reviseJobId) || saved.revision !== saved.current}>
        <label>Describe improvements
          <textarea rows={3} value={instructions} onChange={(e) => setInstructions(e.target.value)}
            placeholder="Add a second weapon, boss phases, tighter jump acceleration, or brighter particle trails…" required minLength={3} maxLength={8000} />
        </label>
        <button type="submit" disabled={working || Boolean(reviseJobId) || saved.revision !== saved.current}>Build revision</button>
      </fieldset>
      {saved.revision !== saved.current && <p>Select the latest revision to edit this game.</p>}
    </form>}
  </>;
}
```

In `frontend/components/glyph-home.tsx` lines `33` and `301-304`, update the genre selector cleanly:
```tsx
type GameGenreHint = "auto" | "platformer" | "shooter" | "racing" | "roguelite" | "puzzle" | "3d";
// ...
const [gameKind, setGameKind] = useState<GameGenreHint>("auto");
// ...
          {isGame ? <div className="composer-selects">
            <label>Game style<select value={gameKind} onChange={(event) => setGameKind(event.target.value as GameGenreHint)}><option value="auto">From description</option><option value="platformer">Action platformer</option><option value="shooter">Top-down shooter</option><option value="racing">Arcade racer</option><option value="roguelite">Roguelite / Strategy</option><option value="puzzle">Physics / Puzzle</option><option value="3d">3D WebGL experience</option></select></label>
            <label>Difficulty<select value={difficulty} onChange={(event) => setDifficulty(event.target.value as Difficulty)}><option value="easy">Easy</option><option value="normal">Normal</option><option value="hard">Hard</option></select></label>
            <label>World<select value={world} onChange={(event) => setWorld(event.target.value as ArcadeTheme | "auto")}><option value="auto">From description</option><option value="forest">Forest</option><option value="cavern">Cavern</option><option value="sky">Sky</option></select></label>
          </div> : ...
```
Also update line `157` in `glyph-home.tsx`:
```tsx
      if (demo) {
        const build = await buildArcade({ kind: "platformer", difficulty: "easy", world,
          description: "", files: [] }, (entry) => setBuildEntries((current) => [...current, entry]));
```

Update `frontend/app/arcade.css` lines `94-141` replacing `.original-*`, `.racing-*`, `.scenario-*` with clean `.html5-*` rules:
```css
.original-workspace { width: min(100% - 32px, 1120px); }
.original-revision-field { display: block; margin: 12px 0; }
.original-control-help { color: #b8c7db; font-size: .82rem; margin: 8px 14px; }
.html5-player { display: grid; gap: 12px; }
.html5-stage { position: relative; aspect-ratio: 16 / 9; border-radius: 14px; overflow: hidden; background: #070b12; border: 1px solid #344254; box-shadow: 0 18px 42px #0007; }
.html5-frame { width: 100%; height: 100%; border: 0; display: block; background: #070b12; }
.html5-focus-pill { position: absolute; right: 12px; bottom: 12px; font-size: 12px !important; min-height: 32px !important; opacity: 0.9; }
.html5-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.html5-qa-badge { margin-left: auto; color: #9cdac8; font: 500 12px "Geist Mono", monospace; }
.html5-controls-list { display: flex; flex-wrap: wrap; gap: 8px 16px; list-style: none; padding: 10px 14px; margin: 0; border-radius: 10px; background: #101624; border: 1px solid #ffffff1c; font-size: 13px; }
.html5-controls-list strong { color: #dce8fc; }
.html5-controls-list span { color: #aab7cc; }
.html5-revise fieldset { display: grid; gap: 12px; }
.html5-revise textarea { width: 100%; box-sizing: border-box; border: 1px solid #ffffff2b; border-radius: 8px; padding: 9px 11px; background: #0e101a; color: #e6e6e6; font: 400 14px Geist, sans-serif; }
```

Update `frontend/tests/arcade-build-e2e.mjs` fixture at line 45–87 cleanly to return a `version: 3` `OriginalGame` JSON (`html` drawing canvas + handling ArrowRight/KeyE, `controls`, `thumbnail_url`, `qa_summary`) and interact with the `<iframe sandbox="allow-scripts">` cleanly!
```javascript
    if (action === "package") {
      assert.equal(record.status, "complete");
      return route.fulfill({ json: {
        version: 3, kind: "original", build_id: id, title: record.title,
        premise: "This browser fixture uses a verified HTML5 game package.", objective: "Find the exit.",
        genre: "adventure", sound: false, music_volume: 65,
        controls: [{ label: "Move", keys: "Arrows" }],
        thumbnail_url: artwork[record.variant % artwork.length],
        qa_summary: { verified_frames: 4, console_errors: 0, canvas_changed: true, critic_scores: { visual_craft: 9 }, repair_rounds: 0 },
        html: "<!doctype html><html><body><canvas id='c' width='640' height='360'></canvas><script>const c=document.getElementById('c').getContext('2d');c.fillStyle='#123';c.fillRect(0,0,640,360);window.addEventListener('keydown',()=>{document.body.dataset.moved='1';});</script></body></html>",
      } });
    }
```
And in `arcade-build-e2e.mjs:76-88`, replace `OriginalGamePlayer` assertions with:
```javascript
  assert.equal(await page.getByRole("region", { name: "Generated HTML5 game" }).count(), 0);
  await page.reload();
  await page.getByRole("button", { name: "Cancel build" }).waitFor();
  jobs.get(first).status = "complete";
  await terminal.getByText(ready, { exact: true }).waitFor();
  await page.getByRole("heading", { name: "Submarine Rescue", exact: true }).waitFor();
  await page.locator("iframe.html5-frame").click();
  await page.keyboard.press("ArrowRight", { delay: 120 });
```

- [ ] **Step 5: Run frontend unit tests, TypeScript check, and Cloudflare build**

Run:
```bash
cd frontend
npm exec vitest run tests/html5-game-studio.test.tsx tests/glyph-home.test.tsx
npm run typecheck
npm test
CLOUDFLARE_PAGES=1 npm run build
```
Expected: All Vitest tests pass, `tsc --noEmit` exits `0`, and `next build` exits `0`.

- [ ] **Step 6: Commit**

```bash
git add frontend/
git commit -m "feat(frontend): replace v2 players with Html5GamePlayer and Edit with AI revisions"
```

---

### Task 8: Full Regression Suite & Live Antigravity + Playwright E2E Verification

**Files / Scope:**
- Verify cleanly across entire repository without mocking Antigravity for the live probe.

- [ ] **Step 1: Run complete backend & frontend automated test suites**

Run:
```bash
.venv/bin/pytest -q
(cd frontend && npm test && npm run typecheck)
```
Expected: All backend and frontend unit tests and typecheck pass with `0` failures and `0` skipped tests introduced.

- [ ] **Step 2: Run live Antigravity CLI + Playwright Chromium end-to-end game build probe**

Verify real `agy` (`gemini-4-hydrogen-xhigh`) builds a real bespoke game end-to-end (blueprint -> `run_game_studio` workspace -> `bundle_game_html` -> `qa_runner.verify_game_html` in sandboxed iframe -> `_acp` visual critic -> `Package` saved cleanly -> prompt revision tested via `revise`), inspecting captured screenshots in `/tmp/live-game-check/`:
```bash
.venv/bin/python - <<'PY'
import asyncio, tempfile
from pathlib import Path
from app.config import Settings
from app.original_games.spec import BuildRequest
from app.original_games import storage, worker

with tempfile.TemporaryDirectory() as tmp:
    settings = Settings(data_dir=Path(tmp))
    # Configure temporary data_dir for isolated live smoke check
    import app.original_games.routes as routes, app.game_storage as gs, app.games as games
    for m in (worker, routes, gs, games):
        m.get_settings = lambda: settings
    bid = storage.submit("live-probe", BuildRequest(
        request_key="1" * 32,
        brief="Top-down bioluminescent cavern twin-stick survival shooter with dash, enemy telegraphs, crystals, and boss wave.",
        preference="shooter",
        difficulty="normal",
    ))
    row = storage.claim("live-lease")
    asyncio.run(worker.process(row, "live-lease"))
    with gs.game_db() as db:
        out = db.execute("SELECT state, error, length(package) FROM game_builds WHERE id=?", (bid,)).fetchone()
        print("LIVE_RESULT:", dict(out))
        assert out["state"] == "complete", out["error"]
PY
```
Expected: `LIVE_RESULT: {'state': 'complete', 'error': None, 'length(package)': ...}` with zero `console_errors` and passing `VisualCritique`.

- [ ] **Step 3: Clean up any temporary scratch output and check `git status`**

Run: `git status --short`
Expected: Only intended commits / clean tree with zero accidental build artifacts committed.
