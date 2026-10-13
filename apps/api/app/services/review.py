"""Route uncertain pipeline outcomes to, and resolve, the review queue."""

from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.db.base import uuid7
from app.db.guard import current_tenant_id
from app.errors import Conflict, NotFound, ValidationFailed
from app.jobs.queue import enqueue
from app.models.document import Document, DocumentStatus, SupplierMatch, set_status_and_audit
from app.models.item import CatalogItem, ItemPack
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.opportunity import Opportunity
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewItem, ReviewKind, ReviewStatus
from app.models.supplier import ContactSource, Supplier, SupplierContact
from app.rules.types import NormalizedPrice
from app.schemas.review import (
    AcknowledgeAction,
    AttributeSupplierAction,
    ClassifyReplyManualAction,
    ConfirmPackAction,
    ConfirmTaxAction,
    DiscardAction,
    LinkItemAction,
    MarkSenderTrustedAction,
    NoticeSentAction,
    RemoveClaimAction,
    ResolveAction,
)
from app.services.audit import audit, snapshot
from app.services.items import confirm_pack
from app.services.negotiation_fsm import Event, transition


async def route_to_review(  # noqa: PLR0913 -- public routing helper contract
    session: AsyncSession,
    *,
    kind: str,
    subject_type: str,
    subject_id: UUID,
    reason: str,
    dedupe_key: str | None = None,
    payload: dict[str, object] | None = None,
    audience: str = "buyer",
) -> ReviewItem:
    """Insert or update one review item in the caller's tenant context.

    ``payload`` contains machine-readable context for the reviewer; the human
    action remains separately recorded in ``resolution``.
    """

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("route_to_review requires tenant context")
    key = dedupe_key or f"{kind}:{subject_type}:{subject_id}"
    statement = (
        insert(ReviewItem)
        .values(
            id=uuid7(),
            tenant_id=tenant_id,
            kind=kind,
            subject_type=subject_type,
            subject_id=subject_id,
            reason=reason,
            dedupe_key=key,
            audience=audience,
            payload=payload,
        )
        .on_conflict_do_update(
            index_elements=[ReviewItem.tenant_id, ReviewItem.dedupe_key],
            set_={"reason": reason, "payload": payload, "updated_at": func.now()},
        )
        .returning(ReviewItem)
    )
    result = await session.execute(statement)
    item = result.scalar_one()
    await session.refresh(item)
    return item


def _invalid_action(item: ReviewItem, action: ResolveAction) -> ValidationFailed:
    return ValidationFailed(
        f"Action {action.action!r} is not valid for review kind {item.kind!r}",
        type="review_action_invalid",
        title="Review action is invalid",
    )


async def _enqueue_normalization(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    canonical_item_id: UUID | None = None,
    supplier_id: UUID | None = None,
) -> None:
    del tenant_id
    if canonical_item_id is None and supplier_id is None:
        raise RuntimeError("normalization requires a canonical item or supplier")
    # Import lazily: the normalization job imports this module to route review
    # items, while review resolution imports this service to enqueue reruns.
    from app.services.normalization import enqueue_renormalize  # noqa: PLC0415

    await enqueue_renormalize(
        session,
        canonical_item_id=canonical_item_id,
        supplier_id=supplier_id,
    )


async def _packless_catalog_item(session: AsyncSession, item: ReviewItem) -> CatalogItem | None:
    """The supplier item whose rows a pack review without a pack is about (#759)."""

    if item.subject_type == "catalog_item":
        catalog_item: CatalogItem | None = await session.scalar(
            select(CatalogItem).where(CatalogItem.id == item.subject_id)
        )
        return catalog_item
    # Opened on the canonical item before #759: unambiguous only when exactly
    # one of its supplier items has no pack.
    packless = (
        await session.scalars(
            select(CatalogItem)
            .where(
                CatalogItem.canonical_item_id == item.subject_id,
                CatalogItem.item_pack_id.is_(None),
            )
            .limit(2)
        )
    ).all()
    return packless[0] if len(packless) == 1 else None


