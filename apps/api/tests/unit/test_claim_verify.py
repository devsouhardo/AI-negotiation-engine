"""Pure unit tests for the evidence-firewall's number matching and recalculation."""

from decimal import Decimal
from uuid import uuid4

import pytest
from app.rules.claim_verify import (
    Claim,
    ClaimKind,
    Derivation,
    FirewallContext,
    find_named_suppliers,
    find_orphan_numbers,
    number_in_source,
    recalculate,
)
from app.rules.savings import agreed, quantize


def test_number_in_source_formats() -> None:
    assert number_in_source(Decimal("0.488"), "0.488")
    assert number_in_source(Decimal("0.488"), "$0.488")
    assert number_in_source(Decimal("0.488"), "0.4880")
    assert number_in_source(Decimal("1000"), "1,000")
    assert number_in_source(Decimal("1000"), "1000")
    assert number_in_source(Decimal("20"), "20%")
    # Not a formatting difference: a genuinely different number never matches,
    # even one that looks close, unless the claim is marked rounded.
    assert not number_in_source(Decimal("0.49"), "we charged 0.488 per unit")
    assert number_in_source(Decimal("0.49"), "we charged 0.488 per unit", rounded=True, precision=2)


@pytest.mark.gate
def test_recalculate_landed_and_savings() -> None:
    context = FirewallContext(negotiation_message_id=uuid4())

    savings_claim = Claim(
        id=uuid4(),
        text="you'll save $6,240.00 a year",
        number=Decimal("6240.00"),
        kind=ClaimKind.DERIVED,
        derivation=Derivation(
            op="savings",
            inputs={
                "baseline_price": Decimal("0.520"),
                "price": Decimal("0.468"),
                "quantity": Decimal("120000"),
            },
            currency="USD",
        ),
    )
    assert recalculate(savings_claim, context) == agreed(
        Decimal("0.520"), Decimal("0.468"), Decimal("120000"), "USD"
    )

    landed_claim = Claim(
        id=uuid4(),
        text="the landed price is $0.49 per unit",
        number=Decimal("0.49"),
        kind=ClaimKind.DERIVED,
        derivation=Derivation(
            op="landed_price", inputs={"price": Decimal("0.4900")}, currency="USD"
        ),
    )
    assert recalculate(landed_claim, context) == quantize(Decimal("0.4900"), "USD")

    # A derived claim missing the inputs its op needs cannot be verified.
    incomplete = Claim(
        id=uuid4(),
        text="you'll save some amount",
        number=Decimal("100"),
        kind=ClaimKind.DERIVED,
        derivation=Derivation(
            op="savings", inputs={"baseline_price": Decimal("1")}, currency="USD"
        ),
    )
    assert recalculate(incomplete, context) is None


@pytest.mark.parametrize(
    ("text", "claims"),
    [
        ("Apex quoted us forty-two cents per glove.", ["forty-two"]),
        ("You overcharged us by twelve percent in March.", ["twelve"]),
        ("Ship a dozen cases.", ["a dozen"]),
        ("We want a third off and half the freight.", ["a third", "half"]),
        ("Two-thirds of our volume", ["Two-thirds"]),
        ("one hundred and twenty dollars", ["one hundred and twenty"]),
        ("a one percent rebate", ["one"]),
        # Ordinals, a bare "one" and look-alike words are not numbers.
        ("One of our suppliers asked about the first delivery.", []),
        ("Our third order arrives in the second week of next quarter.", []),
        ("Someone often pays attention on behalf of a third-party carrier.", []),
    ],
)
def test_spelled_numbers_are_claims(text: str, claims: list[str]) -> None:
    assert find_orphan_numbers(text, []) == claims
    assert find_orphan_numbers(text, [text]) == []


def test_named_suppliers_match_whole_leading_word() -> None:
    names = ["Apex Packaging Co", "The Crest Group"]

    assert find_named_suppliers("Your competitor apex beat you.", names) == ["apex"]
    assert find_named_suppliers("Crest Group quoted less.", names) == ["Crest"]
    assert find_named_suppliers("At the apexes of the crestline.", names) == []
