import { Suspense } from "react";
import { ArcadeStudioRoute } from "@/components/arcade-studio";

export const metadata = { title: "Arcade Editor" };

export default function LevelEditor() {
  return <Suspense fallback={<main className="arcade-screen"><p role="status">Opening level…</p></main>}>
    <ArcadeStudioRoute />
  </Suspense>;
}
