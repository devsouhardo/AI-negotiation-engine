"""FX reference-rate and tenant override endpoints."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_role
from app.auth.principal import Principal
from app.db.session import get_session
from app.db.tenant import tenant_session
from app.errors import ValidationFailed
from app.models.fx import FxOverride, FxRate
from app.schemas.base import Numeric18_8
from app.services.audit import audit, snapshot

router = APIRouter(prefix="/fx", tags=["fx"])


# ISO 4217 alphabetic codes.  This intentionally lives at the API boundary so
# malformed or fictional codes cannot become persistent tenant overrides.
_ISO_CURRENCIES = frozenset(
    """
    AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BOV BRL BSD BTN
    BWP BYN BZD CAD CDF CHE CHF CHW CLF CLP CNY COP COU CRC CUC CUP CVE CZK DJF DKK DOP DZD EGP
    ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK
    JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK
    MNT MOP MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN
    PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SLL SOS SRD SSP STN SVC SYP SZL THB
    TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USN UYI UYU UYW UZS VED VES VND VUV WST XAF XCD
    XDR XOF XPF YER ZAR ZMW ZWG
    """.split()  # noqa: SIM905 -- grouped ISO codes stay reviewable
)


class FxRateRead(BaseModel):
    """Public representation of one ECB reference rate."""

    model_config = ConfigDict(from_attributes=True)

    rate_date: date
    quote: str
    rate: Decimal


class FxOverrideWrite(BaseModel):
    """Payload for creating or replacing one dated tenant override."""

    model_config = ConfigDict(extra="forbid")

    rate_to_base: Numeric18_8 = Field(gt=0)
    valid_from: date
    note: str | None = None


class FxOverrideRead(BaseModel):
    """Tenant override returned after a successful write."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    currency: str
    rate_to_base: Decimal
    valid_from: date
    note: str | None
    created_at: datetime
    updated_at: datetime


def _currency_code(value: str) -> str:
    normalized = value.upper()
    if normalized not in _ISO_CURRENCIES:
        raise ValidationFailed(
            "currency must be a valid ISO 4217 three-letter code",
            type="validation_error",
            title="Invalid currency",
        )
    return normalized


@router.get("/rates", response_model=list[FxRateRead])
async def get_rates(
    rate_date: Annotated[date, Query(alias="date")],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[FxRate]:
    """Return all ECB rates recorded for one date."""

    return list(
        (
            await session.scalars(
                select(FxRate).where(FxRate.rate_date == rate_date).order_by(FxRate.quote)
            )
        ).all()
    )


@router.put("/overrides/{currency}", response_model=FxOverrideRead)
async def put_override(
    currency: str,
    payload: FxOverrideWrite,
    principal: Annotated[Principal, Depends(require_role("admin"))],
    session: Annotated[AsyncSession, Depends(tenant_session)],
) -> FxOverride:
    """Create or replace a tenant override effective from ``valid_from``."""

    normalized = _currency_code(currency)
    override = await session.scalar(
        select(FxOverride).where(
            FxOverride.tenant_id == principal.tenant_id,
            FxOverride.currency == normalized,
            FxOverride.valid_from == payload.valid_from,
        )
    )
    before = None if override is None else snapshot(override)
    if override is None:
        override = FxOverride.new(
            tenant_id=principal.tenant_id,
            currency=normalized,
            rate_to_base=payload.rate_to_base,
            valid_from=payload.valid_from,
            note=payload.note,
        )
        session.add(override)
    else:
        override.rate_to_base = payload.rate_to_base
        override.note = payload.note
    await session.flush()
    from app.services.normalization import enqueue_renormalize  # noqa: PLC0415

    await enqueue_renormalize(session, currency=normalized)
    await session.refresh(override)
    await audit(
        session,
        action="fx_override.upsert",
        entity_type="fx_override",
        entity_id=override.id,
        before=None if before is None else cast("dict[str, object]", before),
        after=cast("dict[str, object]", snapshot(override)),
        actor=principal,
    )
    await session.flush()
    return override


__all__ = ["FxOverrideRead", "FxOverrideWrite", "FxRateRead", "router"]