async def _confirm_pack(
    session: AsyncSession,
    item: ReviewItem,
    action: ConfirmPackAction,
    actor: Principal,
) -> None:
    if item.subject_type == "item_pack":
        pack = await session.scalar(select(ItemPack).where(ItemPack.id == item.subject_id))
        if pack is None:
            raise NotFound(f"Item pack {item.subject_id} was not found")
        await confirm_pack(session, actor, pack.id, action.units_per_pack)
        await _enqueue_normalization(
            session, item.tenant_id, canonical_item_id=pack.canonical_item_id
        )
        return
    if item.subject_type not in {"catalog_item", "canonical_item"}:
        raise _invalid_action(item, action)
    catalog_item = await _packless_catalog_item(session, item)
    if catalog_item is None:
        raise ValidationFailed(
            "Not exactly one supplier item of this canonical item lacks a pack, "
            "so the units cannot be applied to one of them",
            type="review_pack_subject_ambiguous",
            title="No single supplier item lacks a pack",
        )
    if action.units_per_pack is None:
        raise ValidationFailed(
            "confirm_pack for a supplier item requires units_per_pack",
            type="review_pack_units_missing",
            title="Units per pack are required",
        )
    # Imported lazily because matching routes uncertainty through this module.
    from app.services.item_mapping import confirm_supplier_pack  # noqa: PLC0415

    await confirm_supplier_pack(session, catalog_item, action.units_per_pack, actor)


async def _confirm_tax(
    session: AsyncSession,
    item: ReviewItem,
    action: ConfirmTaxAction,
) -> None:
    if item.subject_type != "quote_line":
        raise _invalid_action(item, action)
    if action.tax_included is None and action.tax_rate is None:
        raise ValidationFailed(
            "confirm_tax requires tax_included or tax_rate",
            type="review_tax_missing",
            title="Tax treatment is incomplete",
        )
    if action.tax_included is True and action.tax_rate is None:
        # An included-tax price cannot be reduced to ex-tax without the rate,
        # so the line would stay tax_unresolved with no review item left.
        raise ValidationFailed(
            "confirm_tax with tax_included requires tax_rate",
            type="review_tax_rate_missing",
            title="Tax rate is required when tax is included",
        )
    line = await session.scalar(select(QuoteLine).where(QuoteLine.id == item.subject_id))
    if line is None:
        raise NotFound(f"Quote line {item.subject_id} was not found")
    if action.tax_included is not None:
        line.tax_included = action.tax_included
    if action.tax_rate is not None:
        line.tax_rate = action.tax_rate
    await session.flush()
    if line.canonical_item_id is not None:
        await _enqueue_normalization(
            session,
            item.tenant_id,
            canonical_item_id=line.canonical_item_id,
        )
    else:
        quote = await session.get(SupplierQuote, line.supplier_quote_id)
        if quote is not None:
            await _enqueue_normalization(session, item.tenant_id, supplier_id=quote.supplier_id)


async def _attribute_supplier(
    session: AsyncSession,
    item: ReviewItem,
    action: AttributeSupplierAction,
) -> None:
    if item.subject_type != "document":
        raise _invalid_action(item, action)
    document = await session.scalar(select(Document).where(Document.id == item.subject_id))
    if document is None:
        raise NotFound(f"Document {item.subject_id} was not found")
    supplier = await session.scalar(select(Supplier).where(Supplier.id == action.supplier_id))
    if supplier is None:
        raise NotFound(f"Supplier {action.supplier_id} was not found")
    document.supplier_id = supplier.id
    document.meta = {**document.meta, "supplier_match": SupplierMatch.BUYER.value}
    await session.flush()


async def _mark_sender_trusted(
    session: AsyncSession,
    item: ReviewItem,
    action: MarkSenderTrustedAction,
    actor: Principal,
) -> None:
    if item.subject_type != "document":
        raise _invalid_action(item, action)
    document = await session.scalar(select(Document).where(Document.id == item.subject_id))
    if document is None:
        raise NotFound(f"Document {item.subject_id} was not found")
    supplier = await session.scalar(select(Supplier).where(Supplier.id == action.supplier_id))
    if supplier is None:
        raise NotFound(f"Supplier {action.supplier_id} was not found")

    document.sender_status = "verified"
    document.supplier_id = supplier.id
    document.meta = {**document.meta, "supplier_match": SupplierMatch.BUYER.value}
    await set_status_and_audit(
        session,
        document,
        DocumentStatus.RECEIVED,
        reason="sender_mismatch resolved: mark_sender_trusted",
        actor=actor,
    )

    original_from = document.meta.get("original_from")
    if isinstance(original_from, dict) and "address" in original_from:
        addr = str(original_from["address"]).strip().lower()
        if addr:
            display_name = str(original_from.get("display_name") or "").strip() or None
            contact = SupplierContact.new(
                tenant_id=item.tenant_id,
                supplier_id=supplier.id,
                email=addr,
                name=display_name,
                source=ContactSource.EMAIL,
            )
            try:
                async with session.begin_nested():
                    session.add(contact)
                    await session.flush()
            except IntegrityError:
                pass

    await enqueue(
        session,
        "parse_document",
        {"document_id": str(document.id)},
        idempotency_key=f"parse_document:{document.id}:retry",
        tenant_id=item.tenant_id,
    )
    await session.flush()


