"""Savings funnel analytics and event export endpoints."""

import csv
import io
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.tenant import tenant_session
from app.models.savings import SavingsStage
from app.schemas.savings import SavingsByResponse, SavingsEventRead, SavingsSummary
from app.services import savings_analytics

router = APIRouter(prefix="/savings", tags=["savings"])


class SavingsDimension(StrEnum):
    """Supported SQL grouping dimensions."""

    SUPPLIER = "supplier"
    ITEM = "item"
    MONTH = "month"


# The period picker can send any month; outside these bounds the exclusive upper
# bound overflowed into a 500 (#608).
PeriodDate = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 12, 31))]
_PERIOD_BOUNDS = "A date from 2000-01-01 to 2100-12-31, inclusive."


def _period(
    period_from: date | None,
    period_to: date | None,
) -> tuple[date | None, date | None]:
    if period_from is not None and period_to is not None and period_from > period_to:
        from app.errors import ValidationFailed  # noqa: PLC0415

        raise ValidationFailed("from must not be after to")
    return period_from, period_to


@router.get("/summary", response_model=SavingsSummary)
async def get_savings_summary(
    session: Annotated[AsyncSession, Depends(tenant_session)],
    period_from: Annotated[
        PeriodDate | None, Query(alias="from", description=_PERIOD_BOUNDS)
    ] = None,
    period_to: Annotated[PeriodDate | None, Query(alias="to", description=_PERIOD_BOUNDS)] = None,
) -> SavingsSummary:
    """Return identified, asked, agreed, and realized funnel amounts."""

    period_from, period_to = _period(period_from, period_to)
    return await savings_analytics.summary(
        session,
        period_from=period_from,
        period_to=period_to,
    )


@router.get("/by", response_model=SavingsByResponse)
async def get_savings_breakdown(
    dimension: SavingsDimension,
    session: Annotated[AsyncSession, Depends(tenant_session)],
    period_from: Annotated[
        PeriodDate | None, Query(alias="from", description=_PERIOD_BOUNDS)
    ] = None,
    period_to: Annotated[PeriodDate | None, Query(alias="to", description=_PERIOD_BOUNDS)] = None,
) -> SavingsByResponse:
    """Group each stage by supplier, item, or its own stage month."""

    period_from, period_to = _period(period_from, period_to)
    return await savings_analytics.by_dimension(
        session,
        dimension=dimension.value,
        period_from=period_from,
        period_to=period_to,
    )


def _csv_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ";".join(_csv_value(item) for item in value)
    if isinstance(value, dict):
        return f"{value['reference']} {_csv_value(value['date'])}"
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    return str(value)


def _events_csv(rows: list[SavingsEventRead]) -> str:
    output = io.StringIO(newline="")
    fields = list(SavingsEventRead.model_fields)
    writer = csv.writer(output)
    writer.writerow(fields)
    for row in rows:
        values = row.model_dump(mode="python")
        writer.writerow([_csv_value(values[field]) for field in fields])
    return output.getvalue()


async def _get_events(
    session: AsyncSession,
    status: SavingsStage | None,
    supplier_id: UUID | None,
    period_from: date | None,
    period_to: date | None,
) -> list[SavingsEventRead]:
    period_from, period_to = _period(period_from, period_to)
    return await savings_analytics.events(
        session,
        status=status,
        supplier_id=supplier_id,
        period_from=period_from,
        period_to=period_to,
    )


@router.get("/events", response_model=list[SavingsEventRead])
async def get_savings_events(
    session: Annotated[AsyncSession, Depends(tenant_session)],
    status: SavingsStage | None = None,
    supplier_id: UUID | None = None,
    period_from: Annotated[
        PeriodDate | None, Query(alias="from", description=_PERIOD_BOUNDS)
    ] = None,
    period_to: Annotated[PeriodDate | None, Query(alias="to", description=_PERIOD_BOUNDS)] = None,
) -> list[SavingsEventRead]:
    """List tenant savings events, optionally by status, supplier, and stage period."""

    return await _get_events(session, status, supplier_id, period_from, period_to)


@router.get("/events.csv")
async def get_savings_events_csv(
    session: Annotated[AsyncSession, Depends(tenant_session)],
    status: SavingsStage | None = None,
    supplier_id: UUID | None = None,
    period_from: Annotated[
        PeriodDate | None, Query(alias="from", description=_PERIOD_BOUNDS)
    ] = None,
    period_to: Annotated[PeriodDate | None, Query(alias="to", description=_PERIOD_BOUNDS)] = None,
) -> StreamingResponse:
    """Export the event table using the same flat columns as JSON."""

    rows = await _get_events(session, status, supplier_id, period_from, period_to)
    return StreamingResponse(
        iter([_events_csv(rows)]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="savings-events.csv"'},
    )


__all__ = ["router"]
