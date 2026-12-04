"use client";

import { Lock, LockOpen } from "@phosphor-icons/react";
import { useEffect, useRef, useState } from "react";
import {
  approveShotTake,
  approveVoiceLineTake,
  assetContentUrl,
  auditionVoiceLine,
  createShotTake,
  draftShotTake,
  extendShotTake,
  restoreShotTake,
  runContinuityReview,
  saveProjectLook,
  setShotLock,
  shotPreviewUrl,
  updateShotEvent,
  uploadProjectAsset,
  voiceTakeAudioUrl,
} from "@/lib/api";
import type {
  AssetCategory,
  CameraTreatment,
  EmphasisStyle,
  LookSettings,
  ProjectAsset,
  ReelEditorData,
  ShotAssetRef,
  ShotPlan,
  ShotSpec,
  ShotTake,
  VoiceAuditionManifest,
} from "@/lib/types";
import { clock, FPS } from "./reel-filmstrip";

const DEFAULT_TREATMENT: CameraTreatment = {
  opening: { focus_x: 0.5, focus_y: 0.5, zoom: 1, pan_x: 0, pan_y: 0 },
  ending: { focus_x: 0.5, focus_y: 0.5, zoom: 1, pan_x: 0, pan_y: 0 },
  easing: "ease_in_out",
  accent_lift: 0,
};

const DEFAULT_LOOK: LookSettings = {
  name: "Studio neutral",
  font: "original",
  exposure: 1,
  contrast: 1,
  saturation: 1,
  temperature: 0,
  accent: "",
  background: "",
};

function isNeutralLook(look: LookSettings) {
  return (
    look.font === "original" &&
    Math.abs(look.exposure - 1) < 1e-4 &&
    Math.abs(look.contrast - 1) < 1e-4 &&
    Math.abs(look.saturation - 1) < 1e-4 &&
    Math.abs(look.temperature) < 1e-4 &&
    !look.accent &&
    !look.background
  );
}

function cloneLook(look?: LookSettings | null): LookSettings {
  return look ? { ...DEFAULT_LOOK, ...look } : { ...DEFAULT_LOOK };
}

function defaultRoleForCategory(category: AssetCategory): ShotAssetRef["role"] {
  if (category === "place") return "background";
  if (category === "prop" || category === "graphic") return "foreground";
  if (category === "look") return "look";
  return "subject";
}

function parsePronunciationMap(raw: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const pair of raw.split(",")) {
    const [term, repl] = pair.split("=");
    if (term?.trim() && repl?.trim()) out[term.trim()] = repl.trim();
  }
  return out;
}

function cloneTreatment(treatment?: CameraTreatment): CameraTreatment {
  if (!treatment) return structuredClone(DEFAULT_TREATMENT);
  return {
    opening: { ...treatment.opening },
    ending: { ...treatment.ending },
    easing: treatment.easing,
    accent_lift: treatment.accent_lift,
  };
}

