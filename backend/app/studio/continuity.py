"""Sequence continuity checks, factual overlay retention, and Antigravity continuity review."""
from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.studio.antigravity import AntigravityProvider
from app.studio.html_reel import ReelEdits, load_motion, read_edits, reel_cues
from app.studio.reel_accuracy import _quantities
from app.studio.reel_timeline import _atomic_file
from app.studio.shot_plan import ShotPlan, ShotSpec, load_shot_plan
from app.studio.vision import capture_keyframes


class ContinuityFinding(BaseModel):
    code: str
    severity: Literal["warning", "error", "info"]
    shot_ids: list[str] = Field(default_factory=list)
    message: str
    suggestion: str = ""


class ContinuityPairSummary(BaseModel):
    from_shot_id: str
    to_shot_id: str
    shared_subject_track: str = ""
    shared_asset_ids: list[str] = Field(default_factory=list)
    focus_delta: float
    cut_frame: int


class ContinuityReport(BaseModel):
    plan_revision: int
    edits_revision: int = 0
    passed: bool
    review_times: list[float] = Field(default_factory=list)
    pairs: list[ContinuityPairSummary] = Field(default_factory=list)
    findings: list[ContinuityFinding] = Field(default_factory=list)
    factual_status: Literal["verified", "pending", "none"] = "none"
    director_review: str = ""
    reviewed_at: float | None = None


class _DirectorFinding(BaseModel):
    code: str = "director_note"
    severity: Literal["warning", "error", "info"] = "info"
    shot_ids: list[str] = Field(default_factory=list)
    message: str
    suggestion: str = ""


class _DirectorContinuitySchema(BaseModel):
    summary: str
    findings: list[_DirectorFinding] = Field(default_factory=list)


def continuity_report_path(directory: Path) -> Path:
    return directory / "continuity-report.json"


def continuity_review_times(plan: ShotPlan) -> list[float]:
    times: set[float] = set()
    cursor = 0
    total = sum(shot.duration_frames for shot in plan.shots)
    for shot in plan.shots:
        end = cursor + shot.duration_frames
        mid = cursor + shot.duration_frames // 2
        times.add(round(cursor / plan.fps, 3))
        times.add(round(mid / plan.fps, 3))
        times.add(round(max(cursor, end - 1) / plan.fps, 3))
        if end < total:
            times.add(round(end / plan.fps, 3))
        cursor = end
    return sorted(times)


def _pair_findings(a: ShotSpec, b: ShotSpec, pair: ContinuityPairSummary) -> list[ContinuityFinding]:
    findings: list[ContinuityFinding] = []
    a_take = a.approved_take()
    b_take = b.approved_take()
    shared = bool(pair.shared_subject_track or pair.shared_asset_ids)
    if shared:
        if {a.continuity.direction, b.continuity.direction} == {"left_to_right", "right_to_left"}:
            findings.append(ContinuityFinding(
                code="direction_reversal",
                severity="warning",
                shot_ids=[a.shot_id, b.shot_id],
                message=f"Subject travel reverses from {a.continuity.direction} to {b.continuity.direction} across cut.",
                suggestion="Match screen direction or insert a neutral bridge shot.",
            ))
        if (a.continuity.direction == "match_cut" or b.continuity.direction == "match_cut") and pair.focus_delta > 0.28:
            findings.append(ContinuityFinding(
                code="match_cut_focus_gap",
                severity="warning",
                shot_ids=[a.shot_id, b.shot_id],
                message=f"Match-cut focus shifts by {pair.focus_delta:.2f} normalized units across the cut.",
                suggestion="Align the outgoing ending focus point closer to the incoming opening focus point.",
            ))
        if (
            a.continuity.eyeline
            and a.continuity.eyeline.startswith("look_")
            and a.continuity.eyeline == b.continuity.eyeline
        ):
            findings.append(ContinuityFinding(
                code="eyeline_gap",
                severity="warning",
                shot_ids=[a.shot_id, b.shot_id],
                message=f"Both shots share eyeline '{a.continuity.eyeline}' instead of complementary screen directions.",
                suggestion="Flip the incoming eyeline or widen into an establishing bridge frame.",
            ))
    if a.continuity.carry_palette and b.continuity.carry_palette:
        temp_a = a_take.look.temperature if a_take.look else 0.0
        temp_b = b_take.look.temperature if b_take.look else 0.0
        if abs(temp_a - temp_b) > 0.85:
            findings.append(ContinuityFinding(
                code="palette_temperature_jump",
                severity="warning",
                shot_ids=[a.shot_id, b.shot_id],
                message=f"Color temperature shifts sharply ({temp_a:+.2f} to {temp_b:+.2f}) while carry_palette is enabled.",
                suggestion="Apply a shared saved look preset or narrow the color temperature difference.",
            ))
    return findings


