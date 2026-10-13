"""Digest preview for the caller and the caller's own opt-out (#268)."""

from datetime import UTC, datetime
from typing import Annotated, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter  # type: ignore[import-untyped]
from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_role
from app.auth.principal import Principal, current_principal
from app.config import get_settings
from app.db.tenant import tenant_session
from app.errors import AppError, NotFound
from app.integrations import resend
from app.jobs.cron import CRON_SCHEDULES
from app.models.digest import DigestSend, UserSettings
from app.models.tenant import AppUser
from app.models.tenant_settings import TenantSettings
from app.services import digest as digest_service
from app.services.digest import Digest

router = APIRouter(tags=["digest"])


class DigestSettingsOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    digest_opt_out: bool
    tenant_digest_enabled: bool
    # False when RESEND_API_KEY or DIGEST_FROM is unset, so the screen disables
    # "send test to me" instead of letting the click hit a 503.
    send_test_available: bool
    # The caller's own address and the next Monday 07:00 slot in the tenant's
    # timezone; null when the workspace or the caller has the digest off (#794).
    to: str
    next_send_at: datetime | None


class DigestSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    digest_opt_out: bool


class DigestPreviewOut(BaseModel):
    """The header fields the digest screen shows above the frame, plus both parts."""

    model_config = ConfigDict(extra="forbid")

    # Null until DIGEST_FROM is set, so the screen says the sender is not set up (#794).
    from_address: str | None
    to: str
    subject: str
    # The week the digest reports, in words: "Oct 5 to Oct 11, 2026" (#797).
    week: str
    html: str
    text: str
    # False when there is no saving and nothing waiting: the job skips this digest.
    has_content: bool


class SendTestOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: str
    to: str


async def _user_or_404(session: AsyncSession, principal: Principal) -> AppUser:
    user = await session.get(AppUser, principal.user_id)
    if user is None:
        raise NotFound("User was not found")
    return user


def _next_send(timezone: str) -> datetime:
    """The weekly_digest cron's next slot in the tenant's timezone, as the ticker computes it."""

    schedule = next(spec["schedule"] for spec in CRON_SCHEDULES if spec["name"] == "weekly_digest")
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    slot = cast("datetime", croniter(schedule, datetime.now(zone)).get_next(datetime))
    return (slot if slot.tzinfo is not None else slot.replace(tzinfo=zone)).astimezone(UTC)


async def _settings_out(session: AsyncSession, principal: Principal) -> DigestSettingsOut:
    user = await _user_or_404(session, principal)
    tenant = (
        await session.execute(
            select(TenantSettings.digest_enabled, TenantSettings.timezone).where(
                TenantSettings.tenant_id == principal.tenant_id
            )
        )
    ).one_or_none()
    tenant_enabled = True if tenant is None else tenant.digest_enabled
    opt_out = bool(
        await session.scalar(
            select(UserSettings.digest_opt_out).where(
                UserSettings.tenant_id == principal.tenant_id,
                UserSettings.user_id == principal.user_id,
            )
        )
    )
    return DigestSettingsOut(
        digest_opt_out=opt_out,
        tenant_digest_enabled=tenant_enabled,
        send_test_available=resend.configured(),
        to=user.email,
        next_send_at=(
            _next_send("UTC" if tenant is None else tenant.timezone)
            if tenant_enabled and not opt_out
            else None
        ),
    )


async def _preview(session: AsyncSession, principal: Principal) -> tuple[Digest, str]:
    user = await _user_or_404(session, principal)
    digest = await digest_service.build(session, user)
    return digest, digest_service.render_html(digest)


