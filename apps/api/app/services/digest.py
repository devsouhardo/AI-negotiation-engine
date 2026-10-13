"""Build and render the weekly buyer digest (#268).

``build`` is pure data from the opportunity, approval, negotiation and
savings services: every number here is one the ledger already holds. The
renderers are plain Python rather than a template engine: the email is a
dozen lines, the text part mirrors the HTML part, and no image or tracking
pixel ever appears. This mail goes to APRON's own users, never a supplier.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from html import escape
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.guard import current_tenant_id
from app.models.approval import Approval, ApprovalStatus
from app.models.evidence import EvidenceSubjectType
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState
from app.models.opportunity import Opportunity, OpportunityConfidence, OpportunityStatus
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.models.tenant_settings import TenantSettings
from app.rules.display import price
from app.rules.savings import format_money
from app.services import savings_analytics
from app.services.evidence import build_chain
from app.services.opportunities import title_for

_TOP_N = 5
_LISTED_CONFIDENCE = (OpportunityConfidence.VERIFIED.value, OpportunityConfidence.PROBABLE.value)


@dataclass(frozen=True, slots=True)
class DigestOpportunity:
    id: UUID
    title: str
    confidence: str
    identified_savings: Decimal
    currency: str
    evidence: str
    url: str


@dataclass(frozen=True, slots=True)
class Waiting:
    kind: str  # approval | counter
    text: str
    url: str


@dataclass(frozen=True, slots=True)
class Digest:
    to_name: str
    to_email: str
    from_address: str
    tenant_name: str
    # The week reported on, as the email's header reads it: "Oct 5 to Oct 11, 2026".
    week: str
    subject: str
    opportunities: list[DigestOpportunity]
    waiting: list[Waiting]
    realized_this_month: Decimal | None
    agreed_not_invoiced: Decimal | None
    currency: str
    base_url: str

    @property
    def has_content(self) -> bool:
        return bool(self.opportunities or self.waiting)


def iso_week(now: datetime) -> str:
    """``2026-W39``: the idempotency unit for one digest."""

    calendar = now.date().isocalendar()
    return f"{calendar.year}-W{calendar.week:02d}"


def week_label(now: datetime, timezone: str = "UTC") -> str:
    """``Oct 5 to Oct 11, 2026``: the Monday to Sunday week before ``now``'s, in the
    tenant's timezone. The Monday job reports the week just ended, and a preview later
    in the week reads the same week as the email that went out."""

    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    today = now.astimezone(zone).date()
    end = today - timedelta(days=today.weekday() + 1)
    start = end - timedelta(days=6)
    first = f"{start:%b} {start.day}" + ("" if start.year == end.year else f", {start.year}")
    return f"{first} to {end:%b} {end.day}, {end.year}"


def _money(amount: Decimal | None, currency: str) -> str:
    if amount is None:
        return f"unavailable (no FX rate into {currency})"
    return f"{format_money(amount, currency)} {currency}"


def _subject(opportunities: list[DigestOpportunity], approvals_waiting: int) -> str:
    currencies = {row.currency for row in opportunities}
    if not opportunities:
        head = "No new savings"
    else:
        head = f"{len(opportunities)} saving{'' if len(opportunities) == 1 else 's'}"
    if opportunities and len(currencies) == 1:
        total = sum((row.identified_savings for row in opportunities), Decimal(0))
        head += f" worth {_money(total, currencies.pop())} a year"
    if approvals_waiting:
        head += f" · {approvals_waiting} approval{'' if approvals_waiting == 1 else 's'} waiting"
    return head


async def _top_opportunities(
    session: AsyncSession, tenant_id: UUID, base_url: str
) -> list[DigestOpportunity]:
    rows = (
        await session.execute(
            select(Opportunity, Supplier, CanonicalItem)
            .join(Supplier, Supplier.id == Opportunity.supplier_id)
            .outerjoin(CanonicalItem, CanonicalItem.id == Opportunity.canonical_item_id)
            .where(
                Opportunity.tenant_id == tenant_id,
                Opportunity.status == OpportunityStatus.OPEN.value,
                Opportunity.confidence.in_(_LISTED_CONFIDENCE),
                Opportunity.identified_savings.is_not(None),
            )
            .order_by(Opportunity.identified_savings.desc(), Opportunity.id)
            .limit(_TOP_N)
        )
    ).all()
    result: list[DigestOpportunity] = []
    for opportunity, supplier, item in rows:
        chain = await build_chain(session, EvidenceSubjectType.OPPORTUNITY, opportunity.id)
        item_name = item.name if item is not None else "unknown item"
        result.append(
            DigestOpportunity(
                id=opportunity.id,
                title=title_for(opportunity.kind, item_name, supplier.name),
                confidence=opportunity.confidence,
                identified_savings=opportunity.identified_savings or Decimal(0),
                currency=opportunity.currency,
                evidence=chain[-1].quoted_text if chain else "",
                # The web opens one opportunity through the list route (#609).
                url=f"{base_url}/opportunities?id={opportunity.id}",
            )
        )
    return result


async def _waiting(session: AsyncSession, tenant_id: UUID, base_url: str) -> list[Waiting]:
    approvals = (
        await session.execute(
            select(Approval, AppUser)
            .join(AppUser, AppUser.id == Approval.requested_by)
            .where(
                Approval.tenant_id == tenant_id,
                Approval.status == ApprovalStatus.PENDING.value,
            )
            .order_by(Approval.created_at)
        )
    ).all()
    result = [
        Waiting(
            kind="approval",
            text=(
                f"{approval.risk_tier.title()}-risk approval requested by "
                f"{requester.name or requester.email}"
                + (f": {approval.reason}" if approval.reason.strip() else "")
            ),
            url=f"{base_url}/approvals",
        )
        for approval, requester in approvals
    ]
    counters = (
        await session.execute(
            select(Negotiation, Supplier, CanonicalItem)
            .join(Supplier, Supplier.id == Negotiation.supplier_id)
            .join(CanonicalItem, CanonicalItem.id == Negotiation.canonical_item_id)
            .where(
                Negotiation.tenant_id == tenant_id,
                Negotiation.state == NegotiationState.COUNTER.value,
            )
            .order_by(Negotiation.updated_at)
        )
    ).all()
    for negotiation, supplier, item in counters:
        message = await session.scalar(
            select(NegotiationMessage)
            .where(
                NegotiationMessage.negotiation_id == negotiation.id,
                NegotiationMessage.direction == "in",
            )
            .order_by(NegotiationMessage.created_at.desc(), NegotiationMessage.id.desc())
            .limit(1)
        )
        raw_price = (message.classification or {}).get("counter_price") if message else None
        at = (
            f" at {price(Decimal(raw_price))} {negotiation.currency}"
            if isinstance(raw_price, str)
            else ""
        )
        result.append(
            Waiting(
                kind="counter",
                text=f"{supplier.name} countered{at} on {item.name}",
                url=f"{base_url}/negotiations/{negotiation.id}",
            )
        )
    return result


async def build(session: AsyncSession, user: AppUser, *, now: datetime | None = None) -> Digest:
    """Everything one member's digest says this week, as data."""

    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        raise RuntimeError("digest.build requires a tenant context")
    settings = get_settings()
    base_url = settings.WEB_BASE_URL.rstrip("/")
    moment = now or datetime.now(UTC)
    tenant = await session.get(Tenant, tenant_id)
    timezone = await session.scalar(
        select(TenantSettings.timezone).where(TenantSettings.tenant_id == tenant_id)
    )

    opportunities = await _top_opportunities(session, tenant_id, base_url)
    waiting = await _waiting(session, tenant_id, base_url)
    month_start = moment.date().replace(day=1)
    summary = await savings_analytics.summary(
        session, period_from=month_start, period_to=moment.date()
    )
    return Digest(
        to_name=user.name or user.email,
        to_email=user.email,
        from_address=settings.DIGEST_FROM or "digest (DIGEST_FROM not configured)",
        tenant_name=tenant.name if tenant is not None else "",
        week=week_label(moment, timezone or "UTC"),
        subject=_subject(opportunities, sum(1 for row in waiting if row.kind == "approval")),
        opportunities=opportunities,
        waiting=waiting,
        realized_this_month=summary.realized,
        agreed_not_invoiced=await savings_analytics.agreed_not_invoiced(session),
        currency=summary.currency,
        base_url=base_url,
    )


