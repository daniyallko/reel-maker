import { Suspense } from "react";
import { ProjectEntry } from "@/components/project-entry";

export default function ProjectPage() {
  return <Suspense fallback={<p role="status">Opening reel editor…</p>}><ProjectEntry /></Suspense>;
}
