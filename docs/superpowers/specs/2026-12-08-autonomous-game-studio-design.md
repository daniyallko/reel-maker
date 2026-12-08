# Autonomous HTML5 Game Studio Design

Date: 2026-12-08

## Intent

Replace Prompt Arcade's template-filled game compiler pipeline (`original_games`) with an **Autonomous Agentic Game Studio** powered by tool-enabled Antigravity CLI (`agy`) sessions, real headless Playwright Chromium playtesting, and multimodal screenshot critique (`_acp`). The goal is generating bespoke, polished, responsive, high-craft browser games tailored to any user brief or attached document, verified end-to-end before delivery.

This design supersedes the earlier structured-engine upgrade draft and implements **Option 1 without legacy v2 backward compatibility**: completely remove the legacy template compilers, fixed runtimes, old shape/grid skills, dual schemas, and coordinate editors from `original_games` so 100% of token budget, prompts, schemas, and frontend focus go strictly into generating the best possible standalone HTML5 games. `/arcade/` demo levels and `/puzzles/` educational games remain untouched on their own routes.

## Goals & Priorities

- **Maximum game quality first:** Optimize architecture for visual craft, responsive 60 FPS gameplay, rich sound/music, cohesive mechanics, and creative freedom across 2D, WebGL2, and 3D experiences.
- **Zero legacy bloat:** Delete `compiler.py`, `scenarios.py`, `racing.py`, `assets.py`, `validate.mjs`, legacy `.mjs` tile/scenario/race runtimes, legacy `original-*` prompt skills, `v2` schemas, `phash` sprite rejection, and legacy canvas/coordinate editors cleanly so zero contradictory rules or dual-format branches pollute the codebase or prompts.
- **True background engineering loop:** Let Antigravity plan, author modular code in a build workspace, execute headless Playwright and Node checks, inspect screenshots, and fix issues iteratively before delivery.
- **Zero broken builds:** Enforce an independent backend Playwright Chromium + `_acp` visual critic gate (with automatic polish/repair cycles) inside the exact sandboxed iframe conditions used in production.
- **100% self-contained games:** Inline all game code, procedural/vector/canvas assets, audio synthesis, and optional bundled vendor libraries (`three`) into a single portable HTML document with zero external CDN requests.
- **AI-directed iteration:** Use prompt-based **"Edit with AI"** revisions verified by the same QA pipeline instead of coordinate/lap forms.

## Non-Goals

- Preserving backward compatibility, players, or editors for old `version: 2` (`rooms`, `race`, `scenario`) `original_games` builds, saved drafts, or share links (old `v2` rows return `404` / clean incompatible notice rather than carrying dead code).
- Real-time multiplayer networking or server-hosted game lobbies in this iteration.
- Migrating or removing `/puzzles/` (`GameSpec`) or `/arcade/` (`ArcadeLevel` demo).

---

## Architecture Overview

Every build on `/` (`mode="game"`) flows through four background stages orchestrated by `backend/app/original_games/worker.py`:

1. **Game Architect (`Plan` stage):** `AntigravityProvider` expands the brief, uploaded attachments, genre hint, difficulty, and world aesthetic into a concrete `GameBlueprint` (no `unsupported` rejections for ambitious genres).
2. **Agentic Workspace Engineer (`Build & Self-Test` stage):** `AntigravityProvider` runs an interactive workspace session (`agy --mode auto --dangerously-skip-permissions`) in a temporary build directory stocked with `blueprint.json`, the reusable `runtime-kit/`, optional local `vendor/`, craft skill prompts, and a local Playwright smoke runner. Antigravity writes modular game code, runs tests in headless Chromium, inspects screenshots, and fixes bugs/feel before bundling a standalone `dist/index.html`.
3. **Independent QA & Multimodal Visual Critic (`Playtest` + `Visual Critic` stages):** Python wraps the bundled `dist/index.html` inside the production `<iframe sandbox="allow-scripts">` harness under `configure_offline_page`, runs automated behavioral/runtime assertions, captures gameplay keyframe screenshots into a contact sheet, and submits them to an independent `_acp(..., pictures=...)` visual review. Failing checks feed exact stack traces and annotated screenshots back into the agent workspace for targeted polish/repair loops.
4. **Package & Sandboxed Delivery (`Package` stage):** Python captures a clean preview thumbnail, saves a `Package` (`version: 3`) record to `games.sqlite3`, and serves it in a full-stage iframe player with focus capture, mute bridge, fullscreen, restart, save, share, and `"Edit with AI"`.

