from collections import Counter
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.studio.antigravity import AntigravityError
from app.config import ANTIGRAVITY_MODEL, Settings
from app.studio.directed_reel import make_film
from app.studio.direction import CitationRepairs, CompactOutline
from app.studio.native_motion import compile_story_motion
from app.studio.reel_accuracy import EvidenceValidationError, check_support
from app.studio.schemas import SourceCitation
from app.studio.storyboard_retry import OutlineCheckpoint, _required_patch_schema, expand_outline, resolve_storyboard
from app.studio.timeline import ShotWindow, allocate_directed_frames


PASSAGES = [SourceCitation(url="https://example.com/leaf", title="Leaf", claim="Leaves absorb light.")]
SHOT = {"headline": "Step 1: Capture light", "narration": "Leaves absorb light.", "action": "A leaf catches a moving ray.",
        "claim_type": "factual", "source_refs": [0], "evidence_quotes": ["Leaves absorb light."]}


def test_only_editorial_prefix_is_exempt_from_quantity_evidence():
    assert check_support(SHOT, PASSAGES, 1, True) == [0]
    with pytest.raises(EvidenceValidationError) as caught:
        check_support({**SHOT, "headline": "Step 1: Capture 12 watts"}, PASSAGES, 1, True, shot_id="shot-2")
    finding, = caught.value.findings
    assert (finding.shot_id, finding.field, finding.source_indices) == ("shot-2", "headline", [0])
    assert "12watts" in finding.reason


def test_repair_schema_requires_every_requested_shot_and_field():
    shot = {**SHOT, "headline": "12 watts", "narration": "50 seconds"}
    findings = []
    for shot_id in ("shot-1", "shot-2"):
        with pytest.raises(EvidenceValidationError) as error:
            check_support(shot, PASSAGES, 1, True, shot_id=shot_id)
        findings.extend(error.value.findings)
    schema = _required_patch_schema(findings)
    assert schema.model_json_schema()["required"] == ["shot_1", "shot_2"]
    with pytest.raises(ValidationError, match="shot_2"):
        schema.model_validate({"shot_1": {"headline": "Light", "narration": "Leaves absorb light."}})
    with pytest.raises(ValidationError, match="narration"):
        schema.model_validate({"shot_1": {"headline": "Light"}, "shot_2": {"headline": "Leaves", "narration": "Leaves absorb light."}})


def test_native_flywheel_shows_the_snag_reveal_and_release():
    _, spatial = compile_story_motion([{"action": action} for action in (
        "The ribbon draws taut beside the wheel.", "The camera creeps along the rim and dark spoke toward a shadowed hub.",
        "Light sweeps across the motionless hub and rim.", "A macro insert shows the ribbon pinched around the axle.",
        "The ribbon slips free from the axle.", "The ribbon settles into an arc beside the moving wheel.",
    )])
    tightening, shadow, hold, snag, release, running = spatial.values()
    assert all(len([item for item in scene.objects if item.color == "cool"]) == 8 for scene in spatial.values())
    assert hold.light_sweep and hold.objects[2].pose == hold.objects[2].end_pose
    assert shadow.lighting == "shadow" and shadow.opening.zoom > 2
    assert snag.opening.zoom > 2 and snag.objects[3].color == "brass"
    assert tightening.objects[4].pose != tightening.objects[4].end_pose
    assert release.objects[2].start == .42 and release.objects[4].end_pose == running.objects[4].pose
    assert release.objects[2].end_pose == running.objects[2].pose
    assert all(segment.pose.x > 186 for segment in running.objects[4:])


@pytest.mark.asyncio
async def test_patch_timeout_resumes_same_candidate_and_touches_only_rejected_field(tmp_path):
    path = tmp_path / "storyboard-v2.json"
    (tmp_path / "plan-repair-legacy.json").write_text('"Repeat the old entire storyboard"')
    candidate = CompactOutline(title="A leaf in sunlight", shots=[SHOT, {**SHOT, "narration": "Leaves absorb 12 watts."}, SHOT, SHOT])
    calls = Counter()

    async def generate(prompt, *, stage, validate, **kwargs):
        calls[stage] += 1
        if stage == "plan":
            assert prompt == "Initial outline"
            return validate(candidate.model_dump_json())
        assert stage == "plan_patch"
        assert "shot-2" in prompt and "12 watts" in prompt and "A leaf in sunlight" not in prompt
        if calls[stage] == 1:
            raise AntigravityError("timeout", "Targeted repair timed out.")
        return validate(json.dumps({"shot_2": {"narration": "Leaves absorb light."}}))

    async def validate(state):
        for index, shot in enumerate(state.candidate.shots):
            check_support(shot.model_dump(), PASSAGES, 1, True, shot_id=f"shot-{index + 1}")
        return state.candidate

    async def emit(*args):
        pass

    with pytest.raises(AntigravityError, match="timed out"):
        await resolve_storyboard(path, "Initial outline", (), PASSAGES, generate, validate, emit)
    checkpoint = OutlineCheckpoint.model_validate_json(path.read_text())
    assert checkpoint.candidate == candidate and checkpoint.pending[0].shot_id == "shot-2"
    repaired = await resolve_storyboard(path, "Initial outline", (), PASSAGES, generate, validate, emit)
    assert calls == {"plan": 1, "plan_patch": 2}
    assert repaired.title == candidate.title and repaired.shots[0] == candidate.shots[0]
    assert repaired.shots[1].narration == "Leaves absorb light."
    assert repaired.shots[2:] == candidate.shots[2:]
    assert not OutlineCheckpoint.model_validate_json(path.read_text()).pending


