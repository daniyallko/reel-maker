"use client";

import { useEffect, useRef, useState } from "react";
import { startGame, stepGame, TICK, type GameAction, type GameState } from "../../backend/app/original_games/runtime.mjs";
import type { AssetRole, OriginalGame } from "@/lib/original-game";

const WIDTH = 960, HEIGHT = 400, TILE = 40;
const KEY_ACTION: Partial<Record<string, GameAction>> = {
  ArrowLeft: "left", KeyA: "left", ArrowRight: "right", KeyD: "right",
  ArrowUp: "up", KeyW: "up", Space: "up", ArrowDown: "down", KeyS: "down",
  KeyE: "interact", Enter: "interact", KeyX: "fire", KeyJ: "fire",
};
const ONE_HAND: Partial<Record<string, GameAction>> = { KeyF: "interact", KeyG: "fire" };
const ART: AssetRole[] = ["player", "prop", "creature", "scenery", "tile"];
type Inputs = Set<GameAction>;

function actionFor(held: Inputs, pulse: GameAction | null, pad?: Gamepad): GameAction {
  const button = (index: number) => pad?.buttons[index]?.pressed;
  const axis = pad?.axes[0] ?? 0;
  const vertical = pad?.axes[1] ?? 0;
  const left = held.has("left") || button(14) || axis < -.3;
  const right = held.has("right") || button(15) || axis > .3;
  const up = held.has("up") || button(0) || button(12) || vertical < -.4;
  if (pulse) return pulse;
  if (held.has("interact") || button(1)) return "interact";
  if (held.has("fire") || button(2) || button(7)) return "fire";
  if (left) return up ? "jumpLeft" : "left";
  if (right) return up ? "jumpRight" : "right";
  if (up) return "up";
  return held.has("down") || button(13) || vertical > .4 ? "down" : "wait";
}

function draw(ctx: CanvasRenderingContext2D, game: OriginalGame, state: GameState, images: Map<AssetRole, HTMLImageElement>) {
  const room = game.rooms[state.room];
  const camera = Math.max(0, Math.min(room.grid[0].length * TILE - WIDTH, state.x * TILE - WIDTH * .37));
  const scenery = images.get("scenery")!;
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(scenery, 0, 0, WIDTH, HEIGHT);
  ctx.fillStyle = game.accent;
  ctx.fillRect(0, HEIGHT - 3, WIDTH, 3);
  for (const [y, row] of room.grid.entries()) {
    for (let x = Math.max(0, Math.floor(camera / TILE)); x < Math.min(row.length, Math.ceil((camera + WIDTH) / TILE)); x++) {
      const left = x * TILE - camera, top = y * TILE;
      if (row[x] === "#") ctx.drawImage(images.get("tile")!, left, top, TILE, TILE);
      if (row[x] === "~") {
        ctx.fillStyle = "#24b5cd73";
        ctx.fillRect(left, top, TILE, TILE);
        if (room.grid[y - 1]?.[x] !== "~") {
          ctx.fillStyle = "#a0edffb8";
          ctx.fillRect(left, top + 4, TILE, 2);
        }
      }
      if (row[x] === "^") {
        ctx.strokeStyle = "#ffa997";
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.moveTo(left + 4, top + 36);
        ctx.lineTo(left + 20, top + 12);
        ctx.lineTo(left + 36, top + 36);
        ctx.stroke();
      }
      if (row[x] === "=") ctx.drawImage(images.get("tile")!, left, top - (state.clock % 8 < 4 ? 0 : TILE), TILE, TILE);
    }
  }
  const frame = (Math.floor(state.clock / 2) % 3) * 64;
  function sprite(role: AssetRole, x: number, y: number) {
    ctx.drawImage(images.get(role)!, frame, 0, 64, 64, x * TILE - camera, y * TILE - 4, TILE, TILE);
  }
  room.entities.forEach((entity, index) => {
    if (state.visited & (1 << index)) return;
    const left = entity.x * TILE - camera;
    if (left < -TILE || left > WIDTH) return;
    sprite(entity.kind === "escort" || entity.kind === "enemy" ? "creature" : "prop", entity.x, entity.y);
    ctx.font = "bold 12px system-ui";
    ctx.textAlign = "center";
    ctx.lineWidth = 4;
    ctx.strokeStyle = "#10151c";
    ctx.fillStyle = "#fff";
    ctx.strokeText(entity.label, left + TILE / 2, entity.y * TILE - 9, 150);
    ctx.fillText(entity.label, left + TILE / 2, entity.y * TILE - 9, 150);
  });
  if (state.following) sprite("creature", state.x - state.face, state.y);
  sprite("player", state.x, state.y);
}

function loadImage(url: string) {
  const image = new Image();
  image.src = url;
  return image.decode().then(() => image);
}

