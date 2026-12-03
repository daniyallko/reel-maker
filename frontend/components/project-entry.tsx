"use client";

import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { StandaloneReel } from "./html-reel";
import { LegacyProjectView, ProjectView } from "./project-view";

export function ProjectEntry({ standalone = false }: { standalone?: boolean }) {
  const params = useSearchParams();
  const id = params.get("id");
  if (!id || !/^[a-zA-Z0-9_-]{1,128}$/.test(id)) {
    return <main><p role="alert">This reel link is missing a valid project ID.</p><Link href="/">Back to the studio</Link></main>;
  }
  if (params.get("pipeline") === "trailer") return <LegacyProjectView key={id} id={id} />;
  return standalone ? <StandaloneReel key={id} id={id} /> : <ProjectView key={id} id={id} />;
}
