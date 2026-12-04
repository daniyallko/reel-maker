"""Frame-based editing and shared HTML/export audio."""
import hashlib
import json
import math
import subprocess
import tempfile
import wave
from bisect import bisect_left
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from app.studio.audio import MUSIC_BY_STYLE, MUSIC_DIR
from app.studio.renderer import SFX_FILES

from app.studio.timebase import DIRECTED_TARGET_FRAMES, FPS
RATE = 24000
SAMPLES_PER_FRAME = RATE // FPS


TrackLane = Literal["footage", "graphics", "titles", "narration", "music", "effects"]


class ReelClip(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    scene_id: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    track: TrackLane = "footage"
    slip_frames: int = Field(default=0, ge=-DIRECTED_TARGET_FRAMES, le=DIRECTED_TARGET_FRAMES)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    speed_curve: Literal["constant", "ease_in_out", "ramp_in", "ramp_out"] = "constant"
    transition: Literal["inherit", "cut", "wipe", "whip", "dissolve"] = "inherit"
    transition_frames: int | None = Field(default=None, ge=0, le=12)
    independent_narration: bool = True


class TimelineTrackItem(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    lane: TrackLane
    label: str = Field(default="", max_length=120)
    start_frame: int = Field(ge=0)
    end_frame: int = Field(gt=0)
    asset_id: str | None = None
    asset_version: str | None = None
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    gain: float = Field(default=1.0, ge=0.0, le=2.0)
    transition: Literal["none", "cut", "wipe", "whip", "dissolve"] = "none"
    locked: bool = False


class ReelDesign(BaseModel):
    font: Literal["original", "sans", "serif", "mono"] = "original"
    music: Literal["original", "launch", "tech_launch", "deep_dive", "roast", "none"] = "original"
    variation: int = Field(default=0, ge=0, le=1000000)
    music_gain: float = Field(default=0.32, ge=0, le=1)
    voice_gain: float = Field(default=1, ge=0, le=2)
    fade_frames: int = Field(default=24, ge=0, le=90)
    ducking: float = Field(default=0.32, ge=0.1, le=1.0)
    cue_align: bool = True
    clips: list[ReelClip] | None = Field(default=None, min_length=1, max_length=64)
    tracks: list[TimelineTrackItem] = Field(default_factory=list, max_length=128)
    caption_text: dict[int, str] = Field(default_factory=dict, max_length=512)
    caption_timing: dict[int, tuple[float, float]] = Field(default_factory=dict, max_length=512)


def source_clips(board):
    if hasattr(board, "to_source_clips"):
        return board.to_source_clips()
    return [
        ReelClip(id=scene.id, scene_id=scene.id, start=math.ceil(scene.start * FPS - 1e-7),
                 end=math.ceil(scene.end * FPS - 1e-7) if index < len(board.scenes) - 1 else round(board.duration * FPS),
                 transition_frames=scene.transition_frames)
        for index, scene in enumerate(board.scenes)
    ]


def picture_frames(start: int, end: int, duration: int, curve: str) -> list[int]:
    span = end - start - 1
    def position(index):
        t = index / max(1, duration - 1)
        if curve == "ramp_in":
            return t * t
        if curve == "ramp_out":
            return 1 - (1 - t) ** 2
        if curve == "ease_in_out":
            return 4 * t ** 3 if t < .5 else 1 - (-2 * t + 2) ** 3 / 2
        return t
    return [start + math.floor(position(i) * span + .5) for i in range(duration)]


def resolve_clips(board, design):
    source = {clip.scene_id: clip for clip in source_clips(board)}
    scenes = {scene.id: scene for scene in board.scenes}
    destination = 0
    seen = set()
    result = []
    for clip in design.clips or source.values():
        original = source.get(clip.scene_id)
        if not original or not original.start <= clip.start < clip.end <= original.end or clip.id in seen:
            raise ValueError("Each clip must have a unique ID and stay within its source scene.")
        span = clip.end - clip.start
        shifted_start = max(original.start, min(original.end - span, clip.start + clip.slip_frames))
        shifted_end = shifted_start + span
        effective_slip = shifted_start - clip.start
        timeline_duration = max(1, round(span / clip.speed))
        payload = clip.model_dump()
        scene = scenes[clip.scene_id]
        transition = scene.transition if clip.transition == "inherit" else clip.transition
        transition_frames = clip.transition_frames if clip.transition_frames is not None else original.transition_frames
        if clip.transition != "inherit" and transition != scene.transition and clip.transition_frames is None:
            transition_frames = 5
        frames = picture_frames(shifted_start, shifted_end, timeline_duration, clip.speed_curve)
        cues = []
        for item in scene.events:
            target = original.start + item.frame
            if shifted_start <= target < shifted_end:
                local = next((i for i, mapped in enumerate(frames) if mapped >= target), None)
                if local is not None:
                    cues.append({**item.model_dump(), "frame": local})
        payload.update({
            "start": shifted_start,
            "end": shifted_end,
            "slip_frames": effective_slip,
            "offset": destination,
            "duration": timeline_duration,
            "picture_frames": frames,
            "events": cues,
            "transition": transition,
            "transition_frames": 0 if transition == "cut" else min(timeline_duration, 8 if transition_frames is None else transition_frames),
        })
        result.append(payload)
        destination += timeline_duration
        seen.add(clip.id)
    if not FPS <= destination <= DIRECTED_TARGET_FRAMES:
        raise ValueError("Keep the edited reel between 1 and 60 seconds.")
    if any(index < 0 or len(value) > 120 or "\n" in value or "\r" in value
           for index, value in design.caption_text.items()):
        raise ValueError("Each caption must be a single line of up to 120 characters.")
    track_ids = [item.id for item in design.tracks]
    if len(set(track_ids)) != len(track_ids) or any(item.end_frame <= item.start_frame for item in design.tracks):
        raise ValueError("Timeline overlays need a unique ID and a non-empty time range.")
    return result, destination


def resolve_tracks(board, design, clips, total: int) -> list[dict]:
    derived: list[dict] = []
    scenes = {scene.id: scene for scene in board.scenes}
    for clip in clips:
        start_frame = clip["offset"]
        end_frame = clip["offset"] + clip.get("duration", clip["end"] - clip["start"])
        scene = scenes.get(clip["scene_id"])
        headline = scene.headline if scene else clip["scene_id"]
        derived.append({
            "id": f"lane-footage-{clip['id']}",
            "lane": "footage",
            "label": headline,
            "start_frame": start_frame,
            "end_frame": end_frame,
            "asset_id": clip["scene_id"],
            "speed": clip.get("speed", 1.0),
            "gain": 1.0,
            "transition": scene.transition if (clip.get("transition", "inherit") == "inherit" and scene) else clip.get("transition", "cut"),
            "locked": False,
        })
        if scene and (scene.callouts or scene.claims):
            derived.append({
                "id": f"lane-graphics-{clip['id']}",
                "lane": "graphics",
                "label": scene.callouts[0] if scene.callouts else headline,
                "start_frame": start_frame,
                "end_frame": end_frame,
                "asset_id": clip["scene_id"],
                "speed": 1.0,
                "gain": 1.0,
                "transition": "none",
                "locked": False,
            })
        derived.append({
            "id": f"lane-titles-{clip['id']}",
            "lane": "titles",
            "label": headline,
            "start_frame": start_frame,
            "end_frame": end_frame,
            "asset_id": clip["scene_id"],
            "speed": 1.0,
            "gain": 1.0,
            "transition": "none",
            "locked": False,
        })
        narration_end = min(end_frame, start_frame + (clip["end"] - clip["start"])) if clip.get("independent_narration", True) else end_frame
        derived.append({
            "id": f"lane-narration-{clip['id']}",
            "lane": "narration",
            "label": scene.narration[:42] if scene and scene.narration else f"Line {clip['scene_id']}",
            "start_frame": start_frame,
            "end_frame": max(start_frame + 1, narration_end),
            "asset_id": clip["scene_id"],
            "speed": 1.0,
            "gain": design.voice_gain,
            "transition": "none",
            "locked": False,
        })
        if scene and scene.sfx != "none":
            derived.append({
                "id": f"lane-effects-{clip['id']}",
                "lane": "effects",
                "label": scene.sfx,
                "start_frame": start_frame,
                "end_frame": min(total, start_frame + 18),
                "asset_id": scene.sfx,
                "speed": 1.0,
                "gain": 1.0,
                "transition": "none",
                "locked": False,
            })
        for event in clip.get("events", []):
            if event["effect"] != "none":
                effect_start = start_frame + event["frame"]
                derived.append({
                    "id": f"event-{clip['id']}-{event['id']}", "lane": "effects", "label": event["effect"],
                    "start_frame": effect_start, "end_frame": min(total, effect_start + 18),
                    "asset_id": event["effect"], "speed": 1.0, "gain": 1.0,
                    "transition": "none", "locked": True,
                })
    if design.music != "none" and design.music_gain > 0:
        derived.append({
            "id": "lane-music-bed",
            "lane": "music",
            "label": f"Score ({design.music})",
            "start_frame": 0,
            "end_frame": total,
            "asset_id": design.music,
            "speed": 1.0,
            "gain": design.music_gain,
            "transition": "none",
            "locked": False,
        })
    existing_ids = {item["id"] for item in derived}
    for custom in design.tracks:
        if custom.end_frame <= custom.start_frame:
            continue
        item = custom.model_dump()
        if item["id"] in existing_ids:
            derived = [entry if entry["id"] != item["id"] else item for entry in derived]
        else:
            derived.append(item)
    return derived


def map_captions(cues, clips, design):
    for index, (start, end) in design.caption_timing.items():
        if (not 0 <= index < len(cues) or not math.isfinite(start) or not math.isfinite(end)
                or not 0 <= start < end <= 40):
            raise ValueError("Enter valid caption start and end times.")
    result = []
    for clip in clips:
        slip = clip.get("slip_frames", 0)
        raw_start = (clip["start"] - slip) / FPS
        raw_end = (clip["end"] - slip) / FPS
        offset = clip["offset"] / FPS
        clip_dur = clip.get("duration", clip["end"] - clip["start"]) / FPS
        independent = clip.get("independent_narration", True)
        if independent:
            raw_end = min(raw_end, raw_start + clip_dur)
        pictures = clip.get("picture_frames", [])
        for index, cue in enumerate(cues):
            text = design.caption_text.get(index, cue["text"]).strip()
            timing = design.caption_timing.get(index)
            cue_start, cue_end = timing or (cue["start"], cue["end"])
            if independent or not pictures:
                left, right = max(raw_start, cue_start), min(raw_end, cue_end)
                out_left = offset + left - raw_start
                out_right = offset + right - raw_start
            else:
                out_left = offset + bisect_left(pictures, math.ceil(cue_start * FPS - 1e-7)) / FPS
                out_right = offset + bisect_left(pictures, math.ceil(cue_end * FPS - 1e-7)) / FPS
            if text and out_left < out_right:
                result.append({
                    **cue,
                    "id": index,
                    "text": text,
                    "start": round(out_left, 6),
                    "end": round(min(offset + clip_dur, out_right), 6),
                    "source_offset": round(raw_start - offset, 6),
                    "estimated": bool(not timing and cue.get("estimated", True)),
                })
    return result


def artifact_key(*values):
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:20]


def audio_revision(directory, design, clips, score=None, score_version=3):
    voice = (directory / "audio/narration.wav").stat()
    inputs = ("mix-v4", voice.st_mtime_ns, voice.st_size, clips, design.music,
              design.variation, design.music_gain, design.voice_gain, design.fade_frames)
    if abs(design.ducking - 0.32) > 1e-4 or not design.cue_align or design.tracks:
        inputs += (design.ducking, design.cue_align, [item.model_dump() for item in design.tracks])
    if score and design.music == "original":
        inputs += (score.model_dump(),)
    if score_version != 3 and design.music == "original":
        inputs += (score_version,)
    return artifact_key(*inputs)


def _atomic_file(path, writer):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=path.suffix) as handle:
        pending = Path(handle.name)
    try:
        writer(pending)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def _read_audio(path):
    pcm = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(RATE), "pipe:1"],
        capture_output=True, check=True, timeout=30,
    ).stdout
    return np.frombuffer(pcm, dtype="<f4").reshape(-1, 2)


