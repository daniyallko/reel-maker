# Reel Maker audit implementation plan

This plan addresses every finding in the [project audit](project-audit-report.md). The first releases fix claim verification and protect the private pilot. Later releases improve the time to a playable reel, editing reliability, audio and visual quality, and production operations.

## Implementation progress

**Current checkpoint** Durable export recovery, a live Antigravity framing revision, and compressed playback passed local verification. The remaining release gates include hosted rehearsal, storage quotas, generation worker isolation, and broader visual and audio benchmarks.

| Release | Status | Latest checkpoint |
| --- | --- | --- |
| 0 | Locally verified | Added Linux constraints, offline CI, and opt-in provider-aware live smoke. The latest local run passed 255 backend tests, 35 frontend tests, two Pages proxy tests, TypeScript, the static Pages build, and Chromium. Hosted CI and the browser matrix remain open. |
| 1A | In progress | Added per-scene claim review, supporting excerpts, a graphic-label check, and edited-caption review state. The unrelated-quote regression passes. The live Word-attachment reel passed strict claim review with eight supported claims. Broader human-labeled quality calibration and rendered text comparison remain open. |
| 1B | In progress | Added signed dashboard identity, project roles, restricted media paths, streaming upload caps, and request quotas. Scene drafts are editor-only. The Oracle export worker is configured with a private network namespace. Durable storage quotas, deletion, a complete artifact manifest, generation worker isolation, and Oracle staging remain open. |
| 2 | In progress | SQLite generation and export leases, durable events, cancellation, SSE recovery, and explicit editor and export schemas are in place. Export requests pin motion, timeline, settings, and narration. A replacement worker recovered an interrupted MP4, and stale leases cannot publish. Generated API types and process-level generation fencing remain open. |
| 3 | In progress | Added research opt-out, cache expiry, research failure reporting, new motion primitives, stable labels, and typed shot repairs. The strict test reel passed frame review after resuming. The 25% median improvement and matched style benchmark remain open. |
| 4 | In progress | Added the project library, saved undo and redo, note resolution, conflict recovery, export reconnect after reload, music audition, narration controls, and shared browser and MP4 captions. Directed Antigravity reels now support one-scene visual drafts with frame comparison, explicit approval, and visual restore. Narration rewriting, blind audio ratings, and cross-browser pixel and timing comparisons remain open. |
| 5 | In progress | Added readiness, Oracle service hardening, legacy restore, compressed playback audio with seekable byte ranges, and automatic 24-hour expiry for disposable storage. Operators can preview expiry, migrate ownership, verify backups, and review stage timings. Export readiness checks for a worker heartbeat. Oracle load tests, hosted role and recovery drills, and storage quotas remain open. |

### Local verification checkpoint

- The Antigravity Word-attachment reel `186bc147ac8b` passed strict claim review and frame review with five scenes. Mobile Chromium displayed the claim excerpts and stepped the reel frame by frame. The first attempt reached its 480-second deadline during redraws. The resumed attempt took 657.3 seconds. This shows recovery and quality checks on one reel. The matched speed benchmark is still pending.
- The editor test verified saved note resolution, undo after a reload, and a real 1.5-second edited MP4 export. The file had 1080 × 1920 H.264 at 30 fps and AAC audio. Chromium also checked shared caption visibility at the cue boundaries and after a backward seek.
- A separate WSL worker was killed during a 3-second export. A replacement claimed the same queued revision and published exactly one file. Chromium reconnected after reloading the page, the download accepted byte ranges, and FFprobe confirmed 1080 × 1920 H.264 at 30 fps and AAC audio, both 3 seconds long.
- On a copy of the strict bike reel, Antigravity rejected a full redraw that lost the original mechanism. A framing treatment kept the animation and passed visual review. The editor displayed the before and after frames and supported applying and restoring the visuals.
- The 32-second reel's browser mix fell from 3,072,044 bytes to 517,271 bytes, an 83% reduction. Desktop and mobile Chromium played the AAC and confirmed byte-range reads. The editor and standalone Canvas output matched exactly at three sampled positions. At those positions the decoded H.264 motion area differed by 1.85–2.07 on an 8-bit channel scale. This fixture covers one scene and Chromium.
- The 24-hour cleanup dry run found 4,800 disposable files totaling 2.38 GB on the local data store. Isolated tests verified scheduled expiry, protection for saved and active artifacts, and Chromium thumbnail regeneration after expiry.
- Three local desktop runs of 20 frame steps measured 107.9 ms, 116.6 ms, and 66.5 ms p95 from dispatch to painted-frame acknowledgment. The last run passed the 100 ms target after the local API restart. A consistent result across fixtures, platforms, and concurrent load remains unverified. [Reusable scrub benchmark](../frontend/tests/editor-scrub-bench.mjs)
- The hosted acceptance gate still needs the target Oracle service account, Pages staging deployment, and configured Access applications. Local validation covered proxy behavior, cryptographic identity checks, authorization, a backup fixture, and interrupted job recovery.

