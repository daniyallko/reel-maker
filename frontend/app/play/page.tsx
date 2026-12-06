"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { GameHeader } from "@/components/mini-game-studio";
import { MiniGamePlayer } from "@/components/mini-game-player";
import { gameRequest, type Game } from "@/lib/mini-game";

export default function PlayPage() {
  const [game, setGame] = useState<Game | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("game") ?? "";
    if (!/^[A-Za-z0-9_-]{22}$/.test(id)) { setError("This game link is incomplete."); return; }
    let active = true;
    gameRequest<Game>("published/" + id).then((result) => { if (active) setGame(result); },
      (failure: Error) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, []);
  return <div className="game-studio">
    <GameHeader />
    <main className="mg-shared">
      {game ? <MiniGamePlayer game={game} /> : <div className="mg-shared-message"><p role={error ? "alert" : "status"}>{error || "Loading game…"}</p><Link href="/puzzles/">Back to Playroom</Link></div>}
    </main>
  </div>;
}
