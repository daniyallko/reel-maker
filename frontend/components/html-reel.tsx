"use client";

import { ArrowSquareOut, DownloadSimple, Pause, Play, SlidersHorizontal } from "@phosphor-icons/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, applySceneDraft, draftScene, getProject, getReelEditor, getReelExport, getReelWaveform, getSceneDraft, restoreSceneMotion, saveReelDesign, saveReelNote, setReelNoteStatus, startReelExport } from "@/lib/api";
import type { ReelClip, ReelDesign, ReelEditorData, ReelExport, SceneDraft, StudioOutput } from "@/lib/types";
import { clipAt, clipDuration, clock, FPS, ReelFilmstrip, sourceFrame } from "./reel-filmstrip";
import { ShotInspector } from "./shot-inspector";
import { ReelTrackTools } from "./reel-track-tools";

function ReelPlayer({ id, output, editor, frame, onFrame, standalone, selected, onSelect, waveform, jump, clearJump, mobileSheetOpen, onToggleMobileSheet, hasShotInspector }: {
  id: string;
  output: StudioOutput;
  editor: ReelEditorData;
  frame: number;
  onFrame: (frame: number) => void;
  standalone: boolean;
  selected: string;
  onSelect: (id: string) => void;
  waveform: number[];
  jump: { frame: number } | null;
  clearJump: () => void;
  mobileSheetOpen: boolean;
  onToggleMobileSheet: () => void;
  hasShotInspector: boolean;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const iframe = useRef<HTMLIFrameElement>(null);
  const narration = useRef<HTMLAudioElement>(null);
  const sentFrame = useRef("");
  const sentAt = useRef<{ time: number; started: number } | null>(null);
  const [audioFallback, setAudioFallback] = useState("");
  const [audioAttempt, setAudioAttempt] = useState(0);
  const audioSource = audioFallback === editor.audio_url ? editor.audio_url.replace("?format=aac", "") : editor.audio_url;
  const maximum = editor.total_frames - 1;
  const [scale, setScale] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [ready, setReady] = useState(false);
  const [frameAttempt, setFrameAttempt] = useState(0);
  const [frameError, setFrameError] = useState(false);
  const [error, setError] = useState("");
  const { design } = editor;

  useEffect(() => {
    const target = viewport.current;
    if (!target || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => setScale(entry.contentRect.width / 1080));
    observer.observe(target);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const receive = (event: MessageEvent) => {
      if (event.source !== iframe.current?.contentWindow) return;
      if (event.data?.type === "link2reel-ready") {
        sentFrame.current = "";
        setFrameError(false);
        setReady(true);
      }
      const timing = sentAt.current;
      if (timing && event.data?.type === "link2reel-painted" && event.data.time === timing.time) {
        sentAt.current = null;
        if (performance.getEntriesByName("reel-frame-paint", "measure").length >= 200) {
          performance.clearMeasures("reel-frame-paint");
        }
        performance.measure("reel-frame-paint", { start: timing.started, end: performance.now() });
      }
    };
    window.addEventListener("message", receive);
    return () => window.removeEventListener("message", receive);
  }, []);

  useEffect(() => {
    if (ready) return;
    const timeout = window.setTimeout(() => setFrameError(true), 10000);
    return () => window.clearTimeout(timeout);
  }, [ready, frameAttempt]);

  const paint = useCallback((target: number, notify: boolean) => {
    if (!ready) return;
    const time = sourceFrame(editor, target) / FPS;
    const editTime = target / FPS;
    const caption = editor.captions.find((cue) => editTime >= cue.start && editTime < cue.end)?.text ?? "";
    const clip = clipAt(editor, target);
    const transition = clip.offset > 0 ? clip.transition : "cut";
    const localFrame = target - clip.offset;
    const key = `${target}/${time}/${transition}/${clip.transition_frames}/${localFrame}/${design.font}/${notify}/${caption}`;
    if (sentFrame.current === key) return;
    sentFrame.current = key;
    sentAt.current = notify ? { time, started: performance.now() } : null;
    iframe.current?.contentWindow?.postMessage({ type: "link2reel-frame", time, editTime, font: design.font, notify,
      caption, transition, localFrame, transitionFrames: clip.transition_frames }, "*");
  }, [ready, editor, design.font]);

  useEffect(() => {
    paint(frame, !playing);
  }, [paint, frame, playing]);

  useEffect(() => { setPlaying(false); setError(""); }, [editor.audio_url]);

  useEffect(() => {
    if (!playing) return;
    let request = 0;
    let lastFrame = -1;
    const advance = () => {
      const voice = narration.current;
      if (!voice) return;
      const next = Math.min(maximum, Math.floor(voice.currentTime * FPS));
      if (next !== lastFrame) {
        lastFrame = next;
        onFrame(next);
      }
      request = requestAnimationFrame(advance);
    };
    request = requestAnimationFrame(advance);
    return () => cancelAnimationFrame(request);
  }, [maximum, onFrame, playing]);

  const seek = useCallback((next: number) => {
    const clamped = Math.min(maximum, Math.max(0, next));
    const voice = narration.current;
    voice?.pause();
    paint(clamped, true);
    onFrame(clamped);
  }, [maximum, onFrame, paint]);

  useEffect(() => {
    if (!jump) return;
    seek(jump.frame);
    clearJump();
  }, [jump, seek, clearJump]);

  async function togglePlayback() {
    const voice = narration.current;
    if (!voice) return;
    if (!voice.paused) {
      voice.pause();
      return;
    }
    voice.currentTime = frame === maximum ? 0 : frame / FPS;
    try {
      await voice.play();
      setError("");
    } catch {
      setError("Playback could not start. Try playing again.");
    }
  }

  return (
    <div className="html-player">
      <div className="html-reel-monitor">
      <div className="html-reel-viewport" ref={viewport}>
        <iframe
          key={frameAttempt}
          ref={iframe}
          src={`/api/studio/projects/${encodeURIComponent(id)}/frame?motion=${editor.motion_revision ?? "original"}`}
          title={`${output.title} motion graphics`}
          sandbox="allow-scripts"
          style={{ transform: `scale(${scale})` }}
          onLoad={() => iframe.current?.contentWindow?.postMessage({ type: "link2reel-ping" }, "*")}
        />
        {!ready && <div className="html-reel-loading">
          {frameError ? <button type="button" className="btn btn-secondary" onClick={() => {
            setFrameError(false);
            setFrameAttempt((current) => current + 1);
          }}>Retry motion preview</button> : <span role="status">Loading motion graphics…</span>}
        </div>}
      </div>
      <audio
        key={`${audioSource}:${audioAttempt}`}
        ref={narration}
        src={audioSource}
        preload="auto"
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => { setPlaying(false); onFrame(maximum); }}
        onError={() => {
          if (audioSource.endsWith("?format=aac")) setAudioFallback(editor.audio_url);
          else setError("The audio mix could not load.");
        }}
      />
      <div className="html-reel-controls">
        <button type="button" className="btn btn-primary" disabled={!ready} onClick={togglePlayback}>
          {playing ? <Pause size={16} aria-hidden="true" /> : <Play size={16} aria-hidden="true" />}
          {playing ? "Pause" : "Play"}
        </button>
        <button type="button" className="btn btn-secondary" aria-label="Previous frame" disabled={frame === 0} onClick={() => seek(frame - 1)}>−1</button>
        <button type="button" className="btn btn-secondary" aria-label="Next frame" disabled={frame === maximum} onClick={() => seek(frame + 1)}>+1</button>
        <output className="mono">{clock(frame)} · Frame {frame + 1} of {maximum + 1}</output>
      </div>
      {error && <div role="alert">
        <p>{error}</p>
        <button type="button" className="btn btn-secondary" onClick={() => {
          setError("");
          setAudioAttempt((attempt) => attempt + 1);
        }}>Retry audio</button>
      </div>}
      </div>
      {standalone ? <input className="html-reel-scrubber" type="range" min={0} max={maximum} value={frame} step={1}
        aria-label="Scrub reel frame" aria-valuetext={`Frame ${frame + 1}, ${clock(frame)}`}
        onChange={(event) => seek(Number(event.target.value))} /> : <>
        <ReelFilmstrip id={id} editor={editor} output={output} frame={frame} onSeek={seek} selected={selected} onSelect={onSelect} waveform={waveform} />
        <div className="mobile-playhead-dock" role="region" aria-label="Quick playhead bar">
          <div className="mobile-playhead-row">
            <button type="button" className="btn btn-primary" disabled={!ready} onClick={togglePlayback} aria-label={playing ? "Pause playback" : "Play reel"}>
              {playing ? <Pause size={15} aria-hidden="true" /> : <Play size={15} aria-hidden="true" />}
            </button>
            <button type="button" className="btn btn-secondary" aria-label="Step back one frame" disabled={frame === 0} onClick={() => seek(frame - 1)}>−1</button>
            <button type="button" className="btn btn-secondary" aria-label="Step forward one frame" disabled={frame === maximum} onClick={() => seek(frame + 1)}>+1</button>
            <output className="mono">{clock(frame)}</output>
            {hasShotInspector && (
              <button type="button" className="btn btn-secondary" aria-expanded={mobileSheetOpen} onClick={onToggleMobileSheet}>
                <SlidersHorizontal size={15} aria-hidden="true" /> {mobileSheetOpen ? "Hide shot" : "Shot controls"}
              </button>
            )}
          </div>
          <input
            className="html-reel-scrubber"
            type="range"
            min={0}
            max={maximum}
            value={frame}
            step={1}
            aria-label="Quick playhead scrubber"
            aria-valuetext={`Frame ${frame + 1}, ${clock(frame)}`}
            onChange={(event) => seek(Number(event.target.value))}
          />
        </div>
      </>}
    </div>
  );
}

