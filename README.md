# LINK2REEL

Autonomous research-to-motion-video studio. A topic, description, public URL, document, image set, or mixed brief becomes a sourced 30–40 second vertical video with typed cinematic scenes, studio narration, deterministic HTML motion, and scene-bounded word captions.

## Run

- Frontend: http://localhost:3000
- Backend: http://localhost:8000
- Health: http://localhost:8000/api/health

Requirements: Python 3.12, Node 22+, FFmpeg with `libx264`, `libass`, and `flite`, and Playwright Chromium.

```bash
python3 -m venv .venv
.venv/bin/pip install -e './backend[dev]'
.venv/bin/playwright install chromium
npm --prefix frontend install
```

Start the backend with its physical-memory cap:

```bash
backend/scripts/run_limited.sh
```

The launcher defaults to 3 GiB (`CUTLINE_MEMORY_MAX`) and limits native worker threads. Start the frontend with a 1.5 GiB heap:

```bash
NODE_OPTIONS=--max-old-space-size=1536 npm --prefix frontend run dev -- --hostname 0.0.0.0 --port 3000
```

Sign in to Antigravity CLI under the Linux or WSL user running the backend. Use **Watch portfolio demo** for the offline sample.

## 2026 model stack

- `gemini-4-hydrogen` (`thinking_level=HIGH`) for research planning and synthesis, storyboards, motion HTML, and the six-criterion Vision audit.
- `gemini-nano-banana-2.1` for requested vertical generated artwork and the cover thumbnail. Screenshots, supplied images, and procedural scenes use their directed asset paths instead.
- `gemini-3.8-flash-tts` through `v1beta` for Charon, Fenrir, Puck, and Aoede narration. Transcript text stays verbatim; style travels on `Part.speech_metadata`.

Provider failures have deterministic visual, audio, script, and motion fallbacks. No generated HTML may load external scripts or resources. Fallbacks do not claim external research, exact word-level TTS timestamps, or an AI review that did not occur.

## Production graph

1. **Research:** Playwright captures the public page and supplied evidence. Antigravity can discover supporting URLs when its built-in web search is available.
2. **Storyboard:** Hydrogen XHigh writes the outline, evidence, shot direction, and timing windows for a 60-second reel. Each beat specifies what changes on screen and what proves it.
3. **Assets:** The scene builder composes native CSS 3D, motion graphics, and approved source assets. The cover comes from a captured frame.
4. **Narration and timing:** TTS produces measured scene segments. The timeline retimes scenes around complete narration, pads and concatenates segment audio, and selects music from the requested style. Estimated word captions remain inside their measured scene audio; they are not exact TTS timestamps.
5. **Motion and creative QA:** Deterministic single-file HTML exposes `window.seekTo(t)`. Review frames include the hook pair, every scene midpoint, and the final frame, capped at 12. One audit/revision cycle scores typography/contrast, safe-zone compliance, editorial craft, visual momentum, narrative alignment, and asset relevance.
6. **Browser reel and export:** The dashboard loads the motion HTML, aligned narration, music, and time-coded captions. You can step through frames, change typography and the soundtrack, and save suggestions on individual frames. **Open HTML in new tab** opens the saved design in a standalone player. **Download video** queues a 1080×1920, 30fps MP4 and reuses a finished export with the same design.

## HTML reel editor

The filmstrip shows frames from the motion composition and a narration waveform. Drag the playhead or step one frame at a time. Select a clip to trim, split, move, or delete it. Caption corrections, soundtrack settings, and clip order are saved with the reel. Undo and redo are available within the open editing session.

Automatic scores vary by reel and respond to its scene timing. Use **Try another score**, then play the reel to audition it. The dashboard, standalone player, and MP4 use the same audio mix. **Download video** renders the saved revision on demand.

**Build log** shows the active Antigravity stage, accepted responses, narration activity, and FFmpeg progress. Failed jobs expose **Resume generation** and reuse compatible checkpoints.

## Antigravity CLI

Install and sign in to Antigravity CLI under the same Linux or WSL user that runs FastAPI. Check that `agy models` includes `gemini-4-hydrogen-xhigh`. The backend finds `agy` on `PATH` or in `~/.local/bin`. Set `ANTIGRAVITY_CLI_PATH` to use a different installation. Piper, Chromium, and FFmpeg handle media locally. Install the Piper voice with `python -m piper.download_voices --data-dir data/localvoices en_US-lessac-high` from the backend directory, or use the `localvoices` subdirectory of your configured data directory.

When a reel starts, Antigravity refines the brief using the description and supporting attachments. For web research, the application supplies Antigravity with the description separately and runs the resulting public-topic queries through the configured web search. Extractable PDF, DOCX, TXT, and Markdown are supported. Expand **Enhanced brief** in the completed project to review the direction used for the storyboard.

