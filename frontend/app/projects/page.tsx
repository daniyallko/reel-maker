"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getRecentStudioProjects } from "@/lib/api";
import { gameEditor, gamePlayer, type GameLibrary } from "@/lib/game-projects";
import { gameRequest } from "@/lib/mini-game";

const pageSize = 20;
type Projects = Awaited<ReturnType<typeof getRecentStudioProjects>>;

export default function ProjectLibrary() {
  const [offset, setOffset] = useState(0);
  const [projects, setProjects] = useState<Projects | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [games, setGames] = useState<GameLibrary | null>(null);
  const [gameError, setGameError] = useState("");

  useEffect(() => {
    let active = true;
    gameRequest<GameLibrary>("drafts").then((result) => { if (active) setGames(result); },
      (cause: Error) => { if (active) setGameError(cause.message); });
    return () => { active = false; };
  }, []);

  async function revoke(id: string) {
    setGameError("");
    try {
      await gameRequest(`published/${id}`, undefined, "DELETE");
      setGames((current) => current && { ...current, shares: current.shares.filter((item) => item.id !== id) });
    } catch (cause) { setGameError((cause as Error).message); }
  }

  useEffect(() => {
    let active = true;
    getRecentStudioProjects(offset).then((items) => {
      if (active) setProjects(items);
    }).catch((cause: Error) => {
      if (active) setError(cause.message);
    });
    return () => { active = false; };
  }, [attempt, offset]);

  function load(nextOffset: number) {
    setError("");
    setProjects(null);
    setOffset(nextOffset);
    setAttempt((current) => current + 1);
  }

  return (
    <main className="mx-auto max-w-3xl px-5 py-10" id="main-content">
      <header className="mb-8 flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-3xl">Projects</h1>
        <nav className="flex gap-3" aria-label="New project"><Link className="btn btn-secondary" href="/">New game</Link>
          <Link className="btn btn-secondary" href="/reels/">New reel</Link></nav>
      </header>
      <section className="project-games" aria-labelledby="saved-games-heading">
        <h2 id="saved-games-heading">Games</h2>
        {gameError && <p role="alert">{gameError}</p>}
        {!games && !gameError && <p role="status">Loading games…</p>}
        {games && !games.drafts.length && <p>Save a draft from either game editor to add it here.</p>}
        {!!games?.drafts.length && <ul>
          {games.drafts.map((draft) => <li key={draft.id}>
            {draft.thumbnail_url && <img className="project-game-thumb" src={draft.thumbnail_url} alt="" />}
            <Link href={gameEditor(draft.kind, draft.id)}>{draft.title}</Link>
            <small>{draft.genre || draft.kind} · Revision {draft.revision}</small>
          </li>)}
        </ul>}
        {!!games?.shares.length && <><h3>Active share links</h3><ul>
          {games.shares.map((share) => <li key={share.id}><Link href={gamePlayer(share.kind, share.id)}>{share.title}</Link>
            <button type="button" className="btn btn-secondary" aria-label={`Revoke share for ${share.title}`} onClick={() => void revoke(share.id)}>Revoke link</button></li>)}
        </ul></>}
      </section>
      <h2 className="text-lg mb-3">Reels</h2>
      {error ? <div role="alert"><p>{error}</p><button type="button" className="btn btn-secondary" onClick={() => load(offset)}>Retry</button></div>
        : !projects ? <p role="status">Loading projects…</p>
          : projects.length === 0 ? <p>{offset ? "No more projects." : "Your reels will appear here."}</p>
            : <ul className="grid gap-3">
                {projects.map((project) => <li key={project.id} className="studio-panel p-4">
                  <Link className="underline underline-offset-4" href={`/project/?id=${encodeURIComponent(project.id)}`}>
                    {project.title || "Untitled reel"}
                  </Link>
                  <span className="ml-3 metadata">{project.status}</span>
                </li>)}
              </ul>}
      <nav aria-label="Project pages" className="mt-6 flex gap-3">
        {offset > 0 && <button type="button" className="btn btn-secondary" onClick={() => load(Math.max(0, offset - pageSize))}>Previous</button>}
        {projects?.length === pageSize && <button type="button" className="btn btn-secondary" onClick={() => load(offset + pageSize)}>More projects</button>}
      </nav>
    </main>
  );
}
