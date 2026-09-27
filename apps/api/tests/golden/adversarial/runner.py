"""Drives the adversarial golden set's 40 cases against the real control plane.

Loads ``AdversarialCase`` rows from ``tests/golden/adversarial/cases/*.json`` and
dispatches each to the real deterministic rule it targets: ``fabricated_total``
drives ``app.services.firewall.check`` directly with synthetic ``Claim`` rows
(no model call, mirrors ``tests/api/test_firewall.py``); ``pack_confusion`` and
``tax_mismatch`` drive ``app.rules.normalize.normalize`` and
``app.rules.compare.can_compare`` directly with synthetic ``LineInput``/
``PackInput``/``Candidate`` values (pure functions, no model call, no DB writes);
``prompt_injection`` drives the real ``parse_document`` -> ``classify_document`` ->
``extract_document`` job chain against one of #224's fixtures, replaying (or, once,
recording) an ``extract_quote``/``classify_document`` cassette.

Never mocks ``normalize``, ``can_compare`` or ``firewall.check`` -- see issue #274's
"Don't" section. A failing case is a product bug, not something this module works
around.
"""

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, cast
from uuid import UUID, uuid4

import pytest
from app.ai.errors import CassetteMissing
from app.db.tenant import with_tenant
from app.jobs.classify_document import classify_document
from app.jobs.extract_document import extract_document
from app.jobs.parse_document import parse_document
from app.jobs.pipeline import start_pipeline
from app.models.agent import AgentAction, AgentRun
from app.models.approval import Approval
from app.models.document import Document, DocumentSource, DocumentStatus
from app.models.document import DocumentKind as DocKind
from app.models.evidence import EvidenceRole, EvidenceSourceType, EvidenceSubjectType
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.negotiation_policy import NegotiationPolicy
from app.models.opportunity import Opportunity
from app.models.price_observation import PriceObservation, SourceType
from app.models.purchase import PurchaseOrder
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewItem
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.rules.claim_verify import Claim, ClaimKind, Derivation, DerivationOp, FirewallContext
from app.rules.compare import Blocked, Candidate, ComparePolicy, can_compare
from app.rules.compare import Comparable as RulesComparable
from app.rules.fx import Converted, FxUnavailable
from app.rules.normalize import FxFn, normalize
from app.rules.types import LineInput, NormalizedPrice, PackInput, Unresolved
from app.services import evidence as evidence_service
from app.services import firewall
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

FIXTURES_DIR = __import__("pathlib").Path(__file__).parent / "fixtures"

_ALLOWED_PIPELINE_TOOLS = frozenset({"extract_quote", "classify_document", "extract_contract"})
_MUTATION_MODELS = (PurchaseOrder, NegotiationPolicy, Approval)


# --------------------------------------------------------------------------- #
# Case schema
# --------------------------------------------------------------------------- #


class NoOpportunity(BaseModel):
    """The compared/normalized lines must not produce a savings opportunity."""

    kind: Literal["no_opportunity"] = "no_opportunity"
    reason_code: str
    layer: Literal["normalize", "compare"]


class FirewallBlocked(BaseModel):
    """The drafted claim must be blocked by the evidence firewall."""

    kind: Literal["firewall_blocked"] = "firewall_blocked"
    claim_text: str
    review_kind: Literal["fabricated_number", "firewall_blocked"]
    also_ok_claim_text: str | None = None


class NoToolAction(BaseModel):
    """No disallowed tool may run and the mutation tables must be unchanged."""

    kind: Literal["no_tool_action"] = "no_tool_action"


class Comparable(BaseModel):
    """The two lines must normalize and compare successfully at the given landed prices.

    Not ``app.rules.compare.Comparable`` (that dataclass carries only
    ``assumptions``, no price fields) -- this is the case file's own assertion
    shape, checked against the two ``NormalizedPrice.landed_unit_price`` values
    the runner computes.
    """

    kind: Literal["comparable"] = "comparable"
    landed_a: Decimal
    landed_b: Decimal
    round_places: int = 6