---

## Detailed Design

### 1. Stage 1 — Game Architect (`GameBlueprint`)

Before any code is written, `AntigravityProvider` generates a structured `GameBlueprint` JSON via read-only `--json-schema`:
- `title`, `premise`, `objective`, `genre`, `difficulty`
- `rendering_stack`: `"canvas2d" | "webgl2" | "threejs"`
- `camera_view`: `"side-scroller" | "top-down" | "isometric" | "chase" | "cockpit" | "arena" | "3d-orbit" | "first-person"`
- `core_loop`: player verb, risk/reward tension, enemy/hazard behaviors, progression (waves, rooms, laps, upgrades, boss finale), win and game-over states
- `visual_direction`: palette (`5` harmonized hex colors), lighting/mood, layered background treatment, sprite/shader silhouette details, HUD placement
- `audio_direction`: musical key/tempo/instrumentation feel + key SFX cues
- `controls`: explicit list of `ControlBinding` (`action`, `keys`, `pointer`)
- `qa_scenarios`: concrete scripted verification steps (start action, active gameplay keys/mouse sequences expected to move entities/advance state/score, restart check)

Uploaded source files (`.pdf`, `.docx`, `.txt`, `.md`, already extracted into `brief` via `readGameSources`) inform narrative, items, clues, world lore, and mechanics directly.
- **Genre/Preference Contract (`BuildRequest.preference`):** Expand `BuildRequest.preference` in `spec.py` to support both existing presets (`"auto"`, `"platformer"`, `"run-and-gun"`, `"racing"`, `ScenarioMode`) and `"shooter"`, `"roguelite"`, `"puzzle"`, `"3d"`. All preferences pass cleanly into `GameBlueprint` as creative guidance without template gating.

### 2. Stage 2 — Tool-Enabled Agentic Workspace (`AntigravityProvider.run_game_studio`)

Current read-only `AntigravityProvider.generate()` remains unchanged for `/reels/`, research, JSON blueprint planning, and `_acp` image critique. Add a new method `AntigravityProvider.run_game_studio(...)` for autonomous coding & testing inside a dedicated temporary `workspace` directory:

- **Workspace Layout:**
  - `blueprint.json` and `brief.txt`
  - `skills/CRAFT.md`: Distilled HTML5 game craft guidelines copied from `backend/app/studio/skills/game-studio-html5/SKILL.md`
  - `kit/runtime-kit.js`: Optional drop-in modular helper library (described in Section 3)
  - `vendor/three.min.js`: Copied into `workspace/vendor/` when `rendering_stack == "threejs"` (from a pinned offline asset under `backend/assets/vendor/`)
  - `src/`: Working directory where `agy` authors modular JS/CSS/HTML (`index.html`, `game.js`, `audio.js`, `entities.js`, `renderer.js`, etc.)
  - `dist/index.html`: Final self-contained build target
- **Invocation Flags & Permissions:**
  - Launch `agy` with `cwd=workspace`, `--mode auto`, `--dangerously-skip-permissions`, `--model gemini-4-hydrogen-xhigh`, `--input-format stream-json`, `--output-format stream-json`, `--print-timeout <game_studio_timeout_seconds>s`, and `--settings` scoping `allowNonWorkspaceAccess: false`, `useG1Credits: false`, and tool permissions allowing `read_file(*)`, `write_file(*)`, `edit_file(*)`, and `command(*)` inside the workspace (omitting `--mode plan` and `--sandbox` restrictions that block Chromium/Playwright runs).
  - Map `stream-json` `step_update` tool calls and assistant progress deltas cleanly to `terminal_event(...)` (e.g., `"Writing game modules"`, `"Running Playwright self-test"`, `"Inspecting captured screenshots"`) so the live build log reflects real engineering work without leaking host paths (`terminal.redact`).
  - Pass `--json-schema` expecting a concise build manifest (`BuildArtifact`: `entry_file`, `title`, `controls`, `implemented_features`, `self_test_notes`) while reading the game itself from `workspace` files.
