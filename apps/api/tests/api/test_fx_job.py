"""FX job and tenant override endpoint tests."""

from collections.abc import Callable
from datetime import date
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from app.integrations.ecb import fetch_rates
from app.jobs import fx as fx_job
from app.models.fx import FxRate
from app.models.tenant import Tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# The fixture XML carries only these two dates. Other tests seed their own
# permanent, global FxRate rows on other dates (e.g. the Harbor Fresh Foods
# seed's SEK/USD reference rates) that persist in the shared test database
# regardless of file/execution order, so this scopes the count to what this
# fixture itself produces instead of the whole table.
_FIXTURE_DATES = (date(2026, 9, 11), date(2026, 9, 14))


@pytest.mark.asyncio
async def test_job_upserts_from_fixture_xml_idempotently(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = Path(__file__).parents[1] / "fixtures" / "fx" / "ecb_hist.xml"
    body = fixture.read_bytes()

    def transport_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body, request=request)

    transport = httpx.MockTransport(transport_handler)

    async def fixture_fetch() -> list[FxRate]:
        return await fetch_rates(transport=transport)

    monkeypatch.setattr(fx_job, "fetch_rates", fixture_fetch)
    query = select(FxRate).where(FxRate.rate_date.in_(_FIXTURE_DATES))

    await fx_job.fx_refresh(db, {})
    first = list((await db.scalars(query)).all())

    await fx_job.fx_refresh(db, {})
    second = list((await db.scalars(query)).all())

    assert len(first) == 5
    assert len(second) == len(first)
    assert {(row.rate_date, row.quote, row.rate) for row in second} == {
        (row.rate_date, row.quote, row.rate) for row in first
    }


@pytest.mark.asyncio
async def test_override_put_requires_admin_and_validates_currency(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = Tenant.new(name=f"FX Tenant {uuid4()}", auth_org_id=f"org-fx-{uuid4()}")
    db.add(tenant)
    await db.flush()
    tenant_id = tenant.id
    org_id = tenant.auth_org_id
    payload = {"rate_to_base": "0.0965", "valid_from": "2026-09-04", "note": "seed"}

    buyer = await client.put(
        "/fx/overrides/SEK",
        headers=auth_headers(tenant_id, "buyer", org_id=org_id),
        json=payload,
    )
    invalid = await client.put(
        "/fx/overrides/ZZZ",
        headers=auth_headers(tenant_id, "admin", org_id=org_id),
        json=payload,
    )
    admin = await client.put(
        "/fx/overrides/SEK",
        headers=auth_headers(tenant_id, "admin", org_id=org_id),
        json=payload,
    )

    assert buyer.status_code == 403
    assert invalid.status_code == 422
    assert invalid.json()["type"] == "validation_error"
    assert admin.status_code == 200
    assert admin.json()["currency"] == "SEK"
    assert admin.json()["rate_to_base"] == "0.09650000"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rate",
    # The contract fuzzer's two 500s against the Numeric(18, 8) column: a value
    # that rounds to 0 under the positive check, and one with 11 whole digits.
    [5e-324, 10000000000.0],
    ids=["below_scale", "too_many_digits"],
)
async def test_override_rate_outside_column_is_422(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    rate: float,
) -> None:
    tenant = Tenant.new(name=f"FX Tenant {uuid4()}", auth_org_id=f"org-fx-{uuid4()}")
    db.add(tenant)
    await db.flush()

    response = await client.put(
        "/fx/overrides/UGX",
        headers=auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id),
        json={"rate_to_base": rate, "valid_from": "2000-01-01"},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"


COVERS = [
    "PUT /fx/overrides/{currency}",
]
