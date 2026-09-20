"""Pure unit tests for the drafted-ask post-checks."""

from app.ai.prompts.schemas import Claim
from app.rules.draft_checks import claims_reference_allowed_evidence, numbers_outside_claims


def test_number_outside_claims_detected() -> None:
    claim = Claim(
        text="our target is 0.455 per unit",
        evidence_id="E-target",
        number="0.455",
        kind="target",
    )
    outside = numbers_outside_claims(
        "Our target is 0.455 per unit, down from 0.61 last quarter.", [claim]
    )

    assert outside == ["0.61"]


def test_claim_with_disallowed_evidence_detected() -> None:
    allowed_claim = Claim(
        text="0.488 landed per unit", evidence_id="E-quote-1", number="0.488", kind="quoted"
    )
    disallowed_claim = Claim(
        text="0.52 was the baseline", evidence_id="E-baseline-9", number="0.52", kind="quoted"
    )

    result = claims_reference_allowed_evidence(
        [allowed_claim, disallowed_claim], {"E-quote-1", "E-target"}
    )

    assert result == [disallowed_claim]


__all__: list[str] = []
