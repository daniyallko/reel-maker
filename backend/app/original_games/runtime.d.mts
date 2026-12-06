import type { OriginalGame } from "../../../frontend/lib/original-game";

export type GameAction = "left" | "right" | "up" | "down" | "jumpLeft" | "jumpRight" | "interact" | "fire" | "wait";
export type GameState = {
  room: number; x: number; y: number; face: number; rise: number; health: number; oxygen: number;
  inventory: number; coins: number; visited: number; clock: number; flags: number; deaths: number;
  completed: boolean; message: string; following: boolean;
};
export const TICK: number;
export const ACTIONS: GameAction[];
export function startGame(game: OriginalGame): GameState;
export function stepGame(game: OriginalGame, state: GameState, action: GameAction): GameState;
export function verifyGame(game: OriginalGame): { rooms: number; exercised: string[]; ticks: number; coins: number };