@router.get("/digest/preview", response_class=HTMLResponse)
async def preview_digest(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> HTMLResponse:
    """Render exactly what this week's job would send the caller; sends nothing."""

    _, html = await _preview(session, principal)
    return HTMLResponse(html)


@router.get("/digest/preview/json", response_model=DigestPreviewOut)
async def preview_digest_json(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> DigestPreviewOut:
    """The same preview as header fields plus both parts, for the digest screen (#271),
    which shows the fields as text and puts the HTML in a sandboxed frame."""

    digest, html = await _preview(session, principal)
    return DigestPreviewOut(
        from_address=get_settings().DIGEST_FROM or None,
        to=digest.to_email,
        subject=digest.subject,
        week=digest.week,
        html=html,
        text=digest_service.render_text(digest),
        has_content=digest.has_content,
    )


def _resend_problem(exc: resend.ResendError) -> AppError:
    """Map a Resend failure to problem details (#564); no ``digest_send`` row is written."""

    if exc.status in {401, 403}:
        # A revoked or invalid key is a deployment state, like an unset one: 409.
        return AppError(
            "Resend rejected RESEND_API_KEY",
            status=409,
            type="resend_rejected",
            title="Email sending is misconfigured",
        )
    if exc.status == 429:  # noqa: PLR2004
        return AppError(
            "Resend is rate limiting this deployment",
            status=429,
            type="resend_rate_limited",
            title="Email provider rate limit",
            headers={"Retry-After": exc.retry_after} if exc.retry_after else None,
        )
    return AppError(str(exc), status=502, type="resend_failed", title="Email provider failed")


@router.post("/digest/send-test", response_model=SendTestOut)
async def send_test_digest(
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> SendTestOut:
    """Send the caller their own digest now, at most once an hour (#271).

    The hour bucket is recorded as a ``digest_send`` row with a ``test:``
    week, which is both the rate limit and the audit trail; the Monday job
    only ever looks for real ISO-week rows.
    """

    user = await _user_or_404(session, principal)
    bucket = f"test:{datetime.now(UTC).strftime('%Y-%m-%dT%H')}"
    already = await session.scalar(
        select(DigestSend.id).where(
            DigestSend.tenant_id == principal.tenant_id,
            DigestSend.user_id == user.id,
            DigestSend.week == bucket,
        )
    )
    if already is not None:
        raise AppError(
            "A test digest was already sent this hour",
            status=429,
            type="rate_limited",
            title="One test digest per hour",
        )
    if not resend.configured():
        raise AppError(
            "RESEND_API_KEY and DIGEST_FROM are not configured in this deployment",
            # 409, not 503: the e2e floor is "never a 5xx", and this is a known
            # deployment state, not an outage.
            status=409,
            type="resend_not_configured",
            title="Email sending is not configured",
        )
    digest = await digest_service.build(session, user)
    try:
        message_id = await resend.send(
            to=digest.to_email,
            subject=f"[test] {digest.subject}",
            html=digest_service.render_html(digest),
            text=digest_service.render_text(digest),
            idempotency_key=f"digest-test:{principal.tenant_id}:{user.id}:{bucket}",
        )
    except resend.ResendError as exc:
        raise _resend_problem(exc) from exc
    session.add(
        DigestSend.new(
            tenant_id=principal.tenant_id, user_id=user.id, week=bucket, message_id=message_id
        )
    )
    await session.flush()
    return SendTestOut(message_id=message_id, to=digest.to_email)


@router.get("/me/digest", response_model=DigestSettingsOut)
async def get_my_digest(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> DigestSettingsOut:
    return await _settings_out(session, principal)


@router.put("/me/digest", response_model=DigestSettingsOut)
async def put_my_digest(
    payload: DigestSettingsIn,
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> DigestSettingsOut:
    """Opt the caller in or out; the row is created on first write."""

    row = await session.scalar(
        select(UserSettings).where(
            UserSettings.tenant_id == principal.tenant_id,
            UserSettings.user_id == principal.user_id,
        )
    )
    if row is None:
        row = UserSettings(tenant_id=principal.tenant_id, user_id=principal.user_id)
        session.add(row)
    row.digest_opt_out = payload.digest_opt_out
    await session.flush()
    return await _settings_out(session, principal)


__all__ = ["router"]
