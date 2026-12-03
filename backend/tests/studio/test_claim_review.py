import pytest

from app.studio.claim_review import ClaimReviewBatch, ClaimToReview, ClaimVerificationError, confirm_claims
from app.studio.schemas import SourceCitation


@pytest.mark.parametrize(("text", "passage", "status", "failure"), [
    ("The bicycle has a blue frame.", "The apple is red.", "supported", "recognizable subject"),
    ("The route spans 12 mph.", "The route spans 12 km.", "supported", "quantities"),
    ("The old route is shorter.", "The old route is longer.", "contradicted", "stronger evidence"),
    ("The tree is 70 years old.", "The tree is old.", "nonfactual", "stronger evidence"),
])
def test_strict_claims_fail_without_support(text, passage, status, failure):
    claim = ClaimToReview(id="shot-1:narration:0", text=text, placement="narration", source_indices=[0])
    source = SourceCitation(url="inline://notes", title="Notes", claim=passage)
    batch = ClaimReviewBatch.model_validate({"reviews": [
        {"id": claim.id, "status": status, "source_index": 0, "excerpt": passage, "reason": "Test verdict."},
    ]})
    with pytest.raises(ClaimVerificationError, match=failure):
        confirm_claims([claim], [source], batch)


def test_claim_retains_exact_evidence_and_rejects_a_passage_outside_its_scope():
    claim = ClaimToReview(id="shot-1:graphic:0", text="The route spans 12 km.", placement="graphic", source_indices=[1])
    source = SourceCitation(url="inline://notes", title="Notes", claim=claim.text, locator="Page 1")
    batch = ClaimReviewBatch.model_validate({"reviews": [
        {"id": claim.id, "status": "supported", "source_index": 1, "excerpt": claim.text, "reason": "Same route and distance."},
    ]})
    assert confirm_claims([claim], [source, source], batch)[0].evidence == source
    batch.reviews[0].source_index = 0
    with pytest.raises(ClaimVerificationError, match="missing its supporting passage"):
        confirm_claims([claim], [source, source], batch)