async def _apply_manual_classification(
    session: AsyncSession,
    item: ReviewItem,
    action: ClassifyReplyManualAction,
    actor: Principal,
) -> None:
    if item.subject_type != "negotiation_message":
        raise _invalid_action(item, action)
    message = await session.get(NegotiationMessage, item.subject_id)
    if message is None:
        raise NotFound(f"Negotiation message {item.subject_id} was not found")
    negotiation = await session.get(Negotiation, message.negotiation_id)
    if negotiation is None:
        raise NotFound(f"Negotiation {message.negotiation_id} was not found")

    # Import lazily: the classify_reply job imports this module to route
    # review items, while manual resolution imports the job's normalization
    # helper to land on the same landed price the automated path would use.
    from app.jobs.classify_reply import normalize_reply_price  # noqa: PLC0415

    kind_event = {
        "accept": Event.CLASSIFY_ACCEPT,
        "counter": Event.CLASSIFY_COUNTER,
        "reject": Event.CLASSIFY_REJECT,
    }

    classification: dict[str, object] = {"kind": action.kind, "source": "manual"}
    if action.currency is not None:
        classification["currency"] = action.currency
    if action.terms_days is not None:
        classification["terms_days"] = action.terms_days
    if action.incoterm is not None:
        classification["incoterm"] = action.incoterm
    if action.counter_price is not None:
        currency = action.currency or negotiation.currency
        normalized = await normalize_reply_price(
            session,
            negotiation,
            action.counter_price,
            currency,
            datetime.now(UTC).date(),
            action.incoterm,
            None,
        )
        classification["counter_price"] = (
            str(normalized.landed_unit_price)
            if isinstance(normalized, NormalizedPrice)
            else str(action.counter_price)
        )
    message.classification = classification
    await session.flush()

    event = kind_event.get(action.kind)
    if event is not None:
        await transition(session, negotiation, event, actor, message=message)


async def _remove_claim(
    session: AsyncSession,
    item: ReviewItem,
    action: RemoveClaimAction,
    actor: Principal,
) -> None:
    if item.subject_type != "negotiation_message":
        raise _invalid_action(item, action)
    message = await session.get(NegotiationMessage, item.subject_id)
    if message is None:
        raise NotFound(f"Negotiation message {item.subject_id} was not found")

    # Import lazily: app.services.drafts imports app.services.firewall, which
    # imports this module for route_to_review -- a top-level import here
    # would cycle.
    from app.services import drafts  # noqa: PLC0415

    await drafts.remove_claim(session, message, action.claim_text, actor)


async def _link_item(
    session: AsyncSession,
    item: ReviewItem,
    action: LinkItemAction,
    actor: Principal,
) -> None:
    if item.subject_type != "catalog_item":
        raise _invalid_action(item, action)
    catalog_item = await session.scalar(
        select(CatalogItem).where(CatalogItem.id == item.subject_id)
    )
    if catalog_item is None:
        raise NotFound(f"Catalog item {item.subject_id} was not found")

    # Imported lazily because matching routes uncertainty through this module.
    from app.services.item_mapping import map_catalog_item  # noqa: PLC0415

    await map_catalog_item(
        session,
        catalog_item,
        canonical_item_id=action.canonical_item_id,
        create_item=action.create_item,
        actor=actor,
        item_pack_id=action.item_pack_id,
        new_pack=action.new_pack,
    )


async def _acknowledge_baseline_change(
    session: AsyncSession, item: ReviewItem, actor: Principal
) -> None:
    """The buyer saw the saving no longer holds; submit and send may proceed (#623)."""

    opportunity = await session.get(Opportunity, item.subject_id)
    if opportunity is None:
        raise NotFound(f"Opportunity {item.subject_id} was not found")
    before = snapshot(opportunity)
    opportunity.baseline_changed_at = None
    await session.flush()
    await audit(
        session,
        action="opportunity.baseline_change_acknowledged",
        entity_type="opportunity",
        entity_id=opportunity.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(opportunity)),
        actor=actor,
    )