export function ShotInspector({
  id,
  editor,
  shotPlan,
  activeShotId,
  disabled,
  canDraftAi,
  mobileSheetOpen,
  onCloseMobileSheet,
  onSelectShot,
  onJumpToFrame,
  onEditorChange,
  onError,
}: {
  id: string;
  editor: ReelEditorData;
  shotPlan: ShotPlan;
  activeShotId: string;
  disabled: boolean;
  canDraftAi: boolean;
  mobileSheetOpen: boolean;
  onCloseMobileSheet: () => void;
  onSelectShot: (shotId: string, startFrame: number) => void;
  onJumpToFrame: (frame: number) => void;
  onEditorChange: (next: ReelEditorData) => void;
  onError: (message: string) => void;
}) {
  const shotIndex = Math.max(
    0,
    shotPlan.shots.findIndex((item) => item.shot_id === activeShotId),
  );
  const shot: ShotSpec = shotPlan.shots[shotIndex] ?? shotPlan.shots[0];
  const approvedTake: ShotTake =
    shot.takes.find((item) => item.take_id === shot.approved_take_id) ?? shot.takes[0];

  const [compareTakeId, setCompareTakeId] = useState(approvedTake.take_id);
  const [label, setLabel] = useState("");
  const [durationFrames, setDurationFrames] = useState(approvedTake.duration_frames);
  const [treatment, setTreatment] = useState<CameraTreatment>(() => cloneTreatment(approvedTake.treatment));
  const [draftRefs, setDraftRefs] = useState<ShotAssetRef[]>(() => approvedTake.asset_refs.map((ref) => ({ ...ref })));
  const [draftLook, setDraftLook] = useState<LookSettings>(() => cloneLook(approvedTake.look));
  const [assetName, setAssetName] = useState("");
  const [assetCategory, setAssetCategory] = useState<AssetCategory>("product");
  const [assetFile, setAssetFile] = useState<File | null>(null);
  const [lookName, setLookName] = useState("");
  const [aiNote, setAiNote] = useState("");
  const [busy, setBusy] = useState(false);

  const voiceManifest = editor.voice_auditions ?? null;
  const [localVoiceManifest, setLocalVoiceManifest] = useState<VoiceAuditionManifest | null>(null);
  const activeVoiceManifest = localVoiceManifest ?? voiceManifest;
  const voiceLine = activeVoiceManifest?.lines.find((line) => line.shot_id === shot.shot_id);
  const [voiceText, setVoiceText] = useState(shot.narration);
  const [pronRaw, setPronRaw] = useState("");
  const [pauseMs, setPauseMs] = useState(0);
  const [emphasis, setEmphasis] = useState<EmphasisStyle>("normal");
  const [voiceScale, setVoiceScale] = useState(1);
  const [voiceTakeId, setVoiceTakeId] = useState("");
  const previewVoice = voiceLine?.takes.find((take) => take.take_id === voiceTakeId) ?? voiceLine?.takes.at(-1);

  const selectedTake = shot.takes.find((item) => item.take_id === compareTakeId) ?? approvedTake;
  const comparingOther = selectedTake.take_id !== approvedTake.take_id;
  const libraryAssets = editor.asset_library?.assets ?? [];
  const lookAssets = libraryAssets.filter((item) => item.category === "look");
  const mediaAssets = libraryAssets.filter((item) => item.category !== "look");
  const continuity = editor.continuity;
  const syncKey = `${shot.shot_id}:${approvedTake.take_id}:${approvedTake.duration_frames}`;
  const lastSyncRef = useRef(syncKey);

  useEffect(() => {
    if (lastSyncRef.current === syncKey) return;
    lastSyncRef.current = syncKey;
    setCompareTakeId(approvedTake.take_id);
    setDurationFrames(approvedTake.duration_frames);
    setTreatment(cloneTreatment(approvedTake.treatment));
    setDraftRefs(approvedTake.asset_refs.map((ref) => ({ ...ref })));
    setDraftLook(cloneLook(approvedTake.look));
    setVoiceText(shot.narration);
    setLocalVoiceManifest(null);
    setLabel("");
  }, [syncKey, approvedTake, shot.narration]);

  function loadTakeIntoControls(take: ShotTake) {
    setCompareTakeId(take.take_id);
    setDurationFrames(take.duration_frames);
    setTreatment(cloneTreatment(take.treatment));
    setDraftRefs(take.asset_refs.map((ref) => ({ ...ref })));
    setDraftLook(cloneLook(take.look));
  }

  function attachProjectAsset(asset: ProjectAsset) {
    const versionRecord = asset.versions.find((v) => v.version === asset.latest_version) ?? asset.versions.at(-1);
    if (asset.category === "look" && versionRecord?.look) {
      setDraftLook(cloneLook(versionRecord.look));
      return;
    }
    const role = defaultRoleForCategory(asset.category);
    setDraftRefs((current) => {
      const rest = current.filter((item) => item.asset_id !== asset.asset_id);
      return [
        ...rest,
        {
          asset_id: asset.asset_id,
          version: asset.latest_version,
          role,
          label: asset.name,
          url: "",
          opacity: 1,
          mask: "none",
        },
      ];
    });
  }

  function shotBounds(targetShotId: string) {
    const clip = editor.clips.find((item) => item.scene_id === targetShotId);
    if (clip) return { start: clip.offset, end: Math.max(clip.offset, clip.offset + (clip.end - clip.start) - 1) };
    const src = editor.source_clips.find((item) => item.scene_id === targetShotId);
    if (src) return { start: src.start, end: Math.max(src.start, src.end - 1) };
    return { start: 0, end: Math.max(0, editor.total_frames - 1) };
  }

  async function runAction(task: () => Promise<ReelEditorData>, selectTake?: (next: ReelEditorData) => string | undefined) {
    if (busy || disabled) return;
    setBusy(true);
    onError("");
    try {
      const next = await task();
      onEditorChange(next);
      if (selectTake) {
        const picked = selectTake(next);
        if (picked) setCompareTakeId(picked);
      }
    } catch (cause) {
      onError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function updateKeyframe(phase: "opening" | "ending", field: keyof CameraTreatment["opening"], value: number) {
    setTreatment((current) => ({
      ...current,
      [phase]: { ...current[phase], [field]: value },
    }));
  }

  const bounds = shotBounds(shot.shot_id);
  const actionsDisabled = busy || disabled;

  return (
    <section
      className="shot-inspector"
      aria-label="Shot inspector"
      data-sheet-open={mobileSheetOpen ? "true" : "false"}
      id="inspector-shots"
    >
      <div className="shot-inspector-header">
        <div>
          <p className="mono shot-inspector-kicker">
            SHOT {shotIndex + 1} OF {shotPlan.shots.length} · {shot.purpose.replace(/_/g, " ").toUpperCase()}
          </p>
          <h3>{shot.headline}</h3>
        </div>
        <div className="shot-inspector-header-actions">
          <button
            type="button"
            className="btn btn-secondary"
            aria-pressed={shot.locked}
            disabled={actionsDisabled}
            onClick={() => runAction(() => setShotLock(id, shot.shot_id, editor.revision, !shot.locked))}
          >
            {shot.locked ? <Lock size={15} aria-hidden="true" /> : <LockOpen size={15} aria-hidden="true" />}
            {shot.locked ? "Unlock shot" : "Lock shot"}
          </button>
          {mobileSheetOpen && (
            <button type="button" className="btn btn-secondary mobile-sheet-close" onClick={onCloseMobileSheet}>
              Done
            </button>
          )}
        </div>
      </div>

      <div className="shot-strip" role="group" aria-label="Shots">
        {shotPlan.shots.map((item, idx) => {
          const itemBounds = shotBounds(item.shot_id);
          const isCurrent = item.shot_id === shot.shot_id;
          return (
            <button
              key={item.shot_id}
              type="button"
              aria-pressed={isCurrent}
              className={isCurrent ? "shot-pill active" : "shot-pill"}
              onClick={() => onSelectShot(item.shot_id, itemBounds.start)}
            >
              <span>Shot {idx + 1}</span>
              <small className="mono">
                {(item.duration_frames / FPS).toFixed(1)}s · {item.takes.length}t{item.locked ? " · locked" : ""}
              </small>
            </button>
          );
        })}
      </div>

      <div className="shot-meta-row">
        <span className="mono">
          {clock(bounds.start)} – {clock(bounds.end)} ({shot.duration_frames} frames)
          {selectedTake.spatial_recipe ? " · 3D geometry" : ""}
        </span>
        <div className="reel-edit-actions">
          <button type="button" className="btn btn-secondary" onClick={() => onJumpToFrame(bounds.start)}>
            Jump to opening
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => onJumpToFrame(bounds.end)}>
            Jump to ending
          </button>
        </div>
      </div>

      {shot.asset_refs.length > 0 && (
        <div className="shot-assets" aria-label="Approved asset references">
          <span className="shot-section-label">Approved assets</span>
          <div className="shot-asset-list">
            {shot.asset_refs.map((asset) => (
              <span key={`${asset.asset_id}:${asset.version}`} className="shot-asset-chip">
                <strong>{asset.label || asset.asset_id}</strong>
                <small className="mono">
                  {asset.role} · {asset.version}
                </small>
              </span>
            ))}
          </div>
        </div>
      )}

      <div className="shot-take-bar">
        <label>
          Compare take
          <select
            aria-label="Compare take"
            value={selectedTake.take_id}
            onChange={(event) => {
              const found = shot.takes.find((item) => item.take_id === event.target.value);
              if (found) loadTakeIntoControls(found);
            }}
          >
            {shot.takes.map((item) => (
              <option key={item.take_id} value={item.take_id}>
                {item.label || item.take_id} ({item.take_id === shot.approved_take_id ? "approved" : item.status})
              </option>
            ))}
          </select>
        </label>
        <div className="reel-edit-actions">
          <button
            type="button"
            className="btn btn-primary"
            disabled={actionsDisabled || shot.locked || !comparingOther}
            onClick={() => runAction(() => approveShotTake(id, shot.shot_id, selectedTake.take_id, editor.revision))}
          >
            Approve take
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={actionsDisabled || shot.locked || shot.take_history.length === 0}
            onClick={() => runAction(() => restoreShotTake(id, shot.shot_id, editor.revision))}
          >
            Restore previous take
          </button>
        </div>
      </div>

      <div className={comparingOther ? "shot-previews comparing" : "shot-previews"}>
        <div className="shot-preview-group">
          <p className="shot-section-label">
            Approved take · {approvedTake.label || approvedTake.take_id} ({approvedTake.duration_frames}f)
          </p>
          <div className="shot-preview-pair">
            <figure>
              <figcaption>Opening</figcaption>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={shotPreviewUrl(id, shot.shot_id, approvedTake.take_id, "opening")}
                alt={`Approved take ${approvedTake.label || approvedTake.take_id} opening frame`}
                width={346}
                height={614}
              />
            </figure>
            <figure>
              <figcaption>Ending</figcaption>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={shotPreviewUrl(id, shot.shot_id, approvedTake.take_id, "ending")}
                alt={`Approved take ${approvedTake.label || approvedTake.take_id} ending frame`}
                width={346}
                height={614}
              />
            </figure>
          </div>
        </div>

        {comparingOther && (
          <div className="shot-preview-group">
            <p className="shot-section-label">
              Candidate take · {selectedTake.label || selectedTake.take_id} ({selectedTake.duration_frames}f)
            </p>
            <div className="shot-preview-pair">
              <figure>
                <figcaption>Opening</figcaption>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={shotPreviewUrl(id, shot.shot_id, selectedTake.take_id, "opening")}
                  alt={`Candidate take ${selectedTake.label || selectedTake.take_id} opening frame`}
                  width={346}
                  height={614}
                />
              </figure>
              <figure>
                <figcaption>Ending</figcaption>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={shotPreviewUrl(id, shot.shot_id, selectedTake.take_id, "ending")}
                  alt={`Candidate take ${selectedTake.label || selectedTake.take_id} ending frame`}
                  width={346}
                  height={614}
                />
              </figure>
            </div>
          </div>
        )}
      </div>

      <fieldset className="shot-camera-panel" disabled={actionsDisabled || shot.locked}>
        <legend>Camera keyframes and duration</legend>
        <div className="shot-timing-row">
          <label>
            Take label
            <input
              type="text"
              placeholder="e.g. Tight sprocket push"
              maxLength={80}
              value={label}
              onChange={(event) => setLabel(event.target.value)}
            />
          </label>
          <label>
            Duration (frames · {(durationFrames / FPS).toFixed(2)}s)
            <input
              type="number"
              min={15}
              max={Math.max(15, (editor.max_total_frames ?? 1800) - shotPlan.shots.reduce((total, item) => total + item.duration_frames, 0) + shot.duration_frames)}
              step={5}
              value={durationFrames}
              onChange={(event) => setDurationFrames(Math.max(15, Math.min(Number(event.target.max), Number(event.target.value) || 15)))}
            />
          </label>
          <label>
            Easing
            <select
              value={treatment.easing}
              onChange={(event) =>
                setTreatment((current) => ({
                  ...current,
                  easing: event.target.value as CameraTreatment["easing"],
                }))
              }
            >
              <option value="ease_in_out">Ease in & out</option>
              <option value="ease_out">Ease out</option>
              <option value="ease_in">Ease in</option>
              <option value="linear">Linear</option>
            </select>
          </label>
        </div>

        <div className="shot-keyframes-grid">
          {(["opening", "ending"] as const).map((phase) => (
            <div key={phase} className="shot-keyframe-card">
              <h4>{phase === "opening" ? "Opening framing" : "Ending framing"}</h4>
              <label>
                Zoom ({treatment[phase].zoom.toFixed(2)}×)
                <input
                  type="range"
                  aria-label={`${phase} zoom`}
                  min={0.85}
                  max={2.2}
                  step={0.05}
                  value={treatment[phase].zoom}
                  onChange={(event) => updateKeyframe(phase, "zoom", Number(event.target.value))}
                />
              </label>
              <label>
                Focus X ({Math.round(treatment[phase].focus_x * 100)}%)
                <input
                  type="range"
                  aria-label={`${phase} focus X`}
                  min={0.15}
                  max={0.85}
                  step={0.02}
                  value={treatment[phase].focus_x}
                  onChange={(event) => updateKeyframe(phase, "focus_x", Number(event.target.value))}
                />
              </label>
              <label>
                Focus Y ({Math.round(treatment[phase].focus_y * 100)}%)
                <input
                  type="range"
                  aria-label={`${phase} focus Y`}
                  min={0.15}
                  max={0.85}
                  step={0.02}
                  value={treatment[phase].focus_y}
                  onChange={(event) => updateKeyframe(phase, "focus_y", Number(event.target.value))}
                />
              </label>
              <label>
                Pan X ({Math.round(treatment[phase].pan_x * 100)}%)
                <input
                  type="range"
                  aria-label={`${phase} pan X`}
                  min={-0.35}
                  max={0.35}
                  step={0.02}
                  value={treatment[phase].pan_x}
                  onChange={(event) => updateKeyframe(phase, "pan_x", Number(event.target.value))}
                />
              </label>
              <label>
                Pan Y ({Math.round(treatment[phase].pan_y * 100)}%)
                <input
                  type="range"
                  aria-label={`${phase} pan Y`}
                  min={-0.35}
                  max={0.35}
                  step={0.02}
                  value={treatment[phase].pan_y}
                  onChange={(event) => updateKeyframe(phase, "pan_y", Number(event.target.value))}
                />
              </label>
            </div>
          ))}
        </div>

        <label className="shot-accent-lift">
          Accent lift ({Math.round(treatment.accent_lift * 100)}%)
          <input
            type="range"
            aria-label="Accent lift"
            min={0}
            max={0.4}
            step={0.05}
            value={treatment.accent_lift}
            onChange={(event) => setTreatment((current) => ({ ...current, accent_lift: Number(event.target.value) }))}
          />
        </label>

        <details className="shot-inspector-panel">
        <summary>Assets and look</summary>
        <div className="shot-look-panel" aria-label="Color and look">
          <span className="shot-section-label">Color & look</span>
          {lookAssets.length > 0 && (
            <label>
              Apply saved look
              <select
                value={draftLook.look_id ?? ""}
                onChange={(event) => {
                  const chosen = lookAssets.find((item) => item.asset_id === event.target.value);
                  const ver = chosen?.versions.find((v) => v.version === chosen.latest_version) ?? chosen?.versions.at(-1);
                  if (ver?.look) setDraftLook(cloneLook(ver.look));
                }}
              >
                <option value="">Custom look</option>
                {lookAssets.map((item) => (
                  <option key={item.asset_id} value={item.asset_id}>
                    {item.name} ({item.latest_version})
                  </option>
                ))}
              </select>
            </label>
          )}
          <div className="shot-look-sliders">
            <label>
              Exposure ({draftLook.exposure.toFixed(2)})
              <input
                type="range"
                aria-label="Exposure"
                min={0.5}
                max={1.6}
                step={0.05}
                value={draftLook.exposure}
                onChange={(event) => setDraftLook((cur) => ({ ...cur, exposure: Number(event.target.value) }))}
              />
            </label>
            <label>
              Contrast ({draftLook.contrast.toFixed(2)})
              <input
                type="range"
                aria-label="Contrast"
                min={0.6}
                max={1.6}
                step={0.05}
                value={draftLook.contrast}
                onChange={(event) => setDraftLook((cur) => ({ ...cur, contrast: Number(event.target.value) }))}
              />
            </label>
            <label>
              Saturation ({draftLook.saturation.toFixed(2)})
              <input
                type="range"
                aria-label="Saturation"
                min={0}
                max={1.8}
                step={0.05}
                value={draftLook.saturation}
                onChange={(event) => setDraftLook((cur) => ({ ...cur, saturation: Number(event.target.value) }))}
              />
            </label>
            <label>
              Temperature ({draftLook.temperature.toFixed(2)})
              <input
                type="range"
                aria-label="Temperature"
                min={-1}
                max={1}
                step={0.05}
                value={draftLook.temperature}
                onChange={(event) => setDraftLook((cur) => ({ ...cur, temperature: Number(event.target.value) }))}
              />
            </label>
          </div>
          <div className="reel-edit-actions">
            <input
              type="text"
              placeholder="Preset name"
              aria-label="Look preset name"
              value={lookName}
              onChange={(event) => setLookName(event.target.value)}
            />
            <button
              type="button"
              className="btn btn-secondary"
              disabled={!lookName.trim()}
              onClick={async () => {
                if (busy || actionsDisabled || !lookName.trim()) return;
                setBusy(true);
                onError("");
                try {
                  const res = await saveProjectLook(id, { name: lookName.trim(), look: draftLook });
                  onEditorChange({ ...editor, asset_library: res.library });
                  setDraftLook(cloneLook(res.version.look));
                  setLookName("");
                } catch (cause) {
                  onError((cause as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              Save look preset
            </button>
          </div>
        </div>

        <div className="shot-layers-editor" aria-label="Shot asset layers">
          <span className="shot-section-label">Parallax layers ({draftRefs.length})</span>
          {draftRefs.length > 0 && (
            <ul className="shot-layer-list">
              {draftRefs.map((ref, idx) => (
                <li key={`${ref.asset_id}:${ref.version}:${idx}`} className="shot-layer-row">
                  <span>
                    <strong>{ref.label || ref.asset_id}</strong> <small className="mono">{ref.version}</small>
                  </span>
                  <select
                    aria-label={`Layer role for ${ref.label || ref.asset_id}`}
                    value={ref.role}
                    onChange={(event) =>
                      setDraftRefs((cur) =>
                        cur.map((item, i) => (i === idx ? { ...item, role: event.target.value as ShotAssetRef["role"] } : item)),
                      )
                    }
                  >
                    <option value="background">Background</option>
                    <option value="subject">Subject</option>
                    <option value="foreground">Foreground</option>
                    <option value="primary">Primary</option>
                  </select>
                  <select
                    aria-label={`Mask for ${ref.label || ref.asset_id}`}
                    value={ref.mask ?? "none"}
                    onChange={(event) =>
                      setDraftRefs((cur) =>
                        cur.map((item, i) => (i === idx ? { ...item, mask: event.target.value as ShotAssetRef["mask"] } : item)),
                      )
                    }
                  >
                    <option value="none">No mask</option>
                    <option value="rounded">Rounded</option>
                    <option value="circle">Circle</option>
                    <option value="inset">Inset</option>
                  </select>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    aria-pressed={Boolean(ref.region_mask)}
                    onClick={() =>
                      setDraftRefs((cur) =>
                        cur.map((item, i) =>
                          i === idx
                            ? {
                                ...item,
                                region_mask: item.region_mask
                                  ? null
                                  : {
                                      opening: { shape: "rect", x: 0.25, y: 0.25, w: 0.5, h: 0.5, radius: 12 },
                                      ending: { shape: "rect", x: 0, y: 0, w: 1, h: 1, radius: 24 },
                                      easing: "ease_in_out",
                                    },
                              }
                            : item,
                        ),
                      )
                    }
                  >
                    {ref.region_mask ? "Mask wipe on" : "Animate mask"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => setDraftRefs((cur) => cur.filter((_, i) => i !== idx))}
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}
          {mediaAssets.length > 0 && (
            <div className="shot-library-grid">
              {mediaAssets.map((asset) => (
                <div key={asset.asset_id} className="shot-library-card">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={assetContentUrl(id, asset.asset_id, asset.latest_version, "thumb")}
                    alt={asset.name}
                    width={96}
                    height={96}
                  />
                  <div>
                    <strong>{asset.name}</strong>
                    <small className="mono">
                      {asset.category} · {asset.latest_version}
                    </small>
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => attachProjectAsset(asset)}
                  >
                    {`Attach ${asset.name}`}
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        </details>
        <div className="reel-edit-actions">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() =>
              runAction(
                () =>
                  createShotTake(id, shot.shot_id, editor.revision, {
                    treatment,
                    duration_frames: durationFrames,
                    label: label.trim() || undefined,
                    asset_refs: draftRefs,
                    look: isNeutralLook(draftLook) && !approvedTake.look ? undefined : draftLook,
                    approve: false,
                  }),
                (next) => next.shot_plan?.shots[shotIndex]?.takes.at(-1)?.take_id,
              )
            }
          >
            Save as new take
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() =>
              runAction(
                () => extendShotTake(id, shot.shot_id, editor.revision, 15),
                (next) => next.shot_plan?.shots[shotIndex]?.approved_take_id,
              )
            }
          >
            Extend +15f
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() =>
              runAction(
                () =>
                  createShotTake(id, shot.shot_id, editor.revision, {
                    treatment,
                    duration_frames: durationFrames,
                    label: label.trim() || undefined,
                    asset_refs: draftRefs,
                    look: isNeutralLook(draftLook) && !approvedTake.look ? undefined : draftLook,
                    approve: true,
                  }),
                (next) => next.shot_plan?.shots[shotIndex]?.approved_take_id,
              )
            }
          >
            Apply and approve
          </button>
        </div>
      </fieldset>

      {!!shot.events?.length && (
        <details className="shot-inspector-panel">
          <summary>Motion and sound cues</summary>
          <div className="shot-look-sliders">
            {shot.events.map((cue) => (
              <form key={`${shot.shot_id}-${cue.id}-${cue.frame}`} onSubmit={(event) => {
                event.preventDefault();
                const frame = Number(new FormData(event.currentTarget).get("frame"));
                void runAction(() => updateShotEvent(id, shot.shot_id, cue.id, editor.revision, frame));
              }}>
                <label>
                  {cue.id.replace(/[_-]/g, " ")} frame{cue.estimated ? " (estimated)" : ""}
                  <input name="frame" type="number" required min={0} max={shot.duration_frames - 1}
                    defaultValue={cue.frame} disabled={actionsDisabled || shot.locked} />
                </label>
                <button type="submit" className="btn btn-secondary" disabled={actionsDisabled || shot.locked}>Save cue</button>
              </form>
            ))}
          </div>
        </details>
      )}

      <details className="shot-inspector-panel">
      <summary>Audio and voice</summary>
      <div className="shot-voice-panel" aria-label="Voice audition">
        <span className="shot-section-label">Voice retake and local audition</span>
        <div className="shot-look-sliders">
          <label>
            Voice line text
            <input
              type="text"
              aria-label="Voice line text"
              disabled={actionsDisabled || shot.locked}
              value={voiceText}
              onChange={(event) => setVoiceText(event.target.value)}
            />
          </label>
          <label>
            Pronunciation overrides
            <input
              type="text"
              aria-label="Pronunciation overrides"
              placeholder="e.g. Hz=hertz, ms=milliseconds"
              disabled={actionsDisabled || shot.locked}
              value={pronRaw}
              onChange={(event) => setPronRaw(event.target.value)}
            />
          </label>
          <label>
            Pause before line (ms)
            <input
              type="number"
              aria-label="Pause before line (ms)"
              min={0}
              max={1200}
              step={50}
              disabled={actionsDisabled || shot.locked}
              value={pauseMs}
              onChange={(event) => setPauseMs(Math.max(0, Math.min(1200, Number(event.target.value) || 0)))}
            />
          </label>
          <label>
            Voice emphasis
            <select
              aria-label="Voice emphasis"
              disabled={actionsDisabled || shot.locked}
              value={emphasis}
              onChange={(event) => setEmphasis(event.target.value as EmphasisStyle)}
            >
              <option value="normal">Normal</option>
              <option value="measured">Measured</option>
              <option value="energized">Energized</option>
            </select>
          </label>
          <label>Voice pace <select value={voiceScale} onChange={(event) => setVoiceScale(Number(event.target.value))}>
            <option value={0.75}>Fast</option><option value={0.9}>Brisk</option><option value={1}>Natural</option>
            <option value={1.12}>Deliberate</option><option value={1.25}>Slow</option>
          </select></label>
        </div>
        <div className="reel-edit-actions">
          <button
            type="button"
            className="btn btn-secondary"
            disabled={actionsDisabled || shot.locked || !voiceText.trim()}
            onClick={async () => {
              if (busy || actionsDisabled || shot.locked || !voiceText.trim()) return;
              setBusy(true);
              onError("");
              try {
                const updated = await auditionVoiceLine(id, shot.shot_id, {
                  text: voiceText.trim(),
                  pronunciation: parsePronunciationMap(pronRaw),
                  pause_ms: pauseMs,
                  emphasis,
                  voice_scale: voiceScale,
                });
                setLocalVoiceManifest(updated);
                setVoiceTakeId(updated.lines.find((line) => line.shot_id === shot.shot_id)?.takes.at(-1)?.take_id ?? "");
                onEditorChange({ ...editor, voice_auditions: updated });
              } catch (cause) {
                onError((cause as Error).message);
              } finally {
                setBusy(false);
              }
            }}
          >
            Audition local voice
          </button>
          {voiceLine && voiceLine.takes.length > 1 && <label>Voice take <select value={previewVoice?.take_id ?? ""}
            onChange={(event) => setVoiceTakeId(event.target.value)}>
            {voiceLine.takes.map((take) => <option key={take.take_id} value={take.take_id}>
              {take.label} · {take.duration_seconds.toFixed(1)}s{take.take_id === voiceLine.approved_take_id ? " · approved" : ""}
            </option>)}
          </select></label>}
          {(() => {
            const candidate = previewVoice?.take_id !== voiceLine?.approved_take_id ? previewVoice : undefined;
            if (!candidate) return null;
            return (
              <button
                type="button"
                className="btn btn-primary"
                disabled={actionsDisabled || shot.locked}
                onClick={() =>
                  runAction(async () => {
                    const next = await approveVoiceLineTake(id, shot.shot_id, candidate.take_id, editor.revision);
                    setLocalVoiceManifest(null);
                    return next;
                  })
                }
              >
                Approve voice retake
              </button>
            );
          })()}
        </div>
        {(() => {
          const previewTake = previewVoice;
          if (!previewTake) return null;
          return (
            <audio
              controls
              preload="none"
              aria-label="Audition voice sample"
              src={voiceTakeAudioUrl(id, shot.shot_id, previewTake.take_id)}
            />
          );
        })()}
      </div>

      </details>
      {!actionsDisabled && (
        <form
          className="shot-asset-upload"
          onSubmit={async (event) => {
            event.preventDefault();
            if (!assetFile || !assetName.trim() || busy) return;
            setBusy(true);
            onError("");
            try {
              const res = await uploadProjectAsset(id, assetFile, { name: assetName.trim(), category: assetCategory });
              onEditorChange({ ...editor, asset_library: res.library });
              setAssetName("");
              setAssetFile(null);
            } catch (cause) {
              onError((cause as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          <span className="shot-section-label">Add reusable asset</span>
          <div className="reel-edit-actions">
            <input
              type="text"
              placeholder="Asset name"
              aria-label="New asset name"
              value={assetName}
              onChange={(event) => setAssetName(event.target.value)}
            />
            <select
              aria-label="New asset category"
              value={assetCategory}
              onChange={(event) => setAssetCategory(event.target.value as AssetCategory)}
            >
              <option value="product">Product</option>
              <option value="person">Person</option>
              <option value="place">Place</option>
              <option value="prop">Prop</option>
              <option value="graphic">Vector graphic</option>
              <option value="footage">Footage clip</option>
            </select>
            <input
              type="file"
              aria-label="Asset file"
              accept="image/*,image/svg+xml,video/mp4,video/webm,video/quicktime"
              onChange={(event) => setAssetFile(event.target.files?.[0] ?? null)}
            />
            <button type="submit" className="btn btn-secondary" disabled={!assetFile || !assetName.trim() || busy}>
              Upload asset
            </button>
          </div>
        </form>
      )}

      {continuity && (
        <details className="shot-inspector-panel">
        <summary>Continuity</summary>
        <div className="shot-continuity-panel" aria-label="Sequence continuity">
          <div className="shot-continuity-head">
            <span className="shot-section-label">
              Sequence continuity ({continuity.passed ? "Aligned" : "Needs attention"} · Claims: {continuity.factual_status})
            </span>
            {!actionsDisabled && (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy}
                onClick={async () => {
                  if (busy) return;
                  setBusy(true);
                  onError("");
                  try {
                    const report = await runContinuityReview(id);
                    onEditorChange({ ...editor, continuity: report });
                  } catch (cause) {
                    onError((cause as Error).message);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                Run continuity review
              </button>
            )}
          </div>
          {continuity.director_review && <p className="shot-continuity-summary">{continuity.director_review}</p>}
          {continuity.findings.length > 0 && (
            <ul className="shot-continuity-list">
              {continuity.findings.map((finding, index) => (
                <li key={`${finding.code}-${index}`} data-severity={finding.severity}>
                  <strong>{finding.shot_ids.join(" -> ")}</strong>: {finding.message}
                  {finding.suggestion ? <small>{finding.suggestion}</small> : null}
                </li>
              ))}
            </ul>
          )}
        </div>
        </details>
      )}

      {canDraftAi && (
        <form
          className="shot-ai-draft"
          onSubmit={(event) => {
            event.preventDefault();
            if (!aiNote.trim() || shot.locked) return;
            void runAction(
              () => draftShotTake(id, shot.shot_id, editor.revision, aiNote.trim()),
              (next) => next.shot_plan?.shots[shotIndex]?.takes.at(-1)?.take_id,
            ).then(() => setAiNote(""));
          }}
        >
          <label>
            Direction note for AI take (this shot only)
            <input
              type="text"
              placeholder="e.g. Push closer to the gear teeth"
              maxLength={400}
              disabled={actionsDisabled || shot.locked}
              value={aiNote}
              onChange={(event) => setAiNote(event.target.value)}
            />
          </label>
          <button type="submit" className="btn btn-secondary" disabled={actionsDisabled || shot.locked || !aiNote.trim()}>
            Draft AI take
          </button>
        </form>
      )}
    </section>
  );
}
