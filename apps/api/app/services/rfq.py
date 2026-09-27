"""Create an RFQ from a purchase request and draft one message per supplier.

Autonomy level 1 (#232): every quantity, unit, date and site in a draft comes
straight from the RFQ's own Decimal/date rows, rendered by the Jinja template
``app/templates/rfq_email.txt``. The model, called only when the buyer wrote
``notes``, never sees those values at all (``app/ai/rfq_wording.py``) and
``app/rules/rfq_wording_checks.py`` is the deterministic gate that refuses a
draft if the model's wording states a number the buyer never wrote (golden
rule 6). No draft is ever sent from here: it is stored as a ``draft``
``negotiation_message`` for the buyer's own ``mailto:`` handoff
(``app/tools/send.py``).
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import cast
from uuid import UUID

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.provider import Provider
from app.ai.rfq_wording import draft_wording
from app.errors import ValidationFailed
from app.models.item import CanonicalItem, CatalogItem
from app.models.negotiation import NegotiationMessage
from app.models.purchase import PurchaseRequest
from app.models.rfq import Rfq, RfqLine
from app.models.site import Site
from app.models.supplier import Supplier
from app.rules.rfq_wording_checks import numbers_not_in_source
from app.services.audit import Actor, audit, snapshot
from app.tools.send import mailto_url

__all__ = [
    "RfqDraftView",
    "create_rfq",
    "draft_view",
    "eligible_suppliers",
    "reference_token",
]

_ACTIVITY_WINDOW_DAYS = 730  # ~24 months, golden rule 6's "unresolved history" floor.
_MAILTO_BODY_LIMIT = 2000

_ENV = Environment(
    loader=FileSystemLoader(str(Path(__file__).parents[1] / "templates")),
    autoescape=select_autoescape(disabled_extensions=("txt",), default=False),
    trim_blocks=True,
    lstrip_blocks=True,
)


@dataclass(frozen=True, slots=True)
class RfqDraftView:
    """A drafted supplier message plus the fields recomputed at read time."""

    message: NegotiationMessage
    to: str
    subject: str
    mailto_url: str | None


def reference_token(rfq_id: UUID) -> str:
    """The reply-linking token later issues (#257) match on: ``RFQ-<id short>``."""

    return f"RFQ-{rfq_id.hex[:8]}"


def _subject(rfq_id: UUID, tenant_name: str) -> str:
    return f"RFQ {reference_token(rfq_id)} from {tenant_name}"


async def eligible_suppliers(
    session: AsyncSession,
    tenant_id: UUID,
    canonical_item_ids: set[UUID],
    buyer_supplier_ids: set[UUID],
    *,
    now: datetime | None = None,
) -> list[Supplier]:
    """Suppliers with a recent catalog entry for every item, union the buyer's own picks.

    "Recent" means the catalog mapping itself was touched within the last 24
    months (``CatalogItem.updated_at``): the only activity signal the model
    carries, since suppliers this seldom get no invoice or PO of their own.
    """

    catalog_supplier_ids: set[UUID] = set()
    if canonical_item_ids:
        cutoff = (now or datetime.now(UTC)) - timedelta(days=_ACTIVITY_WINDOW_DAYS)
        rows = (
            await session.execute(
                select(CatalogItem.supplier_id, CatalogItem.canonical_item_id).where(
                    CatalogItem.tenant_id == tenant_id,
                    CatalogItem.canonical_item_id.in_(canonical_item_ids),
                    CatalogItem.updated_at >= cutoff,
                )
            )
        ).all()
        by_supplier: dict[UUID, set[UUID]] = {}
        for supplier_id, canonical_item_id in rows:
            by_supplier.setdefault(supplier_id, set()).add(canonical_item_id)
        catalog_supplier_ids = {
            supplier_id for supplier_id, items in by_supplier.items() if items >= canonical_item_ids
        }

    all_ids = catalog_supplier_ids | buyer_supplier_ids
    if not all_ids:
        return []
    return list(
        (
            await session.scalars(
                select(Supplier).where(Supplier.tenant_id == tenant_id, Supplier.id.in_(all_ids))
            )
        ).all()
    )


async def _canonical_items(session: AsyncSession, ids: set[UUID]) -> dict[UUID, CanonicalItem]:
    if not ids:
        return {}
    items = (await session.scalars(select(CanonicalItem).where(CanonicalItem.id.in_(ids)))).all()
    return {item.id: item for item in items}


async def _site_names(session: AsyncSession, ids: set[UUID]) -> dict[UUID, str]:
    if not ids:
        return {}
    sites = (await session.scalars(select(Site).where(Site.id.in_(ids)))).all()
    return {site.id: site.name for site in sites}


async def _render_numeric_block(
    session: AsyncSession,
    *,
    reference: str,
    tenant_name: str,
    lines: list[RfqLine],
    due_at: date | None,
) -> str:
    items = await _canonical_items(session, {line.canonical_item_id for line in lines})
    site_names = await _site_names(
        session, {line.site_id for line in lines if line.site_id is not None}
    )
    rendered_lines = [
        {
            "name": items[line.canonical_item_id].name,
            "quantity": str(line.quantity),
            "unit": line.unit,
            "site": site_names.get(line.site_id) if line.site_id is not None else None,
        }
        for line in lines
    ]
    template = _ENV.get_template("rfq_email.txt")
    return template.render(
        reference=reference,
        tenant_name=tenant_name,
        due_at=due_at.isoformat() if due_at is not None else None,
        lines=rendered_lines,
    )


async def draft_rfq_messages(  # noqa: PLR0913 -- every keyword is a distinct draft-rendering input
    session: AsyncSession,
    *,
    rfq: Rfq,
    suppliers: list[Supplier],
    notes: str | None,
    tenant_name: str,
    actor: Actor,
    provider: Provider,
) -> list[NegotiationMessage]:
    """Render one shared body, then store it as a draft per not-yet-drafted supplier."""

    reference = reference_token(rfq.id)
    numeric_block = await _render_numeric_block(
        session,
        reference=reference,
        tenant_name=tenant_name,
        lines=rfq.lines,
        due_at=rfq.due_at,
    )

    body = numeric_block
    if notes:
        result = await draft_wording(provider, notes, subject_id=rfq.id)
        offending = numbers_not_in_source(result.value.body, f"{notes}\n{numeric_block}")
        if offending:
            raise ValidationFailed(
                "The model's RFQ wording introduced a number the buyer's notes did not contain",
                type="rfq_wording_invented_number",
                title="RFQ wording introduced a number",
            )
        body = f"{result.value.body}\n\n{numeric_block}"
        await audit(
            session,
            action="rfq.wording",
            entity_type="rfq",
            entity_id=rfq.id,
            after=cast("dict[str, object]", {"model": result.model}),
            actor=actor,
        )

    messages: list[NegotiationMessage] = []
    for supplier in suppliers:
        existing = await session.scalar(
            select(NegotiationMessage).where(
                NegotiationMessage.rfq_id == rfq.id,
                NegotiationMessage.supplier_id == supplier.id,
            )
        )
        if existing is not None:
            messages.append(existing)
            continue
        message = NegotiationMessage.new(
            tenant_id=rfq.tenant_id,
            rfq_id=rfq.id,
            supplier_id=supplier.id,
            round=1,
            direction="out",
            status="draft",
            body=body,
        )
        session.add(message)
        await session.flush()
        await audit(
            session,
            action="negotiation_message.create",
            entity_type="negotiation_message",
            entity_id=message.id,
            after=cast("dict[str, object]", snapshot(message)),
            actor=actor,
        )
        messages.append(message)
    return messages


async def create_rfq(  # noqa: PLR0913 -- every keyword is a distinct creation input
    session: AsyncSession,
    *,
    tenant_id: UUID,
    tenant_name: str,
    request: PurchaseRequest,
    supplier_ids: list[UUID],
    needed_by: date | None,
    notes: str | None,
    provider: Provider,
    actor: Actor,
) -> Rfq:
    """Create an RFQ and lines from ``request``, then draft one message per supplier."""

    if not request.lines:
        raise ValidationFailed(
            f"Purchase request {request.id} has no lines to request a quote for",
            type="purchase_request_empty",
            title="Purchase request has no lines",
        )
    if any(line.canonical_item_id is None for line in request.lines):
        raise ValidationFailed(
            f"Purchase request {request.id} has a line with no canonical item",
            type="purchase_request_line_uncanonicalized",
            title="Purchase request line has no canonical item",
        )

    rfq = Rfq.new(
        tenant_id=tenant_id,
        title=f"RFQ for purchase request {request.id}",
        purchase_request_id=request.id,
        due_at=needed_by or request.needed_by,
    )
    session.add(rfq)
    await session.flush()
    for line_no, line in enumerate(request.lines, start=1):
        session.add(
            RfqLine.new(
                tenant_id=tenant_id,
                rfq_id=rfq.id,
                line_no=line_no,
                canonical_item_id=cast("UUID", line.canonical_item_id),
                quantity=line.quantity,
                unit=line.unit,
                site_id=line.site_id,
            )
        )
    await session.flush()
    await session.refresh(rfq)
    await audit(
        session,
        action="rfq.create",
        entity_type="rfq",
        entity_id=rfq.id,
        after=cast("dict[str, object]", snapshot(rfq)),
        actor=actor,
    )

    canonical_item_ids = {line.canonical_item_id for line in rfq.lines}
    suppliers = await eligible_suppliers(session, tenant_id, canonical_item_ids, set(supplier_ids))
    await draft_rfq_messages(
        session,
        rfq=rfq,
        suppliers=suppliers,
        notes=notes,
        tenant_name=tenant_name,
        actor=actor,
        provider=provider,
    )
    await session.flush()
    return rfq


async def draft_view(
    session: AsyncSession, message: NegotiationMessage, tenant_name: str
) -> RfqDraftView:
    """Recompute a draft's ``to``, ``subject`` and ``mailto:`` at read time.

    Nothing here is persisted (mirrors ``app/tools/send.py``'s own
    ``_to_address``): the supplier's contact can change after the draft was
    written, so the address is always looked up fresh.
    """

    supplier = await session.get(Supplier, message.supplier_id)
    to = supplier.contacts[0].email if supplier is not None and supplier.contacts else ""
    subject = _subject(cast("UUID", message.rfq_id), tenant_name)
    mailto = None
    if len(message.body) <= _MAILTO_BODY_LIMIT:
        mailto = mailto_url(to=to, subject=subject, body=message.body)
    return RfqDraftView(message=message, to=to, subject=subject, mailto_url=mailto)
