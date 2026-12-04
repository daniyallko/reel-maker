"use client";

import { useEffect, useRef, useState } from "react";

type Entry = {
  sequence: number;
  timestamp: number;
  attempt_id: string;
  stage: string;
  kind: "status" | "command" | "output" | "result" | "exit" | "error";
  stream: string;
  text: string;
};

export function BuildTerminal({ id, latest }: { id: string; latest?: string }) {
  const log = useRef<HTMLDivElement>(null);
  const cursor = useRef(0);
  const [rows, setRows] = useState<Entry[]>([]);
  const [status, setStatus] = useState("Connecting");
  const [follow, setFollow] = useState(true);
  const [attempt, setAttempt] = useState("");
  const [filter, setFilter] = useState("all");
  const [stage, setStage] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (typeof EventSource === "undefined") return;
    cursor.current = 0;
    setRows([]);
    setStatus("Connecting");
    const source = new EventSource(`/api/studio/projects/${encodeURIComponent(id)}/terminal`);
    let pending: Entry[] = [];
    let flush: ReturnType<typeof setTimeout> | undefined;
    source.onopen = () => setStatus("Live");
    source.onerror = () => setStatus(source.readyState === EventSource.CLOSED ? "Unavailable" : "Reconnecting");
    source.addEventListener("gap", () => setNotice("Older log entries have expired."));
    source.onmessage = ({ data }) => {
      try {
        const entry = JSON.parse(data) as Entry;
        if (!Number.isSafeInteger(entry.sequence) || entry.sequence <= cursor.current ||
            typeof entry.text !== "string" || typeof entry.attempt_id !== "string") return;
        cursor.current = entry.sequence;
        pending.push(entry);
        flush ??= setTimeout(() => {
          const incoming = pending;
          pending = [];
          flush = undefined;
          setRows((current) => [...current, ...incoming].slice(-2500));
        }, 100);
      } catch {
        setNotice("A build log entry could not be read.");
      }
    };
    return () => {
      source.close();
      clearTimeout(flush);
    };
  }, [id]);

  const attempts = [...new Set(rows.map((row) => row.attempt_id))];
  const stages = [...new Set(rows.map((row) => row.stage))];
  const visible = rows.filter((row) => (!attempt || row.attempt_id === attempt) &&
    (!stage || row.stage === stage) && (filter === "all" || row.kind === filter));

  useEffect(() => {
    if (follow && log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [rows, follow, attempt, filter, stage]);

  return (
    <section className="build-terminal studio-panel" aria-label="Build log" data-build-terminal>
      <header className="build-terminal-toolbar">
        <h2>Build log</h2>
        <span role="status" className="build-terminal-status">{status}</span>
        <label>Show
          <select value={filter} onChange={(event) => setFilter(event.target.value)}>
            <option value="all">All activity</option>
            <option value="command">Commands</option>
            <option value="result">Results</option>
            <option value="error">Errors</option>
          </select>
        </label>
        {stages.length > 1 && <label>Stage
          <select value={stage} onChange={(event) => setStage(event.target.value)}>
            <option value="">All stages</option>
            {stages.map((value) => <option key={value} value={value}>{value.replaceAll("_", " ")}</option>)}
          </select>
        </label>}
        {attempts.length > 1 && <label>Attempt
          <select value={attempt} onChange={(event) => setAttempt(event.target.value)}>
            <option value="">All attempts</option>
            {attempts.map((value, index) => <option key={value} value={value}>
              {value.startsWith("export-") ? "Export" : value.startsWith("edit-") ? "Edit" : "Build"} {index + 1}
            </option>)}
          </select>
        </label>}
        <button type="button" aria-pressed={follow} onClick={() => setFollow(!follow)}>{follow ? "Pause scrolling" : "Follow latest"}</button>
        <button type="button" disabled={visible.length === 0} onClick={async () => {
          try {
            await navigator.clipboard.writeText(visible.map((row) => `[${row.stage}] ${row.text}`).join("\n"));
            setNotice("Visible log copied.");
          } catch {
            setNotice("Select the log text to copy it.");
          }
        }}>Copy</button>
      </header>
      <div className="build-terminal-output" ref={log} tabIndex={0} aria-label="Terminal output"
        onWheel={(event) => { if (event.deltaY < 0) setFollow(false); }}>
        {visible.length ? visible.slice(follow ? -400 : -2500).map((row) => (
          <div className="build-terminal-entry" key={row.sequence} data-kind={row.kind}>
            <span>{new Date(row.timestamp * 1000).toLocaleTimeString()} · {row.stage.replaceAll("_", " ")}</span>
            <code>{row.kind === "command" ? "$ " : ""}{row.text}</code>
          </div>
        )) : <p>{latest || (status === "Unavailable" ? "Build log access is unavailable." : "Waiting for backend activity…")}</p>}
      </div>
      {notice && <p className="build-terminal-status" role="status">{notice}</p>}
    </section>
  );
}
