"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ArrowRight, ArrowSquareOut, FilmStrip, GameController, LinkSimple, ListNumbers, MapPin, Paperclip, PencilSimple, Plus, Sparkle, SquaresFour, Trash } from "@phosphor-icons/react";
import { exampleGame, GAME_FORMATS, gameFromSource, gameProblem, gameRequest, type Game, type GameItem, type GameKind } from "@/lib/mini-game";
import { isArcadeKind, useGameDraft, useGameRevision } from "@/lib/game-projects";
import { MiniGamePlayer } from "./mini-game-player";
import { GameDraftControls, GameRevisionStatus } from "./game-project-tools";

const STORAGE_KEY = "link2reel:mini-game:v1";
const reviewKey = (id: string) => `${STORAGE_KEY}:source:${id}`;
const FORMAT_ICONS = { sort: SquaresFour, order: ListNumbers, explore: MapPin };

export function GameHeader() {
  return <header className="mg-header">
    <Link className="mg-brand" href="/puzzles/"><span><GameController size={22} weight="bold" /></span> Playroom</Link>
    <nav aria-label="Studio"><Link href="/">2D Game Studio</Link><Link href="/reels"><FilmStrip size={17} /> Reel studio</Link><Link href="/projects">Reel library</Link></nav>
  </header>;
}

