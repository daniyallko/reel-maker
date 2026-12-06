"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { advanceRace, pointOnRace, prepareRace, raceLap, raceStanding, RACE_STEP,
  startRace, type RaceInput } from "../../backend/app/original_games/racing_runtime.mjs";
import { drawRaceFrame, drawRaceScene, RACE_HEIGHT, RACE_WIDTH, type RaceImages } from "@/lib/racing-render";
import type { OriginalGame, RaceSpec } from "@/lib/original-game";

type Control = "throttle" | "brake" | "left" | "right" | "drift";
const KEYS: Partial<Record<string, Control>> = {
  ArrowUp: "throttle", KeyW: "throttle", ArrowDown: "brake", KeyS: "brake",
  ArrowLeft: "left", KeyA: "left", ArrowRight: "right", KeyD: "right", Space: "drift",
};
const CONTROLS: [Control, string][] = [["left", "Steer left"], ["right", "Steer right"],
  ["throttle", "Throttle"], ["brake", "Brake"], ["drift", "Drift"]];
const speedDisplay = (speed: number) => Math.round(speed * .65);
const clockDisplay = (seconds: number) => Math.floor(seconds / 60) + ":" + (seconds % 60).toFixed(2).padStart(5, "0");

function getPad() {
  if (typeof navigator.getGamepads !== "function") return undefined;
  return Array.from(navigator.getGamepads()).find((pad) => pad?.connected && pad.mapping === "standard") ?? undefined;
}