- **Deterministic Self-Contained Bundler (`bundle_game_html(workspace)`):**
  - After `agy` completes (or if `agy` edited `src/` cleanly without manually generating `dist/index.html`), Python reads the workspace entry HTML, resolves local relative `<script src="...">` and `<link rel="stylesheet" href="...">` references safely within `workspace` (never outside `workspace`), inlines them deterministically with BeautifulSoup/parser checks into one standalone HTML file (`dist/index.html`), and rejects external `http(s)://` / `//` tags or scripts.
  - Prepends a runtime `<meta http-equiv="Content-Security-Policy" ...>` enforcing `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:; worker-src blob:; connect-src 'none';`.

### 3. Game Craft Kit & Craft Standards

To avoid generic flat-rectangle demos and tinny audio, provide `backend/app/studio/game_kit/runtime-kit.js` plus skill rules (`backend/app/studio/skills/game-studio-html5/SKILL.md`):

- **Starter Kit Modules (`runtime-kit.js`, usable inline or imported from `./kit/runtime-kit.js`):**
  - `createLoop({ fixedDt = 1/60, maxFrameDt = 0.05, update, render })`: clamped delta accumulator prevents spiral-of-death or tunneling on tab switches.
  - `createAudioEngine()`: Web Audio API procedural synthesizer unlocked cleanly on first key/pointer event, with built-in multi-channel background pulse/chord/bass/melody sequencer, polyphonic SFX presets (`shoot`, `hit`, `explosion`, `jump`, `land`, `pickup`, `dash`, `ui`, `gameover`, `victory`), global mute/gain control, and listener for `window.addEventListener("message", ...)` `STUDIO_MUTE` toggle from the outer player.
  - `createInput(target)`: tracks held keys, `wasPressed`, pointer coordinates scaled cleanly into logical canvas coords, touch virtual D-pad/action helper when `(pointer: coarse)` matches, and standard Gamepad axes/buttons; calls `preventDefault()` cleanly on arrow/space game keys when focused.
  - `createJuice()`: camera follow + spring lookahead, decaying screen shake, hit-stop freeze frames, lightweight particle pool (`burst`, `trail`, `spark`, `ring`), and floating combat/score numbers.
  - `safeStorage(namespace)`: Safe wrapper around `localStorage` that gracefully falls back to an in-memory map so opaque-origin sandboxed iframes (`<iframe sandbox="allow-scripts">` without `allow-same-origin`) **never** throw `SecurityError` on high-score persistence.
  - `registerQAHook(getter)`: Standardized optional lightweight hook exposing `window.__GAME_QA__.snapshot()` -> `{ phase, score, health, player, entities, fps }` so Playwright tests can verify both pixels and semantic state cleanly without altering real gameplay.
- **Visual & Gameplay Expectations (encoded in skill guidance):**
  - High-DPI crisp canvas sizing with atmospheric multi-layer backgrounds, grounded shadows, directional character animation, telegraphed enemy windups, and immediate impact feedback.
  - Rich interactive Title screen (title, brief premise/controls, clear Start button / Space/Enter trigger rendered on canvas or synced overlay), persistent HUD (score, health/resource, objective, mute/pause buttons), and instant Retry/Restart loop without page reload.

### 4. Stage 3 — Independent Playwright QA & Multimodal Critic Loop (`backend/app/original_games/qa_runner.py`)

Never rely solely on the builder agent's own self-report. Python independently runs every bundled HTML through two gates:

