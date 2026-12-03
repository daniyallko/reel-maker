"""Frame-based editing and shared HTML/export audio."""
import hashlib
import json
import math
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from app.studio.audio import MUSIC_BY_STYLE, MUSIC_DIR
from app.studio.renderer import SFX_FILES

FPS = 30
RATE = 24000
SAMPLES_PER_FRAME = RATE // FPS


class ReelClip(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    scene_id: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class ReelDesign(BaseModel):
    font: Literal["original", "sans", "serif", "mono"] = "original"
    music: Literal["original", "launch", "tech_launch", "deep_dive", "roast", "none"] = "original"
    variation: int = Field(default=0, ge=0, le=1000000)
    music_gain: float = Field(default=0.32, ge=0, le=1)
    voice_gain: float = Field(default=1, ge=0, le=2)
    fade_frames: int = Field(default=24, ge=0, le=90)
    clips: list[ReelClip] | None = Field(default=None, min_length=1, max_length=64)
    caption_text: dict[int, str] = Field(default_factory=dict, max_length=512)
    caption_timing: dict[int, tuple[float, float]] = Field(default_factory=dict, max_length=512)


def source_clips(board):
    return [
        ReelClip(id=scene.id, scene_id=scene.id, start=math.ceil(scene.start * FPS - 1e-7),
                 end=math.ceil(scene.end * FPS - 1e-7) if index < len(board.scenes) - 1 else round(board.duration * FPS))
        for index, scene in enumerate(board.scenes)
    ]


def resolve_clips(board, design):
    source = {clip.scene_id: clip for clip in source_clips(board)}
    destination = 0
    seen = set()
    result = []
    for clip in design.clips or source.values():
        original = source.get(clip.scene_id)
        if not original or not original.start <= clip.start < clip.end <= original.end or clip.id in seen:
            raise ValueError("Each clip must have a unique ID and stay within its source scene.")
        result.append({**clip.model_dump(), "offset": destination})
        destination += clip.end - clip.start
        seen.add(clip.id)
    if not FPS <= destination <= 40 * FPS:
        raise ValueError("Keep the edited reel between 1 and 40 seconds.")
    if any(index < 0 or len(value) > 120 or "\n" in value or "\r" in value
           for index, value in design.caption_text.items()):
        raise ValueError("Each caption must be a single line of up to 120 characters.")
    return result, destination


def map_captions(cues, clips, design):
    for index, (start, end) in design.caption_timing.items():
        if (not 0 <= index < len(cues) or not math.isfinite(start) or not math.isfinite(end)
                or not 0 <= start < end <= 40):
            raise ValueError("Enter valid caption start and end times.")
    result = []
    for clip in clips:
        start, end, offset = (clip[key] / FPS for key in ("start", "end", "offset"))
        for index, cue in enumerate(cues):
            text = design.caption_text.get(index, cue["text"]).strip()
            timing = design.caption_timing.get(index)
            cue_start, cue_end = timing or (cue["start"], cue["end"])
            left, right = max(start, cue_start), min(end, cue_end)
            if text and left < right:
                result.append({**cue, "id": index, "text": text, "start": left - start + offset,
                               "end": right - start + offset, "source_offset": start - offset,
                               "estimated": bool(not timing and cue.get("estimated", True))})
    return result


def artifact_key(*values):
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:20]


def audio_revision(directory, design, clips, score=None, score_version=3):
    voice = (directory / "audio/narration.wav").stat()
    inputs = ("mix-v3", voice.st_mtime_ns, voice.st_size, clips, design.music,
              design.variation, design.music_gain, design.voice_gain, design.fade_frames)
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
    durations = [(clip["end"] - clip["start"]) / FPS for clip in clips]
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
            src, end, dst = (clip[key] * SAMPLES_PER_FRAME for key in ("start", "end", "offset"))
            block = original[src:end].copy()
            if len(block):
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
        peaks = np.max(np.abs(voice.reshape(total, SAMPLES_PER_FRAME, 2)), axis=(1, 2))
        duck = np.ones(total)
        for index, peak in enumerate(peaks):
            target = 0.32 if peak * design.voice_gain > 0.025 else 1
            previous = duck[index - 1] if index else 1
            duck[index] = previous + (target - previous) * (0.75 if target < previous else 0.12)
        envelope = np.interp(np.arange(len(voice)), np.arange(total) * SAMPLES_PER_FRAME, duck)
        fade_size = min(len(voice) // 2, design.fade_frames * SAMPLES_PER_FRAME)
        if fade_size:
            ramp = np.linspace(0, 1, fade_size)
            envelope[:fade_size] *= ramp
            envelope[-fade_size:] *= ramp[::-1]
        mix += bed[:len(voice)] * envelope[:, None] * design.music_gain
    scenes = {scene.id: scene for scene in board.scenes}
    starts = {clip.scene_id: clip.start for clip in source_clips(board)}
    for clip in [] if music_only else clips:
        effect = scenes[clip["scene_id"]].sfx
        if effect != "none" and clip["start"] == starts[clip["scene_id"]]:
            name, volume = SFX_FILES[effect]
            sound = _read_audio(MUSIC_DIR / "sfx" / name)
            start = clip["offset"] * SAMPLES_PER_FRAME
            size = min(len(sound), len(mix) - start)
            mix[start:start + size] += sound[:size] * volume
    peak = float(np.max(np.abs(mix)))
    _write_audio(path, mix * min(1, 0.97 / max(0.01, peak)))
    return path