export function RacingPlayer({ game, race, onFrame }: { game: OriginalGame; race: RaceSpec; onFrame?: (ready: boolean) => void }) {
  const track = useMemo(() => prepareRace(race), [race]);
  const state = useRef(startRace(race));
  const canvas = useRef<HTMLCanvasElement>(null);
  const music = useRef<HTMLAudioElement>(null);
  const resultSound = useRef<HTMLAudioElement>(null);
  const playing = useRef(false);
  const started = useRef(false);
  const manual = useRef(false);
  const shift = useRef(0);
  const controls = useRef(new Set<Control>());
  const [hud, setHud] = useState(state.current);
  const [startedUI, setStartedUI] = useState(false);
  const [paused, setPaused] = useState(true);
  const [gearbox, setGearbox] = useState("automatic");
  const [car, setCar] = useState(0);
  const [ready, setReady] = useState(false);
  const [sound, setSound] = useState(false);
  const [failure, setFailure] = useState("");

  useEffect(() => {
    let live = true, animation = 0;
    const context = canvas.current?.getContext("2d");
    let previousTime = 0, lastHud = 0, accumulator = 0, gamepadEdges = [false, false, false];
    let scene: HTMLCanvasElement;
    const images: RaceImages = new Map();
    const clearControls = () => controls.current.clear();
    const unlock = () => {
      if (!started.current) { started.current = true; setStartedUI(true); }
      playing.current = !playing.current;
      setPaused(!playing.current);
      clearControls();
    };
    function frame(time: number) {
      if (!live || !context) return;
      const elapsed = previousTime ? Math.min(.08, (time - previousTime) / 1000) : 0;
      previousTime = time;
      const pad = getPad();
      const edge = [9, 4, 5].map((id) => pad?.buttons[id]?.pressed === true);
      if (edge[0] && !gamepadEdges[0]) unlock();
      if (edge[1] && !gamepadEdges[1]) shift.current = -1;
      if (edge[2] && !gamepadEdges[2]) shift.current = 1;
      gamepadEdges = edge;

      if (playing.current) {
        accumulator += elapsed;
        const axis = pad?.axes[0] ?? 0;
        const input: RaceInput = {
          throttle: controls.current.has("throttle") || pad?.buttons[12]?.pressed ? 1 : pad?.buttons[7]?.value ?? 0,
          brake: controls.current.has("brake") || pad?.buttons[13]?.pressed ? 1 : pad?.buttons[6]?.value ?? 0,
          steer: controls.current.has("left") || pad?.buttons[14]?.pressed ? -1 :
            controls.current.has("right") || pad?.buttons[15]?.pressed ? 1 : Math.abs(axis) > .17 ? axis : 0,
          drift: controls.current.has("drift") || pad?.buttons[0]?.pressed,
          automatic: !manual.current,
        };
        while (accumulator >= RACE_STEP) {
          const previous = state.current;
          state.current = advanceRace(race, track, previous, { ...input, shift: shift.current }, game.difficulty);
          shift.current = 0;
          accumulator -= RACE_STEP;
          const driver = state.current.drivers[0];
          if (driver.finish !== null && previous.drivers[0].finish === null && music.current && !music.current.paused) {
            void resultSound.current?.play().catch(() => {});
          }
        }
        if (time - lastHud >= 90) { lastHud = time; setHud(state.current); }
      } else {
        accumulator = 0;
      }
      drawRaceFrame(context, race, track, state.current, scene, images, game.accent);
      animation = requestAnimationFrame(frame);
    }

    const roles = ["scenery", "tile", ...race.garage.map((entry) => entry.asset)];
    void Promise.all(game.assets.filter((asset) => roles.includes(asset.role)).map(async (asset) => {
      const image = new Image();
      image.src = asset.url;
      await image.decode();
      images.set(asset.role, image);
    })).then(() => {
      if (!live) return;
      if (!context || images.size !== roles.length) throw new Error("The racing artwork could not load.");
      scene = drawRaceScene(race, track, images);
      drawRaceFrame(context, race, track, state.current, scene, images, game.accent);
      setReady(true);
      onFrame?.(true);
      animation = requestAnimationFrame(frame);
    }).catch((error: Error) => {
      if (live) { setFailure(error.message); onFrame?.(false); }
    });
    window.addEventListener("blur", clearControls);
    return () => { live = false; cancelAnimationFrame(animation); window.removeEventListener("blur", clearControls); };
  }, [race, track, game, onFrame]);

  function reset(carIndex: number) {
    state.current = startRace(race, carIndex);
    controls.current.clear();
    shift.current = 0;
    setHud(state.current);
  }

  function toggleRace() {
    if (!started.current) { started.current = true; setStartedUI(true); }
    playing.current = !playing.current;
    setPaused(!playing.current);
    controls.current.clear();
    if (playing.current) canvas.current?.focus();
  }

  function backToGarage() {
    reset(car);
    playing.current = false;
    started.current = false;
    setPaused(true);
    setStartedUI(false);
  }

  function toggleSound() {
    if (!music.current) return;
    if (sound) music.current.pause();
    else {
      music.current.volume = (game.music_volume ?? 65) / 100;
      void music.current.play().catch(() => {});
    }
    setSound(!sound);
  }

  const player = hud.drivers[0];
  const standings = raceStanding(hud);
  const position = standings.findIndex((driver) => driver.id === "player") + 1;
  const sector = race.sectors[pointOnRace(track, player.progress).sector];
  const asset = (role: string) => game.assets.find((entry) => entry.role === role)?.url;

  return <section className="original-player racing-player" aria-label="Generated race">
    <div className="racing-dashboard">
      <div><strong>{race.circuit}</strong><span>{sector.name} · {sector.surface}</span></div>
      <div><strong>{speedDisplay(player.speed)}</strong><span>km/h</span></div>
      <div><strong>{player.gear}</strong><span>Gear</span></div>
      <div><strong>{raceLap(player, race, track)} / {race.laps}</strong><span>Lap</span></div>
      <div><strong>{position} / {standings.length}</strong><span>Position</span></div>
    </div>
    <canvas ref={canvas} width={RACE_WIDTH} height={RACE_HEIGHT} tabIndex={0} aria-label="Circuit play area"
      onBlur={() => controls.current.clear()}
      onKeyDown={(event) => {
        if (event.code === "Escape" && startedUI) { event.preventDefault(); toggleRace(); return; }
        if (event.code === "KeyQ" || event.code === "KeyE") {
          event.preventDefault();
          if (!event.repeat) shift.current = event.code === "KeyQ" ? -1 : 1;
          return;
        }
        const action = KEYS[event.code];
        if (action) { event.preventDefault(); controls.current.add(action); }
      }}
      onKeyUp={(event) => { const action = KEYS[event.code]; if (action) controls.current.delete(action); }} />
    {failure && <p role="alert">{failure}</p>}
    {player.finish !== null && <p className="racing-finish" role="status">
      Race complete · Position {position} · {clockDisplay(player.finish)}
    </p>}
    {!startedUI && <fieldset className="race-garage">
      <legend>Choose your car</legend>
      <div className="race-garage-grid">{race.garage.map((entry, index) => <button type="button" key={entry.asset} aria-pressed={car === index}
        onClick={() => { setCar(index); reset(index); }}>
        <img src={asset(entry.asset)} alt="" /><strong>{entry.name}</strong>
        <span>{entry.profile} · {speedDisplay(entry.top_speed)} km/h</span>
      </button>)}</div>
    </fieldset>}
    <div className="original-controls racing-controls">
      <button type="button" disabled={!ready} onClick={toggleRace}>{!startedUI ? "Start race" : paused ? "Resume race" : "Pause race"}</button>
      {startedUI && <button type="button" onClick={backToGarage}>Return to garage</button>}
      <label>Gearbox <select value={gearbox} onChange={(event) => { setGearbox(event.target.value); manual.current = event.target.value === "manual"; }}>
        <option value="automatic">Automatic</option><option value="manual">Manual</option>
      </select></label>
      {gearbox === "manual" && <><button type="button" onClick={() => { shift.current = -1; }}>Gear down</button>
        <button type="button" onClick={() => { shift.current = 1; }}>Gear up</button></>}
      {game.sound && <button type="button" aria-pressed={sound} onClick={toggleSound}>{sound ? "Mute" : "Enable sound"}</button>}
    </div>
    {startedUI && <div className="original-controls racing-drive-controls" aria-label="Driving controls">
      {CONTROLS.map(([action, label]) => <button type="button" key={action}
        onPointerDown={(event) => { event.currentTarget.setPointerCapture(event.pointerId); controls.current.add(action); }}
        onPointerUp={() => controls.current.delete(action)} onPointerCancel={() => controls.current.delete(action)}>{label}</button>)}
    </div>}
    <div className="racing-details">
      <p>{player.drift ? "Drifting" : player.contact ? "Contact" : "Track time"} · {clockDisplay(Math.max(0, hud.elapsed))}
        {player.lapTimes.length > 0 && " · Best lap " + clockDisplay(Math.min(...player.lapTimes))}</p>
      <ol aria-label="Live race standings">{standings.map((driver) => <li key={driver.id}>
        <span>{driver.name} · {race.garage[driver.car].name}</span>
        <span>{driver.finish === null ? "Lap " + raceLap(driver, race, track) : clockDisplay(driver.finish)}</span>
      </li>)}</ol>
      <p className="original-control-help">Arrows or WASD drive. Space drifts. Q and E shift manually. On a standard controller, steer with the stick, drive with the triggers, drift with the bottom button, and shift with the bumpers.</p>
    </div>
    {game.sound && <><audio ref={music} src={asset("music")} preload="none" loop />
      <audio ref={resultSound} src={asset("reward")} preload="none" /></>}
  </section>;
}