def _factual_findings(
    directory: Path,
    plan: ShotPlan,
    edits: ReelEdits,
) -> tuple[list[ContinuityFinding], Literal["verified", "pending", "none"]]:
    findings: list[ContinuityFinding] = []
    source_count = len(plan.sources)
    shots_by_id = {shot.shot_id: shot for shot in plan.shots}
    factual_status: Literal["verified", "pending", "none"] = (
        "verified" if plan.claim_verification == "verified" else "pending" if any(s.claims for s in plan.shots) else "none"
    )

    for shot in plan.shots:
        missing_refs = [ref for ref in shot.source_refs if ref < 0 or ref >= source_count] if source_count else []
        if missing_refs:
            factual_status = "pending"
            findings.append(ContinuityFinding(
                code="citation_drift",
                severity="error",
                shot_ids=[shot.shot_id],
                message=f"Shot '{shot.shot_id}' references missing citation index(es): {missing_refs}.",
                suggestion="Restore valid source citations from the project source bundle.",
            ))

    cues = reel_cues(directory, plan) if (directory / "audio" / "durations.json").is_file() or (directory / "audio" / "cues.json").is_file() else []
    shot_spans: list[tuple[float, float, ShotSpec]] = []
    time_cursor = 0.0
    for shot in plan.shots:
        end_time = time_cursor + shot.duration_frames / plan.fps
        shot_spans.append((time_cursor, end_time, shot))
        time_cursor = end_time

    def _shot_for_time(t: float) -> ShotSpec | None:
        for start_t, end_t, shot in shot_spans:
            if start_t - 1e-4 <= t < end_t + 1e-4:
                return shot
        return plan.shots[-1] if plan.shots else None

    cues_by_shot: dict[str, list[tuple[int, str, str]]] = {}
    for idx, cue in enumerate(cues):
        owner = shots_by_id.get(str(cue.get("scene_id", ""))) or _shot_for_time(float(cue.get("start", 0.0)))
        if owner is None:
            continue
        orig_text = str(cue.get("text", ""))
        edited_text = edits.design.caption_text.get(idx, orig_text)
        cues_by_shot.setdefault(owner.shot_id, []).append((idx, orig_text, edited_text))

    for shot_id, items in cues_by_shot.items():
        owner = shots_by_id[shot_id]
        if not owner.claims and not owner.source_refs:
            continue
        if not any(idx in edits.design.caption_text for idx, _, _ in items):
            continue
        orig_nums = _quantities(" ".join(orig for _, orig, _ in items))
        edited_nums = _quantities(" ".join(edited for _, _, edited in items))
        missing_nums = orig_nums - edited_nums
        if missing_nums:
            factual_status = "pending"
            findings.append(ContinuityFinding(
                code="factual_overlay_missing",
                severity="error",
                shot_ids=[owner.shot_id],
                message=f"Edited caption dropped verified quantity/metric(s) {sorted(missing_nums)} from '{owner.shot_id}'.",
                suggestion="Keep verified numbers and citation overlays intact across caption edits.",
            ))

    if (directory / "motion.txt").is_file():
        motion_html = load_motion(directory)
        for shot in plan.shots:
            for claim in shot.claims:
                if claim.placement == "graphic" and claim.text and claim.text not in motion_html:
                    factual_status = "pending"
                    findings.append(ContinuityFinding(
                        code="factual_overlay_missing",
                        severity="error",
                        shot_ids=[shot.shot_id],
                        message=f"Graphic overlay claim '{claim.text}' is absent from the compiled motion document.",
                        suggestion="Preserve verified graphic callout labels when compiling shot takes.",
                    ))
    return findings, factual_status


