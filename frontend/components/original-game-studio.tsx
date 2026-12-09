"use client";

import { STUDIO_NAME } from "@/lib/branding";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { OriginalBuildStatus, OriginalDraft, OriginalGame } from "@/lib/original-game";
import { gameRequest, GameRequestError } from "@/lib/mini-game";
import type { BuildEntry } from "@/lib/arcade-build";
import { GameBuildTerminal } from "./game-build-terminal";
import { Html5GamePlayer } from "./html5-game-player";

const LABELS: Record<string, string> = {
  sources: "Sources",
  game_blueprint: "Architecture",
  game_studio: "Engineering",
  playtest: "Playwright QA",
  visual_review: "Visual Critic",
  repair: "Polish",
  package: "Bundle",
  build: "Build",
  resume: "Auto-continue",
};

export function OriginalGameStudio() {
  const params = useSearchParams();
  const build = params.get("build");
  const draft = params.get("draft");
  const game = params.get("game");
  const ids = [build, draft, game].filter((value) => value !== null);
  const valid = ids.length === 1 && /^[A-Za-z0-9_-]{22}$/.test(ids[0]);
  return (
    <div className="arcade-screen">
      <nav className="arcade-nav" aria-label="Studio">
        <Link href="/">{STUDIO_NAME}</Link>
        <div><Link href="/">New game</Link><Link href="/projects/">Projects</Link></div>
      </nav>
      <main className="arcade-workspace original-workspace">
        {!valid ? <p role="alert">Choose a game from Projects or start a new build.</p> :
          build ? <BuildScreen key={build} id={build} /> :
          draft ? <StoredGame key={draft} id={draft} draft /> : <StoredGame key={game} id={game!} />}
      </main>
    </div>
  );
}

function BuildScreen({ id }: { id: string }) {
  const [result, setResult] = useState<OriginalBuildStatus | null>(null);
  const [entries, setEntries] = useState<BuildEntry[]>([]);
  const [game, setGame] = useState<OriginalGame | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [working, setWorking] = useState(false);
  const [clock, setClock] = useState(Date.now);
  const [error, setError] = useState("");
  const [frame, setFrame] = useState<"opening" | "ready" | "failed">("opening");

  useEffect(() => {
    let active = true;
    let cursor = 0;
    let terminal: ReturnType<typeof setTimeout>;
    let history: BuildEntry[] = [];
    async function poll() {
      try {
        const next = await gameRequest<OriginalBuildStatus>("builds/" + id + "?after=" + cursor);
        if (!active) return;
        cursor = next.events.at(-1)?.sequence ?? cursor;
        history = history.concat(next.events.map((event) => ({
          stage: LABELS[event.stage] ?? event.stage,
          text: event.text,
          at: event.timestamp * 1000,
          error: event.kind === "error",
          kind: event.kind,
        })));
        setEntries(history);
        setResult(next);
        setError("");
        if (next.events.length === 100 || next.status === "queued" || next.status === "running") {
          terminal = setTimeout(poll, next.events.length === 100 ? 0 : 1400);
        } else if (next.status === "complete") {
          const packageData = await gameRequest<OriginalGame>("builds/" + id + "/package");
          if (active) setGame(packageData);
        }
      } catch (failure) {
        if (!active) return;
        setError((failure as Error).message);
        if (!(failure instanceof GameRequestError) || failure.status >= 500) terminal = setTimeout(poll, 3500);
      }
    }
    void poll();
    return () => { active = false; clearTimeout(terminal); };
  }, [id, refresh]);

  const onFrame = useCallback((ready: boolean) => setFrame(ready ? "ready" : "failed"), []);
  const state = result?.status;
  const retryable = (state === "failed" || state === "cancelled") && result?.can_retry !== false;
  const active = state === "queued" || state === "running";
  const retryAt = state === "queued" ? result?.retry_at : null;
  const retrySeconds = retryAt ? Math.max(0, Math.ceil(retryAt - clock / 1000)) : 0;
  const start = result?.started_at ?? result?.queued_at;

  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setClock(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [active]);

  async function change(action: "cancel" | "retry") {
    setWorking(true);
    setError("");
    try {
      if (action === "cancel") await gameRequest("builds/" + id, undefined, "DELETE");
      else await gameRequest("builds/" + id + "/retry", {});
      setResult(null);
      setRefresh((value) => value + 1);
    } catch (failure) { setError((failure as Error).message); }
    finally { setWorking(false); }
  }

  const status = state === "failed" || frame === "failed" ? "Failed" : state === "cancelled" ? "Canceled" :
    state === "complete" ? (frame === "ready" ? "Ready" : "Opening preview") :
      retryAt ? "Auto-continuing" : "Building";
  const finalEntries = frame === "ready"
    ? [...entries, { stage: "Preview", text: "First frame drawn. The game is ready to play.", at: Date.now() }]
    : entries;

  return <>
    {!game && <header className="hero-copy arcade-heading"><h1>Creating your game</h1>
      <p>{retryAt ? "Your build will continue automatically." :
        state === "queued" ? "Waiting for the Antigravity studio worker." :
        state === "running" ? "Architecting, building, playtesting, and visually verifying your game." :
          retryable ? "This build can be retried." : "Opening this build."}</p></header>}
    <GameBuildTerminal entries={finalEntries} status={status} />
    {retryAt ? <p className="original-control-help">
      Auto-continue {result?.automatic_retries}/{result?.automatic_retry_limit} · {retrySeconds ? "Resuming in " + retrySeconds + "s" : "Waiting for the worker"}
    </p> : active && start != null && <p className="original-control-help">Attempt {result?.attempt} · {Math.max(0, Math.floor(clock / 1000 - start))}s {state === "queued" ? "in queue" : "running"}</p>}
    {result?.error && !retryAt && <p role="alert" className="arcade-message arcade-error">{result.error}</p>}
    {error && <p role="alert" className="arcade-message arcade-error">{error}</p>}
    {(state === "queued" || state === "running") && <div className="arcade-toolbar"><button type="button" disabled={working} onClick={() => void change("cancel")}>Cancel build</button></div>}
    {retryable && <div className="arcade-toolbar"><button type="button" disabled={working} onClick={() => void change("retry")}>Retry build</button></div>}
    {game && <PackageView game={game} buildId={id} initialDraftId={result?.draft ?? undefined} onFrame={onFrame} />}
  </>;
}

