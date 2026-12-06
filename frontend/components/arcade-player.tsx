"use client";

import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { HEIGHT, WIDTH, type ArcadeLevel } from "@/lib/arcade";
import { advance, drawArcade, startLevel, STEP, type Action } from "@/lib/arcade-engine";
import { ARCADE_KEYS, readArcadeController, type ControllerStatus } from "@/lib/arcade-input";

const CONTROLLER_STATUS: Record<ControllerStatus, string> = {
  waiting: "Connect a controller and press any button to use it.",
  connected: "Controller connected.",
  unmapped: "This controller has no standard mapping in your browser.",
  unavailable: "Gamepad input is unavailable in this browser session.",
};

export function ArcadePlayer({ level, onPreview }: { level: ArcadeLevel; onPreview?: (ready: boolean) => void }) {
  const area = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const keyboard = useRef(new Map<string, Action>());
  const pointers = useRef(new Map<number, Action>());
  const taps = useRef(new Map<Action, number>());
  const controller = useRef<{ index: number | null; menu: boolean }>({ index: null, menu: false });
  const [attempt, setAttempt] = useState(0);
  const [hud, setHud] = useState({ x: 76, score: 0, health: 3, clue: "", checkpoint: false, completed: false });
  const [paused, setPaused] = useState(false);
  const [controllerStatus, setControllerStatus] = useState<ControllerStatus>("waiting");
  const isPaused = useRef(false);
  const helpId = useId();

  const releaseControls = useCallback(() => {
    keyboard.current.clear();
    pointers.current.clear();
    taps.current.clear();
  }, []);

  const pause = useCallback((next: boolean) => {
    releaseControls();
    isPaused.current = next;
    setPaused(next);
  }, [releaseControls]);

  const restart = useCallback(() => {
    pause(false);
    setAttempt((value) => value + 1);
    area.current?.focus({ preventScroll: true });
  }, [pause]);

  useEffect(() => {
    const context = canvas.current?.getContext("2d");
    if (!context) { onPreview?.(false); return; }
    const run = startLevel(level);
    releaseControls();
    isPaused.current = false;
    const keys = keyboard.current;
    const held = pointers.current;
    const pressed = taps.current;
    const pad = controller.current;
    let supported = typeof navigator.getGamepads === "function";
    let lastControllerStatus: ControllerStatus | undefined;
    let last = performance.now();
    let lastReport = 0;
    let elapsed = 0;
    let id = 0;
    const clear = () => { releaseControls(); pad.menu = true; };
    drawArcade(context, level, run);
    onPreview?.(true);
    function frame(now: number) {
      const focus = document.activeElement;
      const visible = !document.hidden && document.hasFocus();
      const editing = focus instanceof HTMLElement && (focus.isContentEditable || focus.matches("input, textarea, select"));
      const active = new Set([...keys.values(), ...held.values()]);
      if (visible && !editing) {
        let pads: (Gamepad | null)[] = [];
        try { if (supported) pads = navigator.getGamepads(); } catch { supported = false; }
        const { status, input } = readArcadeController(pads, pad.index);
        const displayStatus = supported ? status : "unavailable";
        if (displayStatus !== lastControllerStatus) {
          setControllerStatus(displayStatus);
          lastControllerStatus = displayStatus;
        }
        if (input?.menu && !pad.menu) {
          if (run.completed) { pad.menu = true; restart(); return; }
          pause(!isPaused.current);
          active.clear();
        }
        pad.index = input?.index ?? null;
        pad.menu = input?.menu ?? false;
        for (const action of input?.actions ?? []) active.add(action);
      } else {
        active.clear();
        pad.menu = true;
      }
      for (const [action, end] of pressed) {
        if (end <= now) pressed.delete(action);
        else if (visible && !editing) active.add(action);
      }
      elapsed = !visible || isPaused.current || run.completed ? 0 : Math.min(elapsed + (now - last) / 1000, .06);
      last = now;
      const advancing = elapsed >= STEP;
      while (elapsed >= STEP) { advance(run, level, active); elapsed -= STEP; }
      if (advancing) drawArcade(context!, level, run);
      if (!lastReport || (advancing && (now - lastReport >= 70 || run.completed))) {
        setHud({ x: Math.round(run.x), score: run.score, health: run.health, clue: run.clue, checkpoint: run.checkpoint, completed: run.completed });
        lastReport = now;
      }
      id = requestAnimationFrame(frame);
    }
    const releaseKey = (event: globalThis.KeyboardEvent) => keys.delete(event.code);
    window.addEventListener("blur", clear);
    window.addEventListener("keyup", releaseKey);
    document.addEventListener("visibilitychange", clear);
    id = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(id);
      window.removeEventListener("blur", clear);
      window.removeEventListener("keyup", releaseKey);
      document.removeEventListener("visibilitychange", clear);
    };
  }, [attempt, level, onPreview, pause, releaseControls, restart]);

  function keyDown(event: KeyboardEvent) {
    if (event.target !== area.current || event.ctrlKey || event.metaKey || event.altKey) return;
    if (["Escape", "KeyP", "KeyR"].includes(event.code)) {
      event.preventDefault();
      if (!event.repeat) {
        if (event.code === "KeyR") restart();
        else if (!hud.completed) pause(!isPaused.current);
      }
      return;
    }
    const action = ARCADE_KEYS[event.code];
    if (!action) return;
    if (action === "fire" && level.kind !== "run-and-gun") return;
    event.preventDefault();
    keyboard.current.set(event.code, action);
  }

  function control(action: Action, label: string, symbol: string) {
    return <button type="button" aria-label={label} onPointerDown={(event) => {
      event.currentTarget.setPointerCapture(event.pointerId);
      pointers.current.set(event.pointerId, action);
      taps.current.set(action, performance.now() + 100);
    }} onPointerUp={(event) => pointers.current.delete(event.pointerId)}
      onPointerCancel={(event) => pointers.current.delete(event.pointerId)}
      onLostPointerCapture={(event) => pointers.current.delete(event.pointerId)}
      onClick={(event) => { if (event.detail === 0) taps.current.set(action, performance.now() + 150); }}>{symbol}</button>;
  }

  return <section className="arcade-player" aria-label="2D game">
    <div className="arcade-hud"><span>{hud.health} health</span><span>{hud.score} points</span>
      <progress aria-label="Level progress" max={level.exit} value={Math.min(level.exit, hud.x)} />
      <span>{hud.checkpoint ? "Checkpoint saved" : "Find the checkpoint"}</span></div>
    <div ref={area} className="arcade-stage" tabIndex={0} aria-label="Play area" aria-describedby={helpId}
      onKeyDown={keyDown} onBlur={(event) => { if (event.target === event.currentTarget) keyboard.current.clear(); }}>
      <canvas ref={canvas} width={WIDTH} height={HEIGHT} aria-label={`${level.title} game view`} onClick={() => area.current?.focus({ preventScroll: true })} />
      {(hud.completed || paused) && <div className="arcade-overlay">
        <strong>{hud.completed ? "Level cleared" : "Paused"}</strong>
        <button type="button" onClick={hud.completed ? restart : () => { pause(false); area.current?.focus(); }}>
          {hud.completed ? "Play again" : "Resume"}
        </button>
      </div>}
    </div>
    <div className="arcade-controls">
      <div>{control("left", "Move left", "←")}{control("right", "Move right", "→")}</div>
      <div>{control("jump", "Jump", "Jump")}{level.kind === "run-and-gun" && control("fire", "Fire", "Fire")}</div>
    </div>
    <div className="arcade-player-footer"><div className="arcade-input-help" id={helpId}>
      <p><strong>Keyboard</strong> Focus the play area. ←/→ or A/D to move · Space, ↑ or W to jump{level.kind === "run-and-gun" ? " · X or J to fire" : ""} · Esc or P to pause · R to restart.</p>
      <p><strong>Controller</strong> D-pad or left stick to move · Bottom face button to jump{level.kind === "run-and-gun" ? " · Left face button or right trigger to fire" : ""} · Menu/Start to pause, resume, or replay after clearing.</p>
      <p>Press jump again in midair for a double jump. <span role="status">{CONTROLLER_STATUS[controllerStatus]}</span></p>
    </div>
      <button type="button" disabled={paused || hud.completed} onClick={() => pause(true)}>Pause</button>
      <button type="button" onClick={restart}>Restart</button></div>
    {hud.clue && <p className="arcade-message" role="status">{hud.clue}</p>}
  </section>;
}
