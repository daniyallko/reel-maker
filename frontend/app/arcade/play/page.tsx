"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArcadeHeader, ArcadeLevelView } from "@/components/arcade-studio";
import { validLevel, type ArcadeLevel } from "@/lib/arcade";
import { gameRequest } from "@/lib/mini-game";

export default function SharedLevel() {
  const [level, setLevel] = useState<ArcadeLevel | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("game") ?? "";
    if (!/^[A-Za-z0-9_-]{22}$/.test(id)) { setError("This level link is incomplete."); return; }
    let active = true;
    gameRequest<ArcadeLevel>("published/" + id).then((result) => {
      if (!active) return;
      if (validLevel(result)) setLevel(result);
      else setError("This link is not a 2D level.");
    }, (failure: Error) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, []);
  return <div className="arcade-screen"><ArcadeHeader /><main className="arcade-workspace">
    {level ? <ArcadeLevelView level={level} /> : <p role={error ? "alert" : "status"}>{error || "Loading level…"}</p>}
    <Link className="arcade-back" href="/">Create your own level</Link>
  </main></div>;
}
