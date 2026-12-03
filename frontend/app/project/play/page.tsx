import { Suspense } from "react";
import { ProjectEntry } from "@/components/project-entry";

export default function ReelPage() {
  return <Suspense fallback={<p role="status">Opening reel…</p>}><ProjectEntry standalone /></Suspense>;
}