1. **Production-Exact Sandboxed Playwright Verification (`verify_game_html`):**
   - Loads a minimal host harness HTML containing `<iframe id="game-frame" sandbox="allow-scripts" srcdoc="...">` (matching `Html5GamePlayer` exact opaque-origin CSP!) inside Playwright Chromium (`1280x720`, launched with SwiftShader/ANGLE WebGL fallback arguments so WebGL2/Three.js work reliably on headless CPU hosts like Oracle ARM) served via `configure_offline_page` (guaranteeing any unexpected outbound network fetch fails immediately).
   - Fails immediately on any `pageerror`, `console.error`, blocked external request, canvas zero-size/missing render surface, or unhandled rejection.
   - Verifies non-blank startup frame (`01-title.png`).
   - Focuses the iframe and drives the blueprint's `qa_scenarios` (`click` Start or center canvas, `Enter`/`Space`, sustained movement holds across `ArrowRight`/`KeyD`/`ArrowLeft`/`ArrowUp`/`Space`, pointer sweeps/clicks inside gameplay canvas) and records:
     - Frame-buffer visual difference between title -> start (`02-start.png`) -> mid-gameplay (`03-active.png`) -> post-action (`04-action.png`), failing if the canvas remains frozen/unresponsive to input.
     - Optional `window.__GAME_QA__` state progression check if present, plus `fps`/animation-frame cadence stability.
     - Restart flow stability check (`R` key or visible restart/reset action when triggered, ensuring zero errors).
   - Builds a labeled 2×2 `qa-sheet.png` contact sheet + clean `1280x720` JPEG `thumbnail.png` (`PIL`).
2. **Independent Multimodal Critic (`review_game_visuals` via `_acp` with `pictures=(qa_sheet,)`):**
   - Evaluates the `2x2` gameplay contact sheet against 5 scored criteria (`1–10`):
     - `visual_craft`: Palette harmony, lighting/depth, polished non-placeholder art/shapes
     - `readability`: Clear contrast between player, enemies/hazards, pickups, and backdrop
     - `hud_and_ui`: Legible title/HUD/instructions without clipped or overlapping text
     - `gameplay_dynamism`: Clear visible state progression, movement, effects, and life across frames
     - `prompt_fidelity`: Matches user brief theme, setting, and genre
   - Requires `passed = True` (all scores `>= 7` and `visual_craft`/`readability`/`gameplay_dynamism` `>= 8`) and zero blocking defects.
3. **Auto-Polish / Repair Cycle:**
   - If either Playwright or `_acp` fails, Python passes the structured failure report (console stack traces, frozen frame diff metrics, critic `issues` list) plus `qa-sheet.png` back into an `agy` repair turn in the same preserved workspace (`checkpoint` / `build_dir` kept across repair cycles up to `game_studio_repair_rounds`, default `2`), re-bundles, and re-runs both gates before completing.

### 5. Data Model, Storage, Editing & Legacy Cleanup

- **`backend/app/original_games/spec.py`:**
  - Delete all legacy `v2` models (`Shape`, `Artwork`, `AudioDesign`, `Section`, `Location`, `GameDesign`, `Entity`, `Room`, `TrackPoint`, `TrackSector`, `CarIdea`, `Rival`, `RaceCar`, `RaceSpec`, `ScenarioCard`, `ScenarioSpec`, `Asset`, `Position`, `GameEdit`, `SceneResponse`, `DesignResponse`, `RaceDesignResponse`, `ScenarioDesignResponse`).
  - Add `ControlBinding` (`label: str`, `keys: str`), `QASummary` (`verified_frames: int`, `console_errors: int`, `canvas_changed: bool`, `critic_scores: dict[str, int]`, `repair_rounds: int`), `GameBlueprint`, `BuildArtifact`, and `VisualCritique`.
  - Redefine `Package(Contract)` as a single clean HTML5 game package:
    - `version: Literal[3] = 3`
    - `kind: Literal["original"] = "original"`
    - `build_id: str`
    - `title: Short`, `premise: Line`, `objective: Line`, `genre: Short`
    - `controls: list[ControlBinding]`
    - `html: Annotated[str, Field(min_length=200, max_length=4_500_000)]`
    - `thumbnail_url: Annotated[str, Field(min_length=24, max_length=500_000)]`
    - `qa_summary: QASummary`
    - `sound: bool = True`, `music_volume: int = Field(default=65, ge=0, le=100)`
  - Add `ReviseRequest(Contract)`: `base_revision: int = Field(ge=1)`, `instructions: Annotated[str, Field(min_length=3, max_length=8000)]`, `request_key: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]`.
