"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { CHECKPOINTS, createArcade, MAX_EXIT, MIN_EXIT, loadArcade, patrolPosition, saveArcade, TERRAIN_NAMES, unreachableTargets, validLevel, type ArcadeLevel, type TerrainRoute } from "@/lib/arcade";
import { useGameDraft, useGameRevision } from "@/lib/game-projects";
import { gameRequest } from "@/lib/mini-game";
import { ArcadePlayer } from "./arcade-player";
import { GameDraftControls, GameRevisionStatus } from "./game-project-tools";
import { LevelMap } from "./level-map";

const MODE_LABEL = { platformer: "Platformer", "run-and-gun": "Run and gun" };

export function ArcadeHeader() {
  return <nav className="arcade-nav" aria-label="Studio">
    <Link href="/">LINK2REEL</Link><div><Link href="/arcade/">Level editor</Link><Link href="/projects/">Projects</Link></div>
  </nav>;
}

export function ArcadeLevelView({ level }: { level: ArcadeLevel }) {
  return <>
    <div className="hero-copy arcade-heading"><p className="hero-eyebrow">{MODE_LABEL[level.kind]}</p><h1>{level.title}</h1><p>{level.objective}</p></div>
    <ArcadePlayer key={JSON.stringify(level)} level={level} />
  </>;
}

export function ArcadeStudio() {
  const [level, setLevel] = useState<ArcadeLevel | null>(null);
  const [playable, setPlayable] = useState<ArcadeLevel | null>(null);
  const [brief, setBrief] = useState("");
  const [edit, setEdit] = useState(false);
  const [error, setError] = useState("");
  const [share, setShare] = useState("");
  const [publishing, setPublishing] = useState(false);
  const savedDraft = useGameDraft();
  const revisions = useGameRevision<ArcadeLevel>("arcade", savedDraft.draft?.id);
  const revision = revisions.job?.status === "complete" && validLevel(revisions.job.game) ? revisions.job.game : null;
  const opened = useRef(false);

  useEffect(() => {
    const saved = loadArcade();
    const opening = saved?.level ?? createArcade("platformer");
    setLevel(opening);
    setPlayable(opening);
    setBrief(saved?.brief ?? "");
  }, []);

  useEffect(() => {
    if (opened.current || savedDraft.loading) return;
    opened.current = true;
    if (validLevel(savedDraft.draft?.game)) {
      setLevel(savedDraft.draft.game);
      setPlayable(savedDraft.draft.game);
      setBrief("");
    }
  }, [savedDraft.loading, savedDraft.draft]);

  function update(next: ArcadeLevel) {
    setLevel(next);
    setShare("");
    setError("");
    if (!validLevel(next)) { setError("Use the marked ranges and give each patrol its own position on solid ground."); return; }
    setPlayable(next);
    try { saveArcade(next, brief); } catch { setError("Browser storage is unavailable. This edit is visible for the current session."); }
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

  return <div className="arcade-screen"><ArcadeHeader />
    <main className="arcade-workspace">
      {savedDraft.loading && <p role="status">Opening level…</p>}
      {!savedDraft.loading && level && playable && <>
        <ArcadeLevelView level={playable} />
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
          <button type="button" onClick={() => { update({ ...level, title: revision.title, objective: revision.objective, theme: revision.theme, pickups: revision.pickups }); revisions.dismiss(); }}>Apply AI concept</button>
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
