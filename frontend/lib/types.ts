export type AssetKind = "photo" | "video";
export type AssetStatus = "pending" | "kept" | "rejected";
export type Genre = "action" | "indie" | "comedy" | "scifi";
export type ProjectStatus = "queued" | "running" | "complete" | "failed" | "cancelled";

export interface CuratedAsset {
  id: string;
  filename: string;
  kind: AssetKind;
  status: AssetStatus;
  score: number;
  emotion: number;
  lighting: number;
  action: number;
  kept: boolean;
  hero: boolean;
  rejection_reason: string | null;
  url: string;
  thumbnail_url: string;
  duration: number | null;
  width: number | null;
  height: number | null;
}

export interface VibeProfile {
  transcript: string;
  destination: string;
  inside_jokes: string[];
  plot_twists: string[];
  energy: string;
}

export interface CastCredit {
  name: string;
  role: string;
  asset_id: string | null;
  card_url: string | null;
}

export interface EDLSegment {
  asset_id: string;
  act: 1 | 2 | 3;
  start: number;
  end: number;
  ken_burns: "zoom_in" | "zoom_out" | "pan_left" | "pan_right";
  title_card: string | null;
  voiceover: string | null;
}

export interface TrailerEDL {
  title: string;
  tagline: string;
  duration: number;
  genre: Genre;
  segments: EDLSegment[];
  cast: CastCredit[];
  beat_markers: number[];
}

export interface PressKitOutput {
  trailer_url: string;
  poster_url: string;
  cast_cards: CastCredit[];
  edl: TrailerEDL;
  duration: number;
  beat_markers: number[];
}

export interface AgentStatusEvent<TOutput = PressKitOutput, TAsset = CuratedAsset> {
  id: number;
  project_id: string;
  agent: string;
  status: "pending" | "running" | "complete" | "failed" | "cancelled";
  message: string;
  progress: number;
  timestamp: number;
  assets: TAsset[] | null;
  payload?: {
    output?: TOutput;
    edl?: TrailerEDL;
    vibe?: VibeProfile;
    [key: string]: unknown;
  } | null;
}

export interface ProjectSnapshot {
  id: string;
  status: ProjectStatus;
  genre: Genre;
  created_at: number;
  assets: CuratedAsset[];
  events: AgentStatusEvent[];
  output: PressKitOutput | null;
  error: string | null;
}

export interface StudioAsset {
  id: string;
  kind: "screenshot" | "image" | "video" | "art" | "thumbnail" | "audio" | "critique";
  label: string;
  url: string;
  mime_type: string;
}

export interface StoryScene {
  id: string;
  start: number;
  end: number;
  headline: string;
  narration: string;
  visual_prompt: string;
  source_refs: number[];
  claims?: VerifiedClaim[];
  visual_type?: "screenshot" | "source_image" | "generated_art" | "kinetic_type" | "diagram" | "data";
  layout?: "hero" | "split" | "bento" | "full_bleed";
  camera?: "push_in" | "pull_out" | "pan_left" | "pan_right" | "static";
  animation?: "clip_reveal" | "stagger" | "counter_roll" | "path_draw" | "parallax";
  transition?: "cut" | "wipe" | "whip" | "dissolve";
  sfx?: "whoosh" | "pop" | "bass_drop" | "none";
  callouts?: string[];
  metrics?: { label: string; value: number; display: string }[];
}

export interface SourceCitation {
  locator?: string | null;
  url: string;
  title: string;
  claim: string;
}

export type ClaimVerification = "verified" | "pending" | "legacy_review";

export interface VerifiedClaim {
  id: string;
  placement: "title" | "headline" | "narration" | "graphic";
  text: string;
  status: "supported" | "contradicted" | "insufficient" | "nonfactual";
  evidence?: SourceCitation | null;
  reason: string;
}

export interface StudioOutput {
  enhanced_brief?: string | null;
  html_url?: string | null;
  title: string;
  trailer_url: string;
  thumbnail_url: string;
  preview_url: string;
  duration: number;
  bpm: number;
  scenes: StoryScene[];
  sources: SourceCitation[];
  script: string;
  source_url: string | null;
  style: string;
  voice: string;
  quality_mode?: "strict" | "draft";
  review_label?: string | null;
  claim_verification?: ClaimVerification;
  narration_voice?: string | null;
  production_provider?: string | null;
  production_models?: string[];
  critique_scores?: Record<string, number>;
}

export type ReelClip = { id: string; scene_id: string; start: number; end: number };
export type ReelStill = { frame: number; url: string };
export type ReelDesign = {
  font: "original" | "sans" | "serif" | "mono";
  music: "original" | "launch" | "tech_launch" | "deep_dive" | "roast" | "none";
  variation: number;
  music_gain: number;
  voice_gain: number;
  fade_frames: number;
  clips: ReelClip[] | null;
  caption_text: Record<number, string>;
  caption_timing: Record<number, [number, number]>;
};

export interface ReelNote {
  id: string;
  frame: number;
  text: string;
  status?: "open" | "resolved";
}

export interface ReelEditorData {
  can_edit?: boolean;
  design: ReelDesign;
  revision: number;
  motion_revision?: string | null;
  motion_history?: (string | null)[];
  claim_verification?: ClaimVerification;
  notes: ReelNote[];
  undo?: ReelDesign[];
  redo?: ReelDesign[];
  captions: { id: number; start: number; end: number; text: string; estimated: boolean; source_offset: number }[];
  clips: (ReelClip & { offset: number })[];
  source_clips: ReelClip[];
  total_frames: number;
  audio_url: string;
  stills: ReelStill[];
}

export interface SceneDraft {
  id: string;
  note_id: string;
  shot: number;
  base_revision: number;
  status: "drafting" | "ready" | "rejected" | "failed" | "applied" | "restored";
  review: string;
  applied_motion?: string | null;
}

export interface ReelExport {
  revision: string;
  status: "rendering" | "complete" | "failed";
  url?: string;
  error?: string;
}

export interface StudioProjectSnapshot {
  id: string;
  can_resume?: boolean;
  can_cancel?: boolean;
  status: ProjectStatus;
  source_url: string;
  source_title?: string;
  style: string;
  voice: string;
  quality_mode?: "strict" | "draft";
  created_at: number;
  assets: StudioAsset[];
  events: AgentStatusEvent<StudioOutput, StudioAsset>[];
  output: StudioOutput | null;
  error: string | null;
}

export interface ProjectInput {
  files: File[];
  cast: string[];
  genre: Genre;
  notes: string;
  voiceNote: Blob | null;
}
