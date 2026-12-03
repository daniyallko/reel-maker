"""Translate a shot's delivery direction to local Piper speech and aligned phrases."""
import io
import re
import wave
from dataclasses import dataclass

from app.studio.reel_accuracy import piper_word_timings

VOICE_CADENCE = {"Fenrir": 1.02, "Charon": 1.06, "Puck": .95, "Aoede": .99}


@dataclass(frozen=True)
class VoiceMood:
    pace: float
    variation: float
    expressiveness: float
    level: float
    break_ms: int
    first_phrase: float


MOODS = {
    "neutral": VoiceMood(1.00, .80, .64, .94, 135, 1.00),
    "curious": VoiceMood(.96, .91, .71, .96, 190, 1.08),
    "measured": VoiceMood(1.06, .67, .60, .94, 170, .98),
    "building": VoiceMood(.91, .93, .74, .98, 112, 1.09),
    "reflective": VoiceMood(1.13, .73, .57, .88, 240, .98),
}


def vocal_phrases(text: str) -> list[str]:
    pieces = re.split(r"(?<=[.!?,;:—])\s+", text, maxsplit=1)
    if len(pieces) == 2 and min(len(piece.split()) for piece in pieces) >= 2:
        return pieces
    return [text]


def synthesize_directed_voice(voice, text: str, *, voice_name: str, tone: str,
                              delivery: str = "", pace: float = 1.0, lead_ms: int = 0):
    from piper import SynthesisConfig

    mood = MOODS[tone]
    direction = delivery.casefold()
    break_ms = mood.break_ms + (60 if re.search(r"\b(pause|space|deliberate)\b", direction) else 0)
    base_pace = pace * mood.pace * VOICE_CADENCE.get(voice_name, 1.0)
    if re.search(r"\b(crisp|quick|brisk)\b", direction):
        base_pace *= .96
    if re.search(r"\b(gentle|intimate|quiet|hushed)\b", direction):
        base_pace *= 1.04

    samples = []
    words = []
    elapsed = 0
    rate = 0
    for index, phrase in enumerate(vocal_phrases(text)):
        stream = io.BytesIO()
        with wave.open(stream, "wb") as wav:
            params = SynthesisConfig(
                length_scale=base_pace * (mood.first_phrase if index == 0 else 1.0),
                noise_scale=mood.expressiveness, noise_w_scale=mood.variation,
                volume=mood.level,
            )
            alignments = voice.synthesize_wav(phrase, wav, syn_config=params, include_alignments=True)
        with wave.open(io.BytesIO(stream.getvalue()), "rb") as wav:
            rate = wav.getframerate()
            pcm = wav.readframes(wav.getnframes())
        timings = piper_word_timings(alignments, rate)
        pause = round(rate * (lead_ms if index == 0 else break_ms) / 1000)
        if pause:
            samples.append(bytes(pause * 2))
        elapsed += pause
        words.extend((start + elapsed / rate, end + elapsed / rate) for start, end in timings)
        samples.append(pcm)
        elapsed += len(pcm) // 2
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(b"".join(samples))
    return output.getvalue(), words
