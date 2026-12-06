"use client";

import { useEffect, useRef, useState } from "react";
import { advanceScenario, enemyIntent, startScenario, type ArenaState, type Move, type ScenarioInput } from "../../backend/app/original_games/scenario_runtime.mjs";
import type { AssetRole, OriginalGame, ScenarioSpec } from "@/lib/original-game";

const TILE = 36, WIDTH = TILE * 19, HEIGHT = TILE * 13;
const KEYS: Partial<Record<string, Move>> = {
  ArrowUp: "up", KeyW: "up", ArrowDown: "down", KeyS: "down", ArrowLeft: "left", KeyA: "left", ArrowRight: "right", KeyD: "right",
};
const COMMANDS: Partial<Record<string, keyof ScenarioInput>> = {
  Space: "fire", KeyR: "reload", KeyE: "interact", KeyQ: "ability", KeyB: "build",
};
const MODE_LABEL = { tactical: "Tactical arena", lanes: "Lane strategy", royale: "Survival arena", extraction: "Extraction",
  hero: "Hero arena", idle: "Idle workshop", craft: "Crafting sandbox", deck: "Deck battle", delivery: "Delivery course" };

function draw(ctx: CanvasRenderingContext2D, spec: ScenarioSpec, state: ArenaState, assets: Map<AssetRole, HTMLImageElement>) {
  const [ground, shadows, cover, accent] = spec.palette;
  ctx.fillStyle = ground;
  ctx.fillRect(0, 0, WIDTH, HEIGHT);
  ctx.globalAlpha = .42;
  ctx.drawImage(assets.get("scenery")!, 0, 0, WIDTH, HEIGHT);
  ctx.globalAlpha = 1;
  ctx.strokeStyle = "#ffffff19";
  for (let x = 0; x < 19; x++) for (let y = 0; y < 13; y++) {
    if (spec.tiles[y][x] === "#") {
      ctx.fillStyle = cover;
      ctx.fillRect(x * TILE, y * TILE, TILE, TILE);
      ctx.drawImage(assets.get("tile")!, x * TILE + 2, y * TILE + 2, TILE - 4, TILE - 4);
    }
    ctx.strokeRect(x * TILE, y * TILE, TILE, TILE);
  }
  if (spec.mode === "royale") {
    const radius = state.zone * TILE, x = 9.5 * TILE, y = 6.5 * TILE;
    ctx.beginPath();
    ctx.moveTo(x, y - radius); ctx.lineTo(x + radius, y); ctx.lineTo(x, y + radius); ctx.lineTo(x - radius, y);
    ctx.closePath();
    ctx.setLineDash([7, 4]);
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.lineWidth = 1;
  }
  if (["tactical", "hero", "extraction"].includes(spec.mode)) {
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2;
    ctx.strokeRect(TILE * 16 + 3, TILE * 6 + 3, TILE - 6, TILE - 6);
    ctx.font = "12px system-ui";
    ctx.fillStyle = "#fff";
    ctx.fillText("EXIT", TILE * 16 + 5, TILE * 6 + 24);
  }
  function sprite(role: AssetRole, cell: { x: number; y: number }, size = TILE) {
    const frame = Math.floor(state.tick / 3) % 3 * 64;
    ctx.drawImage(assets.get(role)!, frame, 0, 64, 64, cell.x*TILE + (TILE-size)/2, cell.y*TILE + (TILE-size)/2, size, size);
  }
  state.items.forEach((item) => {
    if (item.kind === "waypoint" && item.order !== state.traveled) return;
    sprite("prop", item, 27);
  });
  state.defenses.forEach((wall) => {
    ctx.fillStyle = shadows;
    ctx.fillRect(wall.x*TILE + 2, wall.y*TILE + 2, TILE - 4, TILE - 4);
    ctx.strokeStyle = accent;
    ctx.strokeRect(wall.x*TILE + 2, wall.y*TILE + 2, TILE - 4, TILE - 4);
  });
  state.actors.forEach((actor) => {
    ctx.fillStyle = actor.team === "ally" ? "#83ffd3" : "#ff8e8b";
    ctx.fillRect(actor.x*TILE + 6, actor.y*TILE + 30, (TILE - 12) * Math.min(1, actor.hp / 3), 3);
    sprite(actor.team === "tower" ? "prop" : "creature", actor);
  });
  ctx.strokeStyle = accent;
  ctx.strokeRect(state.aim.x*TILE + 3, state.aim.y*TILE + 3, TILE - 6, TILE - 6);
  sprite("player", state.player);
  if (state.pulse) {
    ctx.strokeStyle = accent;
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo((state.pulse.from.x + .5)*TILE, (state.pulse.from.y + .5)*TILE);
    ctx.lineTo((state.pulse.to.x + .5)*TILE, (state.pulse.to.y + .5)*TILE);
    ctx.stroke();
    ctx.lineWidth = 1;
  }
}