function StoredGame({ id, draft }: { id: string; draft?: boolean }) {
  const [data, setData] = useState<OriginalGame | null>(null);
  const [saved, setSaved] = useState<OriginalDraft | null>(null);
  const [failure, setFailure] = useState("");
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  const [loadedRevision, setLoadedRevision] = useState<number | null>(null);

  const reload = useCallback(() => {
    setLoadedRevision(null);
    setRevision((current) => current + 1);
  }, []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setFailure("");
    if (draft) {
      const query = loadedRevision === null ? "" : "?revision=" + loadedRevision;
      gameRequest<OriginalDraft>("drafts/" + id + query).then((value) => {
        if (!active) return;
        if (value.game.kind !== "original" || value.game.version !== 3) throw new Error("This game uses an earlier incompatible format.");
        setSaved(value);
        setData(value.game);
      }).catch((error: Error) => { if (active) setFailure(error.message); }).finally(() => { if (active) setLoading(false); });
    } else {
      gameRequest<OriginalGame>("published/" + id).then((value) => {
        if (active && value.kind === "original" && value.version === 3) setData(value);
        else if (active) setFailure("This shared game uses an earlier incompatible format.");
      }, (error: Error) => { if (active) setFailure(error.message); }).finally(() => { if (active) setLoading(false); });
    }
    return () => { active = false; };
  }, [id, draft, revision, loadedRevision]);

  if (loading) return <p role="status">Opening game…</p>;
  if (failure) return <p role="alert">{failure}</p>;
  if (!data) return null;
  return <PackageView game={data} saved={saved ?? undefined} reload={reload} selectRevision={setLoadedRevision} />;
}

