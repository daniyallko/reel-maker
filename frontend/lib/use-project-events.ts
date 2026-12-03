"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, getProject } from "./api";
import type { AgentStatusEvent, StudioAsset, StudioOutput, StudioProjectSnapshot } from "./types";

export function mergeStudioAssets(current: StudioAsset[], incoming: StudioAsset[]): StudioAsset[] {
  const assets = new Map(current.map((asset) => [asset.id, asset]));
  incoming.forEach((asset) => assets.set(asset.id, asset));
  return [...assets.values()];
}

export type ConnectionState = "connecting" | "live" | "stale" | "closed";

function isTerminal(status: StudioProjectSnapshot["status"]) {
  return status === "complete" || status === "failed" || status === "cancelled";
}

function readEvent(data: string, id: string): AgentStatusEvent<StudioOutput, StudioAsset> | null {
  try {
    const event = JSON.parse(data);
    if (event?.project_id !== id || !Number.isSafeInteger(event.id) || event.id < 1 ||
        typeof event.agent !== "string" || typeof event.message !== "string" ||
        !["pending", "running", "complete", "failed", "cancelled"].includes(event.status) ||
        !Number.isFinite(event.progress) || !Number.isFinite(event.timestamp) ||
        (event.assets != null && !Array.isArray(event.assets))) return null;
    return event;
  } catch {
    return null;
  }
}

export function useProjectEvents(id: string) {
  const [snapshot, setSnapshot] = useState<StudioProjectSnapshot | null>(null);
  const [error, setError] = useState("");
  const [notFound, setNotFound] = useState(false);
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [attempt, setAttempt] = useState(0);

  const retry = useCallback(() => {
    setSnapshot(null);
    setError("");
    setNotFound(false);
    setConnection("connecting");
    setAttempt((value) => value + 1);
  }, []);

  useEffect(() => {
    let active = true;
    let events: EventSource | null = null;
    let reconcileTimer: number | undefined;
    let sequence = 0;

    async function sync(first = false) {
      try {
        const project = await getProject(id);
        if (!active) return null;
        const latestSequence = project.events.at(-1)?.id ?? 0;
        if (latestSequence >= sequence) {
          sequence = latestSequence;
          setSnapshot(project);
        }
        if (isTerminal(project.status)) {
          setConnection("closed");
          events?.close();
        }
        return project;
      } catch (cause) {
        if (active && first) {
          setNotFound(cause instanceof ApiError && cause.status === 404);
          setError(cause instanceof Error ? cause.message : "Project could not be loaded.");
        }
        return null;
      }
    }

    function resync() {
      if (reconcileTimer !== undefined) return;
      reconcileTimer = window.setTimeout(async () => {
        reconcileTimer = undefined;
        const project = await sync();
        if (active && (!project || !isTerminal(project.status)) && events?.readyState === EventSource.CLOSED) {
          void connect();
        }
      }, 1500);
    }

    async function connect() {
      const project = await sync(events === null);
      if (!active || !project || isTerminal(project.status)) return;
      events = new EventSource(`/api/studio/projects/${id}/events?after=${sequence}`);
      events.onopen = () => {
        if (!active) return;
        setConnection("live");
        void sync();
      };
      events.onerror = () => {
        if (!active) return;
        setConnection("stale");
        resync();
      };
      events.onmessage = (message) => {
        if (!active) return;
        const event = readEvent(message.data, id);
        if (!event || event.id > sequence + 1) {
          resync();
          return;
        }
        if (event.id <= sequence) return;
        sequence = event.id;
        const terminal = event.agent === "premiere" && event.status === "complete"
          ? "complete" : event.agent === "pipeline" && (event.status === "failed" || event.status === "cancelled")
            ? event.status : undefined;
        setSnapshot((current) => {
          if (!current) return current;
          const output = event.payload?.output ?? current.output;
          return {
            ...current,
            assets: event.assets ? mergeStudioAssets(current.assets, event.assets) : current.assets,
            output,
            events: [...current.events, event],
            status: terminal ?? current.status,
            error: terminal === "failed" || terminal === "cancelled" ? event.message : current.error,
            can_cancel: terminal ? false : current.can_cancel,
            can_resume: event.payload?.can_resume === true || current.can_resume,
          };
        });
        if (terminal) {
          setConnection("closed");
          events?.close();
        }
      };
    }

    void connect();
    return () => {
      active = false;
      if (reconcileTimer !== undefined) window.clearTimeout(reconcileTimer);
      events?.close();
    };
  }, [id, attempt]);

  return { snapshot, error, notFound, connection, retry };
}
