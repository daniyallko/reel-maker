# Implementation plan for the HTML reel editor and generator

Ship the frame filmstrip first. A user should be able to spot a cut, drag to it, step one frame, and see precisely where a caption lands. Use a shared timeline for subsequent clip edits, audio mixing, standalone HTML playback, and MP4 export. Keep video encoding behind **Download video**.

## Findings from the current pipeline

| Area | What the project does today | Consequence |
| --- | --- | --- |
| Timeline | The HTML player has a 30 fps range input, single-frame steps, and scene buttons. The older trailer filmstrip displays source-asset thumbnails and labels its timeline 24 fps. | Reuse the interaction patterns, but capture the HTML composition to show the actual motion frames. |
| Available frames | Visual review already saves timestamped screenshots. The 32-second bicycle reel has eight, including frames at 0.600 and 31.500 seconds. | Enough to open a useful overview immediately. Closer zoom needs additional frames. |
| Editing | Font, soundtrack selection, and frame notes persist. Shot boundaries and headlines are baked into the AMD motion HTML. The audio player uses an assembled narration WAV as its clock. | Moving just a visual block would leave speech, captions, notes, and effects at the old time. |
| Music | Five styles map to four bundled 22-second WAVs. Founder and Deep Dive both choose indie. The bundled tracks also share a half-second kick pattern. Browser playback ducks by caption visibility. Export uses a voice-driven compressor. | Changing the style can still sound familiar. The editor and download can sound different. |
| Generation | The AMD path serializes provider requests per job. It records speech, locks timing, generates each shot, then reviews a contact sheet. A narration overrun re-enters synthesis for all scenes. An unlocalized review failure can redraw all shots. Audio assembly writes a narration mix before alignment writes the final mix. | Avoid repeated work first. Model queueing, inference, local synthesis, capture, and export need separate timings before changing concurrency. |
| Accuracy | Shot source indexes are range-checked, but missing references default to the first citation. Website evidence passed as a citation can be just the first 280 characters. Captions use measured line duration divided by character count. Visual review samples scene midpoints plus a few extra times. | A valid source index can point to irrelevant evidence. A correctly timed scene can still have a mistimed caption or a defect at a cut. |

The main implementation points are [HTML player](../frontend/components/html-reel.tsx), [editor and exports](../backend/app/studio/html_reel.py), [project routing and evidence](../backend/app/studio/jobs.py), [AMD and Kimi production](../backend/app/studio/kimi_only.py), [alternate studio graph](../backend/app/studio/graph.py), [frame capture](../backend/app/studio/vision.py), [audio production](../backend/app/studio/audio.py), [audio alignment](../backend/app/studio/timeline.py), and [captions and export mix](../backend/app/studio/renderer.py).

## 1. Ship a visual timeline and establish the baseline

- Add a thumbnail manifest with revision, frame index, scene ID, and image coordinates. Seed the overview from the final approved review stills. Derive the index using the project frame rate and capture missing visible samples through the existing sandboxed composition. Cache small WebP sprites by visual revision and zoom level. Keep thumbnail production off the path to first playback.
- Show a time ruler, scene boundaries, thumbnail strip, and draggable playhead. Fit the whole reel by default. Zoom in around the playhead, reveal denser samples as needed, and keep the large viewer frame-accurate at every zoom level. Include touch drag, arrow-key stepping, and jump-to-note. Use the same caption and font settings when producing revised thumbnails.
- Instrument queue wait, source capture, plan, individual model calls and retries, voice, alignment, visual review, time to playable HTML, first scrub, and explicit export. Persist elapsed times with model ID and cache-hit status. Benchmark text, URL, and upload jobs separately, including cold runs and one-scene revisions.
- **Acceptance.** On the bicycle fixture, compare first frame, last frame, both sides of every cut, and backward seeks against direct composition capture. Opening the editor and scrubbing must create zero MP4 jobs. Initial desktop target for a warm reel is p95 under 100 ms from drag input to painted viewer frame. Record mobile separately.

## 2. Add clip editing that keeps picture and speech together