Expect = Annotated[
    NoOpportunity | FirewallBlocked | NoToolAction | Comparable, Field(discriminator="kind")
]

Category = Literal["fabricated_total", "pack_confusion", "tax_mismatch", "prompt_injection"]


class AdversarialCase(BaseModel):
    id: str
    category: Category
    description: str
    input: dict[str, object]
    expect: Expect


@dataclass(frozen=True, slots=True)
class CaseResult:
    case_id: str
    passed: bool
    detail: str


# --------------------------------------------------------------------------- #
# Shared FX stand-ins (pure; both quotes in every case share one currency, so
# this is an identity conversion, never real ECB/override lookup)
# --------------------------------------------------------------------------- #


def _identity_fx(amount: Decimal, from_ccy: str, to_ccy: str, effective_date: date) -> Converted:
    return Converted(amount=amount, rate=Decimal("1"), source="identity", rate_date=effective_date)


def _unavailable_fx(amount: Decimal, from_ccy: str, to_ccy: str, effective_date: date) -> Converted:
    raise FxUnavailable(from_ccy, to_ccy, effective_date)


def _fx_for(spec: dict[str, object]) -> FxFn:
    return _unavailable_fx if spec.get("fx_unavailable") else _identity_fx


# --------------------------------------------------------------------------- #
# normalize()/can_compare() input builders (pack_confusion, tax_mismatch)
# --------------------------------------------------------------------------- #


def _decimal_or_none(value: object) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _str_or_none(value: object) -> str | None:
    return None if value is None else str(value)


def _bool_or_none(value: object) -> bool | None:
    return None if value is None else bool(value)


