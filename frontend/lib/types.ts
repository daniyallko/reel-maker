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

export type TrackLane = "footage" | "graphics" | "titles" | "narration" | "music" | "effects";

export type ReelClip = {
  id: string;
  scene_id: string;
  start: number;
  end: number;
  track?: TrackLane;
  slip_frames?: number;
  speed?: number;
  speed_curve?: "constant" | "ease_in_out" | "ramp_in" | "ramp_out";
  transition?: "inherit" | "cut" | "wipe" | "whip" | "dissolve";
  transition_frames?: number | null;
  independent_narration?: boolean;
};

export interface TimelineTrackItem {
  id: string;
  lane: TrackLane;
  label: string;
  start_frame: number;
  end_frame: number;
  asset_id?: string | null;
  asset_version?: string | null;
  speed: number;
  gain: number;
  transition: "none" | "cut" | "wipe" | "whip" | "dissolve";
  locked: boolean;
}

export interface MaskKeyframe {
  shape: "none" | "rounded" | "circle" | "rect" | "inset";
  x: number;
  y: number;
  w: number;
  h: number;
  radius: number;
}

export interface RegionalMask {
  opening: MaskKeyframe;
  ending: MaskKeyframe;
  easing: "linear" | "ease_in" | "ease_out" | "ease_in_out";
}

export type EmphasisStyle = "normal" | "measured" | "energized";

export interface VoiceLineTake {
  take_id: string;
  created_at: number;
  status: "approved" | "draft";
  label: string;
  text: string;
  spoken_text: string;
  pronunciation: Record<string, string>;
  pause_ms: number;
  emphasis: EmphasisStyle;
  voice_scale: number;
  duration_seconds: number;
  relative_path: string;
}

export interface VoiceLineState {
  shot_id: string;
  approved_take_id: string;
  original_text: string;
  takes: VoiceLineTake[];
}

export interface VoiceAuditionManifest {
  version: number;
  lines: VoiceLineState[];
}

export type ReelStill = { frame: number; url: string };

export interface CameraKeyframe {
  focus_x: number;
  focus_y: number;
  zoom: number;
  pan_x: number;
  pan_y: number;
}

export interface CameraTreatment {
  opening: CameraKeyframe;
  ending: CameraKeyframe;
  easing: "linear" | "ease_in" | "ease_out" | "ease_in_out";
  accent_lift: number;
}

export type AssetCategory = "person" | "product" | "place" | "prop" | "look" | "footage" | "graphic";

export interface LookSettings {
  look_id?: string;
  name: string;
  font: "original" | "sans" | "serif" | "mono";
  exposure: number;
  contrast: number;
  saturation: number;
  temperature: number;
  accent?: string;
  background?: string;
}

export interface AssetDerivative {
  kind: "original" | "thumb" | "preview" | "proxy";
  relative_path: string;
  media_type: string;
  width?: number | null;
  height?: number | null;
  duration_seconds?: number | null;
  byte_size: number;
}

export interface AssetVersion {
  version: string;
  created_at: number;
  note: string;
  original: AssetDerivative;
  derivatives: AssetDerivative[];
  look?: LookSettings | null;
  sha256: string;
}

export interface ProjectAsset {
  asset_id: string;
  name: string;
  category: AssetCategory;
  tags: string[];
  latest_version: string;
  versions: AssetVersion[];
}

export interface AssetLibrary {
  version: number;
  assets: ProjectAsset[];
}

export interface ContinuityFinding {
  code: string;
  severity: "warning" | "error" | "info";
  shot_ids: string[];
  message: string;
  suggestion: string;
}

export interface ContinuityPairSummary {
  from_shot_id: string;
  to_shot_id: string;
  shared_subject_track: string;
  shared_asset_ids: string[];
  focus_delta: number;
  cut_frame: number;
}

export interface ContinuityReport {
  plan_revision: number;
  edits_revision: number;
  passed: boolean;
  review_times: number[];
  pairs: ContinuityPairSummary[];
  findings: ContinuityFinding[];
  factual_status: "verified" | "pending" | "none";
  director_review: string;
  reviewed_at?: number | null;
}

export interface ShotAssetRef {
  asset_id: string;
  version: string;
  role: "primary" | "background" | "subject" | "foreground" | "reference" | "audio" | "look";
  label: string;
  url: string;
  layer_order?: number;
  opacity?: number;
  mask?: "none" | "rounded" | "circle" | "inset";
  region_mask?: RegionalMask | null;
  parallax?: number | null;
}

export interface ShotContinuityRule {
  subject_track: string;
  direction: string;
  eyeline: string;
  carry_palette: boolean;
}

export interface ShotTake {
  take_id: string;
  created_at: number;
  source: "initial" | "manual" | "antigravity" | "restored";
  status: "approved" | "draft" | "rejected";
  label: string;
  note: string;
  duration_frames: number;
  extension_frames?: number;
  treatment: CameraTreatment;
  asset_refs: ShotAssetRef[];
  look?: LookSettings | null;
  spatial_recipe?: object | null;
  review: string;
  note_id?: string | null;
}

export interface ShotSpec {
  shot_id: string;
  purpose: string;
  duration_frames: number;
  headline: string;
  narration: string;
  visual_prompt: string;
  transition: string;
  events?: { id: string; frame: number; estimated: boolean; effect: string; music_gain: number | null }[];
  locked: boolean;
  approved_take_id: string;
  asset_refs: ShotAssetRef[];
  continuity: ShotContinuityRule;
  takes: ShotTake[];
  take_history: string[];
}

export interface ShotPlan {
  version: number;
  plan_revision: number;
  fps: number;
  title: string;
  style: string;
  voice: string;
  bpm: number;
  palette: Record<string, string>;
  visual_style: string;
  continuity: string;
  shots: ShotSpec[];
}
export type ReelDesign = {
  font: "original" | "sans" | "serif" | "mono";
  music: "original" | "launch" | "tech_launch" | "deep_dive" | "roast" | "none";
  variation: number;
  music_gain: number;
  voice_gain: number;
  fade_frames: number;
  ducking?: number;
  cue_align?: boolean;
  clips: ReelClip[] | null;
  tracks?: TimelineTrackItem[];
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
  clips: (ReelClip & { offset: number; duration?: number; picture_frames?: number[] })[];
  source_clips: ReelClip[];
  tracks?: TimelineTrackItem[];
  total_frames: number;
  fps?: number;
  max_total_frames?: number;
  audio_url: string;
  stills: ReelStill[];
  shot_plan?: ShotPlan | null;
  asset_library?: AssetLibrary | null;
  continuity?: ContinuityReport | null;
  voice_auditions?: VoiceAuditionManifest | null;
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
  can_view_terminal?: boolean;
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
