import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { HtmlReel } from "@/components/html-reel";
import type { ReelEditorData, ShotPlan, StudioOutput } from "@/lib/types";

const baseShotPlan: ShotPlan = {
  version: 1,
  plan_revision: 0,
  fps: 30,
  title: "Three-Shot Drivetrain Study",
  style: "deep_dive",
  voice: "Fenrir",
  bpm: 128,
  palette: { bg: "#0e1117", accent: "#e09f3e" },
  visual_style: "Technical vector study",
  continuity: "Orange chain link",
  shots: [
    {
      shot_id: "shot-1",
      purpose: "opening_reveal",
      duration_frames: 90,
      headline: "OPENING REVEAL",
      narration: "Watch the chain engage.",
      visual_prompt: "Sprocket closeup.",
      transition: "cut",
      locked: false,
      approved_take_id: "take-1a",
      asset_refs: [{ asset_id: "asset-sprocket", version: "v1", role: "primary", label: "Sprocket", url: "" }],
      continuity: { subject_track: "chain", direction: "left_to_right", eyeline: "", carry_palette: true },
      takes: [
        {
          take_id: "take-1a",
          created_at: 100,
          source: "initial",
          status: "approved",
          label: "Initial reveal",
          note: "",
          duration_frames: 90,
          treatment: {
            opening: { focus_x: 0.5, focus_y: 0.5, zoom: 1, pan_x: 0, pan_y: 0 },
            ending: { focus_x: 0.5, focus_y: 0.5, zoom: 1, pan_x: 0, pan_y: 0 },
            easing: "ease_in_out",
            accent_lift: 0,
          },
          asset_refs: [],
          review: "",
        },
      ],
      take_history: [],
    },
    {
      shot_id: "shot-2",
      purpose: "demonstration",
      duration_frames: 90,
      headline: "THE MECHANISM",
      narration: "Teeth lift the link forward.",
      visual_prompt: "Gear transfer.",
      transition: "wipe",
      locked: false,
      approved_take_id: "take-2a",
      asset_refs: [{ asset_id: "asset-gear", version: "v1", role: "subject", label: "Gear SVG", url: "" }],
      continuity: { subject_track: "chain", direction: "left_to_right", eyeline: "", carry_palette: true },
      takes: [
        {
          take_id: "take-2a",
          created_at: 100,
          source: "initial",
          status: "approved",
          label: "Wide mechanism",
          note: "",
          duration_frames: 90,
          treatment: {
            opening: { focus_x: 0.5, focus_y: 0.5, zoom: 1, pan_x: 0, pan_y: 0 },
            ending: { focus_x: 0.5, focus_y: 0.5, zoom: 1, pan_x: 0, pan_y: 0 },
            easing: "ease_in_out",
            accent_lift: 0,
          },
          asset_refs: [{ asset_id: "asset-gear", version: "v1", role: "subject", label: "Gear SVG", url: "" }],
          review: "",
        },
        {
          take_id: "take-2b",
          created_at: 120,
          source: "manual",
          status: "draft",
          label: "Tight push-in",
          note: "Focus on sprocket tooth",
          duration_frames: 105,
          treatment: {
            opening: { focus_x: 0.4, focus_y: 0.45, zoom: 1.0, pan_x: -0.05, pan_y: 0.0 },
            ending: { focus_x: 0.55, focus_y: 0.52, zoom: 1.4, pan_x: 0.08, pan_y: -0.04 },
            easing: "ease_out",
            accent_lift: 0.1,
          },
          asset_refs: [{ asset_id: "asset-gear", version: "v1", role: "subject", label: "Gear SVG", url: "" }],
          review: "",
        },
      ],
      take_history: [],
    },
    {
      shot_id: "shot-3",
      purpose: "payoff",
      duration_frames: 90,
      headline: "CLEAN TRANSFER",
      narration: "Torque holds across the climb.",
      visual_prompt: "Wheel spin.",
      transition: "dissolve",
      locked: false,
      approved_take_id: "take-3a",
      asset_refs: [],
      continuity: { subject_track: "chain", direction: "none", eyeline: "", carry_palette: true },
      takes: [
        {
          take_id: "take-3a",
          created_at: 100,
          source: "initial",
          status: "approved",
          label: "Payoff framing",
          note: "",
          duration_frames: 90,
          treatment: {
            opening: { focus_x: 0.5, focus_y: 0.5, zoom: 1, pan_x: 0, pan_y: 0 },
            ending: { focus_x: 0.5, focus_y: 0.5, zoom: 1, pan_x: 0, pan_y: 0 },
            easing: "ease_in_out",
            accent_lift: 0,
          },
          asset_refs: [],
          review: "",
        },
      ],
      take_history: [],
    },
  ],
};