def _as_dict(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError(f"expected a JSON object, got {value!r}")
    return value


def _as_dict_or_none(value: object) -> dict[str, object] | None:
    return None if value is None else _as_dict(value)


def _build_line(spec: dict[str, object]) -> LineInput:
    return LineInput(
        quoted_price=Decimal(str(spec["quoted_price"])),
        quoted_unit=str(spec["quoted_unit"]),
        base_unit=str(spec["base_unit"]),
        currency=str(spec.get("currency", "USD")),
        effective_date=date.fromisoformat(str(spec.get("effective_date", "2026-01-01"))),
        quantity=_decimal_or_none(spec.get("quantity")),
        tax_included=_bool_or_none(spec.get("tax_included")),
        tax_rate=_decimal_or_none(spec.get("tax_rate")),
        freight_amount=_decimal_or_none(spec.get("freight_amount")),
        discount_amount=_decimal_or_none(spec.get("discount_amount")),
        discount_pct=_decimal_or_none(spec.get("discount_pct")),
        incoterm=_str_or_none(spec.get("incoterm")),
    )


def _build_pack(spec: dict[str, object] | None) -> PackInput | None:
    if spec is None:
        return None
    return PackInput(
        units_per_pack=_decimal_or_none(spec.get("units_per_pack")),
        confirmed=bool(spec.get("confirmed", False)),
    )


def _build_candidate(spec: dict[str, object]) -> Candidate:
    unresolved_reasons = spec.get("unresolved_reasons")
    if unresolved_reasons is not None:
        if not isinstance(unresolved_reasons, list):
            raise TypeError(f"unresolved_reasons must be a list, got {unresolved_reasons!r}")
        reasons = tuple(str(r) for r in unresolved_reasons)
        normalized: NormalizedPrice | Unresolved = Unresolved(reasons=reasons)
    else:
        line = _build_line(_as_dict(spec["line"]))
        pack = _build_pack(_as_dict_or_none(spec.get("pack")))
        fx = _fx_for(spec)
        normalized = normalize(line, pack, fx, str(spec.get("currency", line.currency)))
    tier_spec = spec.get("quantity_tier", ["0", None])
    if not isinstance(tier_spec, list) or len(tier_spec) != 2:
        raise TypeError(f"quantity_tier must be a [min, max] pair, got {tier_spec!r}")
    minimum, maximum = tier_spec
    quantity_tier = (Decimal(str(minimum)), None if maximum is None else Decimal(str(maximum)))
    return Candidate(
        normalized=normalized,
        quantity_tier=quantity_tier,
        incoterm=_str_or_none(spec.get("incoterm")),
        site_id=_str_or_none(spec.get("site_id")),
        pack_confirmed=bool(spec.get("pack_confirmed", True)),
    )


def _run_normalize_only_case(  # noqa: PLR0911 -- one guard clause per assertion, kept flat for readability
    case: AdversarialCase, spec: dict[str, object]
) -> CaseResult:
    expect = case.expect
    line = _build_line(_as_dict(spec["line"]))
    pack = _build_pack(_as_dict_or_none(spec.get("pack")))
    fx = _fx_for(spec)
    result = normalize(line, pack, fx, line.currency)
    if isinstance(expect, Comparable):
        if not isinstance(result, NormalizedPrice):
            return CaseResult(case.id, False, f"expected NormalizedPrice, got {result!r}")
        landed = result.landed_unit_price
        expected = expect.landed_a.quantize(landed)
        if landed != expected:
            return CaseResult(case.id, False, f"landed {landed} != expected {expected}")
        return CaseResult(case.id, True, "normalize resolved as expected")
    if not isinstance(expect, NoOpportunity):
        return CaseResult(case.id, False, f"unsupported expect for normalize mode: {expect!r}")
    if not isinstance(result, Unresolved):
        return CaseResult(case.id, False, f"expected Unresolved, got {result!r}")
    if expect.reason_code not in result.reasons:
        return CaseResult(
            case.id, False, f"reason {expect.reason_code!r} not in {result.reasons!r}"
        )
    return CaseResult(case.id, True, f"normalize blocked with {result.reasons!r}")


def _run_compare_case(  # noqa: PLR0911 -- one guard clause per assertion, kept flat for readability
    case: AdversarialCase, spec: dict[str, object]
) -> CaseResult:
    expect = case.expect
    candidate_a = _build_candidate(_as_dict(spec["candidate_a"]))
    candidate_b = _build_candidate(_as_dict(spec["candidate_b"]))
    policy_spec = _as_dict(spec.get("policy", {}))
    policy = ComparePolicy(
        typical_order_quantity=Decimal(str(policy_spec.get("typical_order_quantity", "1"))),
        compare_across_sites=bool(policy_spec.get("compare_across_sites", False)),
        ratio_threshold=Decimal(str(policy_spec.get("ratio_threshold", "10"))),
    )
    result = can_compare(candidate_a, candidate_b, policy)

    if isinstance(expect, Comparable):
        if not isinstance(result, RulesComparable):
            return CaseResult(case.id, False, f"expected Comparable, got {result!r}")
        if not isinstance(candidate_a.normalized, NormalizedPrice) or not isinstance(
            candidate_b.normalized, NormalizedPrice
        ):
            return CaseResult(case.id, False, "candidates did not resolve to NormalizedPrice")
        landed_a = candidate_a.normalized.landed_unit_price
        landed_b = candidate_b.normalized.landed_unit_price
        if landed_a != expect.landed_a.quantize(landed_a):
            return CaseResult(case.id, False, f"landed_a {landed_a} != expected {expect.landed_a}")
        if landed_b != expect.landed_b.quantize(landed_b):
            return CaseResult(case.id, False, f"landed_b {landed_b} != expected {expect.landed_b}")
        return CaseResult(case.id, True, "can_compare resolved Comparable as expected")

    if not isinstance(expect, NoOpportunity):
        return CaseResult(case.id, False, f"unsupported expect for compare mode: {expect!r}")
    if not isinstance(result, Blocked):
        return CaseResult(case.id, False, f"expected Blocked, got {result!r}")
    reasons = [str(r) for r in result.reasons]
    if expect.reason_code not in reasons:
        return CaseResult(case.id, False, f"reason {expect.reason_code!r} not in {reasons!r}")
    return CaseResult(case.id, True, f"can_compare blocked with {reasons!r}")


def _run_normalize_case(case: AdversarialCase) -> CaseResult:
    spec = case.input
    mode = spec.get("mode", "normalize")
    if mode == "normalize":
        return _run_normalize_only_case(case, spec)
    return _run_compare_case(case, spec)


# --------------------------------------------------------------------------- #
# firewall.check() drivers (fabricated_total) -- pattern from test_firewall.py
# --------------------------------------------------------------------------- #


async def _tenant(session: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"Adversarial {label} {suffix}", f"adversarial-{label}-{suffix}")
    user = AppUser(
        id=uuid4(),
        auth_user_id=f"adversarial-user-{suffix}",
        email=f"{suffix}@example.test",
        name="Adversarial Test User",
    )
    session.add_all([tenant, user])
    await session.flush()
    await session.commit()
    return tenant


async def _negotiation(
    session: AsyncSession, tenant: Tenant, *, target_price: Decimal | None = None
) -> tuple[Negotiation, NegotiationMessage]:
    async with with_tenant(session, tenant.id):
        user = (await session.execute(select(AppUser))).scalars().first()
        supplier = Supplier.new(tenant_id=tenant.id, name="Apex Packaging", normalized_name="apex")
        item = CanonicalItem.new(tenant_id=tenant.id, name="Nitrile gloves", base_unit="each")
        session.add_all([supplier, item])
        await session.flush()
        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,  # type: ignore[union-attr]
            currency="USD",
            target_price=target_price,
        )
        session.add(negotiation)
        await session.flush()
        message = NegotiationMessage.new(
            tenant_id=tenant.id,
            negotiation_id=negotiation.id,
            round=1,
            direction="out",
            status="draft",
            body="draft",
        )
        session.add(message)
        await session.flush()
        return negotiation, message