def evaluate_shot_continuity(
    directory: Path,
    plan: ShotPlan | None = None,
    edits: ReelEdits | None = None,
) -> ContinuityReport:
    active_plan = plan or load_shot_plan(directory)
    active_edits = edits or read_edits(directory)
    pairs: list[ContinuityPairSummary] = []
    findings: list[ContinuityFinding] = []
    cut_cursor = 0

    for a, b in zip(active_plan.shots, active_plan.shots[1:], strict=False):
        cut_cursor += a.duration_frames
        a_take = a.approved_take()
        b_take = b.approved_take()
        shared_track = a.continuity.subject_track if (a.continuity.subject_track and a.continuity.subject_track == b.continuity.subject_track) else ""
        shared_assets = sorted({r.asset_id for r in a_take.asset_refs} & {r.asset_id for r in b_take.asset_refs})
        focus_delta = round(
            math.hypot(
                b_take.treatment.opening.focus_x - a_take.treatment.ending.focus_x,
                b_take.treatment.opening.focus_y - a_take.treatment.ending.focus_y,
            ),
            4,
        )
        pair = ContinuityPairSummary(
            from_shot_id=a.shot_id,
            to_shot_id=b.shot_id,
            shared_subject_track=shared_track,
            shared_asset_ids=shared_assets,
            focus_delta=focus_delta,
            cut_frame=cut_cursor,
        )
        pairs.append(pair)
        findings.extend(_pair_findings(a, b, pair))

    factual_findings, factual_status = _factual_findings(directory, active_plan, active_edits)
    findings.extend(factual_findings)
    passed = not any(item.severity == "error" for item in findings)
    report = ContinuityReport(
        plan_revision=active_plan.plan_revision,
        edits_revision=active_edits.revision,
        passed=passed,
        review_times=continuity_review_times(active_plan),
        pairs=pairs,
        findings=findings,
        factual_status=factual_status,
    )

    saved_path = continuity_report_path(directory)
    if saved_path.is_file():
        saved = ContinuityReport.model_validate_json(saved_path.read_text(encoding="utf-8"))
        if saved.plan_revision == report.plan_revision and saved.edits_revision == report.edits_revision:
            extra = [f for f in saved.findings if f.code == "director_note"]
            report = report.model_copy(update={
                "findings": [*report.findings, *extra],
                "director_review": saved.director_review,
                "reviewed_at": saved.reviewed_at,
                "passed": report.passed and not any(f.severity == "error" for f in extra),
            })
    return report


async def _capture_continuity_sheet(directory: Path, html: str, review_times: list[float]) -> Path:
    return await capture_keyframes(html, directory, review_times)


async def _ask_antigravity_continuity(
    settings,
    sheet_path: Path,
    plan: ShotPlan,
    report: ContinuityReport,
) -> tuple[str, list[dict]]:
    provider = AntigravityProvider(settings)
    shots_brief = "\n".join(
        f"- {shot.shot_id} ({shot.purpose}, track={shot.continuity.subject_track or 'none'}, dir={shot.continuity.direction}): {shot.headline}"
        for shot in plan.shots
    )
    prompt = f"""
Inspect this sequence contact sheet showing opening, action, ending, and cut boundary frames across the reel.
Evaluate match cuts, shared subject continuity, eye lines, travel direction, palette consistency, and factual overlay preservation.
Shots:
{shots_brief}
Existing automated findings: {report.model_dump_json()}
Return JSON matching schema with a concise summary and any director findings (code='director_note').
"""
    raw = await provider.generate(
        prompt,
        pictures=(sheet_path,),
        stage="review",
        schema=_DirectorContinuitySchema.model_json_schema(),
    )
    parsed = _DirectorContinuitySchema.model_validate_json(raw)
    return parsed.summary, [item.model_dump() for item in parsed.findings]


async def review_continuity_with_antigravity(job, settings) -> ContinuityReport:
    plan = load_shot_plan(job.directory)
    edits = read_edits(job.directory)
    base = evaluate_shot_continuity(job.directory, plan, edits)
    html = load_motion(job.directory)
    sheet_path = await _capture_continuity_sheet(job.directory, html, base.review_times)
    summary, extra_raw = await _ask_antigravity_continuity(settings, sheet_path, plan, base)
    extra = [
        ContinuityFinding(
            code="director_note",
            severity=item.get("severity", "info") if item.get("severity") in {"warning", "error", "info"} else "info",
            shot_ids=list(item.get("shot_ids") or []),
            message=str(item.get("message") or summary),
            suggestion=str(item.get("suggestion") or ""),
        )
        for item in extra_raw
    ]
    merged_findings = [*[f for f in base.findings if f.code != "director_note"], *extra]
    final = base.model_copy(update={
        "findings": merged_findings,
        "director_review": summary,
        "reviewed_at": time.time(),
        "passed": not any(f.severity == "error" for f in merged_findings),
    })
    _atomic_file(continuity_report_path(job.directory), lambda p: p.write_text(final.model_dump_json(indent=2), encoding="utf-8"))
    return final
