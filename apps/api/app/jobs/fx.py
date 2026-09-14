"""Scheduled refresh of the global ECB reference-rate table."""

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.ecb import fetch_rates
from app.jobs.registry import job
from app.logging import get_logger
from app.models.fx import FxRate


@job("fx_refresh")
async def fx_refresh(session: AsyncSession, payload: dict[str, object]) -> None:
    """Fetch ECB rates and idempotently upsert the returned reference rows."""

    del payload
    rates = await fetch_rates()
    for rate in rates:
        statement = (
            insert(FxRate)
            .values(rate_date=rate.rate_date, quote=rate.quote, rate=rate.rate)
            .on_conflict_do_update(
                index_elements=[FxRate.rate_date, FxRate.quote],
                set_={"rate": rate.rate},
            )
        )
        await session.execute(statement)
    get_logger().info("fx_refresh_complete", rate_count=len(rates))


__all__ = ["fx_refresh"]
