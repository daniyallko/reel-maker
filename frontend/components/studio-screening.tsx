"use client";

import { ArrowClockwise, XCircle } from "@phosphor-icons/react";
import { useState } from "react";
import { cancelReel, resumeReel } from "@/lib/api";
import type { StudioProjectSnapshot } from "@/lib/types";
import type { ConnectionState } from "@/lib/use-project-events";
import { DEFAULT_SETTINGS } from "@/lib/glyph-animals";
import { GlyphCanvas } from "./glyph-canvas";
import { Button } from "./ui";
import { BuildTerminal } from "./build-terminal";

const AGENTS = [
  ["harvester", "Web Harvester"],
  ["brief_editor", "Brief Editor"],
  ["researcher", "Story Researcher"],
  ["scriptwriter", "Narrative Scriptwriter"],
  ["fact_checker", "Claim Review"],
  ["nano_visuals", "Scene Asset Director"],
  ["voice_studio", "Narration Studio"],
  ["motion_coder", "Motion Director"],
  ["vision_director", "Vision Director"],
  ["renderer", "30fps Renderer"],
  ["qa_critic", "QA Critic"],
] as const;

export function StudioScreening({ project, connection, onRetry, error }: { project: StudioProjectSnapshot | null; connection: ConnectionState; onRetry: () => void; error?: string }) {
  const [resuming, setResuming] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [resumeError, setResumeError] = useState("");
  const events = project?.events ?? [];
  const latest = events.at(-1);
  const progress = latest?.progress ?? 0;
  const audioPreview = [...events].reverse().find((event) => typeof event.payload?.preview_url === "string")?.payload?.preview_url as string | undefined;
  const current = events.at(-1);
  const currentLabel = current?.agent === "pipeline" ? "Pipeline" : AGENTS.find(([id]) => id === current?.agent)?.[1] ?? "Studio preparation";
  const sourceTitle = project?.source_title || project?.source_url || "Preparing your source";
  const isWebSource = Boolean(project?.source_url.startsWith("http://") || project?.source_url.startsWith("https://"));
  const connectionLabel = project?.status === "cancelled" ? "Generation cancelled"
    : project?.status === "failed" ? "Production stopped" : connection === "live" ? "Live production" : connection === "stale" ? "Reconnecting to live updates" : connection === "closed" ? "Production review closed" : "Connecting to the studio";

  async function cancel() {
    if (!project) return;
    setCancelling(true);
    setResumeError("");
    try {
      await cancelReel(project.id);
      onRetry();
    } catch (cause) {
      setResumeError((cause as Error).message);
    } finally {
      setCancelling(false);
    }
  }

  async function retry(asDraft = false) {
    if (!project?.can_resume) {
      onRetry();
      return;
    }
    setResuming(true);
    setResumeError("");
    try {
      if (asDraft) await resumeReel(project.id, true);
      else await resumeReel(project.id);
      onRetry();
    } catch (cause) {
      setResumeError((cause as Error).message);
    } finally {
      setResuming(false);
    }
  }

  return (
    <div className="glyph-page">
      <GlyphCanvas species="moth" settings={DEFAULT_SETTINGS} />
      <div className="glyph-page-content">
        <div className="screening-heading mb-8 border-b border-white/10 pb-6">
          <p className="mono mb-3 text-[11px] tracking-[.14em] text-white/55">{connectionLabel.toUpperCase()} / {Math.round(progress)}%</p>
          <h1 className="text-3xl font-medium tracking-tight sm:text-4xl">Building your cinematic reel</h1>
          <p className="mt-3 max-w-full break-words text-sm text-white/55">
            {isWebSource ? <a href={project?.source_url} target="_blank" rel="noopener noreferrer" className="underline decoration-white/30 underline-offset-4">{sourceTitle}</a> : sourceTitle}
          </p>
          <div className="mt-5 h-px bg-white/15" role="progressbar" aria-label="Studio production progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress)}>
            <div className="h-full origin-left bg-white transition-transform duration-500" style={{ transform: `scaleX(${progress / 100})` }} />
          </div>
          <p className="sr-only" role="status" aria-live="polite">{latest?.message ?? "Connecting to the studio"}</p>
          {project?.can_cancel && <Button className="mt-5" disabled={cancelling} onClick={cancel}>
            {cancelling ? "Cancelling…" : "Cancel generation"}
          </Button>}
          {project?.can_cancel && resumeError && <p role="alert">{resumeError}</p>}
        </div>

        <>
          {project?.error || error ? (
            <section className="studio-panel mx-auto mb-6 max-w-2xl p-6 text-center" role="alert">
              <XCircle size={30} className="mx-auto mb-4 text-white" aria-hidden="true" />
              <h2 className="text-2xl">{project?.status === "cancelled" ? "Generation cancelled" : "The reel jammed."}</h2>
              <p className="mt-3 text-sm leading-6 text-white/55">{project?.error || error}</p>
              <Button className="mt-5" disabled={resuming} onClick={() => retry()}><ArrowClockwise size={17} aria-hidden="true" />
                {resuming ? "Resuming…" : project?.can_resume ? "Resume generation" : "Reconnect"}</Button>
              {project?.can_resume && project.status === "failed" && project.quality_mode === "strict" &&
                <Button className="mt-5 ml-2" disabled={resuming} onClick={() => retry(true)}>Generate draft</Button>}
              {resumeError && <p className="mt-3 text-sm">{resumeError}</p>}
            </section>
          ) : null}
          <div className="screening-workbench">
            <div className="screening-terminal">
              <p className="screening-stage">{currentLabel}</p>
              {project?.id ? (project.can_view_terminal === false ? <p role="status">{latest?.message}</p>
                : <BuildTerminal key={project.id} id={project.id} latest={latest?.message} />)
                : <p role="status">Waiting for the backend to accept this project…</p>}
            </div>
            <section id="source-assets" className="studio-panel p-4 sm:p-5" aria-label="Source asset contact sheet">
              <div className="mb-4 flex items-end justify-between gap-3">
                <div>
                  <p className="mono text-[11px] text-white/55">SOURCE CONTACT SHEET</p>
                  <h2 className="mt-1 text-xl">Source assets</h2>
                </div>
                <span className="metadata">{project?.assets.length ?? 0} ASSETS</span>
              </div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                {project?.assets.map((asset) => (
                  <figure key={asset.id} className="relative aspect-[4/3] overflow-hidden rounded-lg border border-white/10 bg-black/45">
                    {asset.kind === "video" ? (
                      <video src={asset.url} className="size-full object-cover" muted playsInline controls aria-label={asset.label} />
                    ) : (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img src={asset.url} alt={asset.label} className="size-full object-cover" loading="lazy" />
                    )}
                    <figcaption className="absolute inset-x-0 bottom-0 bg-black/75 px-2 py-1.5 text-[11px] text-white/75">{asset.label}</figcaption>
                  </figure>
                ))}
                {!project?.assets.length && <p className="col-span-full text-sm text-white/65">Source assets appear here as they are ready.</p>}
              </div>
              {audioPreview && (
                <div className="mt-4 border-t border-white/10 pt-4">
                  <p className="mono mb-2 text-[11px] text-white/45">NARRATION PREVIEW</p>
                  <audio src={audioPreview} controls className="h-11 w-full">Your browser does not support audio playback.</audio>
                </div>
              )}
            </section>

          </div>
        </>
      </div>
    </div>
  );
}