function ClipTools({ editor, frame, selected, disabled, update, waveform }: {
  editor: ReelEditorData;
  frame: number;
  selected: string;
  disabled: boolean;
  update: (design: ReelDesign) => void;
  waveform: number[];
}) {
  const resolved = editor.clips.find((clip) => clip.id === selected) ?? clipAt(editor, frame);
  const index = editor.clips.indexOf(resolved);
  const rawClips = editor.design.clips ?? editor.source_clips;
  const active = rawClips[index];
  const source = editor.source_clips.find((clip) => clip.scene_id === active.scene_id)!;
  const position = sourceFrame(editor, frame) - (resolved.slip_frames ?? 0);
  const canCut = clipAt(editor, frame).id === resolved.id && position > active.start && position < active.end;
  const cue = editor.captions.find((item) => item.start <= frame / FPS && item.end > frame / FPS);
  const [caption, setCaption] = useState(cue?.text ?? "");
  const [captionStart, setCaptionStart] = useState("");
  const [captionEnd, setCaptionEnd] = useState("");
  const [snap, setSnap] = useState(true);
  useEffect(() => {
    setCaption(cue?.text ?? "");
    setCaptionStart(cue?.start.toFixed(3) ?? "");
    setCaptionEnd(cue?.end.toFixed(3) ?? "");
  }, [cue?.id, cue?.text, cue?.start, cue?.end]);

  function setClips(clips: ReelClip[]) {
    update({
      ...editor.design,
      clips: clips.map(({ id, scene_id, start, end, track, slip_frames, speed, speed_curve, transition, independent_narration }) => ({
        id,
        scene_id,
        start,
        end,
        ...(track ? { track } : {}),
        ...(slip_frames ? { slip_frames } : {}),
        ...(speed && speed !== 1 ? { speed } : {}),
        ...(speed_curve && speed_curve !== "constant" ? { speed_curve } : {}),
        ...(transition && transition !== "inherit" ? { transition } : {}),
        ...(independent_narration === false ? { independent_narration } : {}),
      })),
    });
  }

  function replace(...next: ReelClip[]) {
    setClips([...rawClips.slice(0, index), ...next, ...rawClips.slice(index + 1)]);
  }

  function move(direction: number) {
    const next = [...rawClips];
    next.splice(index, 1);
    next.splice(index + direction, 0, active);
    setClips(next);
  }

  function trim(edge: "start" | "end", requested: number) {
    const min = edge === "start" ? source.start : active.start + 1;
    const max = edge === "start" ? active.end - 1 : source.end;
    let next = requested;
    if (snap && requested !== min && requested !== max) {
      for (let frame = Math.max(min, requested - 3); frame <= Math.min(max, requested + 3); frame++) {
        if ((waveform[frame] ?? 1) + 0.01 < (waveform[next] ?? 1)) next = frame;
      }
    }
    if (next !== active[edge]) replace({ ...active, [edge]: next });
  }

  const cutsNarration = active.independent_narration !== false && clipDuration(resolved) < active.end - active.start &&
    waveform.slice(active.start + clipDuration(resolved), active.end).some((peak) => peak > 0.035);
  const trimsSpeech = (active.start > source.start && (waveform[active.start] ?? 0) > 0.035) ||
    (active.end < source.end && (waveform[active.end - 1] ?? 0) > 0.035);

  function captionSourceTime(time: number, offset: number) {
    const clip = clipAt(editor, frame);
    if (clip.independent_narration !== false || !clip.picture_frames?.length) return time + offset;
    const local = Math.max(0, Math.round(time * FPS) - clip.offset);
    return (clip.picture_frames[local] ?? clip.end) / FPS;
  }

  return (
    <fieldset className="reel-edit-panel" disabled={disabled}>
      <legend>Clip and captions</legend>
      <div className="reel-edit-actions">
        <button className="btn btn-secondary" disabled={!canCut || editor.clips.length >= 64}
          onClick={() => replace({ ...active, end: position }, { ...active, id: crypto.randomUUID(), start: position })}>Split at playhead</button>
        <button className="btn btn-secondary" disabled={index === 0} onClick={() => move(-1)}>Move left</button>
        <button className="btn btn-secondary" disabled={index === editor.clips.length - 1} onClick={() => move(1)}>Move right</button>
        <button className="btn btn-secondary" disabled={editor.total_frames - clipDuration(resolved) < FPS} onClick={() => replace()}>Delete clip</button>
      </div>
      <div className="reel-trim">
        <label>Trim in · {clock(active.start)}
          <input type="range" aria-label="Trim in" key={`${active.id}-in-${active.start}`} min={source.start} max={active.end - 1} defaultValue={active.start}
            onPointerUp={(event) => trim("start", Number(event.currentTarget.value))}
            onKeyUp={(event) => trim("start", Number(event.currentTarget.value))} />
        </label>
        <label>Trim out · {clock(active.end)}
          <input type="range" aria-label="Trim out" key={`${active.id}-out-${active.end}`} min={active.start + 1} max={source.end} defaultValue={active.end}
            onPointerUp={(event) => trim("end", Number(event.currentTarget.value))}
            onKeyUp={(event) => trim("end", Number(event.currentTarget.value))} />
        </label>
      </div>
      <label className="reel-snap"><input type="checkbox" checked={snap} onChange={(event) => setSnap(event.target.checked)} /> Snap trims to nearby quiet frames</label>
      <div className="reel-edit-actions">
        <label>
          Clip slip ({active.slip_frames ?? 0}f)
          <input
            type="range"
            aria-label="Clip slip"
            key={`${active.id}-slip-${active.slip_frames ?? 0}`}
            min={source.start - active.start}
            max={source.end - active.end}
            step={1}
            defaultValue={active.slip_frames ?? 0}
            disabled={source.start === active.start && source.end === active.end}
            onPointerUp={(event) => replace({ ...active, slip_frames: Number(event.currentTarget.value) })}
            onKeyUp={(event) => replace({ ...active, slip_frames: Number(event.currentTarget.value) })}
          />
        </label>
        <label>
          Visual speed
          <select
            aria-label="Clip visual speed"
            value={String(active.speed ?? 1)}
            onChange={(event) => replace({ ...active, speed: Number(event.target.value) })}
          >
            <option value="0.5">0.5×</option>
            <option value="0.75">0.75×</option>
            <option value="1">1×</option>
            <option value="1.5">1.5×</option>
            <option value="2">2×</option>
          </select>
        </label>
        <label>
          Speed curve
          <select
            aria-label="Clip speed curve"
            value={active.speed_curve ?? "constant"}
            onChange={(event) => replace({ ...active, speed_curve: event.target.value as ReelClip["speed_curve"] })}
          >
            <option value="constant">Linear</option>
            <option value="ease_in_out">Smooth ramp</option>
            <option value="ramp_in">Ramp in</option>
            <option value="ramp_out">Ramp out</option>
          </select>
        </label>
        <label>
          Cut transition
          <select
            aria-label="Cut transition"
            value={active.transition ?? "inherit"}
            onChange={(event) => replace({ ...active, transition: event.target.value as ReelClip["transition"] })}
          >
            <option value="inherit">Shot default</option>
            <option value="cut">Hard cut</option>
            <option value="wipe">Wipe</option>
            <option value="whip">Whip pan</option>
            <option value="dissolve">Dissolve</option>
          </select>
        </label>
        <label><input type="checkbox" checked={active.independent_narration !== false}
          onChange={(event) => replace({ ...active, independent_narration: event.target.checked })} /> Keep narration at natural speed</label>
      </div>
      {trimsSpeech && <p className="reel-trim-warning" role="status">A trim lands within audible speech.</p>}
      {cutsNarration && <p className="reel-trim-warning" role="status">Some narration extends beyond the shortened clip.</p>}
      {cue && <form className="reel-caption-edit" onSubmit={(event) => {
        event.preventDefault();
        const changed = captionStart !== cue.start.toFixed(3) || captionEnd !== cue.end.toFixed(3);
        const start = Math.max(0, captionSourceTime(Number(captionStart), cue.source_offset));
        const end = captionSourceTime(Number(captionEnd), cue.source_offset);
        if (changed && start >= end) return;
        const timing = changed ? { ...editor.design.caption_timing, [cue.id]: [start, end] as [number, number] } : editor.design.caption_timing;
        update({ ...editor.design, caption_timing: timing, caption_text: { ...editor.design.caption_text, [cue.id]: caption } });
      }}>
        <label>Caption at playhead {cue.estimated && <small>Estimated timing</small>}
          <input value={caption} maxLength={120} onChange={(event) => setCaption(event.target.value)} />
        </label>
        <label>Start (s)<input type="number" required min="0" step="0.001" value={captionStart} onChange={(event) => setCaptionStart(event.target.value)} /></label>
        <label>End (s)<input type="number" required min="0" step="0.001" value={captionEnd} onChange={(event) => setCaptionEnd(event.target.value)} /></label>
        <button className="btn btn-secondary" disabled={Number(captionStart) >= Number(captionEnd) ||
          (caption.trim() === cue.text && captionStart === cue.start.toFixed(3) && captionEnd === cue.end.toFixed(3))}>Save caption</button>
      </form>}
    </fieldset>
  );
}

