"use client";

import { STUDIO_NAME } from "@/lib/branding";
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { CHECKPOINTS, createArcade, MAX_EXIT, MIN_EXIT, loadArcade, patrolPosition, saveArcade, TERRAIN_NAMES, unreachableTargets, validLevel, type ArcadeLevel, type TerrainRoute } from "@/lib/arcade";
import { arcadeBuildPath, loadArcadeBuild, saveArcadeBuild, type ArcadeBuild } from "@/lib/arcade-build";
import { gameEditor, useGameDraft, useGameRevision } from "@/lib/game-projects";
import { gameRequest } from "@/lib/mini-game";
import { ArcadePlayer } from "./arcade-player";
import { GameDraftControls, GameRevisionStatus } from "./game-project-tools";
import { GameBuildTerminal } from "./game-build-terminal";
import { LevelMap } from "./level-map";

const MODE_LABEL = { platformer: "Platformer", "run-and-gun": "Run and gun" };

export function ArcadeHeader({ editorHref = "/arcade/" }: { editorHref?: string }) {
  return <nav className="arcade-nav" aria-label="Studio">
    <Link href="/">{STUDIO_NAME}</Link><div><Link href="/">New game</Link><Link href={editorHref}>Level editor</Link><Link href="/projects/">Projects</Link></div>
  </nav>;
}

export function ArcadeLevelView({ level, onPreview }: { level: ArcadeLevel; onPreview?: (ready: boolean) => void }) {
  return <>
    <div className="hero-copy arcade-heading"><p className="hero-eyebrow">{MODE_LABEL[level.kind]}</p><h1>{level.title}</h1><p>{level.objective}</p></div>
    <ArcadePlayer key={JSON.stringify(level)} level={level} onPreview={onPreview} />
  </>;
}

export function ArcadeStudioRoute() {
  const params = useSearchParams();
  const buildId = params.get("build");
  const draftId = params.get("draft");
  return <ArcadeStudio key={buildId !== null ? `build:${buildId}` : `draft:${draftId ?? "working"}`} buildId={buildId} draftId={draftId} />;
}

