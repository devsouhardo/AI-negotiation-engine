"""Inbound-email HTTP entry point: HMAC auth, no user JWT.

Authenticated by ``X-Ingest-Signature`` alone. Tenant identity comes only
from the ingest key in the recipient's local part (golden rule 8): this
route never opens ``tenant_session`` itself, since no tenant is known until
the recipient has been resolved, and hands off to
``app.integrations.email_inbound`` for everything past that resolution.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.session import get_session
from app.errors import AppError
from app.integrations.email_inbound import (
    MAX_EMAIL_BYTES,
    ingest_raw_email,
    parse_ingest_key,
    resolve_tenant_by_ingest_key,
    verify_signature,
)
from app.logging import get_logger

router = APIRouter(tags=["ingest"])
logger = get_logger()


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


__all__ = ["router"]
