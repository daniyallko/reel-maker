import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.studio.schemas import Storyboard, StudioAudio
from app.studio.timebase import DIRECTED_TARGET_FRAMES, FPS

MIN_SCENE_DURATION = 1.8


@dataclass(frozen=True)
class ShotWindow:
    minimum: int
    preferred: int
    maximum: int
    proof_hold: int = 0


def allocate_directed_frames(windows: list[ShotWindow], measured: list[float]) -> list[int]:
    lower = [max(shot.minimum, math.ceil(seconds * FPS - 1e-7) + shot.proof_hold)
             for shot, seconds in zip(windows, measured, strict=True)]
    upper = [shot.maximum for shot in windows]
    if any(a > b for a, b in zip(lower, upper)) or sum(lower) > DIRECTED_TARGET_FRAMES:
        raise ValueError("The measured narration and required shot holds exceed the 60-second budget.")
    if sum(upper) < DIRECTED_TARGET_FRAMES:
        raise ValueError("The storyboard needs another supported beat to fill 60 seconds.")
    durations = list(lower)
    remaining = DIRECTED_TARGET_FRAMES - sum(lower)
    preferred = [min(shot.maximum, max(duration, shot.preferred))
                 for shot, duration in zip(windows, lower, strict=True)]
    for targets in (preferred, upper):
        room = [cap - count for cap, count in zip(targets, durations, strict=True)]
        capacity = sum(room)
        count = min(remaining, capacity)
        if count <= 0:
            continue
        increments = [count * space // capacity for space in room]
        leftover = count - sum(increments)
        order = sorted(range(len(room)), key=lambda i: (-(count * room[i] % capacity), -windows[i].proof_hold, i))
        for index in order[:leftover]:
            increments[index] += 1
        durations = [length + extra for length, extra in zip(durations, increments, strict=True)]
        remaining -= count
    return durations


def assign_directed_frames(storyboard: Storyboard, durations: list[int]) -> Storyboard:
    cursor = 0
    scenes = []
    for scene, length in zip(storyboard.scenes, durations, strict=True):
        scenes.append(scene.model_copy(update={"start": cursor / FPS, "end": (cursor + length) / FPS}))
        cursor += length
    return storyboard.model_copy(update={"scenes": scenes})


def retime_storyboard(storyboard: Storyboard, measured: list[float]) -> Storyboard:
    if len(measured) != len(storyboard.scenes):
        raise ValueError("Expected one measured duration per scene")

    initial_lengths = [scene.end - scene.start for scene in storyboard.scenes]
    for duration, initial_length in zip(measured, initial_lengths, strict=True):
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Measured narration durations must be positive and finite")
        if duration > initial_length:
            raise ValueError("Measured narration exceeds initial scene slot")

    lengths = [max(MIN_SCENE_DURATION, duration) for duration in measured]
    remaining = storyboard.duration - sum(lengths)
    if remaining < 0:
        raise ValueError("Measured narration and minimum scene durations exceed storyboard duration")
    initial_total = sum(initial_lengths)
    lengths = [
        length + remaining * initial_length / initial_total
        for length, initial_length in zip(lengths, initial_lengths, strict=True)
    ]

    scenes = []
    cursor = 0.0
    for index, (scene, length) in enumerate(zip(storyboard.scenes, lengths, strict=True)):
        end = storyboard.duration if index == len(lengths) - 1 else cursor + length
        scenes.append(scene.model_copy(update={"start": cursor, "end": end}))
        cursor = end
    return storyboard.model_copy(update={"scenes": scenes})


def align_audio_timeline(
    storyboard: Storyboard, audio: StudioAudio, project_dir: Path, *, windows: list[ShotWindow] | None = None,
) -> tuple[Storyboard, StudioAudio]:
    retimed = (assign_directed_frames(storyboard, allocate_directed_frames(windows, audio.durations))
               if windows is not None else retime_storyboard(storyboard, audio.durations))
    if len(audio.segment_paths) != len(retimed.scenes):
        raise ValueError("Expected one narration segment per scene")

    audio_dir = project_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    aligned_paths: list[Path] = []
    inputs: list[str] = []
    filters: list[str] = []
    concat_labels: list[str] = []
    outputs: list[str] = []
    for index, (scene, source) in enumerate(zip(retimed.scenes, audio.segment_paths, strict=True)):
        target = scene.end - scene.start
        path = audio_dir / f"scene-{index:02d}-aligned.wav"
        aligned_paths.append(path)
        inputs.extend(["-i", str(source)])
        if len(retimed.scenes) == 1:
            filters.append(f"[{index}:a]aresample=48000,aformat=sample_fmts=s16:channel_layouts=stereo,apad,atrim=duration={target},asplit=2[a{index}][all]")
        else:
            filters.append(f"[{index}:a]aresample=48000,aformat=sample_fmts=s16:channel_layouts=stereo,apad,atrim=duration={target},asplit=2[a{index}][c{index}]")
            concat_labels.append(f"[c{index}]")
        outputs.extend(["-map", f"[a{index}]", "-ac", "2", "-ar", "48000", str(path)])

    voice_path = audio.voice_path
    voice_path.parent.mkdir(parents=True, exist_ok=True)
    if len(retimed.scenes) > 1:
        filters.append(f"{''.join(concat_labels)}concat=n={len(retimed.scenes)}:v=0:a=1[all]")
    command = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", ";".join(filters),
        *outputs,
        "-map", "[all]", "-ac", "2", "-ar", "48000", str(voice_path),
    ]
    subprocess.run(command, check=True, capture_output=True)
    return retimed, audio.model_copy(update={"voice_path": voice_path, "segment_paths": aligned_paths})
