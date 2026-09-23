"""``@job("weekly_digest")``: one tenant's Monday digest, one email per member (#268).

The cron registry fans this job out per tenant (``app/jobs/cron.py``), so
the worker runs it inside ``with_tenant``; a tenant whose digest is off is
never enqueued, and the check here is the belt to that brace.
"""

from datetime import UTC, datetime
from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.guard import current_tenant_id
from app.integrations import resend
from app.jobs.registry import job
from app.logging import get_logger
from app.models.digest import DigestSend, UserSettings
from app.models.tenant import AppUser, Membership
from app.models.tenant_settings import TenantSettings
from app.services import digest as digest_service
from app.services.audit import audit


@job("weekly_digest")
async def weekly_digest(session: AsyncSession, payload: dict[str, object]) -> None:
    del payload
    log = get_logger()
    tenant_id = current_tenant_id.get()
    if tenant_id is None:
        log.error("weekly_digest ran without a tenant context")
        return
    settings = await session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )
    if settings is None or not settings.digest_enabled:
        log.info("digest.skipped", reason="tenant_disabled", tenant_id=str(tenant_id))
        return

    now = datetime.now(UTC)
    week = digest_service.iso_week(now)
    members = (
        await session.execute(
            select(AppUser, UserSettings)
            .join(Membership, Membership.user_id == AppUser.id)
            .outerjoin(
                UserSettings,
                (UserSettings.user_id == AppUser.id) & (UserSettings.tenant_id == tenant_id),
            )
            .where(Membership.tenant_id == tenant_id)
            .order_by(AppUser.id)
        )
    ).all()
    for user, user_settings in members:
        if user_settings is not None and user_settings.digest_opt_out:
            log.info("digest.skipped", reason="opted_out", user_id=str(user.id))
            continue
        already = await session.scalar(
            select(DigestSend.id).where(
                DigestSend.tenant_id == tenant_id,
                DigestSend.user_id == user.id,
                DigestSend.week == week,
            )
        )
        if already is not None:
            continue
        digest = await digest_service.build(session, user, now=now)
        if not digest.has_content:
            log.info("digest.skipped", reason="nothing_to_report", user_id=str(user.id))
            continue
        if not resend.configured():
            log.warning("digest.skipped", reason="resend_not_configured", user_id=str(user.id))
            continue
        message_id = await resend.send(
            to=digest.to_email,
            subject=digest.subject,
            html=digest_service.render_html(digest),
            text=digest_service.render_text(digest),
            idempotency_key=f"digest:{tenant_id}:{user.id}:{week}",
        )
        sent = DigestSend.new(
            tenant_id=tenant_id, user_id=user.id, week=week, message_id=message_id
        )
        session.add(sent)
        await session.flush()
        await audit(
            session,
            action="digest.sent",
            entity_type="digest_send",
            entity_id=sent.id,
            after=cast(
                "dict[str, object]",
                {"user_id": str(user.id), "week": week, "message_id": message_id},
            ),
        )


__all__ = ["weekly_digest"]