def _write_audio(path, signal):
    def write(pending):
        with wave.open(str(pending), "wb") as wav:
            wav.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
            wav.writeframes(np.rint(np.clip(signal, -1, 1) * 32767).astype("<i2").tobytes())
    _atomic_file(path, write)


def browser_audio_path(master: Path) -> Path:
    return master.with_name(f"{master.stem}-aac-v1.m4a")


def browser_audio(master: Path) -> Path:
    path = browser_audio_path(master)
    if not path.is_file():
        def encode(pending):
            subprocess.run([
                "ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(master), "-map", "0:a:0",
                "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(pending),
            ], check=True, capture_output=True, timeout=30)
        _atomic_file(path, encode)
    return path


def waveform(directory):
    path = directory / "audio/narration.wav"
    stat = path.stat()
    cache = directory / "audio" / f"waveform-{artifact_key(stat.st_mtime_ns, stat.st_size)}.json"
    try:
        return json.loads(cache.read_text(encoding="utf-8"))
    except FileNotFoundError:
        samples = _read_audio(path)
        peaks = [round(float(np.max(np.abs(block))), 3)
                 for start in range(0, len(samples), SAMPLES_PER_FRAME)
                 if (block := samples[start:start + SAMPLES_PER_FRAME]).size]
        _atomic_file(cache, lambda pending: pending.write_text(json.dumps(peaks), encoding="utf-8"))
        return peaks