export function OriginalGamePlayer({ game, onFrame }: { game: OriginalGame; onFrame?: (ready: boolean) => void }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const active = useRef(new Set<GameAction>());
  const pulse = useRef<GameAction | null>(null);
  const state = useRef(startGame(game));
  const music = useRef<HTMLAudioElement>(null);
  const reward = useRef<HTMLAudioElement>(null);
  const danger = useRef<HTMLAudioElement>(null);
  const soundRef = useRef(false);
  const pausedRef = useRef(true);
  const [hud, setHud] = useState(state.current);
  const [paused, setPaused] = useState(true);
  const [sound, setSound] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setInterval> | undefined;
    const context = canvas.current?.getContext("2d");
    const artwork = new Map<AssetRole, HTMLImageElement>();
    let menuPressed = false;
    state.current = startGame(game);
    setHud(state.current);
    void Promise.all(ART.map(async (role) => {
      const asset = game.assets.find((item) => item.role === role);
      if (!asset) throw new Error("The game package is missing artwork.");
      artwork.set(role, await loadImage(asset.url));
    })).then(() => {
      if (!live) return;
      if (!context) throw new Error("This browser could not start the game canvas.");
      draw(context, game, state.current, artwork);
      onFrame?.(true);
      timer = setInterval(() => {
        const pad = typeof navigator.getGamepads === "function" ? Array.from(navigator.getGamepads()).find(
          (item) => item?.connected && item.mapping === "standard",
        ) : undefined;
        const menu = pad?.buttons[9]?.pressed ?? false;
        if (menu && !menuPressed) {
          pausedRef.current = !pausedRef.current;
          setPaused(pausedRef.current);
        }
        menuPressed = menu;
        const action = actionFor(active.current, pulse.current, pad ?? undefined);
        pulse.current = null;
        if (pausedRef.current && action !== "wait") {
          pausedRef.current = false;
          setPaused(false);
        }
        if (pausedRef.current || state.current.completed) {
          draw(context, game, state.current, artwork);
          return;
        }
        const previous = state.current;
        const next = stepGame(game, previous, action);
        state.current = next;
        if (soundRef.current) {
          const effect = next.deaths > previous.deaths || next.health < previous.health ? danger.current :
            next.coins > previous.coins || next.inventory > previous.inventory || next.room > previous.room || next.completed ? reward.current : null;
          if (effect) { effect.currentTime = 0; void effect.play().catch(() => {}); }
        }
        setHud(next);
        draw(context, game, next, artwork);
      }, TICK);
    }).catch((failure: Error) => {
      if (live) { setError(failure.message); onFrame?.(false); }
    });
    return () => { live = false; clearInterval(timer); };
  }, [game, onFrame]);

  function setPlaying(play: boolean) {
    pausedRef.current = !play;
    setPaused(!play);
    active.current.clear();
  }

  function restart() {
    state.current = startGame(game);
    setHud(state.current);
    setPlaying(true);
    canvas.current?.focus();
  }

  function toggleSound() {
    if (soundRef.current) music.current?.pause();
    else if (music.current) {
      music.current.volume = (game.music_volume ?? 65) / 100;
      void music.current.play().catch(() => {});
    }
    soundRef.current = !soundRef.current;
    setSound(soundRef.current);
  }

  function tap(action: GameAction) {
    pulse.current = action;
    if (pausedRef.current) setPlaying(true);
  }

  const room = game.rooms[hud.room];
  const oneHand = game.keyboard_layout === "one-hand";
  const keyAction = (code: string) => (oneHand ? ONE_HAND[code] : undefined) ?? KEY_ACTION[code];
  const asset = (role: AssetRole) => game.assets.find((item) => item.role === role)?.url;
  const controls: [GameAction, string][] = [["left", "Left"], ["right", "Right"], ["up", "Jump / swim up"],
    ...(game.features.includes("swim") ? [["down", "Swim down"] as [GameAction, string]] : []),
    ["interact", "Interact"], ...(game.features.includes("shoot") ? [["fire", "Fire"] as [GameAction, string]] : [])];

  return <section className="original-player" aria-label="Generated 2D game">
    <div className="original-player-hud">
      <strong>{room.name}</strong><span>Health {hud.health}</span>
      {game.features.includes("oxygen") && <span>Oxygen {Math.ceil(hud.oxygen * 100 / 64)}%</span>}
      <span>Items {hud.inventory}</span>{game.features.includes("shop") && <span>Coins {hud.coins}</span>}
      {game.timer_seconds && <span>Time {Math.floor(hud.clock * TICK / 1000)} / {game.timer_seconds}s</span>}
    </div>
    <canvas ref={canvas} width={WIDTH} height={HEIGHT} tabIndex={0} aria-label="Game play area"
      onBlur={() => active.current.clear()}
      onKeyDown={(event) => {
        if (event.code === "Escape") { event.preventDefault(); setPlaying(pausedRef.current); return; }
        if (event.code === "KeyR") { event.preventDefault(); restart(); return; }
        const action = keyAction(event.code);
        if (action) {
          event.preventDefault();
          active.current.add(action);
          if (action === "interact" || action === "fire") pulse.current = action;
        }
      }}
      onKeyUp={(event) => { const action = keyAction(event.code); if (action) active.current.delete(action); }} />
    {error && <p role="alert">{error}</p>}
    <p className="original-game-message" aria-live="polite">{hud.message}</p>
    <div className="original-controls">
      <button type="button" onClick={() => { setPlaying(paused); if (paused) canvas.current?.focus(); }}>{paused ? "Play" : "Pause"}</button>
      {controls.map(([action, label]) => <button type="button" key={action}
        onPointerDown={(event) => { event.currentTarget.setPointerCapture(event.pointerId); tap(action); active.current.add(action); }}
        onPointerUp={() => active.current.delete(action)} onPointerCancel={() => active.current.delete(action)}
        onClick={(event) => { if (event.detail === 0) tap(action); }}>{label}</button>)}
      <button type="button" onClick={restart}>Restart</button>
      {game.sound && <button type="button" aria-pressed={sound} onClick={toggleSound}>{sound ? "Mute" : "Enable sound"}</button>}
    </div>
    <p className="original-control-help">Arrow keys or WASD to move. Space jumps or swims up. {oneHand ? "F interacts." : "E interacts."} {game.features.includes("shoot") && (oneHand ? "G fires. " : "X fires. ")}
      Standard controllers use the D-pad or stick, the bottom button to jump, and the right button to interact.</p>
    {game.sound && <>
      <audio ref={music} src={asset("music")} preload="none" loop />
      <audio ref={reward} src={asset("reward")} preload="none" />
      <audio ref={danger} src={asset("danger")} preload="none" />
    </>}
  </section>;
}