async def resolve(
    session: AsyncSession,
    item: ReviewItem,
    action: ResolveAction,
    actor: Principal,
) -> ReviewItem:
    """Apply one typed human action and resolve or dismiss the item."""

    if item.status != ReviewStatus.OPEN.value:
        raise Conflict(
            f"Review item {item.id} is already {item.status}",
            type="review_not_open",
            title="Review item is not open",
        )

    kinds_by_action: dict[str, tuple[str, ...] | None] = {
        "confirm_pack": (ReviewKind.PACK_UNRESOLVED.value,),
        "confirm_tax": (ReviewKind.TAX_UNRESOLVED.value,),
        "attribute_supplier": (ReviewKind.SENDER_MISMATCH.value,),
        "mark_sender_trusted": (ReviewKind.SENDER_MISMATCH.value,),
        "classify_reply_manual": (ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,),
        "remove_claim": (ReviewKind.FIREWALL_BLOCKED.value, ReviewKind.FABRICATED_NUMBER.value),
        "link_item": (ReviewKind.ITEM_MATCH.value,),
        "acknowledge": (
            ReviewKind.CONTRACT_RENEWAL.value,
            ReviewKind.CONTRACT_EXPIRY.value,
            ReviewKind.BASELINE_CHANGED.value,
        ),
        "notice_sent": (ReviewKind.CONTRACT_RENEWAL.value,),
        "discard": None,
    }
    valid_kinds = kinds_by_action[action.action]
    if valid_kinds is not None and item.kind not in valid_kinds:
        raise _invalid_action(item, action)

    before = snapshot(item)
    if isinstance(action, ConfirmPackAction):
        await _confirm_pack(session, item, action, actor)
    elif isinstance(action, ConfirmTaxAction):
        await _confirm_tax(session, item, action)
    elif isinstance(action, AttributeSupplierAction):
        await _attribute_supplier(session, item, action)
    elif isinstance(action, MarkSenderTrustedAction):
        await _mark_sender_trusted(session, item, action, actor)
    elif isinstance(action, ClassifyReplyManualAction):
        await _apply_manual_classification(session, item, action, actor)
    elif isinstance(action, RemoveClaimAction):
        await _remove_claim(session, item, action, actor)
    elif isinstance(action, LinkItemAction):
        await _link_item(session, item, action, actor)
    elif isinstance(action, AcknowledgeAction) and item.kind == ReviewKind.BASELINE_CHANGED:
        await _acknowledge_baseline_change(session, item, actor)
    elif isinstance(action, (AcknowledgeAction, NoticeSentAction, DiscardAction)):
        pass

    item.resolution = cast("dict[str, object]", action.model_dump(mode="json"))
    item.resolved_by = actor.user_id
    item.resolved_at = datetime.now(UTC)
    item.status = (
        ReviewStatus.DISMISSED.value
        if isinstance(action, DiscardAction)
        else ReviewStatus.RESOLVED.value
    )
    await session.flush()
    await session.refresh(item)
    await audit(
        session,
        action="review.resolved",
        entity_type="review_item",
        entity_id=item.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(item)),
        actor=actor,
    )
    await session.flush()
    await session.refresh(item)
    return item


async def reopen(session: AsyncSession, item: ReviewItem, actor: Principal) -> ReviewItem:
    """Ask a dismissed item-match question again while its supplier line is unmatched (#800).

    Dismissing it left the line with no open question, so nothing would match it.
    """

    if item.kind != ReviewKind.ITEM_MATCH.value or item.status != ReviewStatus.DISMISSED.value:
        raise Conflict(
            f"Review item {item.id} is a {item.status} {item.kind}, not a dismissed item match",
            type="review_not_reopenable",
            title="Only a dismissed item match can be asked again",
        )
    line = await session.get(CatalogItem, item.subject_id)
    if line is None or line.canonical_item_id is not None:
        raise Conflict(
            f"Supplier line {item.subject_id} is already matched or gone",
            type="review_subject_matched",
            title="This supplier line is already matched",
        )
    before = snapshot(item)
    item.status = ReviewStatus.OPEN.value
    item.resolution = None
    item.resolved_by = None
    item.resolved_at = None
    await session.flush()
    await session.refresh(item)
    await audit(
        session,
        action="review.reopened",
        entity_type="review_item",
        entity_id=item.id,
        before=cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(item)),
        actor=actor,
    )
    await session.flush()
    return item


__all__ = ["reopen", "resolve", "route_to_review"]
