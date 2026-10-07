"""The classify_reply job: link, classify, check and apply a supplier reply."""

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from uuid import UUID, uuid4

import httpx
import pytest
from app.ai.prompts.schemas import ReplyClassification
from app.ai.provider import Provider
from app.config import get_settings
from app.db.tenant import with_tenant
from app.jobs.classify_reply import classify_reply_job
from app.models.document import Document
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewItem
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from google import genai


class _FakeModels:
    def __init__(self, parsed: ReplyClassification) -> None:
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
    def __init__(self, parsed: ReplyClassification) -> None:
        self.models = _FakeModels(parsed)
        self.aio = SimpleNamespace(models=self.models)


def _patch_classification(
    monkeypatch: pytest.MonkeyPatch, tenant_id: UUID, classification: ReplyClassification
) -> None:
    def _provider(session: AsyncSession) -> Provider:
        return Provider(
            settings=get_settings(),
            client=cast("genai.Client", _FakeClient(classification)),
            session=session,
            cassette_mode="off",
            tenant_id=tenant_id,
            request_id="test-classify-reply",
        )

    monkeypatch.setattr("app.jobs.classify_reply._provider", _provider)


async def _tenant_and_user(db: AsyncSession, label: str) -> tuple[Tenant, AppUser]:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(f"Classify job {label} {suffix}", f"classify-job-{label}-{suffix}")
    user = AppUser(
        auth_user_id=f"classify-job-user-{label}-{suffix}",
        email=f"{label}-{suffix}@example.test",
        name="Classify Job Test User",
    )
    db.add_all([tenant, user])
    await db.flush()
    await db.commit()
    return tenant, user


async def _setup(
    db: AsyncSession,
    label: str,
    *,
    target_price: Decimal,
) -> dict[str, object]:
    """A tenant with a supplier, a reference quote line, and a SENT negotiation."""

    tenant, user = await _tenant_and_user(db, label)
    supplier = Supplier.new(tenant_id=tenant.id, name="Meridian", normalized_name="meridian")
    item = CanonicalItem.new(tenant_id=tenant.id, name="Chicken breast", base_unit="lb")
    async with with_tenant(db, tenant.id):
        db.add_all([supplier, item])
        await db.flush()

        supplier_quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            quoted_at=datetime.now(UTC).date(),
            currency="USD",
        )
        db.add(supplier_quote)
        await db.flush()
        quote_line = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=supplier_quote.id,
            line_no=1,
            supplier_description="Chicken breast",
            quoted_price=Decimal("0.50"),
            quoted_unit="lb",
            currency="USD",
            canonical_item_id=item.id,
            tax_included=False,
        )
        db.add(quote_line)

        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,
            currency="USD",
            state=NegotiationState.SENT,
            target_price=target_price,
        )
        db.add(negotiation)
        await db.flush()

        sent = NegotiationMessage.new(
            tenant_id=tenant.id,
            negotiation_id=negotiation.id,
            round=negotiation.round,
            direction="out",
            status="sent",
            body="Our ask: $0.50/lb DAP, Net 30.",
            message_id=f"<ask-{uuid4().hex[:8]}@ledgercross.example>",
            sent_at=datetime.now(UTC),
        )
        db.add(sent)
        await db.flush()
        await db.refresh(negotiation, attribute_names=["messages"])

        document = Document.new(
            tenant.id,
            storage_key=f"tenants/{tenant.id}/email/{uuid4()}.eml",
            filename="reply.eml",
            mime="message/rfc822",
            size=10,
            sha256=uuid4().hex,
            source="email",
            kind="email",
            status="received",
            supplier_id=supplier.id,
            message_id=f"<reply-{uuid4().hex[:8]}@meridian.example>",
            meta={
                "text": "See below.",
                "subject": "Re: our ask",
                "in_reply_to": sent.message_id,
                "references": [],
                "original_date": datetime.now(UTC).date().isoformat(),
            },
        )
        db.add(document)
        await db.flush()

    return {"tenant": tenant, "negotiation": negotiation, "document": document}


