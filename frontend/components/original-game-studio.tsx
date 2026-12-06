"use client";

import { STUDIO_NAME } from "@/lib/branding";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { AssetRole, OriginalBuildStatus, OriginalDraft, OriginalGame } from "@/lib/original-game";
import { gameRequest, GameRequestError } from "@/lib/mini-game";
import type { BuildEntry } from "@/lib/arcade-build";
import { GameBuildTerminal } from "./game-build-terminal";
import { OriginalGamePlayer } from "./original-game-player";
import { RacingPlayer } from "./racing-player";
import { ScenarioPlayer } from "./scenario-player";

const LABELS: Record<string, string> = {
  sources: "Sources", game_original_design: "Antigravity", game_race_design: "Antigravity race design", game_scenario_design: "Antigravity scenario design", world: "World", assets: "Assets",
  playtest: "Playtest", freshness: "Freshness", package: "Package", build: "Build", repair: "Repair", resume: "Auto-continue",
};

export function OriginalGameStudio() {
  const params = useSearchParams();
  const build = params.get("build");
  const draft = params.get("draft");
  const game = params.get("game");
  const ids = [build, draft, game].filter((value) => value !== null);
  const valid = ids.length === 1 && /^[A-Za-z0-9_-]{22}$/.test(ids[0]);
  return <div className="arcade-screen">
    <nav className="arcade-nav" aria-label="Studio">
      <Link href="/">{STUDIO_NAME}</Link><div><Link href="/">New game</Link><Link href="/projects/">Projects</Link></div>
    </nav>
    <main className="arcade-workspace original-workspace">
      {!valid ? <p role="alert">Choose a game from Projects or start a new build.</p> :
        build ? <BuildScreen key={build} id={build} /> :
        draft ? <StoredGame key={draft} id={draft} draft /> : <StoredGame key={game} id={game!} />}
    </main>
  </div>;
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
        history = history.concat(next.events.map((event) => ({ stage: LABELS[event.stage] ?? event.stage,
          text: event.text, at: event.timestamp * 1000, error: event.kind === "error", kind: event.kind })));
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
  const unsupported = result?.can_retry !== true && (result?.error_code === "unsupported" || result?.error_code === "unsupported_race");
  const retryable = (state === "failed" || state === "cancelled") && !unsupported && result?.can_retry !== false;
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
        unsupported ? "Revise the brief to use supported game mechanics." :
        state === "queued" ? "Waiting for the Antigravity worker." :
        state === "running" ? "Designing, building, and playtesting this game." :
          retryable ? "This build can be retried." : "Opening this build."}</p></header>}
    <GameBuildTerminal entries={finalEntries} status={status} />
    {retryAt ? <p className="original-control-help">
      Auto-continue {result?.automatic_retries}/{result?.automatic_retry_limit} · {retrySeconds ? "Resuming in " + retrySeconds + "s" : "Waiting for the worker"}
    </p> : active && start != null && <p className="original-control-help">Attempt {result?.attempt} · {Math.max(0, Math.floor(clock / 1000 - start))}s {state === "queued" ? "in queue" : "running"}</p>}
    {result?.error && !retryAt && <p role="alert" className="arcade-message arcade-error">{result.error}</p>}
    {error && <p role="alert" className="arcade-message arcade-error">{error}</p>}
    {(state === "queued" || state === "running") && <div className="arcade-toolbar"><button type="button" disabled={working} onClick={() => void change("cancel")}>Cancel build</button></div>}
    {retryable && <div className="arcade-toolbar"><button type="button" disabled={working} onClick={() => void change("retry")}>Retry build</button></div>}
    {unsupported && <div className="arcade-toolbar"><Link href="/">Revise the brief</Link></div>}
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
  useEffect(() => {
    let active = true;
    setLoading(true);
    setFailure("");
    if (draft) {
      const query = loadedRevision === null ? "" : "?revision=" + loadedRevision;
      gameRequest<OriginalDraft>("drafts/" + id + query).then((value) => {
        if (!active) return;
        if (value.game.kind !== "original") throw new Error("This game uses an earlier editor.");
        setSaved(value);
        setData(value.game);
      }).catch((error: Error) => { if (active) setFailure(error.message); }).finally(() => { if (active) setLoading(false); });
    } else {
      gameRequest<OriginalGame>("published/" + id).then((value) => {
        if (active && value.kind === "original") setData(value);
        else if (active) setFailure("This share uses an earlier game player.");
      }, (error: Error) => { if (active) setFailure(error.message); }).finally(() => { if (active) setLoading(false); });
    }
    return () => { active = false; };
  }, [id, draft, revision, loadedRevision]);

  if (loading) return <p role="status">Opening game…</p>;
  if (failure) return <p role="alert">{failure}</p>;
  if (!data) return null;
  return <PackageView game={data} saved={saved ?? undefined} reload={() => {
    setLoadedRevision(null);
    setRevision((current) => current + 1);
  }} selectRevision={setLoadedRevision} />;
}

