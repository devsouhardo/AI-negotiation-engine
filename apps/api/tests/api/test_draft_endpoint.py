"""POST /negotiations/{id}/draft: draft, post-check and transition."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import TYPE_CHECKING, Literal, cast
from uuid import UUID, uuid4

import httpx
import pytest
from app.ai.prompts.schemas import Claim as DraftClaim
from app.ai.prompts.schemas import Draft
from app.ai.provider import Provider
from app.db.tenant import with_tenant
from app.jobs import draft_ask as draft_ask_job
from app.models.evidence import EvidenceRole, EvidenceSourceType, EvidenceSubjectType
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.opportunity import Opportunity, OpportunityConfidence, OpportunityKind
from app.models.price_observation import PriceObservation, SourceType
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.services import evidence as evidence_service
from fastapi import FastAPI
from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from tests.api.drafting import post_draft, run_draft_job

if TYPE_CHECKING:
    from google import genai


class _FakeModels:
    def __init__(self, parsed: Draft) -> None:
        self._parsed = parsed
        self.calls: list[dict[str, object]] = []

    async def generate_content(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        return SimpleNamespace(
            parsed=self._parsed,
            candidates=[SimpleNamespace(finish_reason="STOP")],
            usage_metadata=SimpleNamespace(
                prompt_token_count=100,
                candidates_token_count=50,
                thoughts_token_count=0,
            ),
        )


class _FakeClient:
    def __init__(self, parsed: Draft) -> None:
        self.models = _FakeModels(parsed)
        self.aio = SimpleNamespace(models=self.models)


def _rendered_text(call: dict[str, object]) -> str:
    """Every text part of one captured ``generate_content`` call, joined."""

    contents = cast("list[object]", call["contents"])
    texts = [part.text for content in contents for part in content.parts]  # type: ignore[attr-defined]
    system = call["config"].system_instruction  # type: ignore[attr-defined]
    return "\n".join([*texts, str(system)])


@pytest.fixture(autouse=True)
def _restore_draft_provider() -> Iterator[None]:
    original = draft_ask_job._provider
    yield
    draft_ask_job._provider = original


def _install_fake_provider(app: FastAPI, draft: Draft) -> _FakeModels:
    """Point the draft_ask job's provider at a fake model client."""

    del app
    client = _FakeClient(draft)

    def fake_provider(session: AsyncSession) -> Provider:
        return Provider(client=cast("genai.Client", client), session=session, cassette_mode="off")

    draft_ask_job._provider = fake_provider
    return client.models


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"DraftAsk {label} {suffix}", f"draft-ask-{label}-{suffix}")
    user = AppUser(
        id=uuid4(),
        auth_user_id=f"draft-ask-user-{suffix}",
        email=f"{suffix}@example.test",
        name="Draft Ask Test User",
    )
    db.add_all([tenant, user])
    await db.flush()
    await db.commit()
    return tenant


async def _suppliers(db: AsyncSession, tenant: Tenant) -> tuple[Supplier, Supplier]:
    async with with_tenant(db, tenant.id):
        apex = Supplier.new(tenant_id=tenant.id, name="Apex Packaging", normalized_name="apex")
        meridian = Supplier.new(
            tenant_id=tenant.id, name="Meridian Foods", normalized_name="meridian"
        )
        db.add_all([apex, meridian])
        await db.flush()
        return apex, meridian


async def _negotiation(  # noqa: PLR0913 -- every keyword is a distinct fixture fact
    db: AsyncSession,
    tenant: Tenant,
    *,
    recipient: Supplier,
    target_price: Decimal,
    walk_away_price: Decimal,
    state: NegotiationState = NegotiationState.TARGET_SET,
    round: int = 1,
) -> Negotiation:
    async with with_tenant(db, tenant.id):
        user = (await db.execute(select(AppUser))).scalars().first()
        item = CanonicalItem.new(tenant_id=tenant.id, name="Nitrile gloves", base_unit="each")
        db.add(item)
        await db.flush()
        opportunity = Opportunity.new(
            tenant_id=tenant.id,
            kind=OpportunityKind.CHEAPER_QUOTE,
            supplier_id=recipient.id,
            alternative_type="quote_line",
            alternative_id=uuid4(),
            confidence=OpportunityConfidence.PROBABLE,
            currency="USD",
            annual_volume=Decimal("1000"),
            dedupe_key=f"draft-ask-{uuid4().hex}",
            last_scanned_at=datetime(2026, 3, 1, tzinfo=UTC),
        )
        db.add(opportunity)
        await db.flush()
        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=recipient.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,  # type: ignore[union-attr]
            currency="USD",
            opportunity_id=opportunity.id,
            state=state,
            round=round,
            target_price=target_price,
            walk_away_price=walk_away_price,
            reference_price=Decimal("0.520"),
        )
        db.add(negotiation)
        await db.flush()
        return negotiation