function makeEditor(plan: ShotPlan = baseShotPlan): ReelEditorData {
  let offset = 0;
  const clips = plan.shots.map((shot) => {
    const start = offset;
    const end = offset + shot.duration_frames;
    offset = end;
    return { id: shot.shot_id, scene_id: shot.shot_id, start, end, offset: start };
  });
  return {
    can_edit: true,
    revision: 2,
    motion_revision: "a".repeat(20),
    motion_history: [],
    design: {
      font: "original",
      music: "original",
      variation: 0,
      music_gain: 0.32,
      voice_gain: 1,
      fade_frames: 24,
      clips: null,
      caption_text: {},
      caption_timing: {},
    },
    notes: [],
    undo: [],
    redo: [],
    captions: [],
    clips,
    source_clips: clips.map(({ id, scene_id, start, end }) => ({ id, scene_id, start, end })),
    total_frames: offset,
    audio_url: "/api/studio/projects/demo/mix/1234?format=aac",
    stills: [],
    shot_plan: plan,
    asset_library: {
      version: 1,
      assets: [
        {
          asset_id: "asset-backdrop",
          name: "Workshop Wall",
          category: "place",
          tags: ["studio"],
          latest_version: "v2",
          versions: [
            {
              version: "v2",
              created_at: 100,
              note: "Latest lighting",
              original: { kind: "original", relative_path: "assets/asset-backdrop/v2/original.png", media_type: "image/png", byte_size: 1200 },
              derivatives: [{ kind: "thumb", relative_path: "assets/asset-backdrop/v2/thumb.webp", media_type: "image/webp", byte_size: 400 }],
              sha256: "abc",
            },
          ],
        },
        {
          asset_id: "asset-warm-look",
          name: "Amber Grade",
          category: "look",
          tags: [],
          latest_version: "v1",
          versions: [
            {
              version: "v1",
              created_at: 100,
              note: "",
              original: { kind: "original", relative_path: "assets/asset-warm-look/v1/look.json", media_type: "application/json", byte_size: 120 },
              derivatives: [],
              look: { look_id: "asset-warm-look", name: "Amber Grade", font: "original", exposure: 1.15, contrast: 1.1, saturation: 1.15, temperature: 0.35, accent: "", background: "" },
              sha256: "def",
            },
          ],
        },
      ],
    },
    continuity: {
      plan_revision: 0,
      edits_revision: 2,
      passed: true,
      review_times: [0, 1.5, 2.967, 3],
      pairs: [],
      findings: [
        {
          code: "direction_reversal",
          severity: "warning",
          shot_ids: ["shot-1", "shot-2"],
          message: "Subject travel reverses across cut.",
          suggestion: "Match screen direction.",
        },
      ],
      factual_status: "verified",
      director_review: "",
      reviewed_at: null,
    },
    tracks: [
      { id: "lane-footage-shot-1", lane: "footage", label: "OPENING REVEAL", start_frame: 0, end_frame: 90, asset_id: "shot-1", speed: 1, gain: 1, transition: "cut", locked: false },
      { id: "lane-graphics-shot-1", lane: "graphics", label: "240 Hz", start_frame: 0, end_frame: 90, asset_id: "shot-1", speed: 1, gain: 1, transition: "none", locked: false },
      { id: "lane-titles-shot-1", lane: "titles", label: "OPENING REVEAL", start_frame: 0, end_frame: 90, asset_id: "shot-1", speed: 1, gain: 1, transition: "none", locked: false },
      { id: "lane-narration-shot-1", lane: "narration", label: "Watch the chain engage.", start_frame: 0, end_frame: 90, asset_id: "shot-1", speed: 1, gain: 1, transition: "none", locked: false },
      { id: "lane-music-bed", lane: "music", label: "Score", start_frame: 0, end_frame: 270, asset_id: "original", speed: 1, gain: 0.32, transition: "none", locked: false },
      { id: "lane-effects-shot-1", lane: "effects", label: "whoosh", start_frame: 0, end_frame: 18, asset_id: "whoosh", speed: 1, gain: 1, transition: "none", locked: false },
    ],
    voice_auditions: {
      version: 1,
      lines: [
        {
          shot_id: "shot-1",
          approved_take_id: "voice-shot-1-v1",
          original_text: "Watch the chain engage.",
          takes: [
            {
              take_id: "voice-shot-1-v1",
              created_at: 100,
              status: "approved",
              label: "Initial voice",
              text: "Watch the chain engage.",
              spoken_text: "Watch the chain engage.",
              pronunciation: {},
              pause_ms: 0,
              emphasis: "normal",
              voice_scale: 1,
              duration_seconds: 1.8,
              relative_path: "audio/scene-0.wav",
            },
          ],
        },
      ],
    },
  };
}

