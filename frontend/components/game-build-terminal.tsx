"use client";

import { useEffect, useRef } from "react";
import type { BuildEntry } from "@/lib/arcade-build";

export function GameBuildTerminal({ entries, status, title = "Game build log" }: { entries: BuildEntry[]; status: "Building" | "Auto-continuing" | "Opening preview" | "Ready" | "Failed" | "Canceled"; title?: string }) {
  const log = useRef<HTMLDivElement>(null);
  const live = status === "Building" || status === "Auto-continuing" || status === "Opening preview";
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [entries]);

  return <section className="build-terminal game-build-terminal" aria-label={title}>
    <header className="build-terminal-toolbar"><h2>{title}</h2><span className="build-terminal-status" role="status">{status}</span></header>
    <div ref={log} className="build-terminal-output" role="log" aria-label="Game terminal output" aria-live={live ? "polite" : "off"} tabIndex={0}>
      {entries.map((entry, i) => <div key={i} className="build-terminal-entry" data-kind={entry.error ? "error" : entry.kind ?? "status"}>
        <span>{new Date(entry.at).toLocaleTimeString()} · {entry.stage}</span><code>{entry.text}</code>
      </div>)}
    </div>
  </section>;
}