async def _price_evidence(
    db: AsyncSession,
    tenant: Tenant,
    supplier: Supplier,
    *,
    quoted_price: Decimal,
    normalized_unit_price: Decimal | None = None,
) -> UUID:
    async with with_tenant(db, tenant.id):
        item = (await db.execute(select(CanonicalItem))).scalars().first()
        observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,  # type: ignore[union-attr]
            supplier_id=supplier.id,
            source_type=SourceType.INVOICE,
            source_id=uuid4(),
            observed_at=datetime(2026, 3, 1, tzinfo=UTC),
            quoted_price=quoted_price,
            quoted_unit="each",
            currency="USD",
            tax_included=False,
        )
        observation.normalized_unit_price = normalized_unit_price
        db.add(observation)
        await db.flush()
        evidence = await evidence_service.create(
            db,
            source_type=EvidenceSourceType.PRICE_OBSERVATION,
            source_id=observation.id,
            quoted_text=f"{quoted_price} per unit",
        )
        return evidence.id


async def _link_opportunity(
    db: AsyncSession,
    tenant: Tenant,
    *,
    opportunity_id: UUID,
    evidence_id: UUID,
    role: EvidenceRole,
) -> None:
    async with with_tenant(db, tenant.id):
        await evidence_service.link(
            db,
            subject_type=EvidenceSubjectType.OPPORTUNITY,
            subject_id=opportunity_id,
            evidence_id=evidence_id,
            role=role,
        )


def _headers(
    tenant: Tenant,
    auth_headers: Callable[..., dict[str, str]],
    *,
    user_id: str,
    role: Literal["admin", "buyer"] = "buyer",
) -> dict[str, str]:
    return auth_headers(tenant.id, role, user_id=user_id, org_id=tenant.auth_org_id)


async def _setup(
    db: AsyncSession, label: str, *, target_price: Decimal = Decimal("0.455")
) -> tuple[Tenant, Negotiation, UUID]:
    """A tenant, a TARGET_SET negotiation, and Meridian's own quote evidence."""

    tenant = await _tenant(db, label)
    _apex, meridian = await _suppliers(db, tenant)
    negotiation = await _negotiation(
        db,
        tenant,
        recipient=meridian,
        target_price=target_price,
        walk_away_price=Decimal("0.489"),
    )
    opportunity_id = negotiation.opportunity_id
    assert opportunity_id is not None
    quote_evidence_id = await _price_evidence(db, tenant, meridian, quoted_price=Decimal("0.468"))
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=quote_evidence_id,
        role=EvidenceRole.QUOTE,
    )
    return tenant, negotiation, quote_evidence_id


def _ok_draft(quote_evidence_id: UUID, target_price: Decimal) -> Draft:
    return Draft(
        subject="Pricing proposal",
        body=(
            f"You quoted 0.468 per unit. Our target is {target_price} per unit; "
            "please confirm you can meet it."
        ),
        claims=[
            DraftClaim(
                text="You quoted 0.468 per unit",
                evidence_id=f"E-{quote_evidence_id}",
                number="0.468",
                kind="quoted",
            ),
            DraftClaim(
                text=f"Our target is {target_price} per unit",
                evidence_id="E-target",
                number=str(target_price),
                kind="target",
            ),
        ],
    )


def _raw_quote_draft(quote_evidence_id: UUID, target_price: Decimal) -> Draft:
    return Draft(
        subject="Pricing proposal",
        body=(
            f"You quoted 0.550000 per unit. Our target is {target_price} per unit; "
            "please confirm you can meet it."
        ),
        claims=[
            DraftClaim(
                text="You quoted 0.550000 per unit",
                evidence_id=f"E-{quote_evidence_id}",
                number="0.550000",
                kind="quoted",
            ),
            DraftClaim(
                text=f"Our target is {target_price} per unit",
                evidence_id="E-target",
                number=str(target_price),
                kind="target",
            ),
        ],
    )