const output: StudioOutput = {
  html_url: "/project/play/?id=demo",
  title: "Three-Shot Drivetrain Study",
  trailer_url: "",
  thumbnail_url: "/media/demo/visuals/cover.png",
  preview_url: "/media/demo/audio/narration.wav",
  duration: 9,
  bpm: 128,
  scenes: baseShotPlan.shots.map((shot, idx) => ({
    id: shot.shot_id,
    start: idx * 3,
    end: (idx + 1) * 3,
    headline: shot.headline,
    narration: shot.narration,
    visual_prompt: shot.visual_prompt,
    source_refs: [0],
  })),
  sources: [],
  script: "Script",
  source_url: "inline://brief",
  style: "deep_dive",
  voice: "Fenrir",
  production_provider: "Antigravity CLI",
};

const apiMocks = vi.hoisted(() => ({
  getReelEditor: vi.fn(),
  getReelWaveform: vi.fn(),
  getReelStills: vi.fn(),
  getSceneDraft: vi.fn(),
  createShotTake: vi.fn(),
  approveShotTake: vi.fn(),
  restoreShotTake: vi.fn(),
  setShotLock: vi.fn(),
  saveProjectLook: vi.fn(),
  runContinuityReview: vi.fn(),
  saveReelDesign: vi.fn(),
  extendShotTake: vi.fn(),
  auditionVoiceLine: vi.fn(),
  approveVoiceLineTake: vi.fn(),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    getReelEditor: apiMocks.getReelEditor,
    getReelWaveform: apiMocks.getReelWaveform,
    getReelStills: apiMocks.getReelStills,
    getSceneDraft: apiMocks.getSceneDraft,
    createShotTake: apiMocks.createShotTake,
    approveShotTake: apiMocks.approveShotTake,
    restoreShotTake: apiMocks.restoreShotTake,
    setShotLock: apiMocks.setShotLock,
    saveProjectLook: apiMocks.saveProjectLook,
    runContinuityReview: apiMocks.runContinuityReview,
    saveReelDesign: apiMocks.saveReelDesign,
    extendShotTake: apiMocks.extendShotTake,
    auditionVoiceLine: apiMocks.auditionVoiceLine,
    approveVoiceLineTake: apiMocks.approveVoiceLineTake,
  };
});

