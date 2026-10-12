"""The Suppliers list, a supplier's prices and the reason behind Do not cite (#791)."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.contract import Contract
from app.models.enums import LineType
from app.models.invoice import Invoice, InvoiceLine
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.models.negotiation_policy import NegotiationPolicy
from app.models.price_observation import NormalizationStatus, PriceObservation, SourceType
from app.models.quote import QuoteLine, SupplierQuote
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from sqlalchemy.ext.asyncio import AsyncSession


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Supplier records {label} {suffix}",
        auth_org_id=f"supplier-records-{label}-{suffix}",
        slug=f"supplier-records-{label}-{suffix}",
    )
    db.add(tenant)
    await db.commit()
    return tenant


async def _add(db: AsyncSession, tenant: Tenant, *rows: object) -> None:
    async with with_tenant(db, tenant.id):
        db.add_all(list(rows))
        await db.flush()


def _supplier(
    tenant: Tenant, name: str, *, score: str | None = None, do_not_cite: bool = True
) -> Supplier:
    supplier = Supplier.new(
        tenant_id=tenant.id,
        name=name,
        normalized_name=name.casefold(),
        do_not_cite=do_not_cite,
    )
    supplier.score = None if score is None else Decimal(score)
    return supplier


def _invoice(
    tenant: Tenant,
    supplier: Supplier,
    currency: str,
    amount: str,
    *,
    document_id: UUID | None = None,
) -> tuple[Invoice, InvoiceLine]:
    invoice = Invoice.new(
        tenant_id=tenant.id,
        supplier_id=supplier.id,
        invoice_number=f"INV-{uuid4().hex[:6]}",
        issued_at=date(2026, 9, 1),
        currency=currency,
        document_id=document_id,
    )
    line = InvoiceLine.new(
        tenant_id=tenant.id,
        invoice_id=invoice.id,
        line_no=1,
        description="Goods",
        quantity=Decimal("1"),
        unit="each",
        unit_price=Decimal(amount),
        line_type=LineType.GOODS,
    )
    return invoice, line


def _headers(
    auth_headers: Callable[..., dict[str, str]], tenant: Tenant, role: str = "buyer"
) -> dict[str, str]:
    return auth_headers(tenant.id, role, org_id=tenant.auth_org_id)


@pytest.mark.asyncio
async def test_list_sorts_by_spend_and_flags_the_filters(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "list")
    crestline = _supplier(tenant, "Crestline Distribution", score="100", do_not_cite=False)
    apex = _supplier(tenant, "Apex Packaging Co", score="99")
    nordic = _supplier(tenant, "Nordic Labels AB", score="54", do_not_cite=False)
    adventure = _supplier(tenant, "Adventure Works")
    euro = _supplier(tenant, "Euro Only GmbH", score="80", do_not_cite=False)
    policy = NegotiationPolicy.new(tenant.id)
    policy.min_supplier_score = 60
    await _add(db, tenant, crestline, apex, nordic, adventure, euro, policy)
    rows: list[object] = []
    for supplier, currency, amount in (
        (crestline, "USD", "96000"),
        (apex, "USD", "56740.75"),
        (apex, "EUR", "100"),
        (euro, "EUR", "999999"),
    ):
        rows.extend(_invoice(tenant, supplier, currency, amount))
    gloves = CanonicalItem.new(tenant_id=tenant.id, name="Nitrile gloves", base_unit="each")
    rows.append(gloves)
    await _add(db, tenant, *rows)
    await _add(
        db,
        tenant,
        CatalogItem.new(
            tenant_id=tenant.id,
            supplier_id=apex.id,
            supplier_sku="APX-1",
            description="Gloves",
            canonical_item_id=gloves.id,
        ),
        Contract.new(
            tenant_id=tenant.id,
            supplier_id=apex.id,
            reference="CON-07",
            effective_at=date(2024, 11, 11),
            expires_at=date(2025, 11, 10),
        ),
        Contract.new(
            tenant_id=tenant.id,
            supplier_id=apex.id,
            reference="CON-11",
            effective_at=date(2025, 11, 11),
            expires_at=date(2026, 11, 10),
        ),
    )

    response = await client.get(
        "/suppliers/overview",
        params={"as_of": "2026-10-12"},
        headers=_headers(auth_headers, tenant),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["base_currency"] == "USD"
    assert body["score_minimum"] == 60
    # Spend in the base currency first, other-currency spend next, no spend last, then by name.
    assert [row["name"] for row in body["items"]] == [
        "Crestline Distribution",
        "Apex Packaging Co",
        "Euro Only GmbH",
        "Adventure Works",
        "Nordic Labels AB",
    ]
    by_name = {row["name"]: row for row in body["items"]}
    apex_row = by_name["Apex Packaging Co"]
    assert {k: Decimal(v) for k, v in apex_row["spend_12m"].items()} == {
        "USD": Decimal("56740.75"),
        "EUR": Decimal("100"),
    }
    assert apex_row["item_count"] == 1
    assert apex_row["contract_count"] == 2
    assert apex_row["contract_reference"] == "CON-11"
    assert apex_row["do_not_cite"] is True
    assert apex_row["below_minimum"] is False
    assert by_name["Nordic Labels AB"]["below_minimum"] is True
    assert by_name["Nordic Labels AB"]["spend_12m"] == {}
    # No score is not below the minimum: there is nothing to compare yet.
    assert by_name["Adventure Works"]["below_minimum"] is False
    assert by_name["Adventure Works"]["contract_reference"] is None


@pytest.mark.asyncio
async def test_list_holds_only_the_callers_suppliers(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    mine = await _tenant(db, "mine")
    theirs = await _tenant(db, "theirs")
    await _add(db, mine, _supplier(mine, "Mine Ltd"))
    await _add(db, theirs, _supplier(theirs, "Theirs Ltd"))

    response = await client.get("/suppliers/overview", headers=_headers(auth_headers, mine))

    assert response.status_code == 200
    assert [row["name"] for row in response.json()["items"]] == ["Mine Ltd"]


def _observation(  # noqa: PLR0913 -- one argument per fact the test varies
    tenant: Tenant,
    supplier: Supplier,
    item: CanonicalItem | None,
    observed_at: datetime,
    quoted_price: str,
    *,
    source_type: SourceType = SourceType.INVOICE,
    source_id: UUID | None = None,
    pack: ItemPack | None = None,
    normalized: str | None = None,
    reasons: list[str] | None = None,
) -> PriceObservation:
    observation = PriceObservation.new(
        tenant_id=tenant.id,
        canonical_item_id=None if item is None else item.id,
        supplier_id=supplier.id,
        source_type=source_type,
        source_id=source_id or uuid4(),
        observed_at=observed_at,
        quoted_price=Decimal(quoted_price),
        quoted_unit="box" if pack is None else pack.pack_name,
        item_pack_id=None if pack is None else pack.id,
        currency="USD",
    )
    if normalized is not None:
        observation.normalized_unit_price = Decimal(normalized)
        observation.normalization_status = NormalizationStatus.NORMALIZED.value
    elif reasons is not None:
        observation.normalization_status = NormalizationStatus.UNRESOLVED.value
        observation.unresolved_reasons = reasons
    return observation


@pytest.mark.asyncio
async def test_prices_show_each_items_latest_quote_as_written(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "prices")
    apex = _supplier(tenant, "Apex Packaging Co")
    other = _supplier(tenant, "Meridian Supplies")
    gloves = CanonicalItem.new(tenant_id=tenant.id, name="Nitrile gloves, medium", base_unit="each")
    box = CanonicalItem.new(tenant_id=tenant.id, name="Corrugated box", base_unit="each")
    await _add(db, tenant, apex, other, gloves, box)
    gloves_box = ItemPack.new(
        tenant_id=tenant.id,
        canonical_item_id=gloves.id,
        pack_name="box",
        units_per_pack=Decimal("100"),
    )
    gloves_box.confirmed = True
    bundle = ItemPack.new(tenant_id=tenant.id, canonical_item_id=box.id, pack_name="bundle")
    quote_document = uuid4()
    quote = SupplierQuote.new(
        tenant_id=tenant.id,
        supplier_id=apex.id,
        quoted_at=date(2026, 10, 3),
        currency="USD",
        document_id=quote_document,
    )
    invoice_document = uuid4()
    invoice, invoice_line = _invoice(tenant, apex, "USD", "52", document_id=invoice_document)
    await _add(db, tenant, gloves_box, bundle, quote, invoice, invoice_line)
    quote_line = QuoteLine.new(
        tenant_id=tenant.id,
        supplier_quote_id=quote.id,
        line_no=1,
        supplier_description="Corrugated box, bundle",
        quoted_price=Decimal("31.25"),
        quoted_unit="bundle",
        currency="USD",
    )
    await _add(db, tenant, quote_line)
    await _add(
        db,
        tenant,
        # Gloves: two months of normalized invoice prices, then the latest.
        _observation(
            tenant,
            apex,
            gloves,
            datetime(2026, 7, 14, tzinfo=UTC),
            "54",
            pack=gloves_box,
            normalized="0.54",
        ),
        _observation(
            tenant,
            apex,
            gloves,
            datetime(2026, 8, 14, tzinfo=UTC),
            "53",
            pack=gloves_box,
            normalized="0.53",
        ),
        _observation(
            tenant,
            apex,
            gloves,
            datetime(2026, 9, 14, tzinfo=UTC),
            "52",
            pack=gloves_box,
            normalized="0.52",
            source_id=invoice_line.id,
        ),
        # The box: quoted per bundle whose size nobody confirmed.
        _observation(
            tenant,
            apex,
            box,
            datetime(2026, 10, 3, tzinfo=UTC),
            "31.25",
            pack=bundle,
            source_type=SourceType.QUOTE,
            source_id=quote_line.id,
            reasons=["pack_unconfirmed"],
        ),
        # Not matched to an item, and another supplier's price: neither is listed.
        _observation(tenant, apex, None, datetime(2026, 10, 4, tzinfo=UTC), "9"),
        _observation(
            tenant, other, gloves, datetime(2026, 10, 5, tzinfo=UTC), "48.8", normalized="0.488"
        ),
    )

    response = await client.get(
        f"/suppliers/{apex.id}/prices", headers=_headers(auth_headers, tenant)
    )

    assert response.status_code == 200
    rows = response.json()
    # Newest price first.
    assert [row["item_name"] for row in rows] == ["Corrugated box", "Nitrile gloves, medium"]
    box_row, gloves_row = rows
    assert box_row["canonical_item_id"] == str(box.id)
    assert Decimal(box_row["quoted_price"]) == Decimal("31.25")
    assert box_row["quoted_unit"] == "bundle"
    assert box_row["pack"] == {
        "id": str(bundle.id),
        "pack_name": "bundle",
        "units_per_pack": None,
        "confirmed": False,
    }
    assert box_row["normalized_unit_price"] is None
    assert box_row["normalization_status"] == "unresolved"
    assert box_row["unresolved_reasons"] == ["pack_unconfirmed"]
    assert box_row["source_type"] == "quote"
    assert box_row["document_id"] == str(quote_document)
    assert box_row["trend"] == []

    assert Decimal(gloves_row["normalized_unit_price"]) == Decimal("0.52")
    assert gloves_row["base_unit"] == "each"
    assert gloves_row["pack"]["confirmed"] is True
    assert gloves_row["observed_at"].startswith("2026-09-14")
    assert gloves_row["document_id"] == str(invoice_document)
    assert gloves_row["unresolved_reasons"] == []
    # Monthly medians of this supplier's normalized prices, oldest first.
    assert [Decimal(value) for value in gloves_row["trend"]] == [
        Decimal("0.54"),
        Decimal("0.53"),
        Decimal("0.52"),
    ]


@pytest.mark.asyncio
async def test_prices_of_an_unknown_or_foreign_supplier_are_404(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    mine = await _tenant(db, "prices-mine")
    headers = _headers(auth_headers, mine)
    theirs = await _tenant(db, "prices-theirs")
    foreign = _supplier(theirs, "Theirs Ltd")
    await _add(db, theirs, foreign)

    for supplier_id in (foreign.id, uuid4()):
        response = await client.get(f"/suppliers/{supplier_id}/prices", headers=headers)
        assert response.status_code == 404
        assert response.json()["type"] == "not_found"


@pytest.mark.asyncio
async def test_profile_says_who_turned_do_not_cite_on(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "reason")
    seeded = _supplier(tenant, "Seeded Ltd")
    by_contract = _supplier(tenant, "Apex Packaging Co")
    by_person = _supplier(tenant, "Bluepeak Logistics", do_not_cite=False)
    await _add(db, tenant, seeded, by_contract, by_person)
    await _add(
        db,
        tenant,
        AuditLog.new(
            tenant.id,
            actor_type="system",
            action="supplier.do_not_cite",
            entity_type="supplier",
            entity_id=by_contract.id,
            before={"do_not_cite": False},
            after={"do_not_cite": True},
        ),
    )
    headers = _headers(auth_headers, tenant)

    patched = await client.patch(
        f"/suppliers/{by_person.id}",
        json={"do_not_cite": True},
        headers=_headers(auth_headers, tenant, "admin"),
    )
    assert patched.status_code == 200
    # A rename that leaves Do not cite alone is not the reason it is on.
    renamed = await client.patch(
        f"/suppliers/{by_person.id}",
        json={"notes": "Fuel surcharge"},
        headers=_headers(auth_headers, tenant, "admin"),
    )
    assert renamed.status_code == 200

    person = (await client.get(f"/suppliers/{by_person.id}/profile", headers=headers)).json()
    contract = (await client.get(f"/suppliers/{by_contract.id}/profile", headers=headers)).json()
    unknown = (await client.get(f"/suppliers/{seeded.id}/profile", headers=headers)).json()

    assert person["do_not_cite_change"]["source"] == "person"
    assert person["do_not_cite_change"]["actor_name"] == "Test User"
    assert person["do_not_cite_change"]["at"] is not None
    assert contract["do_not_cite_change"]["source"] == "contract"
    assert contract["do_not_cite_change"]["actor_name"] is None
    assert unknown["do_not_cite_change"] is None


COVERS = [
    "GET /suppliers/overview",
    "GET /suppliers/{supplier_id}/prices",
]