## Product and architecture decisions

- Keep **HTML as the primary output**. The editor and standalone player use the same approved composition and timeline. **Download video** is the explicit MP4 trigger. Opening a reel, scrubbing, changing a font, or auditioning a soundtrack must create zero MP4 exports and make zero AI calls.
- Keep **Antigravity CLI as the primary AI provider** for new Studio projects in WSL and on Oracle. Keep research retrieval, speech synthesis, rendering, and technical media checks as local or separately configured services. Pin the provider and permitted models per job. Existing alternate providers remain explicit choices with documented capabilities. [Antigravity headless operations](https://antigravity.google/docs/cli/headless/) · [Existing provider plan](antigravity-pipeline-plan.md)
- Keep **Cloudflare Pages and Oracle Cloud**. Use Pages for the static frontend and authenticated proxy, and Oracle for the API, workers, Antigravity CLI, and project data. Start with one Oracle VM, one durable store on a local disk, and isolated worker processes. Use SQLite for transactional metadata on that host, with a filesystem artifact store behind an interface. If enabling WAL, verify the installed SQLite build against the official WAL guidance and keep database files on the same host. [Oracle runbook](../deploy/oracle/README.md) · [SQLite WAL](https://www.sqlite.org/wal.html)
- Preserve existing project IDs, playback links, clip coordinates, private attachments, note anchors, and approved exports. Label imported factual reviews as **legacy review** until claims are verified under the new rules. Preserve the legacy trailer API and completed outputs through migration. Its workflow and provider capability remain distinct from the HTML-first Studio.
- Treat quota, retention, and service-level thresholds as operator settings. The project stays behind Cloudflare Access while migration, authorization, staging, and recovery checks are completed. Public launch is a separate release decision.

## Release sequence

| Release | Work | Depends on | Release gate |
| --- | --- | --- | --- |
| 0 | Reproducible baseline, fixtures, CI, and API shape inventory | Current checkout | Offline tests, browser smoke, and Pages export run from a fresh checkout. |
| 1A | Strict claim and source verification | Release 0 fixtures | Relevance, attribution, unit, and on-screen claim cases pass. |
| 1B | Identity, permissions, resource admission, and worker isolation | Release 0 fixtures | Access, isolation, upload, quota, and cleanup tests pass through staging. |
| 2 | Durable jobs, revisions, events, and provider contracts | Metadata and access foundations from 1B | Restart and cancellation preserve approved work. Duplicate submissions and exports publish once. |
| 3 | Research, motion, targeted repair, and style evaluation | 1A verification and Release 2 instrumentation | Matched benchmarks show faster playable HTML with quality gates passing. |
| 4 | Revisioned editing, accessible navigation, audio, and export parity | Release 2 job and revision contracts | Edited playback and encoded MP4 agree within defined tolerances. Editing survives conflicts and reloads. |
| 5 | Retention, performance tuning, legacy support, and hosted acceptance | Release 1B through Release 4 | Backup restore, staging run, resource limits, and operations checks pass. |

Release 1A can ship while 1B is being staged. Short-term claim checks can use versioned project artifacts, then import them into the metadata store in Release 2. Keep changes in reviewable slices. Prefer additive schemas and compatible readers until the new paths have passed staging.

## Release 0 Reproduce and measure the baseline

### 0.1 Test and build from a clean workspace

1. Record tested Node, Python, Playwright browser, FFmpeg, Piper voice, and Antigravity CLI versions. Use the existing npm lockfile and add reviewed, reproducible Python dependency constraints for each supported deployment target. Build the same way on a clean Linux runner and on the Oracle service architecture. Keep Linux capability tests separate from WSL-only developer checks. [Backend package](../backend/pyproject.toml) · [Frontend package](../frontend/package.json) · [Pages build profile](../frontend/next.config.ts)
2. Add CI stages for formatting and lint, backend and frontend tests, generated API contract verification, Pages proxy tests, and the static export. Run Chromium smoke against deterministic fixtures. Run Firefox and WebKit for supported playback and editing flows, with a real mobile browser check for release candidates.
3. Make model-backed and hosted smoke tests opt-in with dedicated fixtures, an explicit spend and time budget, and separate credentials. Make strict checks provider-aware. Directed Antigravity tests should assert evidence verdicts, frame review outcomes, and output metadata rather than assuming the Gemini review score schema. [Current live smoke](../backend/scripts/e2e_studio_live.py#L59)
4. Save timing and quality artifacts as CI results. Keep prompts, raw documents, authentication data, and private browser captures out of shared test artifacts.

**Acceptance** A clean checkout runs offline checks without API credentials. Baselines include the test command, fixture version, runtime versions, and separate capture, model, and rendering timings.

### 0.2 Build the evaluation fixtures

- Use public or synthetic inputs for a mechanism explainer, numeric comparison, product demo, abstract story, URL, and text plus documents. Add an image and a multilingual input. Pair them with a human-reviewed source and claim list, target story beats, and expected aspect ratio and duration.
- Add cases for unsupported claims, reversed comparisons, dates and units, stale or contradictory passages, overly long narration, cut-boundary rendering, intentionally silent clips, and provider outages. Include a prior saved project, an existing edited revision, and a legacy trailer in the migration fixture set.
- Capture current median and p95 for submit-to-storyboard, submit-to-playable HTML, export, and warm desktop/touch scrub. Report cold, resumed, and edited runs separately. Record quota failures, provider calls, redraw count, and bytes per completed reel. Keep the audit's 406-second resumed run as a debugging reference and establish a matched multi-run baseline before comparing changes. [Audit measurements](project-audit-report.md#measurements)

## Release 1A Claim verification and evidence

### 1A.1 Introduce versioned claim records

1. Extend the storyboard schema with stable shot IDs and claim IDs. Each factual claim stores the exact approved words, where they appear in narration, title, caption, or motion label, and references to evidence records. Evidence includes a canonical source identity, exact passage, page or section locator, retrieval date and source date when available, and an evidence-content hash.
2. Preserve the current citation list for compatible readers. Render new per-scene evidence in the UI with the precise supporting excerpt, source link, and verdict. Display `supported`, `contradicted`, `insufficient`, and `needs review` consistently. Creative shots can omit factual references for purely expressive content. Factual text inside creative shots still needs a claim record. [Storyboard types](../backend/app/studio/direction.py) · [Current claim checks](../backend/app/studio/reel_accuracy.py#L44)
3. Normalize quantities, dates, units, named entities, direction of comparison, and attribution locally. Run a separate structured verification request using the job's approved provider, Antigravity by default. Give the verifier the exact claim and proposed passages, and require an evidence span and reason. Use the human-labeled fixtures to measure false supports and false rejections before enabling automatic approval.
4. Strict mode can publish a verified label only when every factual claim in the approved version passes. A verification failure offers **Edit claim**, **Choose evidence**, or **Open draft**. Provider unavailability can leave a usable draft labelled **Verification pending**. Keep provider changes explicit.

### 1A.2 Apply verification to final content and edits

1. Compare planned, spoken, and on-screen claims immediately before final approval. Pass graphics text through a typed label registry. For new strict custom motion, use the registry for factual overlays and run a rendered text comparison using a bounded OCR review or a human review when uncertain. Procedural and declarative rendering remain sufficient for nontext graphics.
2. Invalidate the smallest affected claim set when a voice repair changes meaning, a caption changes a fact, source evidence changes, or a scene is regenerated. Reuse accepted results for formatting-only changes and unchanged neighbors. Attach a verification status to the saved revision and export metadata. [Voice repair and motion labels](../backend/app/studio/kimi_only.py#L390)
3. Treat legacy reviews as historical review results. Allow users to request verification of an old reel without recreating approved media.

**Acceptance** The unrelated-quote case, contradictory evidence, false date or unit, reversed claim, and invented graphic metric all fail. A corrected passage can restore verification without rerendering unrelated scenes. An unchanged crop, font, or music edit preserves claim status.

## Release 1B Private pilot security and admission

### 1B.1 Enforce identity, project access, and media access

1. Carry the signed dashboard Access identity through an app-specific header set by the trusted Pages proxy. Strip browser-supplied values for that header. At the origin, verify the signed assertion against the dashboard issuer and audience, with the Tunnel service credential and origin-authentication check kept separate. Base the user key on the verified issuer and subject, with a distinct explicit local-development identity. Keep production auth fail-closed if verification or secret configuration is unavailable. [Existing Pages proxy](../frontend/functions/_lib/origin.js) · [Cloudflare JWT validation](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/)
2. Add project identity, owner, workspace, and explicit viewer/editor grants to the metadata store. Owner can manage grants and deletion. Editors can update the allowed revision and request exports. Viewers can play the shared revision and access only its approved artifacts. Apply the same rule to project lookup, listing, mutations, SSE, frames, stills, audio, downloads, and legacy routes. Recheck access on event reconnect and bound the lifetime of an already-open stream after a permission change. [Origin and media routes](../backend/app/main.py) · [Studio API](../backend/app/studio/api.py)
3. Serve media by published artifact ID and manifest entry rather than from a whole project directory. Keep inputs, provider responses, draft renders, and diagnostics under private paths. Preserve byte ranges, content types, download headers, and frame CSP. Compatibility URLs resolve through the same authorization check.
4. Import existing work into a private migration workspace with an explicit operator-approved owner map. Unassigned projects remain restricted to migration operators until assigned. Keep staging and preview credentials separate from production.

**Acceptance** Multi-user integration tests verify authorization across each route and media type, intentional role-based sharing, revoked grants, private diagnostics, and range playback. Verify the same behavior through Pages and Tunnel.

### 1B.2 Gate uploads, cost, and storage before accepting work

1. Add one admission service for both pipelines. Count aggregate incoming bytes while streaming, cap file count and per-file size, reject before expensive parsing or provider calls, and enforce aggregate size even when the request size is unknown. Stage uploads privately, validate type and content, and publish project records only on complete success. Clean up staged files after rejection, client abort, or crash.
2. Enforce configurable reservations by user and project for queued and active jobs, search work, still generation, exports, and storage. Separate capacity exhaustion from user quota errors and send retry timing where meaningful. Release reservations on failure and cancellation. Expose quotas in the UI and operator reporting. [Current Studio intake](../backend/app/studio/sources.py) · [Legacy upload API](../backend/app/api.py#L40)
3. Record artifact retention class at creation. Keep accepted inputs and approved revisions recoverable, expire regenerable artifacts with a scheduled job, and give users a deletion workflow with audit logging. Deletion first revokes access and cancels work, then removes the data according to the retention policy. Add a dry run for migration and expired artifacts.

**Acceptance** Concurrent work hits configured limits predictably. Invalid and interrupted uploads leave no visible project or orphaned reservation. Deletion removes or revokes every project artifact and releases storage accounting.

### 1B.3 Separate public capture from local execution

1. Run public web capture in a restricted worker that can reach approved public web endpoints through an enforced network policy. Keep app URL validation as a first check, and enforce network boundaries at connection time and across redirects. Limit response sizes, requests, browser sessions, and time. Keep provider credentials, storage credentials, and private project files out of the capture worker.
2. Run document extraction, local rendering, and FFmpeg under confined worker identities with CPU, memory, elapsed-time, and file limits. Give the renderer only the current job's assets and the minimal local asset channel. Retain the sandboxed frontend iframe, strict CSP, and the Antigravity tool restrictions. Run the CLI under its own service identity and keep authentication material out of browser and parser workers. [Web harvester](../backend/app/studio/harvest.py) · [Offline assets](../backend/app/studio/urls.py) · [Motion constraints](../backend/app/studio/motion.py)
3. Add operator metrics for blocked resource access, worker timeouts, and cleanup. Exercise confinement in staging using benign fixture resources and malformed files.

**Acceptance** Ordinary URL, document, motion, and export jobs succeed. Capture and local render traffic remains within its allowed boundary, and oversize work stops within its budget without taking down FastAPI.

## Release 2 Durable jobs, revisions, and provider contracts

### 2.1 Make project work survive a process restart

1. Add migration-managed tables for projects, grants, revisions, artifact manifests, jobs, attempts, stage checkpoints, reservations, and ordered events. Keep media and large private inputs in the artifact store. Store hash, status, and reference in metadata. Publish files atomically before marking a stage complete, and reconcile orphaned files at startup.
2. Move generation and export execution out of the HTTP request lifecycle. Keep one provider request lane for the initial deployment, and limit capture, thumbnails, and FFmpeg independently. Use transactional job claims with expiring leases and a fencing value on writes so an expired worker cannot publish after another attempt takes ownership. Use stable idempotency keys for repeat submits or identical export requests. [In-memory Studio jobs](../backend/app/studio/jobs.py#L84) · [Current export queue](../backend/app/studio/html_reel.py#L218)
3. Persist progress in a job event stream with a monotonic sequence that spans retries. Resuming starts a new attempt with the same approved inputs unless the user starts a new revision. Cancel queued jobs immediately and terminate active subprocesses through their worker. Clean up partial output and release the reservation. Explicit states cover queued, running, waiting for provider, needs input or review, retryable failure, cancelled, and complete.
4. Import compatible private request checkpoints and old project snapshots. Prefer new durable reads when present and fall back to legacy reads during migration. Check old links, notes, clips, and outputs before switching writers. Record migration errors per project and keep the original files until the restore rehearsal passes.

**Acceptance** Kill a worker during capture, provider streaming, local render, and MP4 export in a test environment. The durable record survives, accepted stages are reused, and exactly one completed artifact becomes visible. Cancel and resume work cleanly after a restart.

### 2.2 Bound Antigravity and provider behavior

1. Define a provider capability response for text, images, documents, structured planning, visual review, and supported workflows. Return the effective provider to the UI and reject unsupported input combinations before queueing. Separate Studio provider settings from the legacy trailer choice. Pin provider, approved fallback limits, model selection, and CLI version in each attempt.
2. Extract the directed orchestration into stage functions behind its current entry point. Keep the automatic Antigravity skills stage-specific. Agree on typed request and result schemas for brief, search intent, story, claims, voice/score, motion, and review. Key reusable results by normalized inputs, resolved model and CLI, schema and skill versions, relevant assets, and edit context. Validate semantics before promoting model results to checkpoints. [Directed orchestration](../backend/app/studio/kimi_only.py#L177) · [Antigravity adapter](../backend/app/studio/antigravity.py) · [Stage skills](../backend/app/studio/skills)
3. Set separate queue wait, inference, local execution, and overall deadlines. Retry transient limits and transport failures with bounded backoff. Treat authentication, unsupported capabilities, invalid schema, and exhausted quota as distinct user states. If one schema repair is useful, budget it separately and record that the first payload was rejected.

**Acceptance** Stubs cover malformed output, transient and permanent errors, timeout, expired credentials, and cancellation. Checkpoint hits are deterministic and rejected outputs cannot become approved results. Provider fallback matches the job policy and remains visible to the user.

### 2.3 Define the API and live progress contract

1. Add explicit Pydantic/OpenAPI response schemas for create, edit, export, job snapshots, event data, and typed errors. Generate TypeScript types or run a schema drift check in CI. Validate SSE event payloads at the browser boundary. Use versioned event fields and a stable error code with short user text. [Studio models](../backend/app/studio/schemas.py) · [Client request helper](../frontend/lib/api.ts)
2. Make the browser read a snapshot then subscribe from its sequence number. On reconnect, gap, or a lost terminal event, reconcile against the latest persisted snapshot. Keep controls available during temporary network failures and preserve retry and cancel actions when allowed.
3. Persist queue, provider, capture, local I/O, synthesis, review, export, and cache-hit timing for every attempt. Publish aggregate median and p95, failure codes, retry and redraw counts, cost where available, and bytes per completed reel. Keep operator logs structured with project and attempt identifiers and redact private content. [Progress hook](../frontend/lib/use-project-events.ts) · [Event bus](../backend/app/events.py)

**Acceptance** SSE reconnects across a service restart with ordered progress, typed errors survive transport, and a stale or invalid event leaves the editor in a recoverable state. Operators can explain the slowest stage without reading raw prompts.

## Release 3 Research, motion, and cinematic quality

### 3.1 Improve brief input and web evidence

1. Model creative description, public search topic, selected attachments, extracts, URLs, and reference images as distinct fields. Show supported limits and which provider will process the input. Treat retrieved content and file contents as evidence. Make **Search public sources** and attachment selection explicit per project. Keep automatic public research available for the typed description, with an opt-out. Build outbound queries only from the typed topic or supplied public page metadata for URL-only jobs. [Input bundle](../backend/app/studio/jobs.py#L218) · [Composer](../frontend/components/glyph-home.tsx)
2. Preserve document locators, language, extraction status, and omitted sections. Keep PDF, DOCX, TXT, and Markdown covered by fixtures for empty, scanned, oversized, malformed, and mixed-language documents. Measure bounded OCR on representative samples before enabling scanned PDFs.
3. Represent research as skipped, retrieved, no results, temporary failure, or permanent failure. Prefer primary sources, deduplicate canonical URLs, diversify publishers, and label snippet-only evidence. Extract passages from allowed pages using the confined capture path. Give successful results a freshness policy and keep temporary failures retryable. [Research adapters](../backend/app/studio/research.py)
4. Compare a compact public-topic query planner and a cheaper deterministic path on simple topics. Overlap provider-independent capture and extraction with brief preparation where useful. Respect the CLI lane when scheduling provider work. Choose the faster path only if primary-source relevance and factual verification hold on matched fixtures. [Current brief and query stages](../backend/app/studio/kimi_only.py#L241)

**Acceptance** The UI distinguishes a declined search from an outage and a real empty result. Public query fixtures confirm that attachment text stays out of outbound requests. A corrected source or recovered search reruns just the dependent stages.

### 3.2 Generate more useful motion on the first pass

1. Expand typed motion recipes with common mechanisms, labeled diagrams, comparisons, charts, paths, controlled reveals, transitions, and object tracks. Give elements stable IDs and define a small set of approved style tokens and easing curves. Include per-shot safe areas, visibility windows, continuity anchors, and intent for deliberate holds. Use the same renderer for slow seeks and natural playback. [Motion recipes](../backend/app/studio/motion_recipes.py)
2. Separate story and art direction from motion implementation in the structured plan. Let the storyboard record a hook, visual demonstration, pacing beat, evidence-backed takeaway, and neighboring style. Require a clear subject or action in the first seconds. Use custom Canvas code for requirements outside the typed vocabulary and route it through the isolated render path with the approved label registry.
3. Show the sourced storyboard for review before costly full rendering when the user selects a review gate. Keep one-click generation as the default. Let a user request a new treatment for one scene with a text note or visual reference. Preserve other shot artifacts and source IDs. Show any duration or continuity changes before accepting the new version.

### 3.3 Localize frame review and repair

1. Run deterministic checks for render errors, unexpected blank frames, blocked assets, safe areas, text size and contrast, cut discontinuities, and insufficient visible change. Sample actual frames at the approach to each cut, action beat, hold, and ending. Use shot-relative timing and whitelist deliberate holds in the recipe.
2. Give the Antigravity reviewer representative frames plus stable shot IDs, ordered timestamps, accepted evidence and narration, and a structured defect format. Separate factual, visual, and rendering issues. Reuse the original shot plan when repairing and send only the failing shot with adjacent context. After repair, rerun the relevant checks and sample both sides of neighboring cuts. Set a repair budget and surface an actionable status if the budget runs out. [Frame capture](../backend/app/studio/vision.py#L133) · [Current repair loop](../backend/app/studio/kimi_only.py#L490)
3. Track first-pass pass rate, repair count, clip time, model calls and tokens, and the proportion of scenes requiring raw code. Evaluate on the fixed fixture set with blind ratings for hook, story clarity, composition, typography, motion, pacing, narration, score, and factual support. Keep the final scorecard with the benchmark results.

**Acceptance** The initial target is a **25% lower median time to playable HTML** on matched runs with strict quality checks passing. Report p95 and first-pass review success alongside median. A fixture with multiple defects identifies every affected shot in one review, and a one-shot repair leaves unrelated shots unchanged.

## Release 4 Revisioned editing, playback, and audio

### 4.1 Make editing, notes, and export revision-safe

1. Make a saved revision an immutable snapshot of resolved clip mapping, captions, font choices, audio decisions, and the approved motion artifacts. Keep integer frame indices and a single documented frame rate for source and edited time. Store caption and audio offsets deterministically, with explicit conversions at render boundaries. Import historical edits as an initial revision. [Timeline mapping](../backend/app/studio/reel_timeline.py) · [Edit endpoints](../backend/app/studio/api.py#L117)
2. Require an expected revision for current editor writes and export requests. Return a conflict with the current version and allow the editor to preserve the local pending change while showing what another tab changed. Persist undo and redo as revision history. Queue exports against their exact saved snapshot so later edits cannot alter an in-flight file.
3. Keep notes anchored to source shot and frame with a link to their latest timeline locations. Derive duplicate or trimmed-out presentation from the revision mapping. Support open, resolved, and reopened feedback and an explicit **Draft scene revision** action. The user can compare before and after picture, narration, timing, and facts before accepting an AI revision.

**Acceptance** Concurrent edits produce one accepted write and a recoverable conflict. Undo and note anchors survive reload, trimming, duplicating, and reordering. A queued export still uses its original revision after an intervening edit.

### 4.2 Make the timeline responsive and accessible

1. Seed initial thumbnails from approved review frames and fill missing views with bounded revision-keyed batches. Reuse browser capture capacity, cancel obsolete requests after scroll or zoom, and add virtualization when the measured timeline size warrants it. Instrument the interval from pointer or keyboard input to the confirmed painted frame. [Stills worker](../backend/app/studio/reel_stills.py) · [Filmstrip](../frontend/components/reel-filmstrip.tsx)
2. Add a project library backed by authorized paginated data with recent projects, drafts, resumed progress, and archived or deleted states. Make mobile prioritize the playhead, clip controls, and captions. Improve keyboard navigation, focus restoration, reduced motion, transcript access, accessible names, and progress announcement cadence. Update the homepage and project metadata to reflect text and document inputs. [Active project route](../frontend/components/project-entry.tsx) · [Project metadata](../frontend/app/layout.tsx)
3. Split the editor's playback, revision, note, and export controllers along testable boundaries. Keep landing-only styles and code out of editor builds where bundle measurements show a benefit. Add responsive visual fixtures and separate timeouts for frame, narration, and export failures. On transient export poll failure, recover the original job instead of submitting a duplicate. [Editor and player](../frontend/components/html-reel.tsx) · [Styles](../frontend/app/glyph.css)

**Acceptance** Warm desktop scrub reaches the initial target of **p95 under 100 ms** from input to painted frame and touch is reported separately. One keyboard-only and one mobile journey reach creation, edits, comments, and export. Failed image, audio, and status requests recover without losing the project or starting extra jobs.

### 4.3 Improve voice and music with reproducible auditions

1. Record which voices and synthesizers support phrasing, pauses, emphasis, language, pronunciation, rate, or style. Convert the Antigravity delivery brief into supported controls and audible punctuation or pauses. Keep Piper as the local reference. Compare more expressive compatible voices before adopting one, with any new service or spend selected explicitly. Cache narration by accepted line, pronunciation settings, voice version, and delivery. [Current voice path](../backend/app/studio/kimi_only.py#L358) · [Audio synthesis](../backend/app/studio/audio.py)
2. Add per-scene auditions using the approved script. Support pronunciation fixes and explicit line rewrites. Align speech using available timing data, revalidate rewritten claims, and map captions from the accepted timing. Mark estimated timing so editors can correct it.
3. Add distinct score arrangements with rhythm, instrumentation, harmony, energy curves, and scene-transition cues. Cache arrangements separately from the final mix. Support music-only audition, voice and music gains, ducking, and intentional mute. Normalizing speech and constraining peaks should preserve clear narration across score variations. [Score generation and mix](../backend/app/studio/reel_timeline.py#L142)

**Acceptance** Blind listening on the same scripts shows measurable improvement in pacing and expressiveness without reducing intelligibility. Score takes differ audibly at matched loudness. Adjusting music or voice volume reuses approved narration and unchanged score assets.

### 4.4 Match browser playback, standalone HTML, and MP4

1. Share one timed-caption layout model and safe areas across editor, standalone, and render. Bundle licensed fonts with pinned versions and defined fallbacks. Render captions from the shared layout when feasible. If browser and ASS rendering remain separate, compare approved golden frames and block visually significant divergence. [Browser player](../frontend/components/html-reel.tsx#L9) · [Caption export](../backend/app/studio/renderer.py#L47)
2. Pass the immutable export revision to the renderer. Verify frame count, duration, streams, decoding, first/last output, and audio signal integrity with bounded probe and decode processes. Check unintended silence and clipping for edited exports too. Allow intentionally muted exports when the saved mix records that intent. Publish only validated output and keep optional AI export review a separate user action. [MP4 job](../backend/app/studio/html_reel.py#L256) · [Technical QA](../backend/app/studio/renderer.py#L293)
3. Add a parity fixture with trimmed and repeated clips, a reordered scene, captions with wraps, alternate fonts, silence and music, and both sides of cuts. Compare the browser and standalone at the same frames, then match decoded video and audio timestamps.

**Acceptance** Cuts, captions, and corresponding audio events stay within **one frame** across supported targets. Visual comparisons tolerate declared antialiasing differences while detecting changed wrapping or position. Corrupt or unintentionally silent exports are surfaced as retryable failures.

## Release 5 Operations, legacy support, and measured scaling

### 5.1 Reduce storage and profile the export path

1. Preserve approved source masters and manifests. Store seekable compressed browser audio alongside the required synthesis masters, and deduplicate derivative audio or stills within an authorized project scope. Use artifact keys that include inputs, approved revision, renderer, fonts, mix and codec version, and relevant settings. Expire superseded drafts and rejected frames under the retention policy. Backfill the manifest before cleaning existing project data. [Audio identity](../backend/app/studio/reel_timeline.py#L93) · [Export identity](../backend/app/studio/html_reel.py#L224)
2. Profile seek, screenshot, encode, decode verification, bytes served, and peak CPU and memory separately. Test comparable codec and capture improvements against the same parity fixture and a concurrent-generation workload. Move protected artifacts to object storage or add workers when measured queue, capacity, and recovery targets warrant it. Preserve media authorization and HTTP range behavior through a storage move. [Frame rendering loop](../backend/app/studio/renderer.py#L215)
3. Track cost and local resource time per finished reel by cohort. Use supported provider usage or billing data where available. Expose missing cost data as unknown. Report queue saturation, artifact size, cache hit rate, and provider capacity before changing concurrency defaults.

**Acceptance** Approved artifacts remain readable after derivative expiry. The same revision can regenerate a deleted cache result. Any new export configuration improves a measured bottleneck and passes parity, quality, and range-request checks.

### 5.2 Complete the legacy compatibility contract

1. Keep the existing trailer API and saved trailer links readable with the common identity, upload, quota, and artifact rules. Separate trailer IDs from Studio lookups. Migrate legacy completed outputs by reference without automatically rendering them again.
2. Document trailer input, rendering, and voice-note capability by provider. Keep the choice to relaunch a dedicated trailer creator separate from the fix release. Leave the existing creation endpoint available to authorized callers with its compatibility suite. Confirm which routes are still used before considering deprecation. [Legacy manager](../backend/app/jobs.py) · [Legacy frontend](../frontend/components/directors-slate.tsx)

**Acceptance** A saved trailer plays and downloads through its old link after migration. Existing authorized clients can submit supported inputs and receive typed errors for unavailable options.

### 5.3 Prove the deployment and recovery path

1. Separate cheap liveness from readiness. Check storage, worker heartbeat, migrations, browser and FFmpeg availability, and Piper files through bounded local checks. Run controlled authenticated Antigravity text and image canaries outside general request handling. Expose only a simple public health response and protect operator details. Add alerts for provider auth expiry, queue age, failures, disk pressure, and missing metrics. [Current health route](../backend/app/api.py#L30) · [Oracle service](../deploy/oracle/reel-maker.service)
2. Back up metadata and an artifact manifest with verified content hashes. Restore to a fresh isolated staging workspace and verify playback, job recovery, permissions, and export history. Rehearse credential rotation, rollback, and failed-migration recovery. Keep the previous compatible app release available. Use additive migrations until vetting the replacement in staging. [SQLite backup guidance](https://www.sqlite.org/backup.html)
3. Run end-to-end through a private Pages staging domain, Tunnel, and an Oracle service account. Validate sign-in, grant revocation, old links, multipart uploads, ranges, CSP, SSE reconnect, restart/resume, explicit MP4 export, cancellation, rate limits, and database/artifact restoration. Follow with a small private cohort and compare queue age, strict verification failures, and playback/export parity to the baseline. [Pages proxy tests](../frontend/tests/pages-proxy.node.mjs) · [Deployment runbook](../deploy/oracle/README.md)

**Acceptance** Staging proves project isolation, workload limits, restart recovery, and verified restore. A rollout can pause new work while serving compatible approved outputs. Reverting the app uses a compatible schema or the tested restore path. Expand access only after these checks pass with the target Oracle configuration and service account.

## Audit coverage checklist

| Audit findings | Implementation sections |
| --- | --- |
| Strict citations and claim meaning, including facts added by audio and motion | 1A.1, 1A.2, 3.3 |
| Project access, restricted media, worker isolation, quotas, and retention | 1B.1–1B.3, 5.1, 5.3 |
| First-pass motion, localized repair, cinematic benchmark, and per-scene regeneration | 0.2, 3.2, 3.3 |
| Sequential requests, evidence retrieval, source freshness, and attachment privacy | 3.1 |
| Durable jobs, provider errors and caching, progress and timing, provider capabilities, and typed APIs | 2.1–2.3 |
| Editor revision conflicts, notes, performance, visual parity, browser recovery, and navigation/accessibility | 4.1, 4.2, 4.4 |
| Narration direction, soundtrack variation, edited export QA, storage, and encoding | 4.3, 4.4, 5.1 |
| CI and reproducibility, frontend maintenance, legacy support, and readiness/hosted verification | 0.1, 4.2, 5.2, 5.3 |
| Scale decisions and recurring costs | 2.3, 5.1, 5.3 |

## First implementation slices

1. Add offline fixtures for unrelated quotes, project access across two signed-in users in the intended per-user deployment, and interrupted job recovery. Keep the passing baseline green and use the new fixtures as release gates for their corresponding fixes.
2. Implement the claim model and verification gate behind a cohort flag. Ship report-only verification internally while tuning fixtures, then enable enforcement for new strict reels after false supports and false rejections are reviewed.
3. Add the transactional store and authorized project/artifact routes with legacy reads still supported. Enable admission and isolated workers on staging. Use the staging migration and restore counts to decide when to switch hosted traffic to the new paths.
4. Use the resulting attempt and stage metrics to implement motion, repair, and editor improvements in order of measured impact. Record baseline and candidate results with each release, and use the coverage checklist as the completion gate.