describe("ShotInspector and timeline workflow", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    apiMocks.getReelEditor.mockResolvedValue(makeEditor());
    apiMocks.getReelWaveform.mockResolvedValue([]);
    apiMocks.getReelStills.mockResolvedValue([]);
    apiMocks.getSceneDraft.mockResolvedValue(null);
  });

  it("displays opening and ending previews, compares two takes, approves, and toggles shot lock", async () => {
    const approvedPlan: ShotPlan = {
      ...baseShotPlan,
      plan_revision: 1,
      shots: baseShotPlan.shots.map((shot, idx) =>
        idx === 1
          ? {
              ...shot,
              approved_take_id: "take-2b",
              duration_frames: 105,
              take_history: ["take-2a"],
              takes: shot.takes.map((t) =>
                t.take_id === "take-2b" ? { ...t, status: "approved" as const } : { ...t, status: "draft" as const },
              ),
            }
          : shot,
      ),
    };
    apiMocks.approveShotTake.mockResolvedValue({ ...makeEditor(approvedPlan), revision: 3 });
    apiMocks.setShotLock.mockResolvedValue({
      ...makeEditor({
        ...approvedPlan,
        shots: approvedPlan.shots.map((shot, idx) => (idx === 1 ? { ...shot, locked: true } : shot)),
      }),
      revision: 4,
    });

    render(<HtmlReel id="demo" output={output} />);
    await waitFor(() => expect(screen.getByRole("region", { name: "Shot inspector" })).toBeInTheDocument());

    // Select shot-2 in the shot strip.
    fireEvent.click(screen.getByRole("button", { name: /Shot 2/i }));
    expect(screen.getAllByText("Gear SVG").length).toBeGreaterThanOrEqual(1);

    // Select candidate take-2b to compare against approved take-2a.
    fireEvent.change(screen.getByLabelText("Compare take"), { target: { value: "take-2b" } });
    expect(screen.getByAltText(/Approved take .* opening frame/i)).toBeInTheDocument();
    expect(screen.getByAltText(/Candidate take .* ending frame/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Approve take" }));
    await waitFor(() => expect(apiMocks.approveShotTake).toHaveBeenCalledWith("demo", "shot-2", "take-2b", 2));

    fireEvent.click(screen.getByRole("button", { name: "Lock shot" }));
    await waitFor(() => expect(apiMocks.setShotLock).toHaveBeenCalledWith("demo", "shot-2", 3, true));
    expect(screen.getByRole("button", { name: "Unlock shot" })).toBeInTheDocument();

    // Unlock and restore previous take, plus mobile shot controls sheet toggle.
    apiMocks.setShotLock.mockResolvedValue({ ...makeEditor(approvedPlan), revision: 5 });
    apiMocks.restoreShotTake.mockResolvedValue({ ...makeEditor(baseShotPlan), revision: 6 });
    fireEvent.click(screen.getByRole("button", { name: "Unlock shot" }));
    await waitFor(() => expect(apiMocks.setShotLock).toHaveBeenCalledWith("demo", "shot-2", 4, false));

    fireEvent.click(screen.getByRole("button", { name: "Restore previous take" }));
    await waitFor(() => expect(apiMocks.restoreShotTake).toHaveBeenCalledWith("demo", "shot-2", 5));

    const sheetToggle = screen.getByRole("button", { name: /Shot controls/i });
    fireEvent.click(sheetToggle);
    expect(screen.getByRole("region", { name: "Shot inspector" })).toHaveAttribute("data-sheet-open", "true");
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.getByRole("region", { name: "Shot inspector" })).toHaveAttribute("data-sheet-open", "false");
  });

  it("saves a keyframed camera treatment as a new take without calling AI", async () => {
    apiMocks.createShotTake.mockResolvedValue({ ...makeEditor(), revision: 3 });
    render(<HtmlReel id="demo" output={output} />);
    await waitFor(() => expect(screen.getByRole("region", { name: "Shot inspector" })).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("opening zoom"), { target: { value: "1.1" } });
    fireEvent.change(screen.getByLabelText("ending zoom"), { target: { value: "1.5" } });
    fireEvent.change(screen.getByLabelText("ending pan X"), { target: { value: "0.12" } });
    fireEvent.change(screen.getByLabelText("Easing"), { target: { value: "linear" } });
    fireEvent.click(screen.getByRole("button", { name: "Save as new take" }));

    await waitFor(() => expect(apiMocks.createShotTake).toHaveBeenCalledWith(
      "demo",
      "shot-1",
      2,
      expect.objectContaining({
        approve: false,
        duration_frames: 90,
        treatment: expect.objectContaining({
          easing: "linear",
          opening: expect.objectContaining({ zoom: 1.1 }),
          ending: expect.objectContaining({ zoom: 1.5, pan_x: 0.12 }),
        }),
      }),
    ));
  });

  it("attaches project asset layers with color look and runs continuity review", async () => {
    const seeded = makeEditor();
    apiMocks.createShotTake.mockResolvedValue({ ...seeded, revision: 3 });
    apiMocks.runContinuityReview.mockResolvedValue({
      ...seeded.continuity!,
      director_review: "All three cuts preserve chain travel.",
      reviewed_at: 200,
    });

    render(<HtmlReel id="demo" output={output} />);
    await waitFor(() => expect(screen.getByRole("region", { name: "Shot inspector" })).toBeInTheDocument());

    fireEvent.click(screen.getByText("Assets and look", { exact: true }));
    fireEvent.click(screen.getByRole("button", { name: "Attach Workshop Wall" }));
    fireEvent.change(screen.getByLabelText("Exposure"), { target: { value: "1.25" } });
    fireEvent.change(screen.getByLabelText("Temperature"), { target: { value: "0.4" } });
    fireEvent.click(screen.getByRole("button", { name: "Save as new take" }));

    await waitFor(() => expect(apiMocks.createShotTake).toHaveBeenCalledWith(
      "demo",
      "shot-1",
      2,
      expect.objectContaining({
        asset_refs: expect.arrayContaining([
          expect.objectContaining({ asset_id: "asset-backdrop", version: "v2" }),
        ]),
        look: expect.objectContaining({ exposure: 1.25, temperature: 0.4 }),
      }),
    ));

    fireEvent.click(screen.getByText("Continuity", { exact: true }));
    expect(screen.getByText(/Subject travel reverses across cut/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Run continuity review" }));
    await waitFor(() => expect(apiMocks.runContinuityReview).toHaveBeenCalledWith("demo"));
    expect(screen.getByText(/All three cuts preserve chain travel/i)).toBeInTheDocument();
  });

  it("exposes multi-track timeline lanes, clip speed curves, action extension, and local voice auditions", async () => {
    const seeded = makeEditor();
    const withCandidateVoice = {
      ...seeded.voice_auditions!,
      lines: [
        {
          ...seeded.voice_auditions!.lines[0],
          takes: [
            ...seeded.voice_auditions!.lines[0].takes,
            {
              take_id: "voice-shot-1-v2",
              created_at: 200,
              status: "draft" as const,
              label: "Measured retake",
              text: "Watch the drive chain engage.",
              spoken_text: "Watch the drive chain engage.",
              pronunciation: { chain: "chayn" },
              pause_ms: 250,
              emphasis: "measured" as const,
              voice_scale: 1,
              duration_seconds: 2.1,
              relative_path: "audio/lines/shot-1-voice-shot-1-v2.wav",
            },
          ],
        },
      ],
    };
    apiMocks.saveReelDesign.mockResolvedValue({ ...seeded, revision: 3 });
    apiMocks.extendShotTake.mockResolvedValue({ ...seeded, revision: 4 });
    apiMocks.auditionVoiceLine.mockResolvedValue(withCandidateVoice);
    apiMocks.approveVoiceLineTake.mockResolvedValue({
      ...seeded,
      revision: 5,
      voice_auditions: {
        ...withCandidateVoice,
        lines: [{ ...withCandidateVoice.lines[0], approved_take_id: "voice-shot-1-v2" }],
      },
    });

    render(<HtmlReel id="demo" output={output} />);
    await waitFor(() => expect(screen.getByRole("region", { name: "Multi-track timeline" })).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Clip visual speed"), { target: { value: "1.5" } });
    await waitFor(() => expect(apiMocks.saveReelDesign).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByRole("button", { name: "Extend +15f" })).not.toBeDisabled());

    fireEvent.click(screen.getByRole("button", { name: "Extend +15f" }));
    await waitFor(() => expect(apiMocks.extendShotTake).toHaveBeenCalledWith("demo", "shot-1", 3, 15));

    fireEvent.click(screen.getByText("Audio and voice", { exact: true }));
    fireEvent.change(screen.getByLabelText("Voice line text"), { target: { value: "Watch the drive chain engage." } });
    fireEvent.change(screen.getByLabelText("Pronunciation overrides"), { target: { value: "chain=chayn" } });
    fireEvent.change(screen.getByLabelText("Pause before line (ms)"), { target: { value: "250" } });
    fireEvent.change(screen.getByLabelText("Voice emphasis"), { target: { value: "measured" } });
    fireEvent.click(screen.getByRole("button", { name: "Audition local voice" }));

    await waitFor(() => expect(apiMocks.auditionVoiceLine).toHaveBeenCalledWith(
      "demo",
      "shot-1",
      expect.objectContaining({
        text: "Watch the drive chain engage.",
        pronunciation: { chain: "chayn" },
        pause_ms: 250,
        emphasis: "measured",
      }),
    ));
    await waitFor(() => expect(screen.getByRole("button", { name: "Approve voice retake" })).not.toBeDisabled());
    expect(screen.getByLabelText("Audition voice sample")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Approve voice retake" }));
    await waitFor(() => expect(apiMocks.approveVoiceLineTake).toHaveBeenCalledWith("demo", "shot-1", "voice-shot-1-v2", 4));
  });
});
