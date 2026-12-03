"use client";

import { useState } from "react";
import type { ReelDesign, ReelEditorData, TimelineTrackItem } from "@/lib/types";

const sounds = { whoosh: "Whoosh", pop: "Pop", bass_drop: "Bass drop" };

export function ReelTrackTools({ editor, frame, disabled, update }: {
  editor: ReelEditorData;
  frame: number;
  disabled: boolean;
  update: (design: ReelDesign) => void;
}) {
  const [selected, setSelected] = useState("");
  const [lane, setLane] = useState<"titles" | "graphics" | "effects">("titles");
  const [assetId, setAssetId] = useState("");
  const tracks = editor.design.tracks ?? [];
  const assets = (editor.asset_library?.assets ?? []).filter((asset) => ["graphic", "product", "person", "prop", "place"].includes(asset.category));
  const asset = assets.find((item) => item.asset_id === assetId);
  const item = tracks.find((track) => track.id === selected);

  function save(next: TimelineTrackItem) {
    update({ ...editor.design, tracks: tracks.map((track) => track.id === next.id ? next : track) });
  }

  function add() {
    const next: TimelineTrackItem = {
      id: crypto.randomUUID(), lane, label: lane === "titles" ? "New title" : lane === "graphics" ? asset!.name : "Whoosh",
      start_frame: frame, end_frame: Math.min(editor.total_frames, frame + 2 * 30),
      asset_id: lane === "graphics" ? asset!.asset_id : lane === "effects" ? "whoosh" : undefined,
      asset_version: lane === "graphics" ? asset!.latest_version : undefined,
      gain: 1, speed: 1, transition: "none", locked: false,
    };
    setSelected(next.id);
    update({ ...editor.design, tracks: [...tracks, next] });
  }

  return <fieldset className="reel-edit-panel" disabled={disabled}>
    <legend>Timeline layers</legend>
    <div className="reel-edit-actions">
      <label>Layer type <select value={lane} onChange={(event) => setLane(event.target.value as typeof lane)}>
        <option value="titles">Title</option><option value="graphics">Graphic</option><option value="effects">Sound effect</option>
      </select></label>
      {lane === "graphics" && <label>Graphic asset <select value={assetId} onChange={(event) => setAssetId(event.target.value)}>
        <option value="">Choose an image</option>
        {assets.map((entry) => <option key={entry.asset_id} value={entry.asset_id}>{entry.name}</option>)}
      </select></label>}
      <button type="button" className="btn btn-secondary" disabled={(lane === "graphics" && !asset) || tracks.length >= 128}
        onClick={add}>Add layer at playhead</button>
      {tracks.length > 0 && <label>Edit layer <select value={selected} onChange={(event) => setSelected(event.target.value)}>
        <option value="">Choose a layer</option>
        {tracks.map((track) => <option key={track.id} value={track.id}>{track.label || track.lane}</option>)}
      </select></label>}
    </div>
    {item && <form key={JSON.stringify(item)} className="reel-edit-actions" onSubmit={(event) => {
      event.preventDefault();
      const values = new FormData(event.currentTarget);
      const start = Number(values.get("start"));
      const end = Number(values.get("end"));
      if (start >= end) return;
      const effect = values.get("sound") as keyof typeof sounds | null;
      save({ ...item, start_frame: start, end_frame: end, label: effect ? sounds[effect] : String(values.get("label") ?? item.label),
        asset_id: effect ?? item.asset_id, gain: Number(values.get("gain") ?? item.gain) });
    }}>
      {item.lane === "titles" && <label>Title text <input name="label" maxLength={120} required defaultValue={item.label} /></label>}
      {item.lane === "effects" && <>
        <label>Sound <select name="sound" defaultValue={item.asset_id ?? "whoosh"}>
          {Object.entries(sounds).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></label>
        <label>Effect gain <input name="gain" type="number" min={0} max={2} step={0.1} defaultValue={item.gain} /></label>
      </>}
      <label>First frame <input aria-label="Layer first frame" name="start" type="number" min={0} max={editor.total_frames - 1} defaultValue={item.start_frame} required /></label>
      <label>End frame <input aria-label="Layer end frame" name="end" type="number" min={1} max={editor.total_frames} defaultValue={item.end_frame} required /></label>
      <button className="btn btn-secondary">Save layer</button>
      <button type="button" className="btn btn-secondary" onClick={() => {
        setSelected("");
        update({ ...editor.design, tracks: tracks.filter((track) => track.id !== item.id) });
      }}>Remove layer</button>
    </form>}
  </fieldset>;
}