function ArcadeStudio({ buildId, draftId }: { buildId: string | null; draftId: string | null }) {
  const [level, setLevel] = useState<ArcadeLevel | null>(null);
  const [playable, setPlayable] = useState<ArcadeLevel | null>(null);
  const [brief, setBrief] = useState("");
  const [edit, setEdit] = useState(false);
  const [error, setError] = useState("");
  const [share, setShare] = useState("");
  const [publishing, setPublishing] = useState(false);
  const [build, setBuild] = useState<ArcadeBuild | null>(null);
  const activeBuild = useRef<ArcadeBuild | null>(null);
  const savedDraft = useGameDraft();
  const revisions = useGameRevision<ArcadeLevel>("arcade", savedDraft.draft?.id, buildId ?? undefined);
  const revision = revisions.job?.status === "complete" && validLevel(revisions.job.game) ? revisions.job.game : null;
  const opened = useRef(false);

  useEffect(() => {
    if (buildId !== null) {
      const fresh = loadArcadeBuild(buildId);
      if (fresh) {
        activeBuild.current = fresh;
        setBuild(fresh);
        setLevel(fresh.level);
        setPlayable(fresh.level);
        setBrief(fresh.brief);
      }
      return;
    }
    if (draftId !== null) return;
    const saved = loadArcade();
    const opening = saved?.level ?? createArcade("platformer");
    setLevel(opening);
    setPlayable(opening);
    setBrief(saved?.brief ?? "");
  }, [buildId, draftId]);

  useEffect(() => {
    if (opened.current || savedDraft.loading) return;
    opened.current = true;
    if (!activeBuild.current && validLevel(savedDraft.draft?.game)) {
      setLevel(savedDraft.draft.game);
      setPlayable(savedDraft.draft.game);
      setBrief("");
    }
  }, [savedDraft.loading, savedDraft.draft]);

  const recordPreview = useCallback((ready: boolean) => {
    const current = activeBuild.current;
    const preview = ready ? "ready" : "failed";
    if (!current || current.preview === preview) return;
    const result: ArcadeBuild = { ...current, preview, entries: [...current.entries, {
      stage: "Preview", at: Date.now(), text: ready ? "First frame drawn. The game is ready to play." : "This browser could not initialize the game canvas.",
      ...(!ready ? { error: true } : {}),
    }] };
    activeBuild.current = result;
    setBuild(result);
    try { saveArcadeBuild(result); } catch { /* the log remains available in the current editor */ }
  }, []);

  function update(next: ArcadeLevel) {
    setLevel(next);
    setShare("");
    setError("");
    if (!validLevel(next)) { setError("Use the marked ranges and give each patrol its own position on solid ground."); return; }
    setPlayable(next);
    try {
      if (activeBuild.current) {
        const updated = { ...activeBuild.current, level: next };
        saveArcadeBuild(updated);
        activeBuild.current = updated;
      } else if (!draftId && buildId === null) saveArcade(next, brief);
    } catch { setError("Browser storage is unavailable. This edit is visible for the current session."); }
  }

  async function publish() {
    if (!validLevel(level)) { setError("Finish the level settings before sharing."); return; }
    const unreachable = unreachableTargets(level);
    if (unreachable.length) { setError(`Adjust the level to reach: ${unreachable.join(", ")}`); return; }
    setError("");
    setPublishing(true);
    try {
      const linkDraft = savedDraft.draft?.game.kind === level.kind ? `?draft_id=${savedDraft.draft.id}` : "";
      const { id } = await gameRequest<{ id: string }>(`publish${linkDraft}`, level);
      const url = new URL(`/arcade/play/?game=${id}`, window.location.origin).href;
      setShare(url);
      if (navigator.clipboard) void navigator.clipboard.writeText(url).catch(() => {});
    } catch (failure) { setError((failure as Error).message); }
    finally { setPublishing(false); }
  }

  function improve() {
    if (!validLevel(level)) { setError("Finish the level settings before requesting a revision."); return; }
    setError("");
    void revisions.start(level, brief.trim() || level.objective);
  }

  function saveDraft() {
    if (validLevel(level)) void savedDraft.save(level);
    else setError("Finish the level settings before saving.");
  }

  const editorHref = buildId !== null ? arcadeBuildPath(buildId, draftId ?? undefined) : draftId ? gameEditor("platformer", draftId) : undefined;
  return <div className="arcade-screen"><ArcadeHeader editorHref={editorHref} />
    <main className="arcade-workspace">
      {savedDraft.loading && <p role="status">Opening level…</p>}
      {build && <GameBuildTerminal entries={build.entries} status={build.preview === "ready" ? "Ready" : build.preview === "failed" ? "Failed" : "Opening preview"} />}
      {!savedDraft.loading && !level && <div className="arcade-message arcade-error" role="alert">
        <p>{savedDraft.failure || (buildId !== null ? "This game preview is unavailable in this tab. Create a new game or reopen a saved draft from Projects." : "This game draft is unavailable.")}</p>
        <Link href="/">Create a new game</Link>
      </div>}
      {!savedDraft.loading && level && playable && <>
        <ArcadeLevelView level={playable} onPreview={recordPreview} />
        <div className="arcade-toolbar">
          <button type="button" aria-expanded={edit} onClick={() => setEdit(!edit)}>{edit ? "Close editor" : "Edit level"}</button>
          <button type="button" disabled={publishing} onClick={() => void publish()}>{publishing ? "Publishing…" : "Share level"}</button>
          <button type="button" disabled={revisions.starting || revisions.busy} onClick={improve}>{revisions.starting || revisions.busy ? "Improving…" : "Improve with AI"}</button>
        </div>
        <GameDraftControls save={saveDraft} saving={savedDraft.saving} history={savedDraft.draft?.history} error={savedDraft.failure}
          restore={(version) => { void savedDraft.viewRevision(version).then((game) => { if (validLevel(game)) update(game); }); }} />
        <GameRevisionStatus job={revisions.job} cancel={() => void revisions.cancel()} error={revisions.failure} />
        {share && <div className="arcade-share"><label>Shareable link<input readOnly value={share} onFocus={(event) => event.target.select()} /></label>
          <a href={share} target="_blank" rel="noreferrer">Open shared level ↗</a></div>}
        {error && <p className="arcade-message arcade-error" role="alert">{error}</p>}
        {revision && <div className="arcade-share"><div><strong>{revision.title}</strong><p>{revision.objective}</p></div>
          <button type="button" onClick={() => { update(revision); revisions.dismiss(); }}>Apply AI level</button>
          <button type="button" onClick={revisions.dismiss}>Dismiss</button></div>}
        {edit && <section className="arcade-editor glass" aria-label="Edit level">
          <div className="arcade-fields">
            <label>Level title<input value={level.title} maxLength={64} onChange={(e) => update({ ...level, title: e.target.value })} /></label>
            <label>Objective<input value={level.objective} maxLength={180} onChange={(e) => update({ ...level, objective: e.target.value })} /></label>
            <label>Difficulty<select value={level.difficulty} onChange={(e) => update({ ...level, difficulty: e.target.value as ArcadeLevel["difficulty"] })}>
              <option value="easy">Easy</option><option value="normal">Normal</option><option value="hard">Hard</option>
            </select></label>
            <label>World<select value={level.theme} onChange={(e) => update({ ...level, theme: e.target.value as ArcadeLevel["theme"] })}>
              <option value="forest">Forest</option><option value="cavern">Cavern</option><option value="sky">Sky</option>
            </select></label>
            <label>Terrain<select value={level.route ?? "classic"} onChange={(e) => {
              const route = e.target.value as TerrainRoute;
              update({ ...level, route, enemies: level.enemies.filter((x) => patrolPosition(x, { route })) });
            }}>{Object.entries(TERRAIN_NAMES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
            <label>Checkpoint<select value={level.checkpoint} onChange={(e) => update({ ...level, checkpoint: Number(e.target.value) })}>
              {CHECKPOINTS.map((x, i) => <option key={x} value={x}>Trail section {i + 1}</option>)}
            </select></label>
            <label>Exit position<input type="number" min={MIN_EXIT} max={MAX_EXIT} value={level.exit} onChange={(e) => update({ ...level, exit: e.target.valueAsNumber || MIN_EXIT })} /></label>
          </div>
          <LevelMap level={level} onMove={(index, ledge) => update({ ...level, platforms: level.platforms.map((item, i) => i === index ? ledge : item) })} />
          {!!unreachableTargets(level).length && <p className="arcade-error">Reachability warning: {unreachableTargets(level).join(", ")}</p>}
          <details><summary>Platforms</summary>
            {level.platforms.map((platform, i) => <div className="arcade-fields" key={i}>
              {([["x", "Position", 136, 2640], ["y", "Vertical position", 252, 363], ["width", "Width", 60, 200]] as const).map(([field, label, min, max]) =>
                <label key={field}>Platform {i + 1} {label}<input type="number" min={min} max={max} value={platform[field]} onChange={(e) => update({ ...level, platforms: level.platforms.map((item, index) => index === i ? { ...item, [field]: e.target.valueAsNumber || min } : item) })} /></label>)}
              <button type="button" onClick={() => update({ ...level, platforms: level.platforms.filter((_, index) => index !== i) })}>Remove platform {i + 1}</button>
            </div>)}
            <button type="button" disabled={level.platforms.length >= 12} onClick={() => update({ ...level, platforms: [...level.platforms, { x: 490, y: 310, width: 142 }] })}>Add platform</button>
          </details>
          <details><summary>Patrols</summary>
            {level.enemies.map((enemy, i) => <div className="arcade-fields" key={i}>
              <label>Patrol {i + 1} position<input type="number" min={220} max={2670} value={enemy} onChange={(e) => update({ ...level, enemies: level.enemies.map((item, index) => index === i ? e.target.valueAsNumber || 220 : item) })} /></label>
              <button type="button" onClick={() => update({ ...level, enemies: level.enemies.filter((_, index) => index !== i) })}>Remove patrol {i + 1}</button>
            </div>)}
            <button type="button" disabled={level.enemies.length >= 14} onClick={() => {
              const spot = Array.from({ length: 25 }, (_, i) => 221 + i * 13).find((x) => !level.enemies.includes(x));
              if (spot !== undefined) update({ ...level, enemies: [...level.enemies, spot] });
            }}>Add patrol</button>
          </details>
          <details><summary>Collectible clues</summary>
            {level.pickups.map((clue, i) => <label className="arcade-clue-field" key={i}>Clue {i + 1}<input value={clue} maxLength={80}
              onChange={(e) => update({ ...level, pickups: level.pickups.map((value, index) => index === i ? e.target.value : value) })} /></label>)}
          </details>
        </section>}
      </>}
    </main>
  </div>;
}
