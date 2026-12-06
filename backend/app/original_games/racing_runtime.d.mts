import type { RaceSpec } from "../../../frontend/lib/original-game";

export type RaceInput = { throttle?: number; brake?: number; steer?: number; drift?: boolean; shift?: number; automatic?: boolean };
export type Driver = {
  id: string; name: string; car: number; profile: string; progress: number; lane: number;
  lateralSpeed: number; speed: number; gear: number; lapStarted: number | null; lapTimes: number[];
  finish: number | null; drift: boolean; contact: boolean;
};
export type RaceState = { elapsed: number; drivers: Driver[] };
type TrackEdge = { x: number; y: number; start: number; size: number; dx: number; dy: number; angle: number;
  curve: number; surface: RaceSpec["sectors"][number]["surface"]; sector: number };
export type PreparedRace = { length: number; edges: TrackEdge[] };
export const RACE_STEP: number;
export function startRace(race: RaceSpec, car?: number): RaceState;
export function prepareRace(race: RaceSpec): PreparedRace;
export function advanceRace(race: RaceSpec, track: PreparedRace, state: RaceState, input?: RaceInput,
  difficulty?: "easy" | "normal" | "hard", dt?: number): RaceState;
export function pointOnRace(track: PreparedRace, progress: number, lane?: number):
  { x: number; y: number; angle: number; curve: number; surface: TrackEdge["surface"]; sector: number };
export function raceStanding(state: RaceState): Driver[];
export function raceLap(driver: Driver, race: RaceSpec, track: PreparedRace): number;
