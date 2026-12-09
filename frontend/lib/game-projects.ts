"use client";

import { useEffect, useState } from "react";
import type { ArcadeLevel } from "./arcade";
import { arcadeBuildPath } from "./arcade-build";
import { GameRequestError, gameRequest, type Game } from "./mini-game";

type Playable = Game | ArcadeLevel;
type LibraryKind = Playable["kind"] | "original";
export type HistoryItem = { revision: number; created: number };
type Saved = { id: string; revision: number; current: number; history: HistoryItem[]; game: Playable };
export type GameLibrary = {
  drafts: {
    id: string; title: string; kind: LibraryKind; revision: number; updated: number;
    thumbnail_url?: string | null; genre?: string | null;
  }[];
  shares: { id: string; title: string; kind: LibraryKind; draft: string | null; created: number }[];
};

export const isArcadeKind = (kind: Playable["kind"]) => kind === "platformer" || kind === "run-and-gun";
export const gameEditor = (kind: LibraryKind, id: string) => `${kind === "original" ? "/game/" : isArcadeKind(kind) ? "/arcade/" : "/puzzles/"}?draft=${id}`;
export const gamePlayer = (kind: LibraryKind, id: string) => `${kind === "original" ? "/game/" : isArcadeKind(kind) ? "/arcade/play/" : "/play/"}?game=${id}`;

export function useGameDraft() {
  const [draft, setDraft] = useState<Saved | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState("");

  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("draft");
    if (!id) { setLoading(false); return; }
    let active = true;
    gameRequest<Saved>(`drafts/${encodeURIComponent(id)}`).then((data) => {
      if (active) setDraft(data);
    }, (error: Error) => { if (active) setFailure(error.message); }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, []);

  async function save(game: Playable) {
    setFailure("");
    setSaving(true);
    try {
      const existing = draft?.game.kind === game.kind ? draft : null;
      const { id } = await (existing ? gameRequest<{ id: string }>(`drafts/${existing.id}`, { game, base_revision: existing.current }, "PUT") :
        gameRequest<{ id: string }>("drafts", game));
      const saved = await gameRequest<Saved>(`drafts/${id}`);
      setDraft(saved);
      const build = new URLSearchParams(window.location.search).get("build");
      const url = build && isArcadeKind(game.kind) ? arcadeBuildPath(build, id) : gameEditor(game.kind, id);
      window.history.replaceState(window.history.state, "", url);
      return saved;
    } catch (error) { setFailure((error as Error).message); }
    finally { setSaving(false); }
  }

  async function viewRevision(revision: number) {
    if (!draft) return;
    setFailure("");
    try {
      const saved = await gameRequest<Saved>(`drafts/${draft.id}?revision=${revision}`);
      return saved.game;
    } catch (error) { setFailure((error as Error).message); }
  }

  return { draft, loading, saving, failure, save, viewRevision };
}

export type GameTerminalEntry = { sequence: number; timestamp: number; stage: string; kind: string; text: string };
type Job<T> = { status: "queued" | "running" | "complete" | "failed" | "cancelled"; queue_seconds: number; game?: T; error?: string; events?: GameTerminalEntry[] };

function revisionKey(type: "arcade" | "puzzle", draftId?: string, buildId?: string) {
  return `link2reel:revision:${type}:${buildId ? `build:${buildId}` : draftId ?? "working"}`;
}

export async function queueGameRevision(type: "arcade" | "puzzle", game: Playable, source: string,
  options: { draftId?: string; buildId?: string; preserveTheme?: boolean } = {}) {
  const { id } = await gameRequest<{ id: string }>("improve", { game, source: source.slice(0, 8000), preserve_theme: options.preserveTheme ?? false });
  try { (options.buildId ? sessionStorage : localStorage).setItem(revisionKey(type, options.draftId, options.buildId), id); }
  catch { /* polling can continue in the current editor */ }
  return id;
}

export function useGameRevision<T extends Playable>(type: "arcade" | "puzzle", draftId?: string, buildId?: string) {
  const [ticket, setTicket] = useState<{ key: string; id: string } | null>(null);
  const [job, setJob] = useState<Job<T> | null>(null);
  const [starting, setStarting] = useState(false);
  const [failure, setFailure] = useState("");
  const key = revisionKey(type, draftId, buildId);
  const jobId = ticket?.key === key ? ticket.id : "";
  const storage = buildId ? "sessionStorage" : "localStorage";

  useEffect(() => {
    setJob(null);
    setFailure("");
    let id = "";
    try { id = window[storage].getItem(key) ?? ""; } catch { /* game design storage can be blocked */ }
    setTicket(id ? { key, id } : null);
  }, [key, storage]);

  useEffect(() => {
    if (!jobId) return;
    let timer: ReturnType<typeof setTimeout>;
    let active = true;
    let cursor = 0;
    let entries: GameTerminalEntry[] = [];
    async function poll() {
      try {
        const result = await gameRequest<Job<T>>(`improve/${jobId}?after=${cursor}`);
        if (!active) return;
        const batch = result.events ?? [];
        cursor = batch.at(-1)?.sequence ?? cursor;
        entries = [...entries, ...batch];
        setFailure("");
        setJob({ ...result, events: entries });
        if (batch.length === 100 || result.status === "queued" || result.status === "running") {
          timer = setTimeout(poll, batch.length === 100 ? 0 : 1250);
        }
      } catch (error) {
        if (!active) return;
        setFailure((error as Error).message);
        if (error instanceof GameRequestError && error.status === 404) {
          try { window[storage].removeItem(key); } catch { /* expired job can be discarded */ }
          setTicket(null);
          setJob(null);
        } else timer = setTimeout(poll, 4500);
      }
    }
    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, [jobId, key, storage]);

  async function start(game: T, source: string) {
    setFailure("");
    setStarting(true);
    try {
      const id = await queueGameRevision(type, game, source, { draftId, buildId });
      setJob({ status: "queued", queue_seconds: 0 });
      setTicket({ key, id });
    } catch (error) { setFailure((error as Error).message); }
    finally { setStarting(false); }
  }

  async function cancel() {
    try {
      await gameRequest(`improve/${jobId}`, undefined, "DELETE");
      setTicket(null);
      try { window[storage].removeItem(key); } catch { /* the server canceled the job */ }
      setJob({ status: "cancelled", queue_seconds: job?.queue_seconds ?? 0, events: job?.events });
    } catch (error) { setFailure((error as Error).message); }
  }

  function dismiss() {
    try { window[storage].removeItem(key); } catch { /* browser storage can be blocked */ }
    setJob(null);
    setTicket(null);
  }

  return { job, starting, failure, busy: !!jobId && (!job || job.status === "queued" || job.status === "running"), start, cancel, dismiss };
}