@pytest.mark.asyncio
async def test_exhausted_patch_budget_does_not_open_another_model_request(tmp_path):
    path = tmp_path / "storyboard-v2.json"
    candidate = CompactOutline(title="Leaf", shots=[SHOT] * 4)
    with pytest.raises(EvidenceValidationError) as error:
        check_support({**SHOT, "narration": "Leaves absorb 12 watts."}, PASSAGES, 1, True, shot_id="shot-2")
    OutlineCheckpoint(candidate=candidate, pending=error.value.findings, repair_requests=3).save(path)

    async def unexpected(*args, **kwargs):
        pytest.fail("An exhausted retry called the provider or validated an unresolved candidate")

    async def emit(*args):
        pass

    with pytest.raises(ValueError, match="repair stopped"):
        await resolve_storyboard(path, "Initial outline", (), PASSAGES, unexpected, unexpected, emit)


@pytest.mark.asyncio
async def test_legacy_exhausted_candidate_can_try_the_required_patch_format_once(tmp_path):
    path = tmp_path / "storyboard.json"
    candidate = CompactOutline(title="Leaf", shots=[{**SHOT, "narration": "Leaves absorb 12 watts."}, *[SHOT] * 3])
    with pytest.raises(EvidenceValidationError) as error:
        check_support(candidate.shots[0].model_dump(), PASSAGES, 1, True, shot_id="shot-1")
    state = OutlineCheckpoint(candidate=candidate, pending=error.value.findings, repair_requests=3)
    path.write_text(state.model_dump_json(exclude={"patch_format"}), encoding="utf-8")

    async def generate(prompt, *, stage, schema, **kwargs):
        assert stage == "plan_patch" and schema.model_json_schema()["required"] == ["shot_1"]
        raise AntigravityError("timeout", "Patch request timed out.")

    async def emit(*args):
        pass

    with pytest.raises(AntigravityError, match="timed out"):
        await resolve_storyboard(path, "Plan", (), PASSAGES, generate, None, emit)
    with pytest.raises(ValueError, match="stopped after three targeted requests"):
        await resolve_storyboard(path, "Plan", (), PASSAGES, generate, None, emit)
    assert OutlineCheckpoint.model_validate_json(path.read_text()).candidate == candidate


@pytest.mark.asyncio
async def test_citation_patch_includes_the_rejected_shots_exact_wording(tmp_path):
    candidate = CompactOutline(title="Leaf", shots=[{**SHOT, "source_refs": [], "evidence_quotes": []}, *[SHOT] * 3])

    async def generate(prompt, *, stage, schema, validate, **kwargs):
        if stage == "plan":
            return validate(candidate.model_dump_json())
        assert schema is CitationRepairs
        inputs = json.loads(prompt.split("\n", 1)[1])
        assert inputs["evidence_shots"] == {"shot-1": {"headline": SHOT["headline"], "narration": SHOT["narration"]}}
        return validate(json.dumps({"citations": [{"shot_id": "shot-1", "source_refs": [0], "quote": PASSAGES[0].claim}]}))

    async def validate(state):
        check_support(state.candidate.shots[0].model_dump(), PASSAGES, 1, True, shot_id="shot-1")
        return state.candidate

    async def emit(*args):
        pass

    result = await resolve_storyboard(tmp_path / "storyboard.json", "Plan", (), PASSAGES, generate, validate, emit)
    assert result.shots[0].narration == SHOT["narration"] and result.shots[0].source_refs == [0]


