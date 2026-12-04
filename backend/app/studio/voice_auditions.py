"""Per-line local Piper voice auditions, pronunciation/pause/emphasis controls, and explicit retakes."""
from __future__ import annotations

import io
import json
import re
import subprocess
import time
import uuid
import wave
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, Field

from app.config import get_settings
from app.studio.directed_reel import _select_piper_voice, load_piper_voice
from app.studio.reel_accuracy import _quantities
from app.studio.reel_timeline import RATE, _atomic_file
from app.studio.renderer import caption_cues
from app.studio.shot_plan import ShotPlan, ShotSpec, load_shot_plan, save_shot_plan
from app.studio.voice_direction import synthesize_directed_voice

EmphasisStyle = Literal["normal", "measured", "energized"]
DEFAULT_LOCAL_VOICE = Path(__file__).resolve().parents[2] / "data" / "localvoices" / "en_US-lessac-high.onnx"


class VoiceLineTake(BaseModel):
    take_id: str = Field(min_length=1, max_length=80)
    created_at: float = Field(default_factory=time.time)
    status: Literal["approved", "draft"] = "draft"
    label: str = Field(default="", max_length=120)
    text: str = Field(max_length=1000)
    spoken_text: str = ""
    pronunciation: dict[str, str] = Field(default_factory=dict)
    pause_ms: int = Field(default=0, ge=0, le=1200)
    emphasis: EmphasisStyle = "normal"
    voice_scale: float = Field(default=1.0, ge=0.75, le=1.35)
    duration_seconds: float = Field(gt=0.0)
    relative_path: str
    word_timings: list[dict] = Field(default_factory=list)


class VoiceLineState(BaseModel):
    shot_id: str
    approved_take_id: str
    original_text: str
    takes: list[VoiceLineTake] = Field(default_factory=list)


class VoiceAuditionManifest(BaseModel):
    version: Literal[1] = 1
    lines: list[VoiceLineState] = Field(default_factory=list)