export function MiniGameStudio() {
  const [game, setGame] = useState<Game>(() => exampleGame("order"));
  const [kind, setKind] = useState<GameKind>("order");
  const [source, setSource] = useState("");
  const [tab, setTab] = useState<"build" | "edit">("build");
  const [ready, setReady] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [documentName, setDocumentName] = useState("");
  const [reading, setReading] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [link, setLink] = useState("");
  const [showCandidate, setShowCandidate] = useState(false);
  const [review, setReview] = useState<{ source: string; confirmed: boolean } | null>(null);
  const savedDraft = useGameDraft();
  const revisions = useGameRevision<Game>("puzzle", savedDraft.draft?.id);
  const candidate = revisions.job?.status === "complete" ? revisions.job.game : null;
  const opened = useRef(false);

  useEffect(() => {
    try {
      const data = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
      if (data?.game?.version === 1 && data.game.kind in GAME_FORMATS && Array.isArray(data.game.items)) {
        setGame(data.game);
        setKind(data.game.kind);
        setSource(typeof data.source === "string" ? data.source.slice(0, 30000) : "");
        if (typeof data.review?.source === "string") setReview(data.review);
      }
    } catch { /* a blocked or obsolete draft can be ignored */ }
    setReady(true);
  }, []);

  useEffect(() => {
    if (!ready) return;
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify({ game, source, review })); } catch { /* playback stays available */ }
  }, [game, ready, source, review]);

  useEffect(() => {
    if (opened.current || savedDraft.loading) return;
    opened.current = true;
    const stored = savedDraft.draft?.game;
    if (stored && !isArcadeKind(stored.kind)) {
      setGame(stored as Game);
      setKind(stored.kind as GameKind);
      const draft = savedDraft.draft;
      let notes = "";
      let confirmed = false;
      if (draft) {
        try {
          const local = JSON.parse(localStorage.getItem(reviewKey(draft.id)) || "null");
          if (typeof local?.source === "string") {
            notes = local.source;
            confirmed = local.revision === draft.current && local.confirmed === true;
          }
        } catch { /* source notes may be unavailable on this device */ }
      }
      setSource(notes);
      setReview({ source: notes, confirmed });
    }
  }, [savedDraft.loading, savedDraft.draft]);

  function update(next: Game) {
    setGame(next);
    setLink("");
    setShowCandidate(false);
    setReview((current) => current ? { ...current, confirmed: false } : null);
  }

  function updateItem(index: number, changes: Partial<GameItem>) {
    update({ ...game, items: game.items.map((item, i) => i === index ? { ...item, ...changes } : item) });
  }

  function build() {
    setError("");
    if (!source.trim()) {
      update({ ...exampleGame(kind), theme: game.theme, font: game.font, sound: game.sound, points: game.points });
      setReview(null);
      setNotice("");
      return;
    }
    const draft = gameFromSource(source, kind, game);
    update(draft.game);
    setReview({ source: source.trim(), confirmed: false });
    setNotice(draft.needsReview ? "Your draft is playable. Add the missing details in Edit game before sharing." : "Your game is ready to play. Review the cards before sharing.");
    if (draft.needsReview) setTab("edit");
  }

  async function attach(file?: File) {
    if (!file) return;
    setError("");
    setReading(true);
    try {
      if (file.size > 10 * 1024 * 1024) throw Error("Choose a document under 10 MB.");
      const extension = file.name.split(".").pop()?.toLowerCase();
      let text: string;
      if (extension === "txt" || extension === "md") {
        text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      } else {
        const form = new FormData();
        form.append("file", file);
        ({ text } = await gameRequest<{ text: string }>("document", form));
      }
      const combined = [text.trim(), source.trim()].filter(Boolean).join("\n\n");
      if (!text.trim() || combined.length > 30000) throw Error("Keep the combined document and notes to 30,000 characters.");
      setSource(combined);
      setDocumentName(file.name);
      setNotice("Document text is ready. Choose a format and create your game.");
    } catch (failure) { setError((failure as Error).message); }
    finally { setReading(false); }
  }

  function improve() {
    setError("");
    const problem = gameProblem(game);
    if (problem) { setError(problem); return; }
    setShowCandidate(false);
    const material = source.trim() || game.items.map((item) => `${item.label}: ${item.detail}`).join("\n");
    void revisions.start(game, material);
  }

  async function share() {
    setError("");
    const problem = gameProblem(game);
    if (problem || game.items.some((item) => item.detail === "Add a source detail here.")) {
      setError(problem || "Replace the placeholder details before sharing.");
      setTab("edit");
      return;
    }
    if (review && !review.confirmed) { setError("Review the cards against your source before sharing."); return; }
    setPublishing(true);
    try {
      const draftArg = savedDraft.draft?.game.kind === game.kind ? `?draft_id=${savedDraft.draft.id}` : "";
      const { id } = await gameRequest<{ id: string }>(`publish${draftArg}`, game);
      const url = new URL(`/play/?game=${id}`, window.location.origin).href;
      setLink(url);
      setNotice("Game link ready to share.");
      if (navigator.clipboard) void navigator.clipboard.writeText(url).catch(() => {});
    } catch (failure) { setError((failure as Error).message); }
    finally { setPublishing(false); }
  }

  const preview = showCandidate && candidate ? candidate : game;
  return <div className="game-studio" data-game-builder-ready={ready && !savedDraft.loading}>
    <GameHeader />
    <main className="mg-workspace">
      <div className="mg-intro"><h1>Turn a topic<br />into a <em>mini-game.</em></h1>
        <p>Start with a lesson, notes, or a document. Build a game you can play, edit, and share.</p>
        <a className="mg-preview-jump" href="#game-preview">Play the preview <ArrowRight size={17} /></a></div>
      <div className="mg-columns">
        <section className="mg-editor" aria-label="Game builder">
          <div className="mg-tabs"><button type="button" aria-pressed={tab === "build"} onClick={() => setTab("build")}><GameController size={18} /> Build game</button>
            <button type="button" aria-pressed={tab === "edit"} onClick={() => setTab("edit")}><PencilSimple size={17} /> Edit game</button></div>
          {tab === "build" ? <div className="mg-editor-body">
            <label className="mg-label" htmlFor="mg-source">What are we learning?</label>
            <textarea id="mg-source" placeholder="Paste notes or enter a topic, like the water cycle…" value={source} maxLength={30000} onChange={(event) => setSource(event.target.value)} />
            <label className="mg-attach"><Paperclip size={18} /><span>{reading ? "Reading document…" : documentName || "Attach a document"}</span>
              <input aria-label="Attach a document" type="file" accept=".txt,.md,.pdf,.docx" disabled={reading}
                onChange={(event) => { void attach(event.target.files?.[0]); event.target.value = ""; }} /></label>
            <fieldset className="mg-format"><legend className="mg-label">Game format</legend>
              {(Object.keys(GAME_FORMATS) as GameKind[]).map((format) => {
                const Icon = FORMAT_ICONS[format];
                return <button key={format} type="button" aria-pressed={kind === format} onClick={() => {
                  setKind(format);
                  if (!source.trim()) update({ ...exampleGame(format), theme: game.theme, font: game.font, sound: game.sound, points: game.points });
                }}><span className="mg-format-icon"><Icon size={23} weight="duotone" /></span>
                  <span><strong>{GAME_FORMATS[format].name}</strong><small>{GAME_FORMATS[format].hint}</small></span></button>;
              })}
            </fieldset>
            <button type="button" className="mg-create" onClick={build} disabled={reading}>Create game <ArrowRight size={19} weight="bold" /></button>
          </div> : <div className="mg-editor-body mg-edit-fields">
            <label>Game title<input value={game.title} maxLength={64} onChange={(e) => update({ ...game, title: e.target.value })} /></label>
            <label>Instructions<textarea value={game.instructions} rows={2} maxLength={180} onChange={(e) => update({ ...game, instructions: e.target.value })} /></label>
            <div className="mg-edit-options">
              <label>Colors<select value={game.theme} onChange={(e) => update({ ...game, theme: e.target.value as Game["theme"] })}><option value="orchid">Orchid</option><option value="forest">Forest</option><option value="ocean">Ocean</option></select></label>
              <label>Font<select value={game.font} onChange={(e) => update({ ...game, font: e.target.value as Game["font"] })}><option value="modern">Modern</option><option value="serif">Serif</option><option value="mono">Mono</option></select></label>
              <label>Points per item<input type="number" min={1} max={100} value={game.points} onChange={(e) => update({ ...game, points: Math.max(1, Math.min(100, Number(e.target.value) || 1)) })} /></label>
              <label className="mg-check"><input type="checkbox" checked={game.sound} onChange={(e) => update({ ...game, sound: e.target.checked })} /> Sound effects</label>
            </div>
            {game.kind === "sort" && <div className="mg-edit-options">{game.groups.map((group, i) => <label key={i}>Group {i + 1}<input value={group} maxLength={64} onChange={(e) => update({ ...game, groups: i === 0 ? [e.target.value, game.groups[1]] : [game.groups[0], e.target.value] })} /></label>)}</div>}
            <div className="mg-edit-items"><h3>{game.kind === "order" ? "Steps in correct order" : "Game items"}</h3>
              {game.items.map((item, i) => <details key={i}>
                <summary>{i + 1}. {item.label || "Untitled item"}</summary>
                <div className="mg-item-fields"><label>Item label<input maxLength={64} value={item.label} onChange={(e) => updateItem(i, { label: e.target.value })} /></label>
                  <label>Feedback<textarea maxLength={240} value={item.detail} onChange={(e) => updateItem(i, { detail: e.target.value })} /></label>
                  {game.kind === "sort" && <label>Correct group<select value={item.group} onChange={(e) => updateItem(i, { group: e.target.value === "1" ? 1 : 0 })}>{game.groups.map((group, index) => <option key={index} value={index}>{group}</option>)}</select></label>}
                  {game.kind === "order" && <div className="mg-item-actions">{[-1, 1].map((offset) => <button key={offset} type="button" disabled={!game.items[i + offset]} onClick={() => {
                    const items = [...game.items]; [items[i], items[i + offset]] = [items[i + offset], items[i]]; update({ ...game, items });
                  }}>{offset < 0 ? "Move up" : "Move down"}</button>)}</div>}
                  <button className="mg-small-button" type="button" disabled={game.items.length <= 3} onClick={() => update({ ...game, items: game.items.filter((_, index) => index !== i) })}><Trash size={15} /> Remove item</button>
                </div>
              </details>)}
              <button className="mg-small-button" type="button" disabled={game.items.length >= 8} onClick={() => update({ ...game, items: [...game.items, { label: `New item ${game.items.length + 1}`, detail: "Add a source detail here.", group: 0 }] })}><Plus size={16} /> Add item</button>
            </div>
          </div>}
        </section>
        <section className="mg-preview" id="game-preview" aria-label="Live preview">
          <div className="mg-preview-toolbar"><h2><span /> {showCandidate ? "AI revision preview" : "Live preview"}</h2>
            <button type="button" className="mg-share" disabled={publishing || showCandidate} onClick={() => void share()}><LinkSimple size={18} /> {publishing ? "Publishing…" : "Share game"}</button></div>
          <MiniGamePlayer key={JSON.stringify(preview)} game={preview} />
          <div className="mg-preview-footer"><button className="mg-ai" type="button" disabled={revisions.starting || revisions.busy} onClick={improve}><Sparkle size={19} weight="fill" /> {revisions.starting || revisions.busy ? "Improving…" : "Improve with AI"}</button>
            {link && <a href={link} target="_blank" rel="noreferrer">Open shared game <ArrowSquareOut size={17} /></a>}
          </div>
          <GameDraftControls save={() => {
            const problem = gameProblem(game);
            if (problem) setError(problem);
            else void savedDraft.save(game).then((draft) => {
              if (!draft) return;
              try { localStorage.setItem(reviewKey(draft.id), JSON.stringify({ revision: draft.current, source: review?.source ?? "", confirmed: review?.confirmed })); }
              catch { /* the draft is still saved without local evidence */ }
            });
          }} saving={savedDraft.saving} history={savedDraft.draft?.history} error={savedDraft.failure} restore={(version) => {
            void savedDraft.viewRevision(version).then((stored) => {
              if (!stored || isArcadeKind(stored.kind)) return;
              update(stored as Game);
              setReview({ source: "", confirmed: false });
            });
          }} />
          <GameRevisionStatus job={revisions.job} cancel={() => void revisions.cancel()} error={revisions.failure} />
          {review && <section className="mg-source-review" aria-labelledby="mg-review-heading">
            <h3 id="mg-review-heading">Review cards against the source</h3>
            <ol>{game.items.map((item, index) => {
              const excerpt = review.source.split(/\n+/).find((line) => line.toLowerCase().includes(item.label.trim().toLowerCase()));
              return <li key={index}><strong>{item.label}</strong> · {game.kind === "sort" ? game.groups[item.group] : item.detail}
                <p>{excerpt ? excerpt.slice(0, 220) : "No matching excerpt. Check this card before publishing."}</p></li>;
            })}</ol>
            {game.kind === "order" && <p>Confirm that the cards appear in the correct order.</p>}
            <button className="mg-share" type="button" onClick={() => setTab("edit")}>Edit cards</button>
            <button className="mg-share" type="button" disabled={review.confirmed} onClick={() => { setReview({ ...review, confirmed: true }); setError(""); }}>{review.confirmed ? "Cards reviewed" : "Confirm card review"}</button>
          </section>}
          {candidate && <div className="mg-candidate">
            <button type="button" onClick={() => setShowCandidate(!showCandidate)}>{showCandidate ? "View current game" : "Preview AI revision"}</button>
            <button type="button" onClick={() => { update({ ...candidate, theme: game.theme, font: game.font, sound: game.sound, points: game.points }); setKind(candidate.kind); revisions.dismiss(); setReview({ source, confirmed: false }); setNotice("AI revision applied."); }}>Apply revision</button>
            <button type="button" onClick={() => { revisions.dismiss(); setShowCandidate(false); setNotice(""); }}>Discard</button>
          </div>}
          {notice && <p className="mg-notice" role="status">{notice}</p>}{error && <p className="mg-error" role="alert">{error}</p>}
          {link && <label className="mg-link">Shareable link<input readOnly value={link} onFocus={(e) => e.target.select()} /></label>}
        </section>
      </div>
    </main>
  </div>;
}