export function HtmlReel({ id, output, standalone = false }: { id: string; output: StudioOutput; standalone?: boolean }) {
  const [editor, setEditor] = useState<ReelEditorData | null>(null);
  const [frame, setFrame] = useState(0);
  const [selected, setSelected] = useState("");
  const [jump, setJump] = useState<{ frame: number } | null>(null);
  const clearJump = useCallback(() => setJump(null), []);
  const [waveform, setWaveform] = useState<number[]>([]);
  const [unsaved, setUnsaved] = useState<Partial<ReelDesign> | null>(null);
  const [draft, setDraft] = useState("");
  const [savingNote, setSavingNote] = useState(false);
  const [savingDesign, setSavingDesign] = useState(false);
  const [audition, setAudition] = useState(false);
  const [job, setJob] = useState<ReelExport | null>(null);
  const [exportedEdit, setExportedEdit] = useState<number | null>(null);
  const exportKey = `reel-export:${id}`;
  const downloadOnComplete = useRef(false);
  const [exportNotice, setExportNotice] = useState("");
  const downloadLink = useRef<HTMLAnchorElement>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const [sceneDraft, setSceneDraft] = useState<SceneDraft | null>(null);
  const [sceneAccess, setSceneAccess] = useState(false);
  const [workingScene, setWorkingScene] = useState(false);
  const [mobileSheetOpen, setMobileSheetOpen] = useState(false);
  const canDraftScene = !standalone && Boolean(editor && editor.can_edit !== false) && output.production_provider === "Antigravity CLI";
  const sceneDrafting = sceneDraft?.status === "drafting";
  const activeClip = editor?.clips.find((clip) => clip.id === selected) ?? (editor ? clipAt(editor, frame) : undefined);
  const hasShotInspector = Boolean(!standalone && editor && editor.can_edit !== false && editor.shot_plan?.shots?.length);

  useEffect(() => {
    let active = true;
    getReelEditor(id).then((value) => { if (active) setEditor(value); })
      .catch((cause: Error) => { if (active) setError(cause.message); });
    return () => { active = false; };
  }, [id]);

  const waveformSource = editor?.audio_url;
  useEffect(() => {
    if (standalone || !waveformSource) return;
    let active = true;
    getReelWaveform(id).then((value) => { if (active) setWaveform(value); }).catch(() => {});
    return () => { active = false; };
  }, [id, standalone, waveformSource]);

  useEffect(() => {
    if (standalone) return;
    try {
      const pending = JSON.parse(sessionStorage.getItem(exportKey) ?? "null") as { revision: string; edit: number } | null;
      if (pending && /^[0-9a-f]{20}$/.test(pending.revision) && Number.isInteger(pending.edit)) {
        setExportedEdit(pending.edit);
        setJob({ revision: pending.revision, status: "rendering" });
      }
    } catch { /* Export status is also available until the tab closes. */ }
  }, [exportKey, standalone]);

  useEffect(() => {
    if (!canDraftScene) return;
    let active = true;
    let timer: number;
    async function refresh() {
      try {
        const draft = await getSceneDraft(id);
        if (!active) return;
        setSceneAccess(true);
        setSceneDraft(draft);
        if (draft?.status === "drafting") timer = window.setTimeout(refresh, 2500);
      } catch (cause) {
        if (active && sceneDrafting && !(cause instanceof ApiError && [401, 403, 404].includes(cause.status))) {
          timer = window.setTimeout(refresh, 5000);
        }
      }
    }
    if (sceneDrafting) timer = window.setTimeout(refresh, 2500);
    else void refresh();
    return () => { active = false; window.clearTimeout(timer); };
  }, [canDraftScene, id, sceneDrafting]);

  useEffect(() => {
    if (job?.status !== "rendering") return;
    const revision = job.revision;
    let active = true;
    let timer: number;
    let failures = 0;
    async function poll() {
      try {
        const result = await getReelExport(id, revision);
        if (active) {
          setExportNotice("");
          setJob(result);
        }
      } catch (cause) {
        if (!active) return;
        if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) {
          setJob({ revision, status: "failed", error: cause.message });
          return;
        }
        setExportNotice("Reconnecting to the existing export…");
        failures += 1;
        timer = window.setTimeout(poll, Math.min(10000, 2000 * failures));
      }
    }
    timer = window.setTimeout(poll, 2000);
    return () => { active = false; window.clearTimeout(timer); };
  }, [id, job]);

  useEffect(() => {
    if (!job || job.status === "rendering") return;
    try { sessionStorage.removeItem(exportKey); } catch { /* Storage can be disabled. */ }
    if (job.status === "complete" && downloadOnComplete.current) downloadLink.current?.click();
    downloadOnComplete.current = false;
  }, [job, exportKey]);

  async function updateDesign(design: ReelDesign, action: "edit" | "undo" | "redo" = "edit") {
    if (!editor || savingDesign || savingNote) return;
    const previous = editor.design;
    setSavingDesign(true);
    setJob((current) => current?.status === "rendering" ? current : null);
    setError("");
    try {
      const saved = await saveReelDesign(id, design, editor.revision, action);
      setEditor(saved);
      setAudition(false);
      setFrame((current) => Math.min(current, saved.total_frames - 1));
      setUnsaved(null);
    } catch (cause) {
      setError((cause as Error).message);
      if (cause instanceof ApiError && cause.status === 409) {
        try {
          const latest = await getReelEditor(id);
          setEditor(latest);
          setFrame((current) => Math.min(current, latest.total_frames - 1));
          if (action === "edit") {
            const changed = (Object.keys(design) as (keyof ReelDesign)[]).filter(
              (key) => JSON.stringify(design[key]) !== JSON.stringify(previous[key]),
            );
            setUnsaved(Object.fromEntries(changed.map((key) => [key, design[key]])));
          }
        } catch {
          setError("The latest edit could not be loaded. Try saving again when the connection recovers.");
        }
      }
    } finally {
      setSavingDesign(false);
    }
  }

  async function addNote(event: React.FormEvent) {
    event.preventDefault();
    if (!editor || !draft.trim() || savingNote || savingDesign) return;
    setSavingNote(true);
    setError("");
    try {
      const note = await saveReelNote(id, sourceFrame(editor, frame), draft.trim());
      setEditor((current) => current && ({ ...current, notes: [...current.notes, note] }));
      setDraft("");
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setSavingNote(false);
    }
  }

  async function changeNoteStatus(noteId: string, status: "open" | "resolved") {
    if (savingNote || savingDesign) return;
    setSavingNote(true);
    try {
      const note = await setReelNoteStatus(id, noteId, status);
      setEditor((current) => current && ({ ...current, notes: current.notes.map((item) => item.id === noteId ? note : item) }));
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setSavingNote(false);
    }
  }

  async function exportVideo() {
    if (!editor) return;
    setStarting(true);
    setError("");
    setExportNotice("");
    try {
      const result = await startReelExport(id, editor.design, editor.revision);
      downloadOnComplete.current = true;
      setExportedEdit(editor.revision);
      if (result.status === "rendering") {
        try { sessionStorage.setItem(exportKey, JSON.stringify({ revision: result.revision, edit: editor.revision })); }
        catch { /* Storage can be disabled. */ }
      }
      setJob(result);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setStarting(false);
    }
  }

  async function reviseScene(action: "draft" | "apply" | "restore", noteOrDraft?: string) {
    if (!editor || workingScene || savingDesign || savingNote) return;
    setWorkingScene(true);
    setError("");
    try {
      if (action === "draft" && noteOrDraft) {
        setSceneDraft(await draftScene(id, noteOrDraft, editor.revision));
        return;
      }
      const snapshot = action === "apply" && noteOrDraft
        ? await applySceneDraft(id, noteOrDraft, editor.revision)
        : await restoreSceneMotion(id, editor.revision);
      setEditor(snapshot);
      if (action === "apply") setSceneDraft((current) => current && ({ ...current, status: "applied", applied_motion: snapshot.motion_revision }));
      else setSceneDraft((current) => current?.status === "applied" && current.applied_motion === editor.motion_revision
        ? { ...current, status: "restored" } : current);
      setJob((current) => current?.status === "rendering" ? current : null);
    } catch (cause) {
      setError((cause as Error).message);
      if (cause instanceof ApiError && cause.status === 409) {
        try { setEditor(await getReelEditor(id)); } catch { /* Keep the current editor available. */ }
      }
    } finally {
      setWorkingScene(false);
    }
  }

  return (
    <div className={standalone ? "html-reel-standalone" : "html-reel-editor"}>
      {standalone && <h1>{output.title}</h1>}
      {!editor && !error && <p role="status">Loading the reel…</p>}
      {editor && <ReelPlayer key={`${id}:${editor.motion_revision ?? "original"}:${JSON.stringify(editor.design.tracks ?? [])}`} id={id} output={output} editor={editor} frame={frame} onFrame={setFrame}
        standalone={standalone} selected={activeClip?.id ?? ""} onSelect={setSelected} waveform={waveform} jump={jump} clearJump={clearJump}
        mobileSheetOpen={mobileSheetOpen} onToggleMobileSheet={() => setMobileSheetOpen((open) => !open)} hasShotInspector={hasShotInspector} />}
      {editor && !standalone && editor.can_edit !== false && <div className="html-reel-tools">
        <nav className="inspector-jump-bar" aria-label="Inspector sections">
          {editor.shot_plan?.shots?.length ? <a href="#inspector-shots">Shots</a> : null}
          <a href="#inspector-clips">Clips & captions</a>
          <a href="#inspector-audio">Look & audio</a>
          <a href="#inspector-notes">Notes</a>
        </nav>
        {editor.claim_verification === "pending" && output.claim_verification === "verified" &&
          <p role="status">Edited narration or captions need claim review.</p>}
        <a className="btn btn-secondary" href={`/project/play/?id=${encodeURIComponent(id)}`} target="_blank" rel="noopener">
          <ArrowSquareOut size={18} aria-hidden="true" /> Open HTML in new tab
        </a>
        {editor.shot_plan && editor.shot_plan.shots.length > 0 && (
          <ShotInspector
            id={id}
            editor={editor}
            shotPlan={editor.shot_plan}
            activeShotId={activeClip?.scene_id ?? editor.shot_plan.shots[0].shot_id}
            disabled={savingDesign || savingNote || workingScene}
            canDraftAi={canDraftScene && sceneAccess}
            mobileSheetOpen={mobileSheetOpen}
            onCloseMobileSheet={() => setMobileSheetOpen(false)}
            onSelectShot={(shotId, startFrame) => {
              const clip = editor.clips.find((item) => item.scene_id === shotId);
              if (clip) setSelected(clip.id);
              setJump({ frame: startFrame });
            }}
            onJumpToFrame={(targetFrame) => setJump({ frame: targetFrame })}
            onEditorChange={(next) => {
              setEditor(next);
              setFrame((current) => Math.min(current, next.total_frames - 1));
              setJob((current) => (current?.status === "rendering" ? current : null));
            }}
            onError={setError}
          />
        )}
        <div className="reel-edit-actions" id="inspector-clips">
          <button className="btn btn-secondary" disabled={savingDesign || !editor.undo?.length}
            onClick={() => { const design = editor.undo?.at(-1); if (design) void updateDesign(design, "undo"); }}>Undo</button>
          <button className="btn btn-secondary" disabled={savingDesign || !editor.redo?.length}
            onClick={() => { const design = editor.redo?.at(-1); if (design) void updateDesign(design, "redo"); }}>Redo</button>
        </div>
        <ClipTools editor={editor} frame={frame} selected={activeClip?.id ?? ""} disabled={savingDesign || savingNote} update={updateDesign} waveform={waveform} />
        <ReelTrackTools editor={editor} frame={frame} disabled={savingDesign || savingNote || workingScene} update={updateDesign} />
        <div className="html-reel-design" id="inspector-audio">
          <div><label htmlFor="reel-font">Font</label><select id="reel-font" disabled={savingDesign} value={editor.design.font} onChange={(e) =>
            updateDesign({ ...editor.design, font: e.target.value as ReelDesign["font"] })}>
            <option value="original">Original</option><option value="sans">Sans serif</option>
            <option value="serif">Serif</option><option value="mono">Monospace</option>
          </select></div>
          <div><label htmlFor="reel-music">Background music</label><select id="reel-music" disabled={savingDesign} value={editor.design.music} onChange={(e) =>
            updateDesign({ ...editor.design, music: e.target.value as ReelDesign["music"] })}>
            <option value="original">Automatic score</option><option value="launch">Action</option>
            <option value="tech_launch">Sci-fi</option><option value="deep_dive">Indie</option>
            <option value="roast">Comedy</option><option value="none">No music</option>
          </select></div>
        </div>
        <div className="reel-edit-actions">
          <button className="btn btn-secondary" disabled={savingDesign} onClick={() =>
            updateDesign({ ...editor.design, music: "original", variation: (editor.design.variation + 1) % 1000001 })}>Try another score</button>
          {editor.design.music !== "none" && <button type="button" className="btn btn-secondary" aria-expanded={audition}
            onClick={() => setAudition((value) => !value)}>{audition ? "Close music audition" : "Audition music"}</button>}
          <label>Music volume <input type="range" min={0} max={1} step={0.05} key={`music-${editor.design.music_gain}`}
            defaultValue={editor.design.music_gain} disabled={savingDesign || editor.design.music === "none"}
            onPointerUp={(event) => updateDesign({ ...editor.design, music_gain: Number(event.currentTarget.value) })}
            onKeyUp={(event) => updateDesign({ ...editor.design, music_gain: Number(event.currentTarget.value) })} /></label>
          <label>Voice volume <input type="range" min={0} max={2} step={0.05} key={`voice-${editor.design.voice_gain}`}
            defaultValue={editor.design.voice_gain} disabled={savingDesign}
            onPointerUp={(event) => updateDesign({ ...editor.design, voice_gain: Number(event.currentTarget.value) })}
            onKeyUp={(event) => updateDesign({ ...editor.design, voice_gain: Number(event.currentTarget.value) })} /></label>
          <label>Music fade <select disabled={savingDesign} value={editor.design.fade_frames}
            onChange={(event) => updateDesign({ ...editor.design, fade_frames: Number(event.target.value) })}>
            <option value={0}>Off</option><option value={12}>0.4 s</option><option value={24}>0.8 s</option><option value={45}>1.5 s</option>
          </select></label>
          <label>Duck beneath speech ({Math.round((editor.design.ducking ?? 0.32) * 100)}%)
            <input type="range" aria-label="Music ducking" min={0.15} max={0.9} step={0.05}
              key={`duck-${editor.design.ducking ?? 0.32}`}
              defaultValue={editor.design.ducking ?? 0.32} disabled={savingDesign || editor.design.music === "none"}
              onPointerUp={(event) => updateDesign({ ...editor.design, ducking: Number(event.currentTarget.value) })}
              onKeyUp={(event) => updateDesign({ ...editor.design, ducking: Number(event.currentTarget.value) })} /></label>
          <label className="reel-snap"><input type="checkbox" checked={editor.design.cue_align ?? true} disabled={savingDesign || editor.design.music === "none"}
            onChange={(event) => updateDesign({ ...editor.design, cue_align: event.target.checked })} /> Align score cues to cuts</label>
        </div>
        {audition && editor.design.music !== "none" && <audio controls preload="none" aria-label="Music only"
          src={`/api/studio/projects/${encodeURIComponent(id)}/music-preview?revision=${editor.revision}`} />}
        <form onSubmit={addNote} className="html-reel-note" id="inspector-notes">
          <label htmlFor="reel-note">Suggest an edit at frame {frame + 1}</label>
          <textarea id="reel-note" rows={2} maxLength={2000} value={draft} onChange={(e) => setDraft(e.target.value)} />
          <button className="btn btn-secondary" disabled={!draft.trim() || savingNote || savingDesign}>Save suggestion</button>
        </form>
        {editor.notes.length > 0 && <ul className="html-reel-notes">
          {editor.notes.map((note) => {
            const clip = editor.clips.find((item) => item.start <= note.frame && item.end > note.frame);
            const local = clip?.picture_frames?.findIndex((sample) => sample >= note.frame);
            const position = clip ? clip.offset + (local !== undefined && local >= 0 ? local : note.frame - clip.start) : null;
            const draft = sceneDraft?.note_id === note.id ? sceneDraft : null;
            return <li key={note.id}>
              {position === null ? <span>Trimmed out</span> : <button className="mono" onClick={() => setJump({ frame: position })}>{clock(position)} · Frame {position + 1}</button>}
              <p>{note.text}</p>
              <div className="reel-edit-actions">
                <button type="button" className="btn btn-secondary" disabled={savingNote || savingDesign || workingScene}
                  onClick={() => changeNoteStatus(note.id, note.status === "resolved" ? "open" : "resolved")}>
                  {note.status === "resolved" ? "Reopen" : "Resolve"}
                </button>
                {canDraftScene && sceneAccess && note.status === "open" && <button type="button" className="btn btn-secondary"
                  disabled={workingScene || savingDesign || savingNote || sceneDrafting}
                  onClick={() => reviseScene("draft", note.id)}>{draft ? "Draft again" : "Draft scene revision"}</button>}
              </div>
              {draft && <div className="reel-scene-draft">
                <p role="status">{draft.status === "drafting" ? draft.review || `Drafting scene ${draft.shot + 1}…` :
                  draft.status === "applied" ? "Scene revision applied." :
                  draft.status === "restored" ? "Previous visuals restored." : draft.review}</p>
                {(draft.status === "ready" || draft.status === "rejected") && <div className="reel-scene-comparison">
                  {(["before", "after"] as const).map((side) => <figure key={side}>
                    <figcaption>{side === "before" ? "Approved visuals" : "Proposed visuals"}</figcaption>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={`/api/studio/projects/${encodeURIComponent(id)}/scene-draft/${draft.id}/preview/${side}`}
                      alt={`Three frames from scene ${draft.shot + 1} ${side} revision`} width={1080} height={640} />
                  </figure>)}
                </div>}
                {draft.status === "ready" && note.status === "open" && (draft.base_revision === editor.revision ?
                  <button type="button" className="btn btn-secondary" disabled={workingScene || savingDesign || savingNote}
                    onClick={() => reviseScene("apply", draft.id)}>Apply scene revision</button> :
                  <p>Draft again to include the latest saved edit.</p>)}
              </div>}
            </li>;
          })}
        </ul>}
        {canDraftScene && sceneAccess && Boolean(editor.motion_history?.length) &&
          <button className="btn btn-secondary" disabled={workingScene || savingDesign || savingNote || sceneDrafting}
            onClick={() => reviseScene("restore")}>Restore previous visuals</button>}
        {job?.status === "complete" && job.url && (
          <a ref={downloadLink} className="btn btn-primary" href={job.url} download><DownloadSimple size={18} aria-hidden="true" />
            {exportedEdit === editor.revision ? "Save MP4" : "Save previous MP4"}</a>
        )}
        {(job?.status !== "complete" || exportedEdit !== editor.revision) && (
          <button className="btn btn-primary" type="button" disabled={starting || savingDesign || job?.status === "rendering"} onClick={exportVideo}>
            <DownloadSimple size={18} aria-hidden="true" /> {starting || job?.status === "rendering" ? "Rendering video…" : "Download video"}
          </button>
        )}
        {exportNotice && <p role="status">{exportNotice}</p>}
        {unsaved && <div className="reel-edit-actions">
          <button type="button" className="btn btn-secondary" disabled={savingDesign}
            onClick={() => updateDesign({ ...editor.design, ...unsaved })}>Apply my changes to the latest revision</button>
          <button type="button" className="btn btn-secondary" onClick={() => setUnsaved(null)}>Discard pending changes</button>
        </div>}
        {job?.status === "failed" && <p role="alert">{job.error || "The export failed. Try exporting again."}</p>}
      </div>}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

export function StandaloneReel({ id }: { id: string }) {
  const [output, setOutput] = useState<StudioOutput | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    getProject(id).then((project) => {
      if (!project.output?.html_url) throw new Error("This project's HTML reel is unavailable.");
      if (active) setOutput(project.output);
    }).catch((cause: Error) => { if (active) setError(cause.message); });
    return () => { active = false; };
  }, [id]);
  return <main className="html-reel-page">
    {output ? <HtmlReel id={id} output={output} standalone /> : <p role={error ? "alert" : "status"}>{error || "Loading the reel…"}</p>}
  </main>;
}
