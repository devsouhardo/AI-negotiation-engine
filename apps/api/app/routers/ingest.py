"""Inbound-email HTTP entry point: HMAC auth, no user JWT.

Authenticated by ``X-Ingest-Signature`` alone. Tenant identity comes only
from the ingest key in the recipient's local part (golden rule 8): this
route never opens ``tenant_session`` itself, since no tenant is known until
the recipient has been resolved, and hands off to
``app.integrations.email_inbound`` for everything past that resolution.
"""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal, current_principal
from app.config import Settings, get_settings
from app.db.session import get_session
from app.db.tenant import tenant_session
from app.errors import AppError
from app.integrations.email_inbound import (
    MAX_EMAIL_BYTES,
    ingest_raw_email,
    parse_ingest_key,
    resolve_tenant_by_ingest_key,
    verify_signature,
)
from app.logging import get_logger
from app.models.document import Document
from app.models.tenant import Tenant

router = APIRouter(tags=["ingest"])
logger = get_logger()


class IngestStatsResponse(BaseModel):
    """Inbound message counts for the current month."""

    manual_forward_count_this_month: int = 0
    email_count_this_month: int = 0
    gmail_count_this_month: int = 0
    total_count_this_month: int = 0
    by_source: dict[str, int] = {}


class IngestAddressResponse(BaseModel):
    """The tenant's forwarding address, readable by any member; no route changes it."""

    ingest_address: str | None = None


class IngestEmailResponse(BaseModel):
    """The document an inbound email resolved to, new or already ingested."""

    document_id: UUID
    duplicate: bool


def _invalid_signature() -> AppError:
    return AppError(
        "The X-Ingest-Signature header is missing or does not match the body",
        status=401,
        type="invalid_signature",
        title="Invalid signature",
    )


def _unknown_ingest_key() -> AppError:
    return AppError(
        "The recipient does not resolve to a known tenant",
        status=404,
        type="unknown_ingest_key",
        title="Unknown ingest key",
    )


@router.post("/ingest/email", response_model=IngestEmailResponse, status_code=201)
async def ingest_email(  # noqa: PLR0913, PLR0917 -- HMAC header plus the multipart form fields
    response: Response,
    recipient: Annotated[str, Form()],
    raw: Annotated[UploadFile, File()],
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[AsyncSession, Depends(get_session)],
    x_ingest_signature: Annotated[str | None, Header(alias="X-Ingest-Signature")] = None,
) -> IngestEmailResponse:
    """Accept one raw MIME message, deduplicate it, and start its pipeline."""

    raw_bytes = await raw.read()

    if not verify_signature(
        raw_bytes, x_ingest_signature or "", settings.INBOUND_EMAIL_HMAC_SECRET.get_secret_value()
    ):
        raise _invalid_signature()

    if len(raw_bytes) > MAX_EMAIL_BYTES:
        raise AppError(
            "The message exceeds the 26 MiB inbound size limit",
            status=413,
            type="payload_too_large",
            title="Payload too large",
        )

    ingest_key = parse_ingest_key(recipient, settings.INBOUND_EMAIL_DOMAIN)
    if ingest_key is None:
        logger.info("ingest_email_malformed_recipient")
        raise _unknown_ingest_key()

    tenant = await resolve_tenant_by_ingest_key(session, ingest_key)
    if tenant is None:
        logger.info("ingest_email_unknown_key", key_prefix=ingest_key[:4])
        raise _unknown_ingest_key()

    result = await ingest_raw_email(session, tenant, recipient, raw_bytes, "email")
    if result.duplicate:
        response.status_code = 200
    return IngestEmailResponse(document_id=result.document_id, duplicate=result.duplicate)


@router.get("/ingest/stats", response_model=IngestStatsResponse)
async def get_ingest_stats(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> IngestStatsResponse:
    """Return inbound email counts for the current month for the authenticated tenant."""

    now = datetime.now(UTC)
    start_of_month = datetime(now.year, now.month, 1, tzinfo=UTC)

    stmt = (
        select(Document.source, func.count(Document.id))
        .where(
            Document.tenant_id == principal.tenant_id,
            Document.created_at >= start_of_month,
        )
        .group_by(Document.source)
    )
    rows = (await session.execute(stmt)).all()
    counts: dict[str, int] = {str(source): int(count) for source, count in rows}
    manual_forward = counts.get("email", 0)
    gmail = counts.get("gmail", 0)
    total = sum(counts.values())

    return IngestStatsResponse(
        manual_forward_count_this_month=manual_forward,
        email_count_this_month=manual_forward,
        gmail_count_this_month=gmail,
        total_count_this_month=total,
        by_source=counts,
    )


__all__ = ["router"]


@router.get("/ingest/address", response_model=IngestAddressResponse)
async def get_ingest_address(
    principal: Annotated[Principal, Depends(current_principal)],
    session: Annotated[AsyncSession, Depends(tenant_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> IngestAddressResponse:
    """Return the address buyers forward supplier mail to."""

    key = await session.scalar(select(Tenant.ingest_key).where(Tenant.id == principal.tenant_id))
    address = f"in+{key}@{settings.INBOUND_EMAIL_DOMAIN}" if key else None
    return IngestAddressResponse(ingest_address=address)
