"use client";

import { useEffect, useMemo, useRef, useState, type PointerEvent } from "react";
import { getReelStills } from "@/lib/api";
import type { ReelEditorData, ReelStill, StudioOutput } from "@/lib/types";

export const FPS = 30;

export function clock(frame: number) {
  const seconds = Math.floor(frame / FPS);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}.${String(frame % FPS).padStart(2, "0")}`;
}

export function clipDuration(clip: { start: number; end: number; duration?: number }) {
  return Math.max(1, clip.duration ?? clip.end - clip.start);
}

export function clipAt(editor: ReelEditorData, frame: number) {
  return editor.clips.find((clip) => frame < clip.offset + clipDuration(clip)) ?? editor.clips[editor.clips.length - 1];
}

function easeSpeedCurve(u: number, kind?: string) {
  const t = Math.max(0, Math.min(1, u));
  if (kind === "ease_in_out") return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  if (kind === "ramp_in") return t * t;
  if (kind === "ramp_out") return 1 - (1 - t) * (1 - t);
  return t;
}

export function sourceFrame(editor: ReelEditorData, frame: number) {
  const clip = clipAt(editor, frame);
  const dur = clipDuration(clip);
  const local = Math.max(0, Math.min(dur - 1, frame - clip.offset));
  if (clip.picture_frames?.length) return clip.picture_frames[local];
  const span = Math.max(0, clip.end - clip.start - 1);
  if (dur === clip.end - clip.start && (!clip.speed_curve || clip.speed_curve === "constant")) {
    return Math.min(clip.end - 1, clip.start + local);
  }
  const u = dur <= 1 ? 0 : local / (dur - 1);
  return Math.min(clip.end - 1, Math.round(clip.start + easeSpeedCurve(u, clip.speed_curve) * span));
}

export function narrationFrame(editor: ReelEditorData, frame: number) {
  const clip = clipAt(editor, frame);
  if (clip.independent_narration === false) return sourceFrame(editor, frame);
  const local = frame - clip.offset;
  return local < clip.end - clip.start ? clip.start - (clip.slip_frames ?? 0) + local : -1;
}

function nearest(stills: ReelStill[], frame: number, start: number, end: number) {
  return stills.reduce<ReelStill | undefined>((best, still) =>
    still.frame >= start && still.frame < end && (!best || Math.abs(still.frame - frame) < Math.abs(best.frame - frame))
      ? still : best, undefined);
}

export function ReelFilmstrip({ id, editor, output, frame, onSeek, selected, onSelect, waveform }: {
  id: string;
  editor: ReelEditorData;
  output: StudioOutput;
  frame: number;
  onSeek: (frame: number) => void;
  selected: string;
  onSelect: (id: string) => void;
  waveform: number[];
}) {
  const [zoom, setZoom] = useState(1);
  const lane = useRef<HTMLDivElement>(null);
  const [tileCount, setTileCount] = useState(8);
  const [windowStart, setWindowStart] = useState(0);
  const [stills, setStills] = useState<Record<string, ReelStill[]>>({});
  const width = Math.max(2, Math.ceil(editor.total_frames / zoom));
  const maxStart = Math.max(0, editor.total_frames - width);
  const start = Math.min(maxStart, windowStart);
  const end = Math.min(editor.total_frames, start + width);
  const count = end - start;
  const samples = useMemo(() => Array.from({ length: Math.min(tileCount, count) }, (_, index) => {
    const frame = start + Math.floor(index * count / Math.min(tileCount, count));
    const clip = clipAt(editor, frame);
    return { frame, source: sourceFrame(editor, frame), clip };
  }), [editor, start, count, tileCount]);
  const frames = [...new Set(samples.map((sample) => sample.source))].join(",");
  const font = editor.design.font;
  const exact = stills[font] ?? [];
  const missing = frames.split(",").filter((value) => value && !exact.some((still) => still.frame === Number(value))).join(",");

  useEffect(() => {
    if (!lane.current || typeof ResizeObserver === "undefined") return;
    const resize = new ResizeObserver(([entry]) => {
      setTileCount(Math.max(4, Math.min(22, Math.floor(entry.contentRect.width / 43))));
    });
    resize.observe(lane.current);
    return () => resize.disconnect();
  }, []);

  useEffect(() => {
    if (!missing) return;
    const request = new AbortController();
    const timeout = window.setTimeout(() => {
      getReelStills(id, missing, font, request.signal).then((next) => {
        if (!request.signal.aborted) setStills((current) => ({ ...current, [font]: [...(current[font] ?? []), ...next] }));
      }).catch(() => {});
    }, 160);
    return () => { request.abort(); window.clearTimeout(timeout); };
  }, [id, missing, font]);

  const percent = (value: number) => (value - start) / Math.max(1, count - 1) * 100;

  function seekFromPointer(event: PointerEvent<HTMLInputElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    onSeek(start + Math.round(ratio * (count - 1)));
  }
  const peaks = useMemo(() => Array.from({ length: 120 }, (_, index) => {
    const left = start + Math.floor(index * count / 120);
    const right = Math.min(end, start + Math.ceil((index + 1) * count / 120));
    let peak = 0;
    for (let position = left; position < right; position++) {
      peak = Math.max(peak, waveform[narrationFrame(editor, position)] ?? 0);
    }
    return peak;
  }), [count, editor, end, start, waveform]);
  return (
    <section className="reel-timeline" aria-label="Frame timeline">
      <div className="reel-timeline-toolbar">
        <span>Timeline</span>
        <label>Zoom <select value={zoom} onChange={(event) => {
          const next = Number(event.target.value);
          const nextWidth = Math.ceil(editor.total_frames / next);
          setWindowStart(Math.max(0, Math.min(editor.total_frames - nextWidth, frame - Math.floor(nextWidth / 2))));
          setZoom(next);
        }}><option value={1}>Fit</option><option value={2}>2×</option><option value={4}>4×</option><option value={8}>8×</option><option value={16}>16×</option></select></label>
      </div>
      <div className="reel-ruler" aria-hidden="true">
        {[0, 1, 2, 3, 4].map((tick) => <span key={tick}>{clock(Math.round(start + (count - 1) * tick / 4))}</span>)}
      </div>
      <div className="reel-filmstrip" ref={lane}>
        <div className="reel-frames" aria-hidden="true">
          {samples.map(({ frame: position, source, clip }) => {
            const still = exact.find((image) => image.frame === source) ?? nearest(
              font === "original" ? [...exact, ...editor.stills] : exact, source, clip.start, clip.end,
            );
            const caption = editor.captions.find((cue) => cue.start <= position / FPS && position / FPS < cue.end);
            return <div key={position}>{still && (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={still.url} alt="" draggable={false} />
            )}{caption && <span>{caption.text}</span>}</div>;
          })}
        </div>
        <div className="reel-waveform" aria-label="Narration waveform">
          {peaks.map((peak, index) => <i key={index} style={{ height: `${Math.max(6, Math.sqrt(peak) * 100)}%` }} />)}
        </div>
        {editor.clips.filter((clip) => clip.offset > start && clip.offset < end).map((clip) =>
          <span className="reel-cut" key={clip.id} style={{ left: `${percent(clip.offset)}%` }} />)}
        {frame >= start && frame < end && <span className="reel-playhead" style={{ left: `${percent(frame)}%` }} />}
        <input className="reel-scrub-overlay" type="range" min={start} max={end - 1} step={1}
          value={Math.max(start, Math.min(frame, end - 1))}
          aria-label="Scrub reel frame" aria-valuetext={`Frame ${frame + 1}, ${clock(frame)}`}
          onChange={(event) => onSeek(Number(event.target.value))}
          onPointerDown={(event) => {
            if (!event.isPrimary || event.button !== 0) return;
            event.preventDefault();
            event.currentTarget.focus({ preventScroll: true });
            event.currentTarget.setPointerCapture(event.pointerId);
            seekFromPointer(event);
          }}
          onPointerMove={(event) => {
            if (event.currentTarget.hasPointerCapture(event.pointerId)) seekFromPointer(event);
          }}
          onKeyDown={(event) => {
            if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
            event.preventDefault();
            const next = Math.min(editor.total_frames - 1, Math.max(0, frame + (event.key === "ArrowRight" ? 1 : -1)));
            if (next < start || next >= end) setWindowStart(Math.max(0, next - Math.floor(width / 2)));
            onSeek(next);
          }} />
      </div>
      <div className="reel-clip-lane" aria-label="Clips">
        {editor.clips.filter((clip) => clip.offset < end && clip.offset + clipDuration(clip) > start).map((clip) => {
          const dur = clipDuration(clip);
          const shot = editor.shot_plan?.shots.find((item) => item.shot_id === clip.scene_id);
          const headline = shot?.headline ?? output.scenes.find((scene) => scene.id === clip.scene_id)?.headline ?? clip.scene_id;
          return (
            <button key={clip.id} type="button" aria-pressed={selected === clip.id}
              style={{ flexGrow: Math.min(end, clip.offset + dur) - Math.max(start, clip.offset) }}
              onClick={() => { onSelect(clip.id); onSeek(Math.max(start, clip.offset)); }}>
              {shot?.locked ? "🔒 " : ""}{headline}{(clip.speed && clip.speed !== 1) ? ` (${clip.speed}×)` : ""}
            </button>
          );
        })}
      </div>
      {editor.tracks && editor.tracks.length > 0 && (
        <div className="reel-multitrack" role="region" aria-label="Multi-track timeline">
          {(["footage", "graphics", "titles", "narration", "music", "effects"] as const).map((trackName) => {
            const laneItems = editor.tracks!.filter((item) => item.lane === trackName);
            return (
              <div key={trackName} className="reel-track-row">
                <span className="reel-track-name">{trackName}</span>
                <div className="reel-track-bars">
                  {laneItems.map((item) => {
                    const visibleStart = Math.max(start, item.start_frame);
                    const visibleEnd = Math.min(end, item.end_frame);
                    if (visibleEnd <= visibleStart) return null;
                    const leftPct = ((visibleStart - start) / Math.max(1, count)) * 100;
                    const widthPct = ((visibleEnd - visibleStart) / Math.max(1, count)) * 100;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        className="reel-track-chip"
                        data-lane={trackName}
                        style={{ left: `${leftPct}%`, width: `${Math.max(2, widthPct)}%` }}
                        onClick={() => onSeek(item.start_frame)}
                      >
                        {item.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}
      {maxStart > 0 && <input className="html-reel-scrubber" type="range" min={0} max={maxStart}
        value={start} onChange={(event) => setWindowStart(Number(event.target.value))} aria-label="Scroll timeline" />}
    </section>
  );
}