export function ScenarioPlayer({ game, spec, onFrame }: { game: OriginalGame; spec: ScenarioSpec; onFrame?: (ready: boolean) => void }) {
  const state = useRef(startScenario(spec));
  const input = useRef<ScenarioInput>({});
  const held = useRef(new Set<Move>());
  const playing = useRef(false);
  const canvas = useRef<HTMLCanvasElement>(null);
  const music = useRef<HTMLAudioElement>(null);
  const assets = useRef(new Map<AssetRole, HTMLImageElement>());
  const [hud, setHud] = useState(state.current);
  const [ready, setReady] = useState(false);
  const [active, setActive] = useState(false);
  const [sound, setSound] = useState(false);
  const [error, setError] = useState("");
  const isIdle = spec.mode === "idle", isDeck = spec.mode === "deck";

  function step(action: ScenarioInput) {
    const next = advanceScenario(spec, state.current, action);
    state.current = next;
    setHud(next);
    const context = canvas.current?.getContext("2d");
    if (context && "player" in next && assets.current.size === 5) draw(context, spec, next, assets.current);
  }

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setInterval>;
    const images = new Map<AssetRole, HTMLImageElement>();
    void Promise.all(game.assets.filter((entry) => ["player", "prop", "creature", "scenery", "tile"].includes(entry.role)).map(async (asset) => {
      const image = new Image();
      image.src = asset.url;
      await image.decode();
      images.set(asset.role, image);
    })).then(() => {
      if (!live) return;
      const context = canvas.current?.getContext("2d");
      const initial = state.current;
      if (images.size !== 5 || (!context && !isIdle && !isDeck)) throw new Error("The original game artwork could not load.");
      assets.current = images;
      if (context && "player" in initial) draw(context, spec, initial, images);
      setReady(true);
      onFrame?.(true);
      timer = setInterval(() => {
        if (!playing.current || state.current.status !== "playing") return;
        const pad = typeof navigator.getGamepads === "function" ? Array.from(navigator.getGamepads()).find(
          (candidate) => candidate?.connected && candidate.mapping === "standard",
        ) : null;
        const x = pad?.axes[0] ?? 0, y = pad?.axes[1] ?? 0;
        const move: Move | undefined = x < -.35 ? "left" : x > .35 ? "right" : y < -.35 ? "up" : y > .35 ? "down" : undefined;
        const current = state.current;
        const padFire = pad?.buttons[7]?.pressed;
        const aim = padFire && "player" in current ? current.actors.filter((actor) => actor.team !== "ally").sort((a, b) =>
          Math.hypot(a.x - current.player.x, a.y - current.player.y) - Math.hypot(b.x - current.player.x, b.y - current.player.y))[0] : undefined;
        const action = { ...input.current, aim: aim ?? input.current.aim, move: held.current.values().next().value ?? input.current.move ?? move,
          fire: input.current.fire || padFire, interact: input.current.interact || pad?.buttons[1]?.pressed,
          ability: input.current.ability || pad?.buttons[0]?.pressed };
        input.current = { aim: input.current.aim };
        const next = advanceScenario(spec, state.current, action);
        state.current = next;
        setHud(next);
        if (context && "player" in next) draw(context, spec, next, images);
      }, isIdle ? 450 : 145);
    }).catch((problem: Error) => {
      if (live) { setError(problem.message); onFrame?.(false); }
    });
    return () => { live = false; clearInterval(timer); };
  }, [game, spec, isIdle, isDeck, onFrame]);

  const artwork = (role: string) => game.assets.find((item) => item.role === role)?.url;
  function toggle() {
    playing.current = !playing.current;
    setActive(playing.current);
    held.current.clear();
    if (playing.current) canvas.current?.focus();
  }
  function restart(kit?: "dash" | "shield") {
    state.current = startScenario(spec, kit);
    input.current = {};
    held.current.clear();
    setHud(state.current);
    const context = canvas.current?.getContext("2d");
    if (context && "player" in state.current && assets.current.size === 5) draw(context, spec, state.current, assets.current);
  }
  function queue(action: ScenarioInput) {
    input.current = { ...input.current, ...action };
  }
  function aim(event: React.PointerEvent<HTMLCanvasElement>) {
    const area = event.currentTarget.getBoundingClientRect();
    queue({ aim: { x: Math.floor((event.clientX - area.left) * 19 / area.width), y: Math.floor((event.clientY - area.top) * 13 / area.height) } });
  }
  function audioToggle() {
    if (!music.current) return;
    if (sound) music.current.pause();
    else { music.current.volume = (game.music_volume ?? 65) / 100; void music.current.play().catch(() => {}); }
    setSound(!sound);
  }
  const action = (command: keyof ScenarioInput) => queue({ [command]: true });
  return <section className="original-player scenario-player" aria-label={MODE_LABEL[spec.mode]}>
    <div className="original-player-hud"><strong>{spec.zone}</strong><span>{MODE_LABEL[spec.mode]}</span>
      {"player" in hud && <><span>Health {hud.player.hp}</span><span>Energy cell {hud.ammo}</span><span>Supplies {hud.stock}</span>
        {spec.mode === "tactical" && <span>Round {hud.round} / {spec.target}</span>}
        {spec.mode === "royale" && <span>Rivals {hud.actors.length} · Zone {hud.zone}</span>}
        {spec.mode === "lanes" && <span>Wave {hud.wave} · Towers {hud.captured} / 3</span>}
        {spec.mode === "craft" && <span>Built {hud.captured} / {spec.target}</span>}
        {spec.mode === "hero" && <span>Ability {hud.cooldown || "ready"}</span>}
        {spec.mode === "delivery" && <span>Checkpoints {hud.traveled} / {spec.target}</span>}</>}
      {"points" in hud && <span>{hud.points} points · Level {hud.level}</span>}
      {"hand" in hud && <><span>Health {hud.health} · Guard {hud.guard}</span><span>Energy {hud.energy}</span></>}
    </div>
    {!isIdle && !isDeck && <canvas ref={canvas} width={WIDTH} height={HEIGHT} tabIndex={0} aria-label="Scenario play area"
      onBlur={() => held.current.clear()} onPointerMove={aim} onPointerDown={(event) => { aim(event); queue({ fire: true }); }}
      onKeyDown={(event) => {
        const move = KEYS[event.code], command = COMMANDS[event.code];
        if (move) { event.preventDefault(); held.current.add(move); queue({ move }); }
        if (command) { event.preventDefault(); action(command); }
      }}
      onKeyUp={(event) => { const move = KEYS[event.code]; if (move) held.current.delete(move); }} />}
    {"points" in hud && <div className="scenario-workbench">
      <img src={artwork("player")} alt="" /><div><h2>{spec.collectible} workshop</h2>
      <p>{hud.level ? hud.level + " passive points per cycle" : "Tap to earn enough for your first upgrade."}</p>
      <button type="button" disabled={!ready || hud.status !== "playing"} onClick={() => {
        if (!playing.current) { playing.current = true; setActive(true); }
        step({ tap: true });
      }}>Collect {spec.collectible}</button>
      <button type="button" disabled={hud.points < 4 + 3 * hud.level || hud.status !== "playing"}
        onClick={() => step({ upgrade: true })}>Upgrade for {4 + 3 * hud.level} points</button></div>
    </div>}
    {"hand" in hud && <div className="scenario-workbench scenario-deck">
      <img src={artwork("creature")} alt="" /><div><h2>{spec.opponent} · Encounter {hud.encounter} / {spec.target}</h2>
      <p>Rival health {Math.max(0, hud.enemy)} · Next hit {enemyIntent(hud)}</p>
      {hud.reward ? <div className="scenario-hand"><button type="button" onClick={() => step({ card: 0 })}>Add upgraded strike</button>
        <button type="button" onClick={() => step({ card: 1 })}>Add upgraded guard</button></div> :
        <div className="scenario-hand">{hud.hand.map((card, index) => <button key={index} type="button" disabled={!ready || card.cost > hud.energy || hud.status !== "playing"}
          onClick={() => step({ card: index })}><strong>{card.name}</strong><span>{card.effect} {card.power} · {card.cost} energy</span></button>)}
          <button type="button" disabled={!ready || hud.status !== "playing"} onClick={() => step({ endTurn: true })}>End turn</button></div>}</div>
    </div>}
    {error && <p role="alert">{error}</p>}
    <p className="original-game-message" aria-live="polite">{hud.message}</p>
    <div className="original-controls">
      {!isDeck && <button type="button" disabled={!ready} onClick={toggle}>{active ? "Pause" : "Play"}</button>}
      <button type="button" disabled={!ready} onClick={() => restart()}>Restart</button>
      {game.sound && <button type="button" aria-pressed={sound} onClick={audioToggle}>{sound ? "Mute" : "Enable sound"}</button>}
      {"player" in hud && <>
        {(Object.values(KEYS).filter((move, i, all) => all.indexOf(move) === i) as Move[]).map((move) => <button key={move} type="button"
          onPointerDown={(event) => { event.currentTarget.setPointerCapture(event.pointerId); held.current.add(move); queue({ move }); }}
          onPointerUp={() => held.current.delete(move)} onPointerCancel={() => held.current.delete(move)}>{move}</button>)}
        <button type="button" onClick={() => action("interact")}>Interact</button>
        {!["delivery", "craft"].includes(spec.mode) && <><button type="button" onClick={() => action("fire")}>Fire</button>
          <button type="button" onClick={() => action("reload")}>Reload</button></>}
        {["hero", "lanes"].includes(spec.mode) && <><button type="button" onClick={() => action("ability")}>Ability</button>
          {!active && <label>Kit <select onChange={(event) => restart(event.target.value as "dash" | "shield")}>
            <option value="dash">Dash</option><option value="shield">Shield</option></select></label>}</>}
        {spec.mode === "craft" && <button type="button" onClick={() => action("build")}>Build</button>}
      </>}
    </div>
    {"player" in hud && <p className="original-control-help">Arrows or WASD move. Point or tap to aim. E interacts, Space fires, R reloads, Q uses your ability, and B builds.</p>}
    {game.sound && <audio ref={music} src={artwork("music")} preload="none" loop />}
  </section>;
}
