import type { ScenarioSpec, ScenarioCard } from "../../../frontend/lib/original-game";

type Cell = { x: number; y: number };
type Base = { tick: number; message: string; status: "playing" | "won" | "lost" };
export type Move = "up" | "down" | "left" | "right";
export type ScenarioInput = { move?: Move; aim?: Cell; fire?: boolean; reload?: boolean; interact?: boolean;
  ability?: boolean; build?: boolean; tap?: boolean; upgrade?: boolean; card?: number; endTurn?: boolean };
export type ArenaState = Base & { player: Cell & { hp: number }; aim: Cell; actors: (Cell & { hp: number; team: string; label: string })[];
  items: (Cell & { kind: string; order?: number })[]; stock: number; score: number; ammo: number; cooldown: number;
  captured: number; round: number; traveled: number; zone: number; wave: number; defenses: (Cell & { hp: number })[];
  pulse: { from: Cell; to: Cell } | null };
export type IdleState = Base & { points: number; earned: number; level: number };
export type DeckState = Base & { health: number; guard: number; energy: number; encounter: number; enemy: number;
  hand: ScenarioCard[]; reward: boolean; turn: number };
export type ScenarioState = ArenaState | IdleState | DeckState;
export const DIRECTIONS: Record<Move, [number, number]>;
export function startScenario(spec: ScenarioSpec, kit?: "dash" | "shield"): ScenarioState;
export function advanceScenario(spec: ScenarioSpec, state: ScenarioState, input?: ScenarioInput): ScenarioState;
export function enemyIntent(state: DeckState): number;
