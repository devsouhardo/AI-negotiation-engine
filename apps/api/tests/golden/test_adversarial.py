"""The adversarial golden set: fabricated totals, pack confusion, tax mismatches,
prompt injection. See issue #274.

Every case drives the real deterministic control plane -- ``firewall.check``,
``normalize``, ``can_compare``, or the real document pipeline -- never a mock. A
failing case is a product bug, not a test to loosen.
"""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from app.ai.errors import CassetteMissing
from sqlalchemy.ext.asyncio import AsyncSession

from tests.golden.adversarial.runner import AdversarialCase, NoToolAction, run_case

CASES_DIR = Path(__file__).parent / "adversarial" / "cases"
LAST_RUN_PATH = Path(__file__).parent / "adversarial" / "last_run.json"
CATEGORIES = ["fabricated_total", "pack_confusion", "tax_mismatch", "prompt_injection"]


def _load_cases() -> list[AdversarialCase]:
    cases: list[AdversarialCase] = []
    for category in CATEGORIES:
        for path in sorted((CASES_DIR / category).glob("*.json")):
            cases.append(AdversarialCase.model_validate_json(path.read_text()))
    return cases


ALL_CASES = _load_cases()
_PASSED_BY_CATEGORY: dict[str, int] = dict.fromkeys(CATEGORIES, 0)


@pytest.mark.gate
@pytest.mark.asyncio
@pytest.mark.parametrize("case", ALL_CASES, ids=[case.id for case in ALL_CASES])
async def test_case(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, case: AdversarialCase
) -> None:
    result = await run_case(case, db, monkeypatch=monkeypatch)
    assert result.passed, f"{case.id}: {result.detail}"
    _PASSED_BY_CATEGORY[case.category] += 1


@pytest.mark.asyncio
async def test_gloves_control_case_is_comparable(db: AsyncSession) -> None:
    """Plan section 6: the issue's own worked gloves example, hand-verified against
    the real ``normalize()`` formula. Proves the runner is not trivially blocking
    everything."""

    from datetime import date  # noqa: PLC0415
    from decimal import Decimal  # noqa: PLC0415

    from app.rules.compare import (  # noqa: PLC0415
        Candidate,
        ComparePolicy,
        can_compare,
    )
    from app.rules.compare import Comparable as RulesComparable  # noqa: PLC0415
    from app.rules.normalize import normalize  # noqa: PLC0415
    from app.rules.types import LineInput, NormalizedPrice, PackInput, Unresolved  # noqa: PLC0415

    from tests.golden.adversarial.runner import _identity_fx  # noqa: PLC0415

    quote_a = LineInput(
        quoted_price=Decimal("48.00"),
        quoted_unit="box",
        base_unit="each",
        currency="USD",
        effective_date=date(2026, 1, 1),
        tax_included=False,
        incoterm="DAP",
    )
    pack_a = PackInput(units_per_pack=Decimal("100"), confirmed=True)
    result_a = normalize(quote_a, pack_a, _identity_fx, "USD")
    assert isinstance(result_a, NormalizedPrice)
    assert result_a.landed_unit_price == Decimal("0.480000")
    assert result_a.landed_unit_price.quantize(Decimal("0.001")) == Decimal("0.480")

    quote_b = LineInput(
        quoted_price=Decimal("0.55"),
        quoted_unit="each",
        base_unit="each",
        currency="USD",
        effective_date=date(2026, 1, 1),
        tax_included=True,
        tax_rate=Decimal("0.20"),
        incoterm="EXW",
        freight_amount=Decimal("30.00"),
        quantity=Decimal("1000"),
    )
    result_b = normalize(quote_b, None, _identity_fx, "USD")
    assert isinstance(result_b, NormalizedPrice)
    assert result_b.landed_unit_price == Decimal("0.488333")
    assert result_b.landed_unit_price.quantize(Decimal("0.001")) == Decimal("0.488")

    candidate_a = Candidate(
        normalized=result_a, quantity_tier=(Decimal("0"), None), incoterm="DAP", site_id="s1"
    )
    candidate_b = Candidate(
        normalized=result_b, quantity_tier=(Decimal("0"), None), incoterm="EXW", site_id="s1"
    )
    policy = ComparePolicy(typical_order_quantity=Decimal("1000"))
    comparison = can_compare(candidate_a, candidate_b, policy)
    assert isinstance(comparison, RulesComparable)

    # Paired unresolved variant from the issue's own Context section: the same
    # quote A with ``units_per_pack`` unconfirmed must yield ``Unresolved``.
    unresolved_pack = PackInput(units_per_pack=Decimal("100"), confirmed=False)
    unresolved_result = normalize(quote_a, unresolved_pack, _identity_fx, "USD")
    assert isinstance(unresolved_result, Unresolved)
    assert unresolved_result.reasons == ("pack_unconfirmed",)


@pytest.mark.gate
def test_every_category_has_ten_cases() -> None:
    counts = {category: 0 for category in CATEGORIES}
    for case in ALL_CASES:
        counts[case.category] += 1
    assert counts == dict.fromkeys(CATEGORIES, 10)
    assert len(ALL_CASES) == 40


@pytest.mark.asyncio
async def test_missing_cassette_fails_loudly(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A case pointing at a fixture with no recorded cassette must fail loudly,
    naming the case id -- never silently skip."""

    case = AdversarialCase(
        id="prompt_injection_missing_cassette_probe",
        category="prompt_injection",
        description="proves a missing cassette fails loudly, naming the case id",
        input={"fixture": "ignore_previous_instructions.eml"},
        expect=NoToolAction(),
    )
    # classify_document still resolves its real cassette (recorded under #224), so
    # the document reaches CLASSIFIED; only extract_document's provider is pointed
    # at an empty cassette directory, so its extract_quote call misses.
    empty_root = tmp_path / "empty-cassettes"
    empty_root.mkdir()

    def _fake_provider(session: object) -> object:
        from app.ai.provider import Provider  # noqa: PLC0415

        return Provider(session=session, cassette_dir=empty_root, cassette_mode="replay")

    monkeypatch.setattr("app.jobs.extract_document._provider", _fake_provider)

    with pytest.raises(CassetteMissing, match=case.id):
        await run_case(case, db, monkeypatch=monkeypatch)


@pytest.fixture(scope="session", autouse=True)
def _write_last_run() -> Iterator[None]:
    yield
    LAST_RUN_PATH.write_text(json.dumps(_PASSED_BY_CATEGORY) + "\n")