def _score(directory, board, clips, total, variation):
    scene_energy = {"launch": 0.78, "tech_launch": 0.64, "deep_dive": 0.39, "founder": 0.52, "roast": 0.68}
    mood = scene_energy.get(board.style, 0.5)
    seed = artifact_key(directory.name, board.title, board.style, variation)
    direction = board.score
    score_key = (f"score-v{board.score_version}", seed, clips, total)
    if direction:
        score_key += (direction.model_dump(),)
    path = directory / "audio" / f"score-{artifact_key(*score_key)}.wav"
    if path.is_file():
        try:
            return _read_audio(path)
        except subprocess.CalledProcessError:
            if path.is_file():
                raise
    rng = np.random.default_rng(int(seed, 16))
    seconds = total / FPS
    t = np.arange(total * SAMPLES_PER_FRAME) / RATE
    beat = 60 / ((direction.tempo if direction else 64 + mood * 54) + rng.uniform(-9, 9))
    root = rng.choice([55, 61.74, 65.41, 73.42, 82.41, 98])
    progression = rng.choice([[0, 5, 9, 7], [0, 8, 3, 10], [0, 7, 5, 9], [0, 2, 7, 5]])
    rhythm = rng.choice([0.5, 0.75, 1.0])
    durations = [clip.get("duration", clip["end"] - clip["start"]) / FPS for clip in clips]
    boundaries = np.cumsum([0, *durations])
    tones = {"neutral": 0, "curious": 0.08, "measured": -0.08, "building": 0.18, "reflective": -0.15}
    directions = {scene.id: tones.get(scene.tone, 0) for scene in board.scenes}
    scene_levels = np.clip(mood * np.linspace(0.55, 1, len(clips)) +
                           [directions[clip["scene_id"]] for clip in clips], 0.12, 1)
    if direction and len(direction.energy) == len(board.scenes):
        levels = {scene.id: energy for scene, energy in zip(board.scenes, direction.energy, strict=True)}
        scene_levels = np.clip([levels[clip["scene_id"]] for clip in clips], 0.12, 1)
    if len(clips) > 1:
        scene_levels[-1] *= 0.65
    energy = np.interp(t, [0, *((boundaries[:-1] + boundaries[1:]) / 2), seconds],
                       [scene_levels[0], *scene_levels, scene_levels[-1]])
    music = np.zeros_like(t)
    instrument = rng.integers(4)
    if direction and variation == 0:
        instrument = ("pluck", "mallet", "synth", "bass").index(direction.instrument)
    decay, harmonics, pad_level, rhythm_level = (
        (10, (0.42, 0.12), 0.15, 0.95),  # plucked strings
        (16, (0.08, 0.28), 0.15, 0.6),   # soft mallets
        (3.5, (0.19, 0.04), 0.29, 0.35), # warm synth
        (7, (0.32, 0.21), 0.18, 1.1),    # pulsing bass
    )[instrument]
    for bar, start in enumerate(np.arange(0, seconds, beat * 4)):
        left, right = int(start * RATE), min(len(t), int((start + beat * 4) * RATE))
        local = t[left:right] - t[left]
        pitch = root * 2 ** (progression[bar % len(progression)] / 12)
        tones = pitch * 2 ** (np.array([0, rng.choice([3, 4]), 7, 12]) / 12)
        pad = sum(np.sin(2 * np.pi * tone * local) for tone in tones) / len(tones)
        if board.score_version == 4:
            steps = np.array(([0, .5, 1.5, 2.25, 3, 3.5], [0, 1, 2.5, 3.5],
                              [0, 2, 3.25], [0, .75, 1.75, 2, 3])[instrument]) * beat
            selected = np.maximum(0, np.searchsorted(steps, local, side="right") - 1)
            pulse = local - steps[selected]
            note_index = (selected + bar) % len(tones)
        else:
            pulse = local % (beat * rhythm)
            note_index = (local / (beat * rhythm)).astype(int) % len(tones)
        lead = np.sin(4 * np.pi * tones[note_index] * pulse)
        lead += harmonics[0] * np.sin(8 * np.pi * tones[note_index] * pulse)
        lead += harmonics[1] * np.sin(12 * np.pi * tones[note_index] * pulse)
        attack = np.minimum(1, pulse / 0.012)
        gate = np.minimum(1, local / 0.10) * np.clip((beat * 4 - local) / 0.12, 0, 1)
        music[left:right] = gate * (pad_level * pad + 0.15 * lead * attack * np.exp(-pulse * decay))
    pulse = t % (beat * rng.choice([1, 2]))
    music += energy * rhythm_level * 0.33 * np.sin(2 * np.pi * (56 * pulse - 28 * pulse**2)) * np.exp(-pulse * 19)
    music *= (0.4 + energy) * np.clip((seconds - t) / 0.8, 0, 1) * np.minimum(t / 0.2, 1)
    stereo = np.column_stack((music, np.r_[np.zeros(17), music[:-17]]))
    _write_audio(path, stereo)
    return stereo


