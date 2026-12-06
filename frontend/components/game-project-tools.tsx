"use client";

import { useState } from "react";
import Link from "next/link";
import type { HistoryItem } from "@/lib/game-projects";

export function GameDraftControls({ save, saving, history, restore, error }: {
  save: () => void; saving: boolean; history?: HistoryItem[]; restore: (revision: number) => void; error?: string;
}) {
  const [version, setVersion] = useState("");
  return <div className="game-project-tools">
    <button type="button" disabled={saving} onClick={save}>{saving ? "Saving…" : history?.length ? "Save revision" : "Save to Projects"}</button>
    {history?.length ? <>
      <span>Revision {history[0].revision} saved</span>
      <label>Revision history<select value={version} onChange={(event) => setVersion(event.target.value)}>
        <option value="">Select revision</option>
        {history.map(({ revision }) => <option key={revision} value={revision}>Revision {revision}</option>)}
      </select></label>
      <button type="button" disabled={!version} onClick={() => { restore(Number(version)); setVersion(""); }}>Load revision</button>
    </> : <Link href="/projects/">Projects</Link>}
    {error && <span role="alert">{error}</span>}
  </div>;
}

export function GameRevisionStatus({ job, cancel, error }: {
  job: { status: string; queue_seconds: number; error?: string } | null; cancel: () => void; error?: string;
}) {
  if (!job && !error) return null;
  const busy = job?.status === "queued" || job?.status === "running";
  return <div className="game-project-tools">
    {job && <span role="status">{job.status === "queued" ? `AI revision queued · ${Math.floor(job.queue_seconds)}s waiting` :
      job.status === "running" ? `AI revision running · ${Math.floor(job.queue_seconds)}s in queue` :
      job.status === "cancelled" ? "Revision canceled" : job.status === "failed" ? job.error : "AI revision ready"}</span>}
    {busy && <button type="button" onClick={cancel}>Cancel AI revision</button>}
    {error && <span role="alert">{error}</span>}
  </div>;
}