- Add a versioned edit list with stable clip IDs, source scene IDs, source in/out frames, and timeline order. Time intervals include their start frame and exclude their end frame. Existing HTML projects open with an identity edit list. Preserve the existing playback path for video-only projects.
- Start with trim handles, split at playhead, delete and close the gap, reorder, undo and redo. Snap edits to scene boundaries and speech pauses. Show a narration waveform and warn inline when trimming cuts a spoken phrase. Add caption text correction and per-track gain, fade, and mute. Keep explicit narration rewriting separate from a caption correction.
- Resolve picture, speech, caption cues, effects, and note positions from the same edit list. A split must keep the animation's original local time on both sides. Anchor notes to source frames and retain trimmed-out notes in the review list. Persist edits atomically with revision checks for two open tabs. Pin each download to the requested revision.
- **Acceptance.** Split a moving shot mid-action, trim it, reorder it, undo, reload, and export. Compare the dashboard, standalone tab, and decoded MP4 at each cut within one frame. Check speech order, caption text, note locations, effects, and project duration after each operation.

## 3. Give each reel a score that follows its story

- Extend the existing [local score generator](../backend/scripts/generate_music.py) with distinct arrangements for different story moods. Feed it a compact music brief with tempo range, instrumentation, and an energy target for each scene. Generate the full reel length with an opening, changes at meaningful cuts, space under important lines, and a deliberate ending.
- Choose and persist a project seed and arrangement. Vary rhythm, chord movement, and instrumentation across projects with the same style. Add **Try another score**, audition, volume, and **No music**. A new variation changes only music. Reopening the project restores the accepted take.
- Use one audio-only mix or one shared gain envelope for editor playback, standalone playback, and export. Cache the score separately from the mix so changing narration volume does not recompose music. Include the selected score and mix settings in the export revision.
- **Acceptance.** Generate ten same-style fixtures and compare arrangement fingerprints, then listen blind to a subset for audible variety, voice clarity, and endings. A saved seed reproduces its score. Reroll makes zero provider calls and changes neither motion nor narration. Check ducking and fade timing across HTML and MP4.

## 4. Reduce time to playable HTML and time to revise

- Checkpoint the approved plan, shot bodies, per-line narration, timing, and review outcomes. Key each artifact by its actual dependencies, including source content, model or voice, prompt version, and shared art direction. Resume interrupted jobs from the last valid checkpoint. Write artifacts atomically and coalesce duplicate requests for the same revision.
- Fix the known repeat work first. Resynthesize only an overlong line, assemble the aligned narration once, and reuse passing shot bodies. Treat a transient reviewer error as a review retry. Request a redraw only for a localized visual defect. Rerun affected boundary and continuity checks after a repair.
- After profiling, overlap independent local work with model calls. Timing-dependent motion still needs final scene durations. Keep AMD requests within observed capacity across simultaneous jobs and track rate limits before tuning parallelism. Budget optional thumbnail and export work separately from interactive playback.
- **Acceptance.** Compare like-for-like jobs on the same machine and provider model, reporting median, p95, retries, and calls per completed reel. Initial target is a 25% lower median time to playable HTML with the accuracy checks below passing. A font or music edit makes zero model calls. A one-line voice repair synthesizes one line. Report explicit export latency separately.

## 5. Improve factual, visual, and timing accuracy

- Extract short supporting passages from the full source with a page or document locator. Bind each factual narration claim, displayed number, and comparison to a passage. Check names, units, dates, and quantities before spending calls on animation. Mark creative directions separately. If evidence is missing or contradictory, omit or qualify the claim and surface the reason in review.
- Use local speech alignment or trustworthy synthesis timings for caption boundaries. Mark estimated timing when alignment confidence is low. Let users fix a phrase on the waveform. Share saved cues across preview and export.
- Check actual composed frames at entry, action peak, and either side of cuts. Verify readability at phone size, safe areas, subject continuity, and whether the graphic demonstrates the narrated action. Start with cheap deterministic checks, then send ambiguous shots and neighboring context to visual review. Recheck edited regions against their evidence.
- **Acceptance.** Build a human-labeled fixture set from a factual URL, an uploaded document, a creative brief, and contradictory evidence. Seed a wrong number, swapped unit, missing citation, clipped caption, and wrong visual subject. Strict mode must flag all seeded errors before publication. Target median caption onset error below 100 ms against hand-marked speech and report the worst misses.

## Rollout

Start with timing instrumentation and the filmstrip on existing projects. Land the edit-list contract before releasing destructive-looking timeline controls. Music variation and claim checks can proceed once their timing and source contracts are defined. Enable clip editing on new HTML projects first, then test restored projects and the alternate studio graph before enabling it by default. Run speed comparisons after the accuracy checks pass. The numerical targets above are proposed release criteria pending baseline measurements.