def mixed_audio(directory, board, design, clips, total, revision, *, music_only=False, source_audio=None):
    path = directory / "audio" / f"mix-{revision}.wav"
    if path.is_file():
        return path
    if design.voice_gain == 0 and (design.music == "none" or design.music_gain == 0):
        _write_audio(path, np.zeros((total * SAMPLES_PER_FRAME, 2), dtype=np.float32))
        return path
    voice = np.zeros((total * SAMPLES_PER_FRAME, 2), dtype=np.float32)
    if not music_only:
        original = _read_audio(source_audio or directory / "audio/narration.wav")
        for clip in clips:
            clip_dur = clip.get("duration", clip["end"] - clip["start"])
            slip = clip.get("slip_frames", 0)
            src_start_frames = max(0, clip["start"] - slip)
            src = src_start_frames * SAMPLES_PER_FRAME
            if clip.get("independent_narration", True):
                # Keep spoken narration at natural 1.0x pitch/rate regardless of visual speed curve.
                play_frames = min(clip_dur, clip["end"] - clip["start"])
                end = (src_start_frames + play_frames) * SAMPLES_PER_FRAME
                block = original[src:end].copy()
            else:
                pictures = clip.get("picture_frames") or picture_frames(clip["start"], clip["end"], clip_dur, clip.get("speed_curve", "constant"))
                boundaries = np.array([*pictures, clip["end"]]) * SAMPLES_PER_FRAME
                positions = np.interp(np.arange(clip_dur * SAMPLES_PER_FRAME),
                                      np.arange(clip_dur + 1) * SAMPLES_PER_FRAME, boundaries)
                left = positions.astype(int).clip(0, max(0, len(original) - 1))
                right = (left + 1).clip(0, max(0, len(original) - 1))
                fraction = (positions - np.floor(positions))[:, None]
                block = original[left] * (1 - fraction) + original[right] * fraction if len(original) else voice[:0]
            dst = clip["offset"] * SAMPLES_PER_FRAME
            max_len = min(len(block), clip_dur * SAMPLES_PER_FRAME, len(voice) - dst)
            if max_len > 0:
                block = block[:max_len]
                edge = min(RATE // 200, len(block) // 2)
                if edge:
                    fade = np.linspace(0, 1, edge)[:, None]
                    block[:edge] *= fade
                    block[-edge:] *= fade[::-1]
                voice[dst:dst + len(block)] = block
    mix = voice * design.voice_gain
    if design.music != "none" and design.music_gain:
        if design.music == "original":
            bed = _score(directory, board, clips, total, design.variation)
        else:
            track = _read_audio(MUSIC_DIR / MUSIC_BY_STYLE[design.music])
            bed = track[np.arange(len(voice)) % len(track)]
        if design.cue_align and len(clips) > 1:
            bed = bed.copy()
            for clip in clips[1:]:
                cut_sample = clip["offset"] * SAMPLES_PER_FRAME
                left = max(0, cut_sample - int(0.06 * RATE))
                right = min(len(bed), cut_sample + int(0.18 * RATE))
                if right > cut_sample > left:
                    bed[left:cut_sample] *= np.linspace(1.0, 0.72, cut_sample - left)[:, None]
                    bed[cut_sample:right] *= np.linspace(1.18, 1.0, right - cut_sample)[:, None]
        peaks = np.max(np.abs(voice.reshape(total, SAMPLES_PER_FRAME, 2)), axis=(1, 2))
        duck = np.ones(total)
        for index, peak in enumerate(peaks):
            target = design.ducking if peak * design.voice_gain > 0.025 else 1
            previous = duck[index - 1] if index else 1
            duck[index] = previous + (target - previous) * (0.75 if target < previous else 0.12)
        envelope = np.interp(np.arange(len(voice)), np.arange(total) * SAMPLES_PER_FRAME, duck)
        for clip in clips:
            changes = sorted((event["frame"], event["music_gain"]) for event in clip.get("events", [])
                             if event.get("music_gain") is not None)
            clip_end = clip["offset"] + clip["duration"]
            for i, (frame, level) in enumerate(changes):
                a = (clip["offset"] + frame) * SAMPLES_PER_FRAME
                b = (clip["offset"] + changes[i + 1][0] if i + 1 < len(changes) else clip_end) * SAMPLES_PER_FRAME
                ramp = min(2 * SAMPLES_PER_FRAME, (b - a) // 2)
                if ramp:
                    envelope[a:a + ramp] *= np.linspace(1, level, ramp)
                    envelope[b - ramp:b] *= np.linspace(level, 1, ramp)
                envelope[a + ramp:b - ramp] *= level
        fade_size = min(len(voice) // 2, design.fade_frames * SAMPLES_PER_FRAME)
        if fade_size:
            ramp = np.linspace(0, 1, fade_size)
            envelope[:fade_size] *= ramp
            envelope[-fade_size:] *= ramp[::-1]
        mix += bed[:len(voice)] * envelope[:, None] * design.music_gain
    scenes = {scene.id: scene for scene in board.scenes}
    starts = {clip.scene_id: clip.start for clip in source_clips(board)}
    for clip in [] if music_only else clips:
        scene = scenes[clip["scene_id"]]
        effects = [(scene.sfx, 0)] if scene.sfx != "none" and clip["start"] == starts[scene.id] else []
        effects.extend((event["effect"], event["frame"]) for event in clip.get("events", []) if event["effect"] != "none")
        for effect, offset in effects:
            name, volume = SFX_FILES[effect]
            sound = _read_audio(MUSIC_DIR / "sfx" / name)
            start = (clip["offset"] + offset) * SAMPLES_PER_FRAME
            size = min(len(sound), len(mix) - start)
            mix[start:start + size] += sound[:size] * volume
    for custom in [] if music_only else design.tracks:
        if custom.lane == "effects" and custom.asset_id in SFX_FILES:
            name, base_vol = SFX_FILES[custom.asset_id]
            sound = _read_audio(MUSIC_DIR / "sfx" / name)
            start = min(len(mix), custom.start_frame * SAMPLES_PER_FRAME)
            size = min(len(sound), len(mix) - start, (custom.end_frame - custom.start_frame) * SAMPLES_PER_FRAME)
            if size > 0:
                mix[start:start + size] += sound[:size] * (base_vol * custom.gain)
    peak = float(np.max(np.abs(mix)))
    _write_audio(path, mix * min(1, 0.97 / max(0.01, peak)))
    return path