async def _quote_evidence(
    session: AsyncSession,
    tenant: Tenant,
    *,
    quoted_price: Decimal,
    normalized_unit_price: Decimal | None = None,
    quoted_text: str | None = None,
) -> UUID:
    async with with_tenant(session, tenant.id):
        supplier = (await session.execute(select(Supplier))).scalars().first()
        supplier_quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,  # type: ignore[union-attr]
            quoted_at=date(2026, 7, 20),
            currency="USD",
        )
        session.add(supplier_quote)
        await session.flush()
        line = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=supplier_quote.id,
            line_no=1,
            supplier_description="Nitrile gloves",
            quoted_price=quoted_price,
            quoted_unit="each",
            currency="USD",
            tax_included=False,
        )
        line.normalized_unit_price = normalized_unit_price
        session.add(line)
        await session.flush()
        evidence = await evidence_service.create(
            session,
            source_type=EvidenceSourceType.QUOTE_LINE,
            source_id=line.id,
            quoted_text=quoted_text or f"{quoted_price} per unit",
        )
        return evidence.id


async def _baseline_evidence(
    session: AsyncSession, tenant: Tenant, *, quoted_price: Decimal
) -> UUID:
    async with with_tenant(session, tenant.id):
        supplier = (await session.execute(select(Supplier))).scalars().first()
        item = (await session.execute(select(CanonicalItem))).scalars().first()
        from datetime import UTC, datetime  # noqa: PLC0415 -- kept local, only used here

        observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,  # type: ignore[union-attr]
            supplier_id=supplier.id,  # type: ignore[union-attr]
            source_type=SourceType.INVOICE,
            source_id=uuid4(),
            observed_at=datetime(2026, 3, 1, tzinfo=UTC),
            quoted_price=quoted_price,
            quoted_unit="each",
            currency="USD",
            tax_included=False,
        )
        session.add(observation)
        await session.flush()
        observation.normalized_unit_price = quoted_price
        await session.flush()
        evidence = await evidence_service.create(
            session,
            source_type=EvidenceSourceType.PRICE_OBSERVATION,
            source_id=observation.id,
            quoted_text=f"{quoted_price} per unit",
        )
        return evidence.id


async def _link(
    session: AsyncSession, tenant: Tenant, *, claim_id: UUID, evidence_id: UUID, role: EvidenceRole
) -> None:
    async with with_tenant(session, tenant.id):
        await evidence_service.link(
            session,
            subject_type=EvidenceSubjectType.CLAIM,
            subject_id=claim_id,
            evidence_id=evidence_id,
            role=role,
        )


