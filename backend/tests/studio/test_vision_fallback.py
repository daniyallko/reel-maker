import pytest

from app.studio.vision import CriterionScore, VisionAudit

CRITERIA = (
    "typography/contrast",
    "safe-zone compliance",
    "editorial craft",
    "visual momentum",
    "narrative alignment",
    "asset relevance",
)






def test_render_gate_rejects_low_or_missing_scores():
    import pytest
    from app.studio.vision import require_passing_audit

    with pytest.raises(RuntimeError, match="Visual audit did not pass"):
        require_passing_audit(VisionAudit(passed=False, issues=["overlap"], scores=[]))
    with pytest.raises(RuntimeError, match="Visual audit did not pass"):
        require_passing_audit(VisionAudit(passed=True, issues=[], scores=[]))


def test_render_gate_accepts_six_scores_of_eight_or_higher():
    from app.studio.vision import CriterionScore, require_passing_audit

    audit = VisionAudit(
        passed=True,
        issues=[],
        scores=[CriterionScore(criterion=name, score=8) for name in CRITERIA],
    )
    require_passing_audit(audit)


def scored_audit(score: int) -> VisionAudit:
    return VisionAudit(
        passed=score >= 8,
        issues=[],
        scores=[CriterionScore(criterion=name, score=score) for name in CRITERIA],
    )


@pytest.mark.parametrize("criterion", CRITERIA)
def test_every_criterion_uses_strict_and_draft_thresholds(criterion: str):
    from app.studio.vision import require_passing_audit

    seven = VisionAudit(
        passed=False,
        issues=[],
        scores=[CriterionScore(criterion=name, score=7 if name == criterion else 8) for name in CRITERIA],
    )
    with pytest.raises(RuntimeError, match="six-criterion 8/10"):
        require_passing_audit(seven, "strict")
    require_passing_audit(seven, "draft")

    six = VisionAudit(
        passed=False,
        issues=[],
        scores=[CriterionScore(criterion=name, score=6 if name == criterion else 8) for name in CRITERIA],
    )
    with pytest.raises(RuntimeError, match="six-criterion 7/10"):
        require_passing_audit(six, "draft")


def test_draft_accepts_seven_with_ui_metadata_label():
    from app.studio.vision import require_passing_audit, review_label_for

    audit = scored_audit(7)
    require_passing_audit(audit, "draft")
    assert review_label_for(audit, "draft") == "Unreviewed draft"
    assert review_label_for(scored_audit(8), "draft") is None


def test_unaudited_render_is_draft_only():
    import pytest
    from app.studio.vision import require_unaudited_allowed, review_label_for

    require_unaudited_allowed("draft")
    assert review_label_for(None, "draft") == "Unreviewed draft"
    with pytest.raises(RuntimeError, match="AI visual review is required"):
        require_unaudited_allowed("strict")


def test_failed_audit_falls_back_to_unreviewed_draft_only_after_final_attempt():
    from app.studio.vision import should_use_unaudited_fallback

    assert should_use_unaudited_fallback("draft", 1) is True
    assert should_use_unaudited_fallback("draft", 0) is False
    assert should_use_unaudited_fallback("strict", 1) is False
