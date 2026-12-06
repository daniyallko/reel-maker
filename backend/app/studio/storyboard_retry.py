"""Persist a directed storyboard candidate and resume only the unfinished repair."""

import json
import math
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, create_model

from app.studio.direction import CitationRepairs, CompactOutline, ShotEvidencePatch, StoryboardPatch
from app.studio.reel_accuracy import EvidenceFinding, EvidenceValidationError
from app.studio.reel_timeline import _atomic_file
from app.studio.schemas import SourceCitation, VerifiedClaim
from app.studio.timebase import DIRECTED_TARGET_FRAMES

MAX_REPAIR_REQUESTS = 3


class OutlineCheckpoint(BaseModel):
    candidate: CompactOutline
    pending: list[EvidenceFinding] = Field(default_factory=list)
    verified: dict[str, VerifiedClaim] = Field(default_factory=dict)
    rejected: dict[str, EvidenceFinding] = Field(default_factory=dict)
    repair_requests: int = 0
    patch_format: int = 2
    review_batch_size: int = Field(default=5, ge=1, le=5)
    review_policy: str = "evidence-v1"

    def save(self, path: Path):
        _atomic_file(path, lambda file: file.write_text(self.model_dump_json(), encoding="utf-8"))


def select_passages(passages: list[SourceCitation], topic: str) -> list[SourceCitation]:
    """Choose a small source bundle and retain its original evidence order."""
    noise = {"with", "from", "this", "that", "show", "reel", "film", "create", "about", "into", "explain", "what"}
    topic_words = set(re.findall(r"[a-z]{4,}", topic.casefold())) - noise
    ranks = sorted(range(len(passages)), key=lambda i: (
        -len(set(re.findall(r"[a-z]{4,}", passages[i].claim.casefold())) & topic_words), i,
    ))
    chosen = []
    chars = 0
    for i in ranks:
        size = len(passages[i].claim)
        if chars + size > 2800:
            continue
        chosen.append(i)
        chars += size
        if len(chosen) == 16:
            break
    return [passages[i] for i in sorted(chosen)]