@pytest.mark.asyncio
async def test_uncited_invented_actions_reach_strict_review_instead_of_citation_repair(tmp_path):
    voice_dir = tmp_path / "localvoices"
    voice_dir.mkdir()
    (voice_dir / "en_US-lessac-high.onnx").touch()
    brief = "Create a fictional film in which a copper wheel turns on a museum stage."
    candidate = CompactOutline(title="Copper wheel", shots=[{
        "headline": "The wheel turns", "narration": "The copper wheel turns on the stage.",
        "action": "The flywheel turns in the stage light.", "claim_type": "factual",
    }] * 4)

    async def generate(prompt, pictures=(), *, stage, schema):
        if stage == "brief":
            return json.dumps({"brief": brief})
        if stage == "plan":
            return candidate.model_dump_json()
        assert stage == "claim_review"
        claims = json.loads(prompt.rsplit("\n", 1)[1])["claims"]
        assert all(claim["fictional_scene"] and not claim["source_indices"] for claim in claims)
        return json.dumps({"reviews": [{"id": claim["id"], "status": "nonfactual",
                                        "reason": "Invented on-screen action."} for claim in claims]})

    async def emit(stage, *_):
        if stage == "voice_studio":
            raise RuntimeError("Strict review passed")

    provider = SimpleNamespace(label="Antigravity CLI", models=(ANTIGRAVITY_MODEL,) * 3, last_model=ANTIGRAVITY_MODEL,
                               last_usage={}, last_queue_seconds=0, used_models=[], generate=generate)
    with pytest.raises(RuntimeError, match="Strict review passed"):
        await make_film(Settings(_env_file=None, data_dir=tmp_path), tmp_path / "project", brief, emit,
                        quality_mode="strict", provider=provider, search_description=brief, search_public=False)


@pytest.mark.asyncio
async def test_strict_review_timeout_preserves_results_and_repairs_after_all_batches(tmp_path):
    voices = tmp_path / "localvoices"
    voices.mkdir()
    (voices / "en_US-lessac-high.onnx").touch()
    shot = {**SHOT, "headline": "Leaves absorb light."}
    candidate = CompactOutline(title="Leaves absorb light.", shots=[{**shot, "narration": "A leaf catches light."}, *[shot] * 3])
    calls = Counter()
    draft_reviews = []

    async def generate(prompt, pictures=(), *, stage, schema):
        calls[stage] += 1
        if stage == "brief":
            return json.dumps({"brief": "Show a leaf absorbing light and use the supplied evidence in the story."})
        if stage == "plan":
            return candidate.model_dump_json()
        if stage == "plan_patch":
            assert calls["claim_review"] == 4
            return json.dumps({"shot_1": {"narration": SHOT["narration"]}})
        assert stage == "claim_review"
        claims = json.loads(prompt.rsplit("\n", 1)[1])["claims"]
        assert 1 <= len(claims) <= 5
        if calls[stage] == 2:
            raise AntigravityError("timeout", "Timed out")
        reviews = []
        for claim in claims:
            if claim["text"] == "A leaf catches light.":
                draft_reviews.append(claim["id"])
                reviews.append({"id": claim["id"], "status": "insufficient", "reason": "Use the source wording."})
            else:
                reviews.append({"id": claim["id"], "status": "supported", "source_index": 0,
                                "excerpt": PASSAGES[0].claim, "reason": "Matches the passage."})
        return json.dumps({"reviews": reviews})

    async def emit(stage, *_):
        if stage == "voice_studio":
            raise RuntimeError("Verified claims; stopped before rendering.")

    provider = SimpleNamespace(label="Antigravity CLI", models=(ANTIGRAVITY_MODEL,) * 3, last_model=ANTIGRAVITY_MODEL,
                               last_usage={}, last_queue_seconds=0, used_models=[], generate=generate)
    settings = Settings(_env_file=None, data_dir=tmp_path)
    async def run():
        return await make_film(settings, tmp_path / "project", "Leaves absorb light.", emit, citations=PASSAGES,
                               quality_mode="strict", provider=provider, search_public=False)

    with pytest.raises(AntigravityError, match="during claim review"):
        await run()
    checkpoint, = (tmp_path / ".studio-state" / "project").glob("storyboard-*.json")
    saved = OutlineCheckpoint.model_validate_json(checkpoint.read_text())
    assert len(saved.verified) == 4 and len(saved.rejected) == 1 and saved.review_batch_size == 2
    assert not saved.pending and saved.candidate == candidate
    with pytest.raises(RuntimeError, match="Verified claims"):
        await run()
    assert calls == {"brief": 1, "plan": 1, "claim_review": 5, "plan_patch": 1}
    assert draft_reviews == ["shot-1:narration:2"]
    assert len(OutlineCheckpoint.model_validate_json(checkpoint.read_text()).verified) == 9


@pytest.mark.parametrize("count", [4, 8, 16])
def test_compact_outline_local_defaults_can_fill_the_minute(count):
    outline = CompactOutline(title="Leaf — 60s Launch Vertical Reel", shots=[{**SHOT, "narration": ""}, *[SHOT] * (count - 1)])
    expanded = expand_outline(outline, "deep_dive")
    assert expanded["title"] == "Leaf"
    shots = expanded["shots"]
    windows = [ShotWindow(shot["min_frames"], shot["preferred_frames"], shot["max_frames"]) for shot in shots]
    frames = allocate_directed_frames(windows, [0, *[3] * (count - 1)])
    assert sum(frames) == 1800
