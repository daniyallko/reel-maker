"use client";

import { useEffect, useRef, useState } from "react";
import type { OriginalGame } from "@/lib/original-game";

export function Html5GamePlayer({ game, onFrame }: { game: OriginalGame; onFrame?: (ready: boolean) => void }) {
  const stageRef = useRef<HTMLDivElement>(null);
  const frameRef = useRef<HTMLIFrameElement>(null);
  const [runKey, setRunKey] = useState(0);
  const [muted, setMuted] = useState(!game.sound);
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    setMuted(!game.sound);
  }, [game.build_id, game.sound]);

  function postMute(nextMuted: boolean) {
    setMuted(nextMuted);
    frameRef.current?.contentWindow?.postMessage({ type: "STUDIO_MUTE", muted: nextMuted }, "*");
  }

  function focusGame() {
    setFocused(true);
    frameRef.current?.focus();
    frameRef.current?.contentWindow?.focus?.();
  }

  function restart() {
    setRunKey((v) => v + 1);
    setFocused(true);
  }

  function toggleFullscreen() {
    void stageRef.current?.requestFullscreen?.().catch(() => {});
  }

  return (
    <section className="html5-player" aria-label="Generated HTML5 game">
      <div className="html5-stage" ref={stageRef} onClick={focusGame}>
        <iframe
          key={`${game.build_id}-${runKey}`}
          ref={frameRef}
          className="html5-frame"
          sandbox="allow-scripts"
          allow="fullscreen; autoplay"
          title={game.title}
          srcDoc={game.html}
          tabIndex={0}
          onLoad={() => {
            onFrame?.(true);
            frameRef.current?.contentWindow?.postMessage({ type: "STUDIO_MUTE", muted }, "*");
          }}
        />
        {!focused && (
          <button type="button" className="html5-focus-pill" onClick={focusGame}>
            Click or press inside to focus controls
          </button>
        )}
      </div>

      <div className="html5-toolbar">
        <button type="button" onClick={restart}>Restart</button>
        <button type="button" onClick={() => postMute(!muted)}>{muted ? "Unmute sound" : "Mute sound"}</button>
        <button type="button" onClick={toggleFullscreen}>Fullscreen</button>
        <span className="html5-qa-badge">
          Verified {game.qa_summary.verified_frames} frames · {game.qa_summary.console_errors} errors
          {game.qa_summary.repair_rounds > 0 ? ` · ${game.qa_summary.repair_rounds} polish pass` : ""}
        </span>
      </div>

      {game.controls.length > 0 && (
        <ul className="html5-controls-list" aria-label="Game controls">
          {game.controls.map((item, i) => (
            <li key={i}><strong>{item.label}:</strong> <span>{item.keys}</span></li>
          ))}
        </ul>
      )}
    </section>
  );
}