function PackageView({ game, buildId, initialDraftId, saved, reload, selectRevision, onFrame }: {
  game: OriginalGame; buildId?: string; initialDraftId?: string; saved?: OriginalDraft; reload?: () => void;
  selectRevision?: (revision: number | null) => void; onFrame?: (ready: boolean) => void;
}) {
  const [draftId, setDraftId] = useState(initialDraftId);
  const [share, setShare] = useState("");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [instructions, setInstructions] = useState("");
  const [reviseJobId, setReviseJobId] = useState<string | null>(null);
  const [reviseEntries, setReviseEntries] = useState<BuildEntry[]>([]);
  const [reviseStatus, setReviseStatus] = useState<"Building" | "Auto-continuing" | "Ready" | "Failed" | "Canceled">("Building");

  useEffect(() => {
    setShare("");
  }, [game.build_id]);

  useEffect(() => {
    if (!reviseJobId) return;
    let active = true;
    let cursor = 0;
    let timer: ReturnType<typeof setTimeout>;
    let history: BuildEntry[] = [];
    async function pollRevision() {
      try {
        const next = await gameRequest<OriginalBuildStatus>("builds/" + reviseJobId + "?after=" + cursor);
        if (!active) return;
        cursor = next.events.at(-1)?.sequence ?? cursor;
        history = history.concat(next.events.map((event) => ({
          stage: LABELS[event.stage] ?? event.stage,
          text: event.text,
          at: event.timestamp * 1000,
          error: event.kind === "error",
          kind: event.kind,
        })));
        setReviseEntries(history);
        setError("");
        if (next.events.length === 100 || next.status === "queued" || next.status === "running") {
          setReviseStatus(next.retry_at ? "Auto-continuing" : "Building");
          timer = setTimeout(pollRevision, next.events.length === 100 ? 0 : 1200);
        } else if (next.status === "complete") {
          setReviseStatus("Ready");
          setReviseJobId(null);
          setEditOpen(false);
          setInstructions("");
          setShare("");
          reload?.();
        } else {
          setReviseStatus(next.status === "cancelled" ? "Canceled" : "Failed");
          setError(next.error || "The revision did not pass verification.");
          setReviseJobId(null);
        }
      } catch (failure) {
        if (!active) return;
        setError((failure as Error).message);
        if (!(failure instanceof GameRequestError) || failure.status >= 500) {
          timer = setTimeout(pollRevision, 3500);
        } else {
          setReviseJobId(null);
        }
      }
    }
    void pollRevision();
    return () => { active = false; clearTimeout(timer); };
  }, [reviseJobId, reload]);

  async function operation(action: () => Promise<void>) {
    setWorking(true);
    setError("");
    try { await action(); }
    catch (failure) { setError((failure as Error).message); }
    finally { setWorking(false); }
  }

  function save() {
    return operation(async () => {
      const data = await gameRequest<{ id: string }>("builds/" + buildId + "/save", {});
      setDraftId(data.id);
    });
  }

  function publish() {
    return operation(async () => {
      const data = await gameRequest<{ id: string }>("original/share", saved ? { draft: saved.id } : { build: buildId });
      setShare(new URL("/game/?game=" + encodeURIComponent(data.id), window.location.origin).href);
    });
  }

  function submitRevision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!saved || !instructions.trim() || reviseJobId) return;
    const requestKey = Array.from(crypto.getRandomValues(new Uint8Array(16)), (v) => v.toString(16).padStart(2, "0")).join("");
    return operation(async () => {
      setReviseEntries([]);
      setReviseStatus("Building");
      const res = await gameRequest<{ id: string }>("original/drafts/" + saved.id + "/revise", {
        base_revision: saved.current,
        instructions: instructions.trim(),
        request_key: requestKey,
      });
      setReviseJobId(res.id);
    });
  }

  function cancelRevision() {
    if (!reviseJobId) return;
    const jobId = reviseJobId;
    return operation(async () => {
      await gameRequest("builds/" + jobId, undefined, "DELETE");
      setReviseStatus("Canceled");
      setReviseJobId(null);
    });
  }

  return <>
    <header className="hero-copy arcade-heading">
      <h1>{game.title}</h1>
      <p>{game.objective}</p>
      <p>{game.premise}</p>
    </header>
    <Html5GamePlayer game={game} onFrame={onFrame} />
    {(buildId || saved) && <div className="arcade-toolbar">
      {buildId && !draftId && <button type="button" disabled={working} onClick={() => void save()}>Save to Projects</button>}
      {draftId && <Link href={"/game/?draft=" + draftId}>Open saved draft</Link>}
      {saved && <button type="button" onClick={() => setEditOpen((value) => !value)}>{editOpen ? "Close AI editor" : "Edit with AI"}</button>}
      <button type="button" disabled={working || (saved != null && saved.revision !== saved.current)} onClick={() => void publish()}>Share game</button>
    </div>}
    {saved && <label className="original-revision-field">Saved revision <select value={saved.revision}
      onChange={(event) => selectRevision?.(Number(event.target.value))}>{saved.history.map((item) =>
        <option key={item.revision} value={item.revision}>Revision {item.revision}</option>)}</select></label>}
    {share && <div className="arcade-share"><label>Shareable link<input value={share} readOnly onFocus={(event) => event.target.select()} /></label>
      <a href={share} target="_blank" rel="noreferrer">Open shared game ↗</a></div>}
    {error && <p role="alert" className="arcade-message arcade-error">{error}</p>}
    {reviseEntries.length > 0 && <GameBuildTerminal title="AI revision log" entries={reviseEntries} status={reviseStatus} />}
    {reviseJobId && <div className="arcade-toolbar"><button type="button" disabled={working} onClick={() => void cancelRevision()}>Cancel revision</button></div>}
    {editOpen && saved && <form className="arcade-editor glass html5-revise" onSubmit={(event) => void submitRevision(event)}>
      <fieldset disabled={working || Boolean(reviseJobId) || saved.revision !== saved.current}>
        <label>Describe improvements
          <textarea rows={3} value={instructions} onChange={(e) => setInstructions(e.target.value)}
            placeholder="Add a second weapon, boss phases, tighter jump acceleration, or brighter particle trails…" required minLength={3} maxLength={8000} />
        </label>
        <button type="submit" disabled={working || Boolean(reviseJobId) || saved.revision !== saved.current}>Build revision</button>
      </fieldset>
      {saved.revision !== saved.current && <p>Select the latest revision to edit this game.</p>}
    </form>}
  </>;
}