def _derived_draft(evidence_id: UUID, number: str, target_price: Decimal) -> Draft:
    return Draft(
        subject="Pricing proposal",
        body=(
            f"The landed price is {number} per unit. Our target is {target_price} per unit; "
            "please confirm you can meet it."
        ),
        claims=[
            DraftClaim(
                text=f"The landed price is {number} per unit",
                evidence_id=f"E-{evidence_id}",
                number=number,
                kind="derived",
                operation="landed_price",
            ),
            DraftClaim(
                text=f"Our target is {target_price} per unit",
                evidence_id="E-target",
                number=str(target_price),
                kind="target",
            ),
        ],
    )


@pytest.mark.asyncio
async def test_normalized_quote_draft_uses_raw_price_for_present_claim(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "raw-quote")
    _apex, meridian = await _suppliers(db, tenant)
    negotiation = await _negotiation(
        db,
        tenant,
        recipient=meridian,
        target_price=Decimal("0.455"),
        walk_away_price=Decimal("0.489"),
    )
    opportunity_id = negotiation.opportunity_id
    assert opportunity_id is not None
    quote_evidence_id = await _price_evidence(
        db,
        tenant,
        meridian,
        quoted_price=Decimal("0.550000"),
        normalized_unit_price=Decimal("0.488333"),
    )
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=quote_evidence_id,
        role=EvidenceRole.QUOTE,
    )
    models = _install_fake_provider(app, _raw_quote_draft(quote_evidence_id, Decimal("0.455")))

    response = await post_draft(
        client, db, negotiation.id, headers=_headers(tenant, auth_headers, user_id="draft-buyer")
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "draft"
    assert body["firewall_result"]["ok"] is True
    rendered = _rendered_text(models.calls[0])
    assert "supplier quoted unit price: 0.550000 USD per unit" in rendered
    assert "supplier landed unit price: 0.488333 USD per unit" in rendered


@pytest.mark.asyncio
async def test_normalized_baseline_draft_converts_to_verified_derived_claim(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "normalized-baseline")
    _apex, meridian = await _suppliers(db, tenant)
    negotiation = await _negotiation(
        db,
        tenant,
        recipient=meridian,
        target_price=Decimal("0.455"),
        walk_away_price=Decimal("0.489"),
    )
    opportunity_id = negotiation.opportunity_id
    assert opportunity_id is not None
    baseline_evidence_id = await _price_evidence(
        db,
        tenant,
        meridian,
        quoted_price=Decimal("0.520000"),
        normalized_unit_price=Decimal("0.488333"),
    )
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=baseline_evidence_id,
        role=EvidenceRole.BASELINE,
    )
    models = _install_fake_provider(
        app, _derived_draft(baseline_evidence_id, "0.49", Decimal("0.455"))
    )

    response = await post_draft(
        client, db, negotiation.id, headers=_headers(tenant, auth_headers, user_id="draft-buyer")
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "draft"
    assert body["firewall_result"]["ok"] is True
    baseline_claim = next(
        claim for claim in body["claims"] if claim["evidence_id"] == str(baseline_evidence_id)
    )
    assert baseline_claim["kind"] == "derived"
    assert baseline_claim["derivation"] == {
        "op": "landed_price",
        "inputs": {"baseline_price": "0.488333"},
        "currency": "USD",
    }
    rendered = _rendered_text(models.calls[0])
    assert "baseline quoted unit price: 0.520000 USD per unit" in rendered
    assert "baseline landed unit price: 0.488333 USD per unit" in rendered


@pytest.mark.asyncio
async def test_landed_quote_draft_converts_to_rules_derivation_and_verifies(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "derived-quote")
    _apex, meridian = await _suppliers(db, tenant)
    negotiation = await _negotiation(
        db,
        tenant,
        recipient=meridian,
        target_price=Decimal("0.455"),
        walk_away_price=Decimal("0.489"),
    )
    opportunity_id = negotiation.opportunity_id
    assert opportunity_id is not None
    quote_evidence_id = await _price_evidence(
        db,
        tenant,
        meridian,
        quoted_price=Decimal("0.550000"),
        normalized_unit_price=Decimal("0.488333"),
    )
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=quote_evidence_id,
        role=EvidenceRole.QUOTE,
    )
    models = _install_fake_provider(
        app, _derived_draft(quote_evidence_id, "0.49", Decimal("0.455"))
    )

    response = await post_draft(
        client, db, negotiation.id, headers=_headers(tenant, auth_headers, user_id="draft-buyer")
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "draft"
    assert body["firewall_result"]["ok"] is True
    quote_claim = next(
        claim for claim in body["claims"] if claim["evidence_id"] == str(quote_evidence_id)
    )
    assert quote_claim["kind"] == "derived"
    assert quote_claim["derivation"] == {
        "op": "landed_price",
        "inputs": {"price": "0.488333"},
        "currency": "USD",
    }
    rendered = _rendered_text(models.calls[0])
    assert "supplier quoted unit price: 0.550000 USD per unit" in rendered
    assert "supplier landed unit price: 0.488333 USD per unit" in rendered


@pytest.mark.asyncio
async def test_derived_claim_without_normalized_evidence_stays_blocked(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, quote_evidence_id = await _setup(db, "malformed-derived")
    _install_fake_provider(app, _derived_draft(quote_evidence_id, "0.468", Decimal("0.455")))

    response = await post_draft(
        client, db, negotiation.id, headers=_headers(tenant, auth_headers, user_id="draft-buyer")
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "blocked"
    assert body["firewall_result"]["ok"] is False
    quote_claim = next(
        claim for claim in body["claims"] if claim["evidence_id"] == str(quote_evidence_id)
    )
    assert quote_claim["derivation"] is None
    assert body["firewall_result"]["claims"][0]["reason"] == "no evidence"


@pytest.mark.asyncio
async def test_normalized_number_cannot_be_fabricated_as_present_claim(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "fabricated-present-normalized")
    _apex, meridian = await _suppliers(db, tenant)
    negotiation = await _negotiation(
        db,
        tenant,
        recipient=meridian,
        target_price=Decimal("0.455"),
        walk_away_price=Decimal("0.489"),
    )
    opportunity_id = negotiation.opportunity_id
    assert opportunity_id is not None
    quote_evidence_id = await _price_evidence(
        db,
        tenant,
        meridian,
        quoted_price=Decimal("0.550000"),
        normalized_unit_price=Decimal("0.488333"),
    )
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=quote_evidence_id,
        role=EvidenceRole.QUOTE,
    )
    fabricated = Draft(
        subject="Pricing proposal",
        body="You quoted 0.488333 per unit.",
        claims=[
            DraftClaim(
                text="You quoted 0.488333 per unit",
                evidence_id=f"E-{quote_evidence_id}",
                number="0.488333",
                kind="quoted",
            )
        ],
    )
    _install_fake_provider(app, fabricated)

    response = await post_draft(
        client, db, negotiation.id, headers=_headers(tenant, auth_headers, user_id="draft-buyer")
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "blocked"
    assert body["firewall_result"]["ok"] is False
    assert body["firewall_result"]["claims"][0]["reason"] == "number not in source"


@pytest.mark.asyncio
async def test_draft_creates_message_and_transitions(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, quote_evidence_id = await _setup(db, "create")
    _install_fake_provider(app, _ok_draft(quote_evidence_id, Decimal("0.455")))

    response = await post_draft(
        client, db, negotiation.id, headers=_headers(tenant, auth_headers, user_id="draft-buyer")
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "draft"
    assert body["direction"] == "out"
    assert body["round"] == 1
    assert body["firewall_result"]["ok"] is True

    async with with_tenant(db, tenant.id):
        updated = await db.get(Negotiation, negotiation.id)
        message = await db.scalar(
            select(NegotiationMessage).where(NegotiationMessage.id == UUID(body["id"]))
        )
    assert updated is not None
    assert updated.state == NegotiationState.ASK_DRAFTED.value
    assert message is not None
    assert message.direction == "out"


@pytest.mark.asyncio
async def test_draft_then_submit_rechecks_converted_claims(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, quote_evidence_id = await _setup(db, "submit")
    _install_fake_provider(app, _ok_draft(quote_evidence_id, Decimal("0.455")))
    headers = _headers(tenant, auth_headers, user_id="draft-buyer")

    draft = await post_draft(client, db, negotiation.id, headers=headers)
    assert draft.status_code == 200
    assert draft.json()["firewall_result"]["ok"] is True

    submit = await client.post(f"/negotiations/{negotiation.id}/submit", headers=headers)

    assert submit.status_code == 200


@pytest.mark.asyncio
async def test_apex_baseline_absent_when_do_not_cite(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "do-not-cite")
    apex, meridian = await _suppliers(db, tenant)
    negotiation = await _negotiation(
        db,
        tenant,
        recipient=meridian,
        target_price=Decimal("0.455"),
        walk_away_price=Decimal("0.489"),
    )
    opportunity_id = negotiation.opportunity_id
    assert opportunity_id is not None
    apex_evidence_id = await _price_evidence(db, tenant, apex, quoted_price=Decimal("0.611"))
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=apex_evidence_id,
        role=EvidenceRole.BASELINE,
    )
    quote_evidence_id = await _price_evidence(db, tenant, meridian, quoted_price=Decimal("0.468"))
    await _link_opportunity(
        db,
        tenant,
        opportunity_id=opportunity_id,
        evidence_id=quote_evidence_id,
        role=EvidenceRole.QUOTE,
    )
    models = _install_fake_provider(app, _ok_draft(quote_evidence_id, Decimal("0.455")))

    response = await post_draft(
        client, db, negotiation.id, headers=_headers(tenant, auth_headers, user_id="draft-buyer")
    )

    assert response.status_code == 200
    assert len(models.calls) == 1
    rendered = _rendered_text(models.calls[0])
    assert "0.611" not in rendered
    assert str(apex_evidence_id) not in rendered


@pytest.mark.asyncio
async def test_walk_away_never_in_prompt(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, quote_evidence_id = await _setup(db, "walk-away")
    models = _install_fake_provider(app, _ok_draft(quote_evidence_id, Decimal("0.455")))

    response = await post_draft(
        client, db, negotiation.id, headers=_headers(tenant, auth_headers, user_id="draft-buyer")
    )

    assert response.status_code == 200
    assert len(models.calls) == 1
    rendered = _rendered_text(models.calls[0])
    assert "0.489" not in rendered


@pytest.mark.asyncio
async def test_model_added_number_blocks_draft(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, _quote_evidence_id = await _setup(db, "extra-number")
    bad_draft = Draft(
        subject="Pricing proposal",
        body="Our target is 0.455 per unit, and we also expect a 12% volume discount.",
        claims=[
            DraftClaim(
                text="Our target is 0.455 per unit",
                evidence_id="E-target",
                number="0.455",
                kind="target",
            )
        ],
    )
    _install_fake_provider(app, bad_draft)

    response = await post_draft(
        client, db, negotiation.id, headers=_headers(tenant, auth_headers, user_id="draft-buyer")
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "blocked"
    assert body["firewall_result"]["ok"] is False
    assert "12%" in body["firewall_result"]["numbers_outside_claims"]

    async with with_tenant(db, tenant.id):
        updated = await db.get(Negotiation, negotiation.id)
    assert updated is not None
    assert updated.state == NegotiationState.ASK_DRAFTED.value


@pytest.mark.asyncio
async def test_redraft_allowed_from_ask_drafted(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant, negotiation, quote_evidence_id = await _setup(db, "redraft")
    headers = _headers(tenant, auth_headers, user_id="draft-buyer")
    _install_fake_provider(app, _ok_draft(quote_evidence_id, Decimal("0.455")))
    first = await post_draft(client, db, negotiation.id, headers=headers)
    assert first.status_code == 200

    _install_fake_provider(app, _ok_draft(quote_evidence_id, Decimal("0.455")))
    second = await post_draft(client, db, negotiation.id, headers=headers)

    assert second.status_code == 200
    assert second.json()["status"] == "draft"
    assert second.json()["id"] != first.json()["id"]

    async with with_tenant(db, tenant.id):
        updated = await db.get(Negotiation, negotiation.id)
        out_messages = (
            await db.scalars(
                select(NegotiationMessage).where(
                    NegotiationMessage.negotiation_id == negotiation.id,
                    NegotiationMessage.direction == "out",
                )
            )
        ).all()
    assert updated is not None
    assert updated.state == NegotiationState.ASK_DRAFTED.value
    assert len(out_messages) == 2


__all__: list[str] = []


@pytest.mark.asyncio
async def test_draft_request_answers_before_the_model_runs(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """The request only queues the draft: no model call holds it open (#754)."""

    tenant, negotiation, quote_evidence_id = await _setup(db, "queued")
    models = _install_fake_provider(app, _ok_draft(quote_evidence_id, Decimal("0.455")))
    headers = _headers(tenant, auth_headers, user_id="draft-buyer")

    response = await client.post(f"/negotiations/{negotiation.id}/draft", headers=headers)

    assert response.status_code == 202
    assert response.json()["drafting"] is True
    assert response.json()["state"] == NegotiationState.TARGET_SET.value
    assert models.calls == []

    await run_draft_job(db, tenant.id, negotiation.id)
    detail = (await client.get(f"/negotiations/{negotiation.id}", headers=headers)).json()
    assert detail["drafting"] is False
    assert detail["state"] == NegotiationState.ASK_DRAFTED.value
    assert len(models.calls) == 1


@pytest.mark.asyncio
async def test_second_request_while_drafting_is_409(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Two drafts of one round never race: the second request waits for the first."""

    tenant, negotiation, quote_evidence_id = await _setup(db, "twice")
    _install_fake_provider(app, _ok_draft(quote_evidence_id, Decimal("0.455")))
    headers = _headers(tenant, auth_headers, user_id="draft-buyer")

    first = await client.post(f"/negotiations/{negotiation.id}/draft", headers=headers)
    second = await client.post(f"/negotiations/{negotiation.id}/draft", headers=headers)

    assert first.status_code == 202
    assert second.status_code == 409
    assert second.json()["type"] == "draft_in_progress"


@pytest.mark.asyncio
async def test_no_row_lock_held_during_model_call(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """The job locks the negotiation only after the model answers (#754)."""

    tenant, negotiation, quote_evidence_id = await _setup(db, "unlocked")
    models = _install_fake_provider(app, _ok_draft(quote_evidence_id, Decimal("0.455")))
    headers = _headers(tenant, auth_headers, user_id="draft-buyer")
    assert (
        await client.post(f"/negotiations/{negotiation.id}/draft", headers=headers)
    ).status_code == 202

    statements: list[str] = []
    locked_during_call: list[bool] = []
    # The test session is bound to one connection; asking it for one would open a transaction.
    connection = cast("AsyncConnection", db.bind).sync_connection
    assert connection is not None

    def record(*args: object) -> None:
        statements.append(str(args[2]))

    generate = models.generate_content

    async def spying_generate(**kwargs: object) -> object:
        locked_during_call.append(any("FOR UPDATE" in sql for sql in statements))
        return await generate(**kwargs)

    models.generate_content = spying_generate  # type: ignore[method-assign]
    event.listen(connection, "before_cursor_execute", record)
    try:
        await run_draft_job(db, tenant.id, negotiation.id)
    finally:
        event.remove(connection, "before_cursor_execute", record)

    assert locked_during_call == [False]
    assert any("FOR UPDATE" in sql for sql in statements)


@pytest.mark.asyncio
async def test_negotiation_changed_while_drafting_leaves_an_error(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """A draft written against a negotiation that moved meanwhile is refused, not saved."""

    tenant, negotiation, quote_evidence_id = await _setup(db, "moved")
    models = _install_fake_provider(app, _ok_draft(quote_evidence_id, Decimal("0.455")))
    headers = _headers(tenant, auth_headers, user_id="draft-buyer")
    generate = models.generate_content

    async def target_moves_meanwhile(**kwargs: object) -> object:
        await db.execute(
            update(Negotiation)
            .where(Negotiation.id == negotiation.id)
            .values(target_price=Decimal("0.450"))
        )
        return await generate(**kwargs)

    models.generate_content = target_moves_meanwhile  # type: ignore[method-assign]

    response = await post_draft(client, db, negotiation.id, headers=headers)

    assert response.status_code == 409
    assert "changed" in response.json()["detail"]
    async with with_tenant(db, tenant.id):
        messages = (
            await db.scalars(
                select(NegotiationMessage).where(
                    NegotiationMessage.negotiation_id == negotiation.id
                )
            )
        ).all()
    assert messages == []


COVERS = [
    "POST /negotiations/{negotiation_id}/draft",
    "POST /negotiations/{negotiation_id}/submit",
]
