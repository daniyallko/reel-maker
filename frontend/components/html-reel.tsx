"use client";

import { ArrowSquareOut, DownloadSimple, Pause, Play } from "@phosphor-icons/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { getProject, getReelEditor, getReelExport, getReelWaveform, saveReelDesign, saveReelNote, startReelExport } from "@/lib/api";
import type { ReelClip, ReelDesign, ReelEditorData, ReelExport, StudioOutput } from "@/lib/types";
import { clipAt, clock, FPS, ReelFilmstrip, sourceFrame } from "./reel-filmstrip";

const fontStacks = {
  original: "Arial, sans-serif",
  sans: '"Liberation Sans", Arial, sans-serif',
  serif: '"Liberation Serif", Georgia, serif',
  mono: '"Liberation Mono", monospace',
};

function ReelPlayer({ id, output, editor, frame, onFrame, standalone, selected, onSelect, waveform, jump }: {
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
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const iframe = useRef<HTMLIFrameElement>(null);
  const narration = useRef<HTMLAudioElement>(null);
  const sentFrame = useRef("");
  const maximum = editor.total_frames - 1;
  const [scale, setScale] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const { design, captions } = editor;
  const time = frame / FPS;
  const caption = captions.find((cue) => time >= cue.start && time < cue.end);

  useEffect(() => {
    const target = viewport.current;
    if (!target) return;
    const observer = new ResizeObserver(([entry]) => setScale(entry.contentRect.width / 1080));
    observer.observe(target);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const receive = (event: MessageEvent) => {
      if (event.source === iframe.current?.contentWindow && event.data?.type === "link2reel-ready") {
        sentFrame.current = "";
        setReady(true);
      }
    };
    window.addEventListener("message", receive);
    return () => window.removeEventListener("message", receive);
  }, []);

  const paint = useCallback((target: number, notify: boolean) => {
    if (!ready) return;
    const time = sourceFrame(editor, target) / FPS;
    const key = `${time}/${design.font}/${notify}`;
    if (sentFrame.current === key) return;
    sentFrame.current = key;
    iframe.current?.contentWindow?.postMessage({ type: "link2reel-frame", time, font: design.font, notify }, "*");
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

  useEffect(() => { if (jump) seek(jump.frame); }, [jump, seek]);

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
          ref={iframe}
          src={`/api/studio/projects/${encodeURIComponent(id)}/frame`}
          title={`${output.title} motion graphics`}
          sandbox="allow-scripts"
          style={{ transform: `scale(${scale})` }}
          onLoad={() => iframe.current?.contentWindow?.postMessage({ type: "link2reel-ping" }, "*")}
        />
        {caption && <div className="html-reel-caption" style={{ fontFamily: fontStacks[design.font] }}><span>{caption.text}</span></div>}
        {!ready && <p className="html-reel-loading">Loading motion graphics…</p>}
      </div>
      <audio
        key={editor.audio_url}
        ref={narration}
        src={editor.audio_url}
        preload="auto"
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => { setPlaying(false); onFrame(maximum); }}
        onError={() => setError("The audio mix could not load.")}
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
      {error && <p role="alert">{error}</p>}
      </div>
      {standalone ? <input className="html-reel-scrubber" type="range" min={0} max={maximum} value={frame} step={1}
        aria-label="Scrub reel frame" aria-valuetext={`Frame ${frame + 1}, ${clock(frame)}`}
        onChange={(event) => seek(Number(event.target.value))} /> : (
        <ReelFilmstrip id={id} editor={editor} output={output} frame={frame} onSeek={seek} selected={selected} onSelect={onSelect} waveform={waveform} />
      )}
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
  const active = editor.clips.find((clip) => clip.id === selected) ?? clipAt(editor, frame);
  const index = editor.clips.indexOf(active);
  const source = editor.source_clips.find((clip) => clip.scene_id === active.scene_id)!;
  const position = active.start + frame - active.offset;
  const canCut = position > active.start && position < active.end;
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
    update({ ...editor.design, clips: clips.map(({ id, scene_id, start, end }) => ({ id, scene_id, start, end })) });
  }

  function replace(...next: ReelClip[]) {
    setClips([...editor.clips.slice(0, index), ...next, ...editor.clips.slice(index + 1)]);
  }

  function move(direction: number) {
    const next = [...editor.clips];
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

  const trimsSpeech = (active.start > source.start && (waveform[active.start] ?? 0) > 0.035) ||
    (active.end < source.end && (waveform[active.end - 1] ?? 0) > 0.035);

  return (
    <fieldset className="reel-edit-panel" disabled={disabled}>
      <legend>Clip and captions</legend>
      <div className="reel-edit-actions">
        <button className="btn btn-secondary" disabled={!canCut || editor.clips.length >= 64}
          onClick={() => replace({ ...active, end: position }, { ...active, id: crypto.randomUUID(), start: position })}>Split at playhead</button>
        <button className="btn btn-secondary" disabled={index === 0} onClick={() => move(-1)}>Move left</button>
        <button className="btn btn-secondary" disabled={index === editor.clips.length - 1} onClick={() => move(1)}>Move right</button>
        <button className="btn btn-secondary" disabled={editor.total_frames - (active.end - active.start) < FPS} onClick={() => replace()}>Delete clip</button>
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
      {trimsSpeech && <p className="reel-trim-warning" role="status">A trim lands within audible speech.</p>}
      {cue && <form className="reel-caption-edit" onSubmit={(event) => {
        event.preventDefault();
        const changed = captionStart !== cue.start.toFixed(3) || captionEnd !== cue.end.toFixed(3);
        const timing = changed ? { ...editor.design.caption_timing, [cue.id]: [
          Math.max(0, Number(captionStart) + cue.source_offset), Number(captionEnd) + cue.source_offset,
        ] as [number, number] } : editor.design.caption_timing;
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
  const [waveform, setWaveform] = useState<number[]>([]);
  const [history, setHistory] = useState<{ past: ReelDesign[]; future: ReelDesign[] }>({ past: [], future: [] });
  const [draft, setDraft] = useState("");
  const [savingNote, setSavingNote] = useState(false);
  const [savingDesign, setSavingDesign] = useState(false);
  const [job, setJob] = useState<ReelExport | null>(null);
  const downloadLink = useRef<HTMLAnchorElement>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const activeClip = editor?.clips.find((clip) => clip.id === selected) ?? (editor ? clipAt(editor, frame) : undefined);

  useEffect(() => {
    let active = true;
    getReelEditor(id).then((value) => { if (active) setEditor(value); })
      .catch((cause: Error) => { if (active) setError(cause.message); });
    return () => { active = false; };
  }, [id]);

  useEffect(() => {
    if (standalone) return;
    let active = true;
    getReelWaveform(id).then((value) => { if (active) setWaveform(value); }).catch(() => {});
    return () => { active = false; };
  }, [id, standalone]);

  useEffect(() => {
    if (job?.status !== "rendering") return;
    let active = true;
    const timer = window.setTimeout(async () => {
      try {
        const result = await getReelExport(id, job.revision);
        if (active) setJob(result);
      } catch (cause) {
        if (active) setJob({ ...job, status: "failed", error: (cause as Error).message });
      }
    }, 2000);
    return () => { active = false; window.clearTimeout(timer); };
  }, [id, job]);

  useEffect(() => {
    if (job?.status === "complete") downloadLink.current?.click();
  }, [job]);

  async function updateDesign(design: ReelDesign, action: "edit" | "undo" | "redo" = "edit") {
    if (!editor || savingDesign || savingNote) return;
    const previous = editor.design;
    setSavingDesign(true);
    setJob(null);
    setError("");
    try {
      const saved = await saveReelDesign(id, design, editor.revision);
      setEditor(saved);
      setFrame((current) => Math.min(current, saved.total_frames - 1));
      setHistory((current) => {
        if (action === "undo") return { past: current.past.slice(0, -1), future: [previous, ...current.future] };
        if (action === "redo") return { past: [...current.past, previous], future: current.future.slice(1) };
        return { past: [...current.past.slice(-39), previous], future: [] };
      });
    } catch (cause) {
      setError((cause as Error).message);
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

  async function exportVideo() {
    if (!editor) return;
    setStarting(true);
    setError("");
    try {
      setJob(await startReelExport(id, editor.design, editor.revision));
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setStarting(false);
    }
  }

  return (
    <div className={standalone ? "html-reel-standalone" : "html-reel-editor"}>
      {standalone && <h1>{output.title}</h1>}
      {!editor && !error && <p role="status">Loading the reel…</p>}
      {editor && <ReelPlayer id={id} output={output} editor={editor} frame={frame} onFrame={setFrame}
        standalone={standalone} selected={activeClip?.id ?? ""} onSelect={setSelected} waveform={waveform} jump={jump} />}
      {editor && !standalone && <div className="html-reel-tools">
        <a className="btn btn-secondary" href={output.html_url || `/project/${id}/play`} target="_blank" rel="noopener">
          <ArrowSquareOut size={18} aria-hidden="true" /> Open HTML in new tab
        </a>
        <div className="reel-edit-actions">
          <button className="btn btn-secondary" disabled={savingDesign || !history.past.length}
            onClick={() => updateDesign(history.past[history.past.length - 1], "undo")}>Undo</button>
          <button className="btn btn-secondary" disabled={savingDesign || !history.future.length}
            onClick={() => updateDesign(history.future[0], "redo")}>Redo</button>
        </div>
        <ClipTools editor={editor} frame={frame} selected={activeClip?.id ?? ""} disabled={savingDesign || savingNote} update={updateDesign} waveform={waveform} />
        <div className="html-reel-design">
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
        </div>
        <form onSubmit={addNote} className="html-reel-note">
          <label htmlFor="reel-note">Suggest an edit at frame {frame + 1}</label>
          <textarea id="reel-note" rows={2} maxLength={2000} value={draft} onChange={(e) => setDraft(e.target.value)} />
          <button className="btn btn-secondary" disabled={!draft.trim() || savingNote || savingDesign}>Save suggestion</button>
        </form>
        {editor.notes.length > 0 && <ul className="html-reel-notes">
          {editor.notes.map((note) => {
            const clip = editor.clips.find((item) => item.start <= note.frame && item.end > note.frame);
            const position = clip ? clip.offset + note.frame - clip.start : null;
            return <li key={note.id}>
              {position === null ? <span>Trimmed out</span> : <button className="mono" onClick={() => setJump({ frame: position })}>{clock(position)} · Frame {position + 1}</button>}
              <p>{note.text}</p>
            </li>;
          })}
        </ul>}
        {job?.status === "complete" && job.url ? (
          <a ref={downloadLink} className="btn btn-primary" href={job.url} download><DownloadSimple size={18} aria-hidden="true" /> Save MP4</a>
        ) : (
          <button className="btn btn-primary" type="button" disabled={starting || savingDesign || job?.status === "rendering"} onClick={exportVideo}>
            <DownloadSimple size={18} aria-hidden="true" /> {starting || job?.status === "rendering" ? "Rendering video…" : "Download video"}
          </button>
        )}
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
