"use client";

import { useEffect, useState } from "react";
import type { ArcadeLevel } from "./arcade";
import { GameRequestError, gameRequest, type Game } from "./mini-game";

type Playable = Game | ArcadeLevel;
export type HistoryItem = { revision: number; created: number };
type Saved = { id: string; revision: number; current: number; history: HistoryItem[]; game: Playable };
export type GameLibrary = {
  drafts: { id: string; title: string; kind: Playable["kind"]; revision: number; updated: number }[];
  shares: { id: string; title: string; kind: Playable["kind"]; draft: string | null; created: number }[];
};

export const isArcadeKind = (kind: Playable["kind"]) => kind === "platformer" || kind === "run-and-gun";
export const gameEditor = (kind: Playable["kind"], id: string) => `${isArcadeKind(kind) ? "/arcade/" : "/puzzles/"}?draft=${id}`;
export const gamePlayer = (kind: Playable["kind"], id: string) => `${isArcadeKind(kind) ? "/arcade/play/" : "/play/"}?game=${id}`;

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
      window.history.replaceState(window.history.state, "", gameEditor(game.kind, id));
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

type Job<T> = { status: "queued" | "running" | "complete" | "failed" | "cancelled"; queue_seconds: number; game?: T; error?: string };

export function useGameRevision<T extends Playable>(type: "arcade" | "puzzle", draftId?: string) {
  const [jobId, setJobId] = useState("");
  const [job, setJob] = useState<Job<T> | null>(null);
  const [starting, setStarting] = useState(false);
  const [failure, setFailure] = useState("");
  const key = `link2reel:revision:${type}:${draftId ?? "working"}`;

  useEffect(() => {
    setJob(null);
    setFailure("");
    try { setJobId(localStorage.getItem(key) ?? ""); } catch { setJobId(""); }
  }, [key]);

  useEffect(() => {
    if (!jobId) return;
    let timer: ReturnType<typeof setTimeout>;
    let active = true;
    async function poll() {
      try {
        const result = await gameRequest<Job<T>>(`improve/${jobId}`);
        if (!active) return;
        setFailure("");
        setJob(result);
        if (result.status === "queued" || result.status === "running") timer = setTimeout(poll, 1700);
      } catch (error) {
        if (!active) return;
        setFailure((error as Error).message);
        if (error instanceof GameRequestError && error.status === 404) {
          try { localStorage.removeItem(key); } catch { /* expired job can be discarded */ }
          setJobId("");
          setJob(null);
        } else timer = setTimeout(poll, 4500);
      }
    }
    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, [jobId, key]);

  async function start(game: T, source: string) {
    setFailure("");
    setStarting(true);
    try {
      const { id } = await gameRequest<{ id: string }>("improve", { game, source: source.slice(0, 8000) });
      try { localStorage.setItem(key, id); } catch { /* polling can still proceed */ }
      setJob({ status: "queued", queue_seconds: 0 });
      setJobId(id);
    } catch (error) { setFailure((error as Error).message); }
    finally { setStarting(false); }
  }

  async function cancel() {
    try {
      await gameRequest(`improve/${jobId}`, undefined, "DELETE");
      setJobId("");
      try { localStorage.removeItem(key); } catch { /* the server cancelled the job */ }
      setJob({ status: "cancelled", queue_seconds: job?.queue_seconds ?? 0 });
    } catch (error) { setFailure((error as Error).message); }
  }

  function dismiss() {
    try { localStorage.removeItem(key); } catch { /* browser storage can be blocked */ }
    setJob(null);
    setJobId("");
  }

  return { job, starting, failure, busy: !!jobId && (!job || job.status === "queued" || job.status === "running"), start, cancel, dismiss };
}
