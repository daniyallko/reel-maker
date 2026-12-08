import type { GameTerminalEntry } from "./game-projects";

export type ControlBinding = { label: string; keys: string };
export type QASummary = {
  verified_frames: number;
  console_errors: number;
  canvas_changed: boolean;
  critic_scores: Record<string, number>;
  repair_rounds: number;
};

export type OriginalGame = {
  version: 3;
  kind: "original";
  build_id: string;
  title: string;
  premise: string;
  objective: string;
  genre: string;
  controls: ControlBinding[];
  html: string;
  thumbnail_url: string;
  qa_summary: QASummary;
  sound: boolean;
  music_volume: number;
};

export type OriginalBuildStatus = {
  status: "queued" | "running" | "failed" | "cancelled" | "complete";
  attempt: number;
  error: string | null;
  queued_at?: number;
  started_at?: number | null;
  retry_at?: number | null;
  automatic_retries?: number;
  automatic_retry_limit?: number;
  error_code?: string | null;
  can_retry?: boolean;
  events: GameTerminalEntry[];
  draft: string | null;
};

export type OriginalDraft = {
  id: string;
  current: number;
  revision: number;
  history: { revision: number; created: number }[];
  game: OriginalGame;
};
