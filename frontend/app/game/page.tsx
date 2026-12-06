import { Suspense } from "react";
import { OriginalGameStudio } from "@/components/original-game-studio";

export const metadata = { title: "Game Preview" };

export default function GamePage() {
  return <Suspense fallback={<main className="arcade-workspace"><p role="status">Opening game…</p></main>}>
    <OriginalGameStudio />
  </Suspense>;
}