Strict directed reels verify the wording of narration and visible claims against the cited passages before rendering. The original claim review is available in the project. Operators can set `STUDIO_CLAIM_REVIEW=observe` in staging to continue with **Claim verification pending** when factual review needs work.

| Pipeline step | Skill |
| --- | --- |
| Improve the submitted brief | [reel-brief](backend/app/studio/skills/reel-brief/SKILL.md) |
| Plan public evidence searches | [reel-research](backend/app/studio/skills/reel-research/SKILL.md) |
| Write and source the story | [reel-story](backend/app/studio/skills/reel-story/SKILL.md) |
| Check exact narration and graphic claims | [reel-fact-check](backend/app/studio/skills/reel-fact-check/SKILL.md) |
| Direct and repair motion | [reel-motion](backend/app/studio/skills/reel-motion/SKILL.md) |
| Direct voice and score | [reel-voice-score](backend/app/studio/skills/reel-voice-score/SKILL.md) |
| Verify actual frames | [reel-review](backend/app/studio/skills/reel-review/SKILL.md) |

The backend supplies the matching `SKILL.md` instructions to each Antigravity CLI request. Text stages use stream JSON. Image-based review uses isolated ACP sessions with Hydrogen XHigh. For manual Antigravity sessions, copy an individual skill folder to your workspace's `.agents/skills/` directory. [Antigravity skills](https://antigravity.google/docs/skills) · [ACP](https://antigravity.google/docs/cli/acp/)

The [Oracle and Cloudflare Pages setup](deploy/oracle/README.md) includes the systemd service, Pages build settings, private proxy credentials, and deployment checks.

## Studio API

Antigravity Hydrogen XHigh is the AI integration. The [provider archive](archive/non-antigravity-integrations/ARCHIVE.md) records the retired integrations and the revision they came from.

- `POST /api/studio/projects/inputs` — multipart `source`, `style`, `voice`, `quality_mode`, and optional `files`
- `POST /api/studio/projects` — legacy JSON `{url, style, voice, quality_mode}`
- `POST /api/studio/projects/sample` — instant offline demo
- `GET /api/studio/projects/{id}` — project and output snapshot
- `GET /api/studio/projects/{id}/events` — buffered SSE with replay and `Last-Event-ID`
- `GET /api/studio/projects/{id}/terminal` — editor-only execution log with SSE replay
- `GET /api/studio/projects/{id}/edit` — saved design, captions, and frame suggestions
- `POST /api/studio/projects/{id}/exports` — request an MP4 for the chosen font and soundtrack
- `GET /api/studio/projects/{id}/download` — ZIP for legacy pre-rendered projects
- `/media/{id}/...` — captures, generated art, audio, audit contact sheet, and final video

Legacy CUTLINE routes under `/api/projects` remain available for backward compatibility. LINK2REEL uses only `/api/studio`.

## Offline sample

```bash
cd backend
../.venv/bin/python scripts/prebake_link2reel.py
```

This renders a 32-second, third-person portfolio reel from `https://daniyal.pro` and sanitized professional CV evidence. It caches scene assets, cover, aligned narration, captions, citations, a storyboard-derived contact sheet, and the MP4 in `backend/assets/link2reel/sample-output`. Without a configured review provider, its metadata says `Unreviewed draft`; that label is not an AI audit pass. Rebuild after changing the portfolio evidence, scene direction, motion templates, timeline, or caption renderer.

## Verification

```bash
cd backend
../.venv/bin/python -m pytest -q
../.venv/bin/python -c "from app.studio.renderer import SAMPLE_OUTPUT, verify_studio_video; print(verify_studio_video(SAMPLE_OUTPUT / 'trailer.mp4'))"

cd ../frontend
npm test
npm run typecheck
npm run build
node tests/studio-e2e.mjs
CUTLINE_EDITOR_TEST_PROJECT=PROJECT_ID node tests/editor-scrub-bench.mjs
```

The browser suite requires this checkout's backend on port 8000 and frontend on port 3000. The optional live smoke checks Hydrogen XHigh, the 1,800-frame HTML composition, and strict claim and visual review when strict mode is selected. Set `STUDIO_TEST_URL` for a source page or `STUDIO_TEST_TOPIC` for a multipart text brief. For a fictional or private brief, set `STUDIO_TEST_SEARCH_PUBLIC=0`.

```bash
cd backend
STUDIO_LIVE=1 ../.venv/bin/python scripts/e2e_studio_live.py
STUDIO_LIVE=1 STUDIO_TEST_TOPIC="A short cinematic documentary about ocean cleanup robots." ../.venv/bin/python scripts/e2e_studio_live.py
```

Results and unrun live checks are recorded in `docs/superpowers/verification.md`. Design direction and final polish are in `design-system/cutline/MASTER.md` and `docs/superpowers/unslop-audit.md`.

The development server has no authentication. Do not expose it publicly without access controls, URL egress restrictions, and upload isolation.