def expand_outline(candidate: CompactOutline, style: str) -> dict:
    """Apply renderer defaults without asking the model to author timing or score arrays."""
    shots = []
    average = max(1, DIRECTED_TARGET_FRAMES // len(candidate.shots))
    maximum = min(450, max(240, average + 90))
    tempo, instrument = {"deep_dive": (88, "mallet"), "founder": (98, "pluck"),
                         "tech_launch": (118, "synth"), "roast": (124, "bass")}.get(style, (110, "pluck"))
    energy = {"neutral": .5, "curious": .56, "measured": .38, "building": .7, "reflective": .32}
    for index, shot in enumerate(candidate.shots):
        short = not shot.narration.strip() and not shot.proof
        weight = .55 if short else 1.22 if shot.proof else .8 if index == 0 else 1
        shots.append({**shot.model_dump(), "beat_id": shot.beat_id or f"beat-{index + 1}",
                      "min_frames": 15 if short else 45,
                      "preferred_frames": min(maximum, math.ceil(average * weight)), "max_frames": maximum,
                      "proof_hold_frames": 24 if shot.proof else 0,
                      "silent_reason": "Visual demonstration" if not shot.narration.strip() else "",
                      "delivery": shot.tone, "transition": "cut", "transition_frames": 0, "events": []})
    title = re.sub(r"\s*[—–|:]\s*60\s*(?:s|seconds?)\s+(?:[a-z-]+\s+){0,3}(?:reel|video)\s*$",
                   "", candidate.title, flags=re.I).strip() or candidate.title
    return {"title": title, "art_direction": {"palette": {"accent": candidate.accent}},
            "beats": [{"id": beat} for beat in dict.fromkeys(shot["beat_id"] for shot in shots)], "shots": shots,
            "score": {"tempo": tempo, "instrument": instrument,
                      "energy": [energy[shot.tone] for shot in candidate.shots]}}


def _patch_candidate(candidate, patch, findings):
    by_shot = {f"shot-{index + 1}": set() for index in range(len(candidate.shots))}
    for finding in findings:
        if finding.shot_id in by_shot:
            by_shot[finding.shot_id].add(finding.field)
    title_needed = any(finding.field == "title" for finding in findings)
    if title_needed != (patch.title is not None):
        raise ValueError("The storyboard patch returned an unexpected or missing title.")
    data = candidate.model_dump()
    if patch.title is not None:
        data["title"] = patch.title
    seen = set()
    for shot in patch.shots:
        permitted = by_shot.get(shot.shot_id, set()) - {"title"}
        if not permitted or shot.shot_id in seen:
            raise ValueError("The storyboard patch targeted an unexpected or duplicate shot.")
        seen.add(shot.shot_id)
        updates = shot.model_dump(exclude={"shot_id"}, exclude_none=True)
        fields = updates.keys() - {"source_refs", "evidence_quotes"}
        if fields != permitted & {"headline", "narration"}:
            raise ValueError("The storyboard patch must address only the rejected text fields.")
        evidence_fields = {"source_refs", "evidence_quotes"}
        if ("evidence" in permitted or evidence_fields & updates.keys()) and not evidence_fields <= updates.keys():
            raise ValueError("The storyboard patch must include the repaired citations and excerpts.")
        data["shots"][int(shot.shot_id[5:]) - 1].update(updates)
    if seen != {shot_id for shot_id, fields in by_shot.items() if fields - {"title"}}:
        raise ValueError("The storyboard patch omitted a rejected shot.")
    result = CompactOutline.model_validate(data)
    if result == candidate:
        raise ValueError("The storyboard patch did not change the rejected material.")
    return result


def _required_patch_schema(findings):
    shot_fields = {}
    required = {}
    for finding in findings:
        if finding.field == "title":
            required["title"] = (str, Field(min_length=1, max_length=120))
        else:
            shot_fields.setdefault(finding.shot_id.replace("-", "_"), set()).add(finding.field)
    for shot_id, fields in shot_fields.items():
        replacements = {}
        if "headline" in fields:
            replacements["headline"] = (str, Field(min_length=1, max_length=42))
        if "narration" in fields:
            replacements["narration"] = (str, Field(min_length=1, max_length=180))
        if "evidence" in fields:
            replacements["source_refs"] = (list[int], Field(min_length=1, max_length=3))
            replacements["evidence_quotes"] = (list[str], Field(min_length=1, max_length=2))
        else:
            replacements["source_refs"] = (list[int] | None, Field(default=None, min_length=1, max_length=3))
            replacements["evidence_quotes"] = (list[str] | None, Field(default=None, min_length=1, max_length=2))
        required[shot_id] = (create_model(f"Repair_{shot_id}", __config__=ConfigDict(extra="forbid"),
                                          **replacements), ...)
    return create_model("RequiredStoryboardPatch", __config__=ConfigDict(extra="forbid"), **required)


async def resolve_storyboard(path, prompt, pictures, passages, generate, validate, emit, *, review_policy="evidence-v1"):
    if path.is_file():
        state = OutlineCheckpoint.model_validate_json(path.read_text(encoding="utf-8"))
        if "patch_format" not in state.model_fields_set:
            # Existing candidates can try the stricter response format once even after the old format exhausted its budget.
            state.repair_requests = min(state.repair_requests, MAX_REPAIR_REQUESTS - 1)
            state.save(path)
        if state.review_policy != review_policy:
            state.review_policy = review_policy
            state.verified.clear()
            state.rejected.clear()
            state.pending.clear()
            state.save(path)
        await emit("scriptwriter", "Resuming from the saved storyboard candidate.", 22)
    else:
        try:
            candidate = await generate(prompt, pictures=pictures, stage="plan", schema=CompactOutline,
                                       validate=CompactOutline.model_validate_json)
        except ValueError:
            candidate = await generate(prompt + "\nReturn a complete storyboard matching the schema.", pictures=pictures,
                                       stage="plan_structure_repair", schema=CompactOutline,
                                       validate=CompactOutline.model_validate_json)
        state = OutlineCheckpoint(candidate=candidate, review_policy=review_policy)
        state.save(path)

    while True:
        if state.pending:
            if state.repair_requests >= MAX_REPAIR_REQUESTS:
                raise ValueError("Storyboard repair stopped after three targeted requests. Review the rejected fields in the Build log.")
            if any(finding.field == "graphic" for finding in state.pending):
                raise EvidenceValidationError(state.pending)
            state.repair_requests += 1
            state.save(path)
            await emit("scriptwriter", f"Repairing {len(state.pending)} rejected storyboard field(s).", 24)
            # Passage order and IDs are stable for the lifetime of this candidate.
            evidence = {i: source.claim for i, source in enumerate(passages)}
            evidence_shots = {item.shot_id for item in state.pending if item.field == "evidence"}
            context = {f"shot-{index + 1}": {"headline": shot.headline, "narration": shot.narration}
                       for index, shot in enumerate(state.candidate.shots) if f"shot-{index + 1}" in evidence_shots}
            citation_only = all(item.field == "evidence" for item in state.pending)
            schema = CitationRepairs if citation_only else _required_patch_schema(state.pending)

            def apply_patch(raw):
                response = schema.model_validate_json(raw)
                if citation_only:
                    patch = StoryboardPatch(shots=[ShotEvidencePatch(shot_id=item.shot_id, source_refs=item.source_refs,
                                                                    evidence_quotes=[item.quote]) for item in response.citations])
                else:
                    data = response.model_dump()
                    title = data.pop("title", None)
                    patch = StoryboardPatch(title=title, shots=[ShotEvidencePatch(shot_id=key.replace("_", "-"), **value)
                                                              for key, value in data.items()])
                return _patch_candidate(state.candidate, patch, state.pending)

            instructions = (
                "For each supplied shot, return its shot_id, up to three supporting source_refs, and one exact quote from them. "
                "Return an object with a citations array. Preserve the shots and narration."
                if citation_only else
                "Return an object with all the fields required by the response schema. The key shot_1 patches shot-1, and so on. "
                "Each key contains the replacement fields for that shot. Use the supplied evidence to preserve supported meaning. "
                "Keep existing citations when possible. To change them, send both source_refs and evidence_quotes. "
                "Use only supplied passage IDs and quote them verbatim. Output only the patch."
            )
            try:
                state.candidate = await generate(
                    instructions + "\n"
                    + json.dumps({"findings": [item.model_dump() for item in state.pending], "evidence_shots": context,
                                  "passages": evidence}, ensure_ascii=False),
                    stage="plan_patch", schema=schema, cache=False,
                    validate=apply_patch,
                )
            except ValueError as error:
                raise ValueError(f"Storyboard patch was rejected. Resume to retry the saved patch. {error}") from error
            state.pending = []
            state.save(path)
        try:
            result = await validate(state)
        except EvidenceValidationError as error:
            if not error.findings:
                raise
            state.pending = list(error.findings)
            state.save(path)
            for item in state.pending[:8]:
                refs = ", ".join(map(str, item.source_indices)) or "none"
                await emit("fact_checker", f"{item.shot_id} {item.field} rejected (passages {refs}). {item.reason}", 25)
        else:
            state.save(path)
            return result
