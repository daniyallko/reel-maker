"use client";

import { useEffect, useRef, useState } from "react";
import type { OriginalGame } from "@/lib/original-game";

export function Html5GamePlayer({ game, onFrame }: { game: OriginalGame; onFrame?: (ready: boolean) => void }) {
  const stageRef = useRef<HTMLDivElement>(null);
  const frameRef = useRef<HTMLIFrameElement>(null);
  const focusedRef = useRef(false);
  const [runKey, setRunKey] = useState(0);
  const [muted, setMuted] = useState(!game.sound);
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    focusedRef.current = focused;
  }, [focused]);

  useEffect(() => {
    setMuted(!game.sound);
  }, [game.build_id, game.sound]);

  useEffect(() => {
    frameRef.current?.contentWindow?.postMessage({ type: "STUDIO_MUTE", muted }, "*");
  }, [muted]);

  useEffect(() => {
    frameRef.current?.contentWindow?.postMessage({ type: "STUDIO_VOLUME", volume: game.music_volume }, "*");
  }, [game.music_volume]);

  useEffect(() => {
    function handleWindowBlur() {
      if (document.activeElement === frameRef.current) {
        focusedRef.current = true;
        setFocused(true);
      }
    }
    window.addEventListener("blur", handleWindowBlur);
    return () => window.removeEventListener("blur", handleWindowBlur);
  }, []);

  function focusGame() {
    focusedRef.current = true;
    setFocused(true);
    frameRef.current?.focus();
    frameRef.current?.contentWindow?.focus?.();
  }

  function postMute(nextMuted: boolean) {
    setMuted(nextMuted);
    focusGame();
  }

  function restart() {
    focusedRef.current = true;
    setFocused(true);
    setRunKey((v) => v + 1);
  }

  function toggleFullscreen() {
    void stageRef.current?.requestFullscreen?.().catch(() => {});
    focusGame();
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
          onFocus={() => {
            focusedRef.current = true;
            setFocused(true);
          }}
          onBlur={() => {
            focusedRef.current = false;
            setFocused(false);
          }}
          onLoad={() => {
            onFrame?.(true);
            frameRef.current?.contentWindow?.postMessage({ type: "STUDIO_MUTE", muted }, "*");
            frameRef.current?.contentWindow?.postMessage({ type: "STUDIO_VOLUME", volume: game.music_volume }, "*");
            if (focusedRef.current) focusGame();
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