def render_text(digest: Digest) -> str:
    """The plain-text part; the HTML part says exactly this."""

    lines = [
        f"Subject: {digest.subject}",
        "",
        f"{digest.to_name}, here is what changed at {digest.tenant_name} this week.",
        "",
    ]
    for index, row in enumerate(digest.opportunities, start=1):
        lines += [
            f"{index}. {row.title} [{row.confidence}]",
            f"   About {_money(row.identified_savings, row.currency)} a year",
            f"   {row.evidence}",
            f"   Review in APRON: {row.url}",
            "",
        ]
    lines.append("Waiting on you")
    if digest.waiting:
        lines += [f"- {row.text} ({row.url})" for row in digest.waiting]
    else:
        lines.append("- Nothing is waiting on you.")
    lines += [
        "",
        "Realized this month",
        f"{_money(digest.realized_this_month, digest.currency)} confirmed on invoices. "
        f"Agreed but not yet invoiced: {_money(digest.agreed_not_invoiced, digest.currency)}.",
        "",
        "You get this because the weekly digest is on for your workspace. "
        f"Manage in APRON: {digest.base_url}/digest",
    ]
    return "\n".join(lines)


def render_html(digest: Digest) -> str:
    """Dense, black, no images: the mock's Weekly digest screen as an email."""

    e = escape
    parts = [
        "<!doctype html>",
        '<html><head><meta charset="utf-8">',
        f"<title>{e(digest.subject)}</title></head>",
        '<body style="margin:0;padding:16px;background:#000;color:#fff;'
        'font:14px/1.45 -apple-system,Segoe UI,Helvetica,Arial,sans-serif">',
        '<div style="max-width:640px">',
        '<div style="color:#9a9a9a;font-size:12px;margin-bottom:12px">Weekly digest</div>',
        f'<p style="margin:0 0 10px">{e(digest.to_name)}, here is what changed at '
        f"{e(digest.tenant_name)} this week.</p>",
    ]
    for index, row in enumerate(digest.opportunities, start=1):
        parts.append(
            '<div style="border-top:1px solid #262626;padding:8px 0">'
            f"<b>{index}. {e(row.title)}</b> "
            f'<span style="font-size:12px;color:#9a9a9a">{e(row.confidence)}</span>'
            f'<div style="color:#c8c8c8">About '
            f"{e(_money(row.identified_savings, row.currency))} a year</div>"
            f'<div style="color:#9a9a9a;font-size:12px">{e(row.evidence)}</div>'
            f'<div><a href="{e(row.url)}" style="color:#fff">Review in APRON</a></div>'
            "</div>"
        )
    parts.append('<div style="border-top:1px solid #262626;padding:8px 0"><b>Waiting on you</b>')
    if digest.waiting:
        parts += [
            f'<div style="color:#c8c8c8">{e(row.text)}. '
            f'<a href="{e(row.url)}" style="color:#fff">Open</a></div>'
            for row in digest.waiting
        ]
    else:
        parts.append('<div style="color:#c8c8c8">Nothing is waiting on you.</div>')
    parts += [
        "</div>",
        '<div style="border-top:1px solid #262626;padding:8px 0"><b>Realized this month</b>'
        f'<div style="color:#c8c8c8">{e(_money(digest.realized_this_month, digest.currency))} '
        "confirmed on invoices. Agreed but not yet invoiced: "
        f"{e(_money(digest.agreed_not_invoiced, digest.currency))}.</div></div>",
        '<div style="color:#9a9a9a;font-size:12px;margin-top:10px">You get this because the '
        "weekly digest is on for your workspace. "
        f'<a href="{e(digest.base_url)}/digest" style="color:#fff">Manage in APRON</a>.</div>',
        "</div></body></html>",
    ]
    return "".join(parts)


__all__ = [
    "Digest",
    "DigestOpportunity",
    "Waiting",
    "build",
    "iso_week",
    "render_html",
    "render_text",
    "week_label",
]