function PackageView({ game, buildId, initialDraftId, saved, reload, selectRevision, onFrame }: {
  game: OriginalGame; buildId?: string; initialDraftId?: string; saved?: OriginalDraft; reload?: () => void;
  selectRevision?: (revision: number | null) => void; onFrame?: (ready: boolean) => void;
}) {
  const [draftId, setDraftId] = useState(initialDraftId);
  const [share, setShare] = useState("");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  const [edit, setEdit] = useState(false);
  const [inspect, setInspect] = useState(false);
  const [assetRole, setAssetRole] = useState<AssetRole>("player");
  const asset = game.assets.find((entry) => entry.role === assetRole);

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

  function editGame(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    return operation(async () => {
      await gameRequest("original/drafts/" + saved?.id, {
        base_revision: saved?.current, title: form.get("title"), objective: form.get("objective"),
        sound: form.get("sound") === "on", accent: form.get("accent"), room_guidance: form.getAll("guidance"),
        music_volume: Number(form.get("music-volume")), keyboard_layout: form.get("keyboard-layout"),
        race_laps: game.race ? Number(form.get("race-laps")) : null,
        positions: game.rooms.map((room, i) => room.entities.map((entity, j) => ({
          x: Number(form.get("x-" + i + "-" + j) ?? entity.x),
          y: Number(form.get("y-" + i + "-" + j) ?? entity.y),
        }))),
      }, "PUT");
      setEdit(false);
      reload?.();
    });
  }

  return <>
    <header className="hero-copy arcade-heading"><h1>{game.title}</h1><p>{game.objective}</p><p>{game.premise}</p></header>
    {game.race ? <RacingPlayer game={game} race={game.race} onFrame={onFrame} /> :
      game.scenario ? <ScenarioPlayer game={game} spec={game.scenario} onFrame={onFrame} /> : <OriginalGamePlayer game={game} onFrame={onFrame} />}
    {(buildId || saved) && <div className="arcade-toolbar">
      {buildId && !draftId && <button type="button" disabled={working} onClick={() => void save()}>Save to Projects</button>}
      {draftId && <Link href={"/game/?draft=" + draftId}>Open saved draft</Link>}
      {saved && <button type="button" onClick={() => setEdit((value) => !value)}>{edit ? "Close editor" : "Edit game"}</button>}
      <button type="button" disabled={working} onClick={() => void publish()}>Share game</button>
      <button type="button" onClick={() => setInspect((value) => !value)}>{inspect ? "Close assets" : "Inspect assets"}</button>
    </div>}
    {saved && <label className="original-revision-field">Saved revision <select value={saved.revision}
      onChange={(event) => selectRevision?.(Number(event.target.value))}>{saved.history.map((item) =>
        <option key={item.revision} value={item.revision}>Revision {item.revision}</option>)}</select></label>}
    {share && <div className="arcade-share"><label>Shareable link<input value={share} readOnly onFocus={(event) => event.target.select()} /></label>
      <a href={share} target="_blank" rel="noreferrer">Open shared game ↗</a></div>}
    {error && <p role="alert" className="arcade-message arcade-error">{error}</p>}
    {inspect && <section aria-label="Original game assets" className="arcade-editor glass">
      <label>Asset<select value={assetRole} onChange={(event) => setAssetRole(event.target.value as AssetRole)}>
        {game.assets.map((entry) => <option key={entry.role} value={entry.role}>{entry.role}</option>)}
      </select></label>
      {asset && (asset.url.startsWith("data:image/") ? <img className="original-asset-preview" src={asset.url} alt={asset.role + " artwork"} />
        : <audio controls src={asset.url} preload="none" />)}
    </section>}
    {edit && saved && <form className="arcade-editor glass original-editor" onSubmit={(event) => void editGame(event)}>
      <fieldset disabled={working || saved.revision !== saved.current}>
        <label>Title<input name="title" defaultValue={game.title} maxLength={64} required /></label>
        <label>Objective<input name="objective" defaultValue={game.objective} maxLength={180} required /></label>
        <label>Accent<input name="accent" type="color" defaultValue={game.accent} /></label>
        <label><input type="checkbox" name="sound" defaultChecked={game.sound} /> Sound available</label>
        <label>Music volume<input name="music-volume" type="range" min={0} max={100} defaultValue={game.music_volume ?? 65} /></label>
        <label>Keyboard layout<select name="keyboard-layout" defaultValue={game.keyboard_layout ?? "standard"}>
          <option value="standard">Standard</option><option value="one-hand">One hand</option>
        </select></label>
        {game.race && <label>Laps<input type="number" name="race-laps" min={1} max={6} defaultValue={game.race.laps} required /></label>}
        {game.rooms.map((room, i) => <details key={i}><summary>{room.name}</summary>
          <label>Location guidance<input name="guidance" defaultValue={room.guidance} maxLength={180} required /></label>
          {room.entities.map((entity, j) => <div className="original-position" key={j}>
            <span>{entity.label}</span>
            <label>Column<input type="number" name={"x-" + i + "-" + j} defaultValue={entity.x} min={1} max={room.grid[0].length - 2} required /></label>
            <label>Row<input type="number" name={"y-" + i + "-" + j} defaultValue={entity.y} min={1} max={room.grid.length - 1} required /></label>
          </div>)}
        </details>)}
        <button type="submit" disabled={working}>Save revision</button>
      </fieldset>
      {saved.revision !== saved.current && <p>Select the latest revision to edit this game.</p>}
    </form>}
  </>;
}