class VoiceAuditionInput(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    label: str = Field(default="", max_length=120)
    pronunciation: dict[Annotated[str, Field(max_length=100)], Annotated[str, Field(max_length=100)]] = Field(default_factory=dict, max_length=32)
    pause_ms: int = Field(default=0, ge=0, le=1200)
    emphasis: EmphasisStyle = "normal"
    voice_scale: float = Field(default=1.0, ge=0.75, le=1.35)


def voice_auditions_path(directory: Path) -> Path:
    return directory / "voice-auditions.json"


def apply_pronunciation_and_pauses(text: str, pronunciation: dict[str, str], pause_ms: int = 0) -> str:
    spoken = " ".join(text.split())
    for term, replacement in pronunciation.items():
        cleaned_term = term.strip()
        cleaned_repl = replacement.strip()
        if cleaned_term and cleaned_repl:
            spoken = re.sub(rf"\b{re.escape(cleaned_term)}\b", cleaned_repl, spoken, flags=re.IGNORECASE)
    if pause_ms >= 200:
        if "," in spoken:
            spoken = spoken.replace(",", ", ...", 1)
        else:
            spoken = f"... {spoken}"
    return spoken


def _read_wav_pcm(path: Path) -> tuple[int, np.ndarray]:
    with wave.open(str(path), "rb") as wav:
        sr = wav.getframerate()
        channels = wav.getnchannels()
        frames = wav.readframes(wav.getnframes())
    samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return sr, samples


def _write_mono_wav(path: Path, sr: int, samples: np.ndarray) -> None:
    pcm = np.rint(np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    def _write(pending: Path) -> None:
        with wave.open(str(pending), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(sr)
            wav.writeframes(pcm)
    _atomic_file(path, _write)


def _resample_mono(samples: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    if src_rate == dst_rate or len(samples) == 0:
        return samples
    target_len = max(1, round(len(samples) * dst_rate / src_rate))
    x_old = np.linspace(0.0, 1.0, len(samples), endpoint=False)
    x_new = np.linspace(0.0, 1.0, target_len, endpoint=False)
    return np.interp(x_new, x_old, samples).astype(np.float32)


def _wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wav:
        return round(max(0.05, wav.getnframes() / max(1, wav.getframerate())), 4)


def _ensure_scene_segments(directory: Path, plan: ShotPlan) -> None:
    audio_dir = directory / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    missing = [i for i in range(len(plan.shots)) if not (audio_dir / f"scene-{i}.wav").is_file()]
    if not missing:
        return
    narration = audio_dir / "narration.wav"
    if narration.is_file():
        sr, full = _read_wav_pcm(narration)
        dur_path = audio_dir / "durations.json"
        durations = json.loads(dur_path.read_text(encoding="utf-8")) if dur_path.is_file() else [
            shot.duration_frames / plan.fps for shot in plan.shots
        ]
        for idx, scene in enumerate(plan.scenes):
            target = audio_dir / f"scene-{idx}.wav"
            cursor = round(scene.start * sr)
            span = round(min(scene.end - scene.start, durations[idx] if idx < len(durations) else scene.end - scene.start) * sr)
            end = min(len(full), cursor + max(1, span))
            chunk = full[cursor:end] if cursor < len(full) else np.zeros(max(1, int(0.5 * sr)), dtype=np.float32)
            if not target.is_file():
                _write_mono_wav(target, sr, chunk)


def rebase_narration(directory: Path, before: ShotPlan, after: ShotPlan, edits, replacement=None):
    """Keep narration and cues on the same source-frame clock when shot slots change."""
    from types import SimpleNamespace
    from app.studio.html_reel import load_durations, reel_cues

    voice_path = directory / "audio/narration.wav"
    if not voice_path.is_file():
        return
    old_rate, original = _read_wav_pcm(voice_path)
    original = _resample_mono(original, old_rate, RATE)
    old_scenes = before.scenes
    old_durations = load_durations(directory, before)
    old_cues = reel_cues(directory, before)
    combined = np.zeros(round(after.duration * RATE), dtype=np.float32)
    durations, cues = [], []
    caption_text, caption_timing = {}, {}
    for index, (old, scene) in enumerate(zip(old_scenes, after.scenes, strict=True)):
        begin, end = round(scene.start * RATE), round(scene.end * RATE)
        old_start = round(old.start * RATE)
        spoken = min(old.end - old.start, old_durations[index])
        previous = [(i, cue) for i, cue in enumerate(old_cues) if old.start <= cue["start"] < old.end]
        shift = scene.start - old.start
        if replacement and replacement[0] == index:
            samples = replacement[1]
            capacity = end - begin
            if len(samples) > capacity:
                tempo = len(samples) / capacity
                if tempo > 1.15:
                    raise ValueError("The retake is longer than the shot. Extend the shot or audition a shorter line.")
                adjusted = subprocess.run(
                    ["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0",
                     "-af", f"atempo={tempo:.8f}", "-f", "f32le", "pipe:1"],
                    input=samples.astype("<f4", copy=False).tobytes(), capture_output=True, check=True, timeout=15,
                )
                samples = np.frombuffer(adjusted.stdout, dtype="<f4")[:capacity]
            spoken = len(samples) / RATE
            lead = replacement[2] / 1000 * min(1, len(samples) / max(1, len(replacement[1])))
            caption_scene = scene.model_copy(update={"start": min(scene.end, scene.start + lead)})
            scene_cues = [{**cue, "estimated": True} for cue in caption_cues(
                SimpleNamespace(scenes=[caption_scene], directed_motion=after.directed_motion), [max(0, spoken - lead)]
            )]
            if scene.narration != old.narration:
                previous = []
        else:
            samples = original[old_start:old_start + round(spoken * RATE)]
            scene_cues = [{**cue, "start": cue["start"] + shift, "end": min(scene.end, cue["end"] + shift)}
                          for _, cue in previous]
        samples = samples[:end - begin]
        combined[begin:begin + len(samples)] = samples
        durations.append(round(min(spoken, scene.end - scene.start), 6))
        for cue_index, cue in enumerate(scene_cues):
            if cue["start"] >= cue["end"]:
                continue
            new_index = len(cues)
            if cue_index < len(previous):
                old_index, _ = previous[cue_index]
                if old_index in edits.design.caption_text:
                    caption_text[new_index] = edits.design.caption_text[old_index]
                if old_index in edits.design.caption_timing:
                    left, right = edits.design.caption_timing[old_index]
                    left, right = max(scene.start, left + shift), min(scene.end, right + shift)
                    if left < right:
                        caption_timing[new_index] = (left, right)
            cues.append(cue)
    _write_mono_wav(voice_path, RATE, combined)
    _atomic_file(directory / "audio/durations.json", lambda p: p.write_text(json.dumps(durations), encoding="utf-8"))
    _atomic_file(directory / "audio/cues.json", lambda p: p.write_text(json.dumps(cues), encoding="utf-8"))
    edits.design = edits.design.model_copy(update={"caption_text": caption_text, "caption_timing": caption_timing})


def load_voice_auditions(directory: Path, *, persist: bool = False) -> VoiceAuditionManifest:
    path = voice_auditions_path(directory)
    plan = load_shot_plan(directory)
    if path.is_file():
        manifest = VoiceAuditionManifest.model_validate_json(path.read_text(encoding="utf-8"))
        existing_ids = {line.shot_id for line in manifest.lines}
        if {shot.shot_id for shot in plan.shots} <= existing_ids:
            return manifest
    else:
        manifest = VoiceAuditionManifest()

    if persist:
        _ensure_scene_segments(directory, plan)
    by_id = {line.shot_id: line for line in manifest.lines}
    lines: list[VoiceLineState] = []
    for idx, shot in enumerate(plan.shots):
        if shot.shot_id in by_id:
            lines.append(by_id[shot.shot_id])
            continue
        seg_path = directory / "audio" / f"scene-{idx}.wav"
        dur = _wav_duration(seg_path) if seg_path.is_file() else round(shot.duration_frames / plan.fps, 4)
        init_id = f"voice-{shot.shot_id}-v1"
        lines.append(VoiceLineState(
            shot_id=shot.shot_id,
            approved_take_id=init_id,
            original_text=shot.narration,
            takes=[VoiceLineTake(
                take_id=init_id,
                status="approved",
                label="Initial voice" if shot.narration else "Intentional silence",
                text=shot.narration,
                spoken_text=shot.narration,
                duration_seconds=dur,
                relative_path=(directory / "audio" / f"scene-{idx}.wav").relative_to(directory).as_posix(),
            )],
        ))
    seeded = VoiceAuditionManifest(lines=lines)
    if persist:
        save_voice_auditions(directory, seeded)
    return seeded


def save_voice_auditions(directory: Path, manifest: VoiceAuditionManifest) -> None:
    _atomic_file(
        voice_auditions_path(directory),
        lambda p: p.write_text(manifest.model_dump_json(indent=2), encoding="utf-8"),
    )


def _resolve_voice_file(voice_name: str) -> Path:
    settings = get_settings()
    selected = _select_piper_voice(settings, voice_name)
    if selected.is_file():
        return selected
    if DEFAULT_LOCAL_VOICE.is_file():
        return DEFAULT_LOCAL_VOICE
    raise ValueError("Local Piper voice missing. Install en_US-lessac-high in the localvoices directory.")


def _synthesize_local_piper(
    spoken_text: str,
    *,
    voice_name: str,
    emphasis: EmphasisStyle,
    voice_scale: float,
    pause_ms: int,
    tone: str,
    delivery: str,
) -> tuple[bytes, list[dict], float]:
    voice_file = _resolve_voice_file(voice_name)
    voice = load_piper_voice(voice_file, voice_file.stat().st_mtime_ns)
    active_tone = {"normal": tone, "measured": "measured", "energized": "building"}[emphasis]
    data, timings = synthesize_directed_voice(
        voice, spoken_text, voice_name=voice_name, tone=active_tone, delivery=delivery,
        pace=voice_scale, lead_ms=pause_ms,
    )
    with wave.open(io.BytesIO(data), "rb") as rendered:
        duration = round(rendered.getnframes() / rendered.getframerate(), 4)
    return data, [{"start": start, "end": end} for start, end in timings], duration


def _validate_factual_line(shot: ShotSpec, plan: ShotPlan, new_text: str) -> None:
    if not shot.claims and plan.claim_verification != "verified":
        return
    orig_nums = _quantities(shot.narration)
    new_nums = _quantities(new_text)
    missing = orig_nums - new_nums
    if missing:
        raise ValueError(
            f"Voice retake cannot remove verified quantities ({', '.join(sorted(missing))}) from factual shot '{shot.shot_id}'."
        )
    if new_nums - orig_nums:
        raise ValueError("Voice retake introduces a quantity that has not been verified.")


def audition_voice_line(
    directory: Path,
    shot_id: str,
    *,
    text: str,
    pronunciation: dict[str, str] | None = None,
    pause_ms: int = 0,
    emphasis: EmphasisStyle = "normal",
    voice_scale: float = 1.0,
    label: str = "",
) -> tuple[VoiceAuditionManifest, VoiceLineTake]:
    plan = load_shot_plan(directory)
    shot = next((s for s in plan.shots if s.shot_id == shot_id), None)
    if shot is None:
        raise LookupError(f"Shot {shot_id} not found.")
    if shot.locked:
        raise PermissionError("Unlock this shot before auditing voice retakes.")
    clean_text = " ".join(text.split())
    if not clean_text:
        raise ValueError("Narration text cannot be empty.")
    _validate_factual_line(shot, plan, clean_text)

    pron_map = dict(pronunciation or {})
    manifest = load_voice_auditions(directory, persist=True)
    line_state = next(item for item in manifest.lines if item.shot_id == shot_id)
    if len(line_state.takes) >= 24:
        raise ValueError("This shot has reached its voice take limit.")
    spoken = apply_pronunciation_and_pauses(clean_text, pron_map)
    if len(spoken) > 1500:
        raise ValueError("Pronunciation replacements make this line too long.")
    if re.findall(r"\d+(?:[.,]\d+)*", spoken) != re.findall(r"\d+(?:[.,]\d+)*", clean_text):
        raise ValueError("Spell out units in pronunciation overrides and keep the original numbers.")
    wav_bytes, timings, duration = _synthesize_local_piper(
        spoken,
        voice_name=plan.voice,
        emphasis=emphasis,
        voice_scale=voice_scale,
        pause_ms=pause_ms,
        tone=shot.tone,
        delivery=shot.delivery,
    )
    take_id = f"voice-{uuid.uuid4().hex[:10]}"
    rel_path = f"audio/lines/{shot_id}-{take_id}.wav"
    _atomic_file(directory / rel_path, lambda p: p.write_bytes(wav_bytes))

    take = VoiceLineTake(
        take_id=take_id,
        status="draft",
        label=label or f"Audition {len(line_state.takes) + 1}",
        text=clean_text,
        spoken_text=spoken,
        pronunciation=pron_map,
        pause_ms=pause_ms,
        emphasis=emphasis,
        voice_scale=voice_scale,
        duration_seconds=duration,
        relative_path=rel_path,
        word_timings=timings,
    )
    line_state.takes.append(take)
    save_voice_auditions(directory, manifest)
    return manifest, take


def approve_voice_line_take(
    directory: Path,
    shot_id: str,
    take_id: str,
    *,
    revision: int,
) -> tuple[ShotPlan, VoiceAuditionManifest, dict]:
    from app.studio.html_reel import read_edits, write_json

    edits = read_edits(directory)
    if edits.revision != revision:
        raise ValueError("Reload the latest reel before approving a voice retake.")
    plan = load_shot_plan(directory)
    shot_idx = next((i for i, item in enumerate(plan.shots) if item.shot_id == shot_id), None)
    if shot_idx is None:
        raise LookupError(f"Shot {shot_id} not found.")
    shot = plan.shots[shot_idx]
    if shot.locked:
        raise PermissionError("Unlock this shot before approving a voice retake.")

    manifest = load_voice_auditions(directory, persist=True)
    line_state = next((item for item in manifest.lines if item.shot_id == shot_id), None)
    if line_state is None:
        raise LookupError(f"Voice state for {shot_id} not found.")
    target = next((item for item in line_state.takes if item.take_id == take_id), None)
    if target is None:
        raise LookupError(f"Voice take {take_id} not found.")

    _validate_factual_line(shot, plan, target.text)
    take_wav = directory / target.relative_path
    if not take_wav.is_file():
        raise LookupError("Audio take file is missing.")

    _ensure_scene_segments(directory, plan)
    before = plan.model_copy(deep=True)
    rate, samples = _read_wav_pcm(take_wav)
    shot.narration = target.text
    if shot.events:
        words = target.text.split()
        timings = target.word_timings
        for item in shot.events:
            if item.word_index is None:
                continue
            if len(words) == len(timings) and item.word_index < len(words):
                seconds = timings[item.word_index][item.edge]
                item.frame = max(0, min(shot.duration_frames - 1, round(seconds * plan.fps) + item.offset_frames))
                item.estimated = False
            else:
                item.estimated = True
    if (shot.narration != before.shots[shot_idx].narration or target.spoken_text != target.text) and plan.claim_verification == "verified":
        plan.claim_verification = "pending"
    rebase_narration(directory, before, plan, edits, (shot_idx, _resample_mono(samples, rate, RATE), target.pause_ms))
    seg_path = directory / "audio" / f"scene-{shot_idx}.wav"
    for item in line_state.takes:
        if item.take_id != take_id and directory / item.relative_path == seg_path:
            initial = directory / "audio" / "lines" / f"{shot_id}-{item.take_id}.wav"
            _atomic_file(initial, lambda p: p.write_bytes(seg_path.read_bytes()))
            item.relative_path = initial.relative_to(directory).as_posix()
    _atomic_file(seg_path, lambda p: p.write_bytes(take_wav.read_bytes()))

    for item in line_state.takes:
        item.status = "approved" if item.take_id == take_id else "draft"
    line_state.approved_take_id = take_id

    if shot.events:
        from app.studio.shot_plan import _commit_plan_change
        _commit_plan_change(directory, plan, edits, recompile=True)
    else:
        plan.plan_revision += 1
        edits.revision += 1
        save_shot_plan(directory, plan)
        write_json(directory / "reel-edits.json", edits)
    save_voice_auditions(directory, manifest)
    return plan, manifest, edits


def resolve_voice_take_audio(directory: Path, shot_id: str, take_id: str) -> Path:
    manifest = load_voice_auditions(directory, persist=True)
    line = next((item for item in manifest.lines if item.shot_id == shot_id), None)
    if line is None:
        raise LookupError(f"Shot {shot_id} voice line not found.")
    take = next((item for item in line.takes if item.take_id == take_id), None)
    if take is None:
        raise LookupError(f"Voice take {take_id} not found.")
    audio_root = (directory / "audio").resolve()
    resolved = (directory / take.relative_path).resolve()
    if not resolved.is_relative_to(audio_root) or not resolved.is_file():
        raise LookupError("Voice take audio file not found.")
    return resolved