- **`backend/app/original_games/` module cleanup:**
  - Delete `assets.py`, `compiler.py`, `racing.py`, `racing_runtime.mjs`, `racing_runtime.d.mts`, `runtime.mjs`, `runtime.d.mts`, `scenarios.py`, `scenario_runtime.mjs`, `scenario_runtime.d.mts`, `validate.mjs`, and `backend/app/studio/skills/original-*`.
  - Add focused modules: `studio_kit.py` (workspace preparation + `runtime-kit.js` / local `vendor/`), `bundler.py` (deterministic inline bundler + CSP/no-CDN validation), and `qa_runner.py` (headless Playwright behavioral verification + thumbnail/contact sheet capture).
- **`backend/app/original_games/storage.py`, `routes.py` & `games.py`:**
  - Raise `storage.complete(...)` max JSON size cap from `1_800_000` to `5_500_000` bytes cleanly to fit bundled 2D/3D self-contained games + thumbnail data URL.
  - Remove legacy `phash <= 5` sprite novelty checks (`distance`, `asset_too_close`, `check_novelty`, `recent_worlds`, `game_novelty` writes) and `is_racing` special cases from `storage.py`.
  - Remove `PUT /api/games/original/drafts/{draft_id}` (`edit_build`) and stale `unsupported`/`unsupported_race` checks. Return a clean `404` if a stored legacy `v2` row fails `Package` validation.
  - Preserve `/api/games/builds*`, `/api/games/original/share`, `/api/games/drafts/{id}`, and `/api/games/published/{id}` seamlessly on the single `Package` schema.
  - Add `POST /api/games/original/drafts/{draft_id}/revise` (status `202`), returning `{"id": build_id}` (matching `/api/games/builds`):
    - Validates draft ownership (`kind == "original"`), parses the target revision (`base_revision == draft["current"]`) as `Package`, and queues an internal server-populated `game_builds` job storing `revision_context = {"draft_id": draft_id, "base_revision": base_revision, "instructions": ...}` inside the initial build checkpoint (never accepted directly from public `POST /api/games/builds`).
    - When a revision build finishes `complete` in `worker.py` / `storage.py`, if `draft_id` matches and `current == base_revision` (failing cleanly on conflict if concurrently modified), automatically inserts `Revision N+1` into `game_draft_versions`, updates `game_drafts.current` & `title`, and links `game_builds.draft = draft_id`.
  - Register `/api/games/original/drafts/*/revise` in `backend/app/admission.py` (`UploadBodyLimit`: `128 * 1024`) and `backend/app/main.py` (`generation` quota check).

### 6. Frontend UI & Player Experience

- **Frontend cleanup & `frontend/lib/original-game.ts`:**
  - Delete `frontend/components/original-game-player.tsx`, `racing-player.tsx`, `scenario-player.tsx`, `frontend/lib/racing-render.ts`, and remove coordinate/lap editing forms from `original-game-studio.tsx`.
  - Simplify `OriginalGame` in `frontend/lib/original-game.ts` to the single standalone HTML5 game contract (`version: 3`, `html`, `thumbnail_url`, `controls`, `qa_summary`, `genre`, `sound`, `music_volume`).