@pytest.mark.asyncio
async def test_counter_0_468_transitions_to_counter_with_message(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    refs = await _setup(db, "counter", target_price=Decimal("0.40"))
    tenant = cast("Tenant", refs["tenant"])
    negotiation = cast("Negotiation", refs["negotiation"])
    document = cast("Document", refs["document"])
    _patch_classification(
        monkeypatch,
        tenant.id,
        ReplyClassification(
            kind="counter",
            counter_price="0.468",
            currency=None,
            terms_days=30,
            incoterm="DAP",
            tax_included=False,
            confidence=0.95,
            quoted_span="0.468 DAP, Net 30",
        ),
    )

    async with with_tenant(db, tenant.id):
        await classify_reply_job(db, {"document_id": str(document.id)})
        await db.refresh(negotiation)
        message = await db.scalar(
            select(NegotiationMessage).where(
                NegotiationMessage.negotiation_id == negotiation.id,
                NegotiationMessage.direction == "in",
            )
        )

    assert negotiation.state == NegotiationState.COUNTER.value
    assert message is not None
    assert message.classification is not None
    assert message.classification["kind"] == "counter"
    assert Decimal(cast("str", message.classification["counter_price"])) == Decimal("0.468")


@pytest.mark.asyncio
async def test_counter_without_tax_treatment_routes_to_review_as_tax_unknown(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    refs = await _setup(db, "no-tax", target_price=Decimal("0.40"))
    tenant = cast("Tenant", refs["tenant"])
    negotiation = cast("Negotiation", refs["negotiation"])
    document = cast("Document", refs["document"])
    _patch_classification(
        monkeypatch,
        tenant.id,
        ReplyClassification(
            kind="counter",
            counter_price="0.468",
            currency=None,
            terms_days=30,
            incoterm="DAP",
            confidence=0.95,
            quoted_span="0.468 DAP, Net 30",
        ),
    )

    async with with_tenant(db, tenant.id):
        await classify_reply_job(db, {"document_id": str(document.id)})
        await db.refresh(negotiation)
        message = await db.scalar(
            select(NegotiationMessage).where(
                NegotiationMessage.negotiation_id == negotiation.id,
                NegotiationMessage.direction == "in",
            )
        )

    assert negotiation.state == NegotiationState.SUPPLIER_RESPONSE.value
    assert message is not None
    assert message.classification is not None
    assert message.classification["check_reasons"] == ["tax_unknown"]


@pytest.mark.asyncio
async def test_accept_with_span_transitions_to_accept(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    refs = await _setup(db, "accept", target_price=Decimal("0.455"))
    tenant = cast("Tenant", refs["tenant"])
    negotiation = cast("Negotiation", refs["negotiation"])
    document = cast("Document", refs["document"])
    _patch_classification(
        monkeypatch,
        tenant.id,
        ReplyClassification(
            kind="accept",
            counter_price="0.455",
            currency=None,
            terms_days=45,
            incoterm="DAP",
            tax_included=False,
            confidence=0.95,
            quoted_span="0.455 DAP Newark Net 45 confirmed for 120k units",
        ),
    )

    async with with_tenant(db, tenant.id):
        await classify_reply_job(db, {"document_id": str(document.id)})
        await db.refresh(negotiation)

    assert negotiation.state == NegotiationState.ACCEPT.value


@pytest.mark.asyncio
async def test_low_confidence_stays_supplier_response_with_review(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    refs = await _setup(db, "low-confidence", target_price=Decimal("0.468"))
    tenant = cast("Tenant", refs["tenant"])
    negotiation = cast("Negotiation", refs["negotiation"])
    document = cast("Document", refs["document"])
    _patch_classification(
        monkeypatch,
        tenant.id,
        ReplyClassification(
            kind="counter",
            counter_price="0.468",
            currency=None,
            terms_days=30,
            incoterm="DAP",
            confidence=0.5,
            quoted_span="0.468 DAP, Net 30",
        ),
    )

    async with with_tenant(db, tenant.id):
        await classify_reply_job(db, {"document_id": str(document.id)})
        await db.refresh(negotiation)
        message = await db.scalar(
            select(NegotiationMessage).where(
                NegotiationMessage.negotiation_id == negotiation.id,
                NegotiationMessage.direction == "in",
            )
        )
        assert message is not None
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == message.id))

    assert negotiation.state == NegotiationState.SUPPLIER_RESPONSE.value
    assert review is not None
    assert review.kind == "low_confidence_extraction"
    assert review.reason == "reply_classification"
    assert review.subject_type == "negotiation_message"


@pytest.mark.asyncio
async def test_manual_classification_action_applies(
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    client: httpx.AsyncClient,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    refs = await _setup(db, "manual", target_price=Decimal("0.468"))
    tenant = cast("Tenant", refs["tenant"])
    negotiation = cast("Negotiation", refs["negotiation"])
    document = cast("Document", refs["document"])
    _patch_classification(
        monkeypatch,
        tenant.id,
        ReplyClassification(
            kind="counter",
            counter_price="0.468",
            currency=None,
            terms_days=30,
            incoterm="DAP",
            confidence=0.4,
            quoted_span="0.468 DAP, Net 30",
        ),
    )

    async with with_tenant(db, tenant.id):
        await classify_reply_job(db, {"document_id": str(document.id)})
        review = await db.scalar(select(ReviewItem))

    assert review is not None

    response = await client.post(
        f"/review/{review.id}/resolve",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
        json={"action": "classify_reply_manual", "kind": "counter", "counter_price": "0.468"},
    )

    assert response.status_code == 200
    async with with_tenant(db, tenant.id):
        await db.refresh(negotiation)

    assert negotiation.state == NegotiationState.COUNTER.value


__all__: list[str] = []

COVERS = [
    "POST /review/{item_id}/resolve",
]
