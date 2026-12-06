import type { GameTerminalEntry } from "./game-projects";

export type Entity = {
  x: number; y: number; kind: "pickup" | "shop" | "escort" | "switch" | "enemy" | "checkpoint" | "exit"; label: string;
};
export type OriginalRoom = { name: string; guidance: string; grid: string[]; entities: Entity[] };
export type CarAsset = "car_0" | "car_1" | "car_2" | "car_3";
export type AssetRole = "player" | "prop" | "creature" | "scenery" | "tile" | "music" | "reward" | "danger" | CarAsset;
export type RaceCar = {
  name: string; asset: CarAsset; paint: string; trim: string;
  profile: "compact" | "touring" | "rally" | "coupe" | "utility";
  top_speed: number; acceleration: number; handling: number; grip: number;
};
export type RaceSpec = {
  circuit: string; laps: number; width: number;
  centerline: { x: number; y: number }[];
  sectors: { name: string; radius: number; surface: "asphalt" | "gravel" | "wet" }[];
  garage: RaceCar[];
  rivals: { name: string; pace: "balanced" | "aggressive" | "technical" | "sprinter"; car: number }[];
  ground: string; road: string; shoulder: string;
};
export type ScenarioMode = "tactical" | "lanes" | "royale" | "extraction" | "hero" | "idle" | "craft" | "deck" | "delivery";
export type ScenarioCard = { name: string; effect: "strike" | "guard" | "heal" | "draw"; cost: number; power: number };
export type ScenarioSpec = { mode: ScenarioMode; zone: string; collectible: string; opponent: string; target: number;
  layout: "courtyard" | "crossroads" | "orchard"; tiles: string[]; cards: ScenarioCard[]; palette: string[] };
export type OriginalGame = {
  version: 2; kind: "original"; build_id: string; title: string; premise: string; objective: string; features: string[];
  timer_seconds: number | null; difficulty: "easy" | "normal" | "hard"; rooms: OriginalRoom[]; race?: RaceSpec | null; scenario?: ScenarioSpec | null;
  assets: { role: AssetRole; url: string; digest: string }[]; accent: string; sound: boolean; music_volume?: number; keyboard_layout?: "standard" | "one-hand";
};
export type OriginalBuildStatus = {
  status: "queued" | "running" | "failed" | "cancelled" | "complete"; attempt: number; error: string | null;
  queued_at?: number; started_at?: number | null; retry_at?: number | null;
  automatic_retries?: number; automatic_retry_limit?: number; error_code?: string | null; can_retry?: boolean;
  events: GameTerminalEntry[]; draft: string | null;
};
export type OriginalDraft = { id: string; current: number; revision: number; history: { revision: number; created: number }[]; game: OriginalGame };
