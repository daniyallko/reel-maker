"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getRecentStudioProjects } from "@/lib/api";

const pageSize = 20;
type Projects = Awaited<ReturnType<typeof getRecentStudioProjects>>;

export default function ProjectLibrary() {
  const [offset, setOffset] = useState(0);
  const [projects, setProjects] = useState<Projects | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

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
        <Link className="btn btn-secondary" href="/">New reel</Link>
      </header>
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
