"""Bound factual planning to source passages and use speech timing when available."""
import math
import re
import wave
from typing import Literal

import numpy as np
from pydantic import BaseModel

from app.studio.renderer import caption_cues
from app.studio.schemas import SourceCitation


def evidence_passages(sources):
    passages = []
    for source in sources:
        raw = source.content or source.claim
        sections = re.split(r"(?<=\n)(?=\S)|(?<=[.!?])\s+", raw)
        start = 0
        for section in sections:
            position = raw.find(section, start)
            start = position + len(section)
            clean = " ".join(section.split())
            if clean:
                for offset in range(0, len(clean), 360):
                    locator = f"Passage at character {position + offset + 1}"
                    if source.locator:
                        locator = f"{source.locator}, {locator.lower()}"
                    passages.append(source.model_copy(update={"claim": clean[offset:offset + 360], "content": "",
                        "locator": locator}))
            if len(passages) >= 72:
                break
        if len(passages) >= 72:
            break
    return passages[:72]


_QUANTITY = re.compile(
    r"(?<![\w.])\d+(?:[.,]\d+)*(?:\s*(?:%|km/h|mph|kg|km|mm|cm|ms|watts?|meters?|seconds?|minutes?|hours?|"
    r"million|billion)\b|\s*%)?",
    re.IGNORECASE,
)


def _quantities(text):
    return {re.sub(r"[\s,]", "", value.lower()) for value in _QUANTITY.findall(text)}


_EDITORIAL_PREFIX = re.compile(r"^\s*(?:step|stage|part|phase)\s+[1-9]\d?\s*[:.–—-]\s+", re.I)


def claim_quantities(text, field):
    if field in {"title", "headline", "graphic"}:
        text = _EDITORIAL_PREFIX.sub("", text, count=1)
    return _quantities(text)


class EvidenceFinding(BaseModel):
    shot_id: str
    field: Literal["title", "headline", "narration", "graphic", "evidence"]
    value: str
    source_indices: list[int]
    reason: str


class EvidenceValidationError(ValueError):
    def __init__(self, findings):
        self.findings = findings
        super().__init__(". ".join(f"{item.shot_id} {item.field}: {item.reason}" for item in findings[:4]))


def check_support(shot, passages, creative_index, strict, *, shot_id="shot", labels=()):
    refs = shot.get("source_refs") or []
    kind = shot.get("claim_type", "factual")
    def finding(field, value, reason):
        return EvidenceFinding(shot_id=shot_id, field=field, value=value,
                               source_indices=[ref for ref in refs if type(ref) is int], reason=reason)

    if kind not in {"creative", "factual"}:
        raise ValueError("Label each shot factual or creative.")
    if any(type(ref) is not int or not 0 <= ref < creative_index for ref in refs):
        raise EvidenceValidationError([finding("evidence", "", "Use only source indexes supplied with the brief")])
    if kind == "factual" and not refs:
        raise EvidenceValidationError([finding("evidence", "", "Factual shots require a supporting passage")])
    evidence = " ".join(passages[ref].claim for ref in refs)
    supported = _quantities(evidence) if kind == "factual" else set()
    problems = []
    for field, value in [("headline", shot["headline"]), ("narration", shot["narration"]), *(("graphic", label) for label in labels)]:
        unsupported = claim_quantities(value, field) - supported
        if unsupported:
            problems.append(finding(field, value, f"Quantities lack support in the cited passages: {', '.join(sorted(unsupported))}"))
    if problems:
        raise EvidenceValidationError(problems)
    if kind == "creative":
        return refs or [creative_index]
    quotes = shot.get("evidence_quotes")
    if strict and (not isinstance(quotes, list) or not quotes or any(
        not isinstance(quote, str) or len(quote.strip()) < 8 or " ".join(quote.split()).casefold() not in evidence.casefold()
        for quote in quotes
    )):
        raise EvidenceValidationError([finding("evidence", "", "Factual shots in strict mode require a verbatim supporting quote of at least eight characters")])
    return refs


def _speech_envelope(path):
    with wave.open(str(path), "rb") as wav:
        size = wav.getframerate() // 100
        if size <= 0 or wav.getsampwidth() != 2:
            return []
        signal = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32)
        size *= wav.getnchannels()
    return np.sqrt(np.mean(signal[:len(signal) // size * size].reshape(-1, size) ** 2, axis=1))


def _refine_estimates(cues, envelope, origin, duration):
    if len(envelope) == 0 or not np.any(envelope):
        return [{**cue, "estimated": True} for cue in cues]
    levels = np.asarray(envelope)
    audible = np.flatnonzero(levels > max(150, np.percentile(levels, 95) * 0.08))
    if not len(audible):
        return [{**cue, "estimated": True} for cue in cues]
    left = min(duration, audible[0] / 100)
    right = min(duration, (audible[-1] + 1) / 100)
    if right <= left:
        return [{**cue, "estimated": True} for cue in cues]
    edges = [left]
    for cue in cues[:-1]:
        target = left + (right - left) * (cue["end"] - origin) / duration
        low = max(round((edges[-1] + 0.04) * 100), round((target - 0.12) * 100))
        high = min(round((right - 0.04) * 100), round((target + 0.12) * 100), len(levels) - 1)
        if low <= high:
            options = np.arange(low, high + 1)
            score = levels[options] / max(1, np.max(levels)) + np.abs(options / 100 - target) * 1.8
            target = int(options[np.argmin(score)]) / 100
        edges.append(target)
    edges.append(right)
    if any(end <= start for start, end in zip(edges, edges[1:])):
        return [{**cue, "estimated": True} for cue in cues]
    return [{**cue, "start": origin + edges[index], "end": origin + edges[index + 1], "estimated": True}
            for index, cue in enumerate(cues)]


def render_cues(board, durations, word_timings, audio_paths):
    result = []
    for index, scene in enumerate(board.scenes):
        if not scene.narration.strip():
            continue
        # Keep phrase grouping identical for measured and estimated caption timing.
        partial = board.model_copy(update={"scenes": [scene]})
        estimated = list(caption_cues(partial, [durations[index]]))
        words = scene.narration.split()
        timings = word_timings.get(index, [])
        if len(timings) != len(words) or not estimated or not timings[-1][1]:
            try:
                envelope = _speech_envelope(audio_paths[index])
            except (OSError, wave.Error):
                envelope = []
            if estimated:
                result.extend(_refine_estimates(estimated, envelope, scene.start, durations[index]))
            continue
        scale = min(1.0, durations[index] / timings[-1][1])
        used = 0
        for cue in estimated:
            size = len(cue["text"].split())
            start, end = timings[used][0], timings[used + size - 1][1]
            used += size
            result.append({**cue, "start": scene.start + start * scale,
                           "end": min(scene.end, scene.start + end * scale), "estimated": False})
    return result


def piper_word_timings(alignments, rate):
    elapsed = 0
    start = None
    ranges = []
    for item in alignments or []:
        if item.phoneme in {" ", "^", "$", ",", ";", ".", "!", "?", ":"}:
            if start is not None:
                ranges.append((start / rate, elapsed / rate))
                start = None
        elif start is None:
            start = elapsed
        elapsed += max(0, item.num_samples)
    if start is not None:
        ranges.append((start / rate, elapsed / rate))
    return [(start, end) for start, end in ranges if end > start and math.isfinite(end)]