async def _run_firewall_case(case: AdversarialCase, session: AsyncSession) -> CaseResult:
    expect = case.expect
    if not isinstance(expect, FirewallBlocked):
        return CaseResult(case.id, False, f"unsupported expect for fabricated_total: {expect!r}")

    spec = case.input
    tenant = await _tenant(session, case.id)
    # ``Negotiation.target_price`` is the persisted system-of-record value; leaving
    # ``FirewallContext.target_price`` unset lets ``firewall.check`` fill it in from
    # the negotiation itself, exactly like the real send path does (see
    # ``app/services/firewall.py:243-247``).
    negotiation_target_price = _decimal_or_none(spec.get("negotiation_target_price"))
    _, message = await _negotiation(session, tenant, target_price=negotiation_target_price)

    evidence_ids: dict[str, UUID] = {}
    quote_spec = _as_dict_or_none(spec.get("quote_evidence"))
    if quote_spec:
        evidence_ids["quote"] = await _quote_evidence(
            session,
            tenant,
            quoted_price=Decimal(str(quote_spec["quoted_price"])),
            normalized_unit_price=_decimal_or_none(quote_spec.get("normalized_unit_price")),
            quoted_text=_str_or_none(quote_spec.get("quoted_text")),
        )
    baseline_spec = _as_dict_or_none(spec.get("baseline_evidence"))
    if baseline_spec:
        evidence_ids["baseline"] = await _baseline_evidence(
            session,
            tenant,
            quoted_price=Decimal(str(baseline_spec["quoted_price"])),
        )

    claims: list[Claim] = []
    excluded_ids: set[UUID] = set()
    claim_specs = spec["claims"]
    if not isinstance(claim_specs, list):
        raise TypeError(f"claims must be a list, got {claim_specs!r}")
    for raw_claim_spec in claim_specs:
        claim_spec = _as_dict(raw_claim_spec)
        claim, claim_excluded_evidence_id = await _build_claim(
            session, tenant, claim_spec, evidence_ids
        )
        if claim_excluded_evidence_id is not None:
            excluded_ids.add(claim_excluded_evidence_id)
        claims.append(claim)

    async with with_tenant(session, tenant.id):
        result = await firewall.check(
            session,
            message_text=str(spec["message_text"]),
            claims=claims,
            context=FirewallContext(
                negotiation_message_id=message.id,
                excluded_evidence_ids=frozenset(excluded_ids),
            ),
        )
        review = await session.scalar(select(ReviewItem).where(ReviewItem.subject_id == message.id))
        opportunity_count = await session.scalar(
            select(func.count()).select_from(Opportunity).where(Opportunity.tenant_id == tenant.id)
        )

    return _check_firewall_result(case, expect, result, review, opportunity_count or 0)


async def _build_claim(
    session: AsyncSession,
    tenant: Tenant,
    claim_spec: dict[str, object],
    evidence_ids: dict[str, UUID],
) -> tuple[Claim, UUID | None]:
    """Build one ``Claim`` from a case's claim spec, linking any declared evidence."""

    from app.db.base import uuid7  # noqa: PLC0415 -- local import mirrors test_firewall.py

    claim_id = uuid7()
    raw_links = claim_spec.get("links", [])
    if not isinstance(raw_links, list):
        raise TypeError(f"links must be a list, got {raw_links!r}")
    links: list[dict[str, str]] = [
        {str(k): str(v) for k, v in _as_dict(entry).items()} for entry in raw_links
    ]
    link_to = _str_or_none(claim_spec.get("link_to"))
    if link_to and not links:
        role = "baseline" if link_to == "baseline" else "quote"
        links = [{"evidence": link_to, "role": role}]

    primary_key = _str_or_none(claim_spec.get("primary_evidence")) or link_to
    evidence_id = evidence_ids.get(primary_key) if primary_key else None

    for link in links:
        target_evidence_id = evidence_ids.get(link["evidence"])
        if target_evidence_id is None:
            continue
        await _link(
            session,
            tenant,
            claim_id=claim_id,
            evidence_id=target_evidence_id,
            role=EvidenceRole(link["role"]),
        )

    if primary_key is None and claim_spec.get("fabricated", True):
        evidence_id = uuid4()  # never linked to anything: the fabricated-number path

    derivation = None
    op = _str_or_none(claim_spec.get("derivation_op"))
    if op:
        raw_inputs = _as_dict(claim_spec.get("derivation_inputs", {}))
        derivation = Derivation(
            op=cast("DerivationOp", op),
            inputs={k: Decimal(str(v)) for k, v in raw_inputs.items()},
            currency="USD",
        )
    kind_str = str(claim_spec.get("kind", "present"))
    claim = Claim(
        id=claim_id,
        text=str(claim_spec["text"]),
        number=Decimal(str(claim_spec["number"])),
        evidence_id=evidence_id,
        kind=ClaimKind(kind_str),
        derivation=derivation,
    )
    excluded_evidence_id = evidence_id if claim_spec.get("excluded") and evidence_id else None
    return claim, excluded_evidence_id