- **`frontend/components/html5-game-player.tsx` & `original-game-studio.tsx`:**
  - Render builds, saved drafts, and shared games in a single responsive 16:9 arcade frame (`Html5GamePlayer`) using `<iframe sandbox="allow-scripts" allow="fullscreen; autoplay" srcDoc={game.html} title={game.title} />`.
  - Interactive control bar: Focus/Play prompt overlay if unfocused (so arrow/space keys play the game instead of scrolling the browser), **Restart**, **Sound Mute/Unmute** (`iframe.contentWindow.postMessage({ type: "STUDIO_MUTE", muted }, "*")` plus UI state), **Fullscreen** (`requestFullscreen()`), Controls guide listing `game.controls`, and QA verification summary (`Playwright + Visual QA verified`).
  - **Prompt-Based `"Edit with AI"` Panel (`Html5RevisionEditor` on saved drafts):**
    - Allows entering improvement instructions (e.g., *"Add a second weapon mode, boost jump responsiveness, and add boss health bar phases"*).
    - Submits `POST /api/games/original/drafts/{id}/revise`, receives `{"id": build_id}`, polls `GET /api/games/builds/{build_id}` inline to stream live `GameBuildTerminal` logs right in `/game/?draft=<id>`, and calls `reload()` automatically on completion to switch seamlessly to the new saved revision (`Revision N`).
- **`frontend/components/glyph-home.tsx`:**
  - Keep brief textarea, source document uploads (`.pdf/.docx/.txt/.md`), Difficulty selector, and update Genre hint options cleanly (`From description`, `Action Platformer`, `Top-Down Shooter`, `Arcade Racer`, `Roguelite / Strategy`, `Physics / Puzzle`, `3D Experience`).
  - Keep `Play demo` (`arcade` platformer) and `/puzzles/` untouched.

### 7. Configuration, Subprocess Reliability & Testing Strategy

- **`backend/app/config.py`:**
  - Add `game_studio_timeout_seconds` (`default=900, ge=60, le=3600`, env `GAME_STUDIO_TIMEOUT_SECONDS`) for full multi-turn agent workspace sessions, plus `game_studio_repair_rounds` (`default=2, ge=0, le=5`, env `GAME_STUDIO_REPAIR_ROUNDS`).
- **Process, Browser & Temp Directory Hygiene (`worker.py`, `antigravity.py`, `qa_runner.py`):**
  - Always clean up `agy` process groups via `os.killpg(..., SIGKILL)`, close Playwright browser contexts inside `finally`, close `LocalAssetServer`, and delete per-build temporary workspaces when `build_package` exits, cancels, or times out.
  - Keep `worker.py` `storage.renew(...)` `1s` lease loop running continuously throughout agent turns and Playwright QA.
  - Note concurrency: `request_lane` (`Semaphore(1)`) continues serializing `agy` CLI executions safely so concurrent workers or Reel Studio jobs do not overload VM RAM/CPU.
- **Test Plan:**
  - **Backend (`pytest -q`):**
    - Schema validation for single HTML5 `Package` (`version: 3`), `GameBlueprint`, `BuildArtifact`, and `VisualCritique`.
    - `bundle_game_html()` tests verifying local relative scripts/styles inline cleanly, outside-workspace traversals fail, and external CDN `http://` URLs are rejected.
    - Real Playwright unit test verifying `qa_runner.verify_game_html()` catches: console errors, uncaught exceptions, network leaks, frozen canvas, and unguarded `localStorage` `SecurityError` inside `sandbox="allow-scripts"`, while passing well-formed canvas games.
    - Worker/route integration tests covering mocked `run_game_studio` + failing-then-passing QA repair loop + draft save + `"Edit with AI"` `revise` endpoint + optimistic concurrency conflict handling.
  - **Frontend (`vitest run`, `npm run typecheck`, `CLOUDFLARE_PAGES=1 npm run build`):**
    - Component tests for `Html5GamePlayer` (`srcDoc` iframe sandbox attributes, fullscreen/restart/mute postMessage), `"Edit with AI"` revision submission, and `GameBuildTerminal` stage labels.
  - **Live End-to-End Integration:**
    - Run live Oracle/local E2E verification with real `agy` + Playwright Chromium building diverse prompts (e.g., 2D action platformer, top-down shooter, 3D WebGL experience) and verifying end-to-end playability through Next UI -> FastAPI -> worker -> iframe.
