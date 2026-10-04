"""Pure unit tests for the evidence-firewall's number matching and recalculation."""

from decimal import Decimal
from uuid import uuid4

import pytest
from app.rules.claim_verify import (
    Claim,
    ClaimKind,
    Derivation,
    FirewallContext,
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