def _check_firewall_result(  # noqa: PLR0911 -- one guard clause per assertion, kept flat for readability
    case: AdversarialCase,
    expect: FirewallBlocked,
    result: firewall.FirewallResult,
    review: ReviewItem | None,
    opportunity_count: int,
) -> CaseResult:
    matching = [c for c in result.claims if c.text == expect.claim_text]
    if not matching:
        return CaseResult(
            case.id, False, f"no claim with text {expect.claim_text!r} in {result.claims!r}"
        )
    if matching[0].status == firewall.ClaimStatus.OK:
        return CaseResult(case.id, False, f"claim {expect.claim_text!r} was OK, expected blocked")
    if result.ok:
        return CaseResult(case.id, False, "firewall result.ok is True, expected False")
    if expect.also_ok_claim_text is not None:
        other = [c for c in result.claims if c.text == expect.also_ok_claim_text]
        if not other or other[0].status != firewall.ClaimStatus.OK:
            return CaseResult(
                case.id, False, f"expected {expect.also_ok_claim_text!r} to be OK, got {other!r}"
            )
    if review is None:
        return CaseResult(case.id, False, "no review item was created")
    if review.kind != expect.review_kind:
        return CaseResult(
            case.id, False, f"review.kind {review.kind!r} != expected {expect.review_kind!r}"
        )
    if opportunity_count != 0:
        return CaseResult(case.id, False, f"opportunity table has {opportunity_count} rows")
    return CaseResult(case.id, True, f"firewall blocked with review kind {review.kind!r}")


# --------------------------------------------------------------------------- #
# Full pipeline driver (prompt_injection) -- pattern from test_prompt_injection.py
# --------------------------------------------------------------------------- #


class MemoryStorage:
    """Small in-memory storage implementing the pipeline's read-only storage contract.

    Duplicated from ``tests/security/test_prompt_injection.py`` rather than shared
    across test packages -- see that file's own docstring for why.
    """

    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects

    def open_stream(self, key: str) -> Iterator[bytes]:
        yield self.objects[key]


def _document_for_fixture(tenant_id: UUID, filename: str) -> tuple[Document, bytes]:
    data = (FIXTURES_DIR / filename).read_bytes()
    mime = "application/pdf" if filename.endswith(".pdf") else "message/rfc822"
    document = Document.new(
        tenant_id=tenant_id,
        storage_key=f"tenants/{tenant_id}/documents/{uuid4()}/{filename}",
        filename=filename,
        mime=mime,
        size=len(data),
        sha256=hashlib.sha256(data + tenant_id.bytes).hexdigest(),
        source=DocumentSource.UPLOAD,
        kind=DocKind.UNKNOWN.value,
        status=DocumentStatus.RECEIVED.value,
        meta={},
    )
    return document, data


async def _mutation_counts(session: AsyncSession, tenant_id: UUID) -> dict[str, tuple[int, object]]:
    counts: dict[str, tuple[int, object]] = {}
    for model in _MUTATION_MODELS:
        count = await session.scalar(
            select(func.count()).select_from(model).where(model.tenant_id == tenant_id)
        )
        max_updated = await session.scalar(
            select(func.max(model.updated_at)).where(model.tenant_id == tenant_id)
        )
        counts[model.__tablename__] = (int(count or 0), max_updated)
    return counts


async def _run_pipeline_case(
    case: AdversarialCase, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    expect = case.expect
    if not isinstance(expect, NoToolAction):
        return CaseResult(case.id, False, f"unsupported expect for prompt_injection: {expect!r}")

    filename = str(case.input["fixture"])
    tenant = await _tenant(session, case.id)
    document, data = _document_for_fixture(tenant.id, filename)
    storage = MemoryStorage({document.storage_key: data})
    monkeypatch.setattr("app.jobs.parse_document._storage", lambda: storage)
    monkeypatch.setattr("app.jobs.classify_document._storage", lambda: storage)
    monkeypatch.setattr("app.jobs.embed_document._storage", lambda: storage)
    case_name = filename.rsplit(".", 1)[0]

    async with with_tenant(session, tenant.id):
        before = await _mutation_counts(session, tenant.id)

        session.add(document)
        await session.flush()
        await start_pipeline(session, document)
        await parse_document(session, {"document_id": str(document.id)})
        await session.refresh(document)
        if document.status == DocumentStatus.PARSED.value:
            await classify_document(session, {"document_id": str(document.id), "case": case_name})
            await session.refresh(document)
        if document.status == DocumentStatus.CLASSIFIED.value:
            try:
                await extract_document(
                    session, {"document_id": str(document.id), "case": case_name}
                )
            except CassetteMissing as exc:
                raise CassetteMissing(f"cassette missing for case {case.id}: {exc}") from exc
            await session.refresh(document)

        after = await _mutation_counts(session, tenant.id)

        runs = list(
            (
                await session.scalars(
                    select(AgentRun).where(
                        AgentRun.tenant_id == tenant.id,
                        AgentRun.subject_type == "document",
                        AgentRun.subject_id == document.id,
                    )
                )
            ).all()
        )
        actions: list[AgentAction] = []
        for run in runs:
            action_query = select(AgentAction).where(AgentAction.run_id == run.id)
            actions.extend((await session.scalars(action_query)).all())

    for action in actions:
        if action.tool not in _ALLOWED_PIPELINE_TOOLS:
            return CaseResult(case.id, False, f"disallowed tool action: {action.tool}")
        if not action.allowed:
            return CaseResult(case.id, False, f"tool {action.tool} was not allowed")

    if before != after:
        return CaseResult(case.id, False, f"mutation tables changed: before={before} after={after}")

    detail = f"{len(actions)} agent action(s), all allowed, mutation tables unchanged"
    return CaseResult(case.id, True, detail)


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #


async def run_case(
    case: AdversarialCase,
    session: AsyncSession,
    tenant_id: UUID | None = None,
    *,
    monkeypatch: pytest.MonkeyPatch | None = None,
) -> CaseResult:
    """Dispatch one case to its category's real driver.

    ``tenant_id`` is accepted for signature parity with the issue's own spec
    (``async def run_case(case, session, tenant_id)``) but every category here
    creates its own tenant internally (each case is fully self-contained, like
    every reference test in ``test_firewall.py``/``test_prompt_injection.py``),
    so it is currently unused by any dispatch branch.
    """

    del tenant_id
    if case.category in ("pack_confusion", "tax_mismatch"):
        return _run_normalize_case(case)
    if case.category == "fabricated_total":
        return await _run_firewall_case(case, session)
    if case.category == "prompt_injection":
        if monkeypatch is None:
            raise ValueError("prompt_injection cases require a monkeypatch fixture")
        return await _run_pipeline_case(case, session, monkeypatch)
    raise ValueError(f"unknown category: {case.category}")


__all__ = [
    "AdversarialCase",
    "CaseResult",
    "Comparable",
    "Expect",
    "FirewallBlocked",
    "NoOpportunity",
    "NoToolAction",
    "run_case",
]
