"""Items asks "Is this the same item?" and Check answers every item match in full (#792)."""

from collections.abc import Callable
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.models.audit import AuditLog
from app.models.item import CatalogItem
from app.models.review import ReviewItem
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.services.review import route_to_review
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

type Headers = dict[str, str]

COVERS = ["POST /catalog-items/{catalog_item_id}/reject-candidate"]


async def _tenant(db: AsyncSession) -> Tenant:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(f"Suggest {suffix}", f"suggest-{suffix}")
    db.add(tenant)
    await db.commit()
    return tenant


async def _item(client: httpx.AsyncClient, headers: Headers, name: str) -> UUID:
    response = await client.post(
        "/items", headers=headers, json={"name": name, "base_unit": "each"}
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


async def _line(
    db: AsyncSession, tenant: Tenant, description: str, candidates: list[tuple[UUID, str]] | None
) -> tuple[UUID, UUID | None]:
    """An unmapped supplier line and, unless ``candidates`` is None, its open match question."""

    async with with_tenant(db, tenant.id):
        supplier = await db.scalar(select(Supplier).where(Supplier.tenant_id == tenant.id))
        if supplier is None:
            supplier = Supplier.new(tenant_id=tenant.id, name="Northwind", normalized_name="nw")
            db.add(supplier)
            await db.flush()
        line = CatalogItem.new(
            tenant_id=tenant.id, supplier_id=supplier.id, supplier_sku=None, description=description
        )
        db.add(line)
        await db.flush()
        review_id = None
        if candidates is not None:
            review = await route_to_review(
                db,
                kind="item_match",
                subject_type="catalog_item",
                subject_id=line.id,
                reason="Canonical item match confidence 0.8000 is below 0.9200",
                dedupe_key=f"item_match:{line.id}",
                payload={
                    "candidates": [
                        {"canonical_item_id": str(item_id), "name": name, "score": 0.8}
                        for item_id, name in candidates
                    ]
                },
            )
            review_id = review.id
        await db.commit()
        return line.id, review_id


async def _unmapped(client: httpx.AsyncClient, headers: Headers, item_id: UUID | None) -> list[str]:
    params = {} if item_id is None else {"candidate_item_id": str(item_id)}
    response = await client.get("/catalog-items/unmapped", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return [row["description"] for row in response.json()]


@pytest.mark.asyncio
async def test_unmapped_lines_filter_to_those_that_may_be_one_item(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., Headers]
) -> None:
    tenant = await _tenant(db)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    gloves = await _item(client, headers, "Nitrile gloves")
    napkins = await _item(client, headers, "Napkins")
    await _line(
        db, tenant, "A gloves box of 100", [(gloves, "Nitrile gloves"), (napkins, "Napkins")]
    )
    await _line(db, tenant, "B napkin pack", [(napkins, "Napkins")])
    await _line(db, tenant, "C never asked", None)

    assert await _unmapped(client, headers, None) == [
        "A gloves box of 100",
        "B napkin pack",
        "C never asked",
    ]
    assert await _unmapped(client, headers, gloves) == ["A gloves box of 100"]
    assert await _unmapped(client, headers, napkins) == ["A gloves box of 100", "B napkin pack"]
    assert await _unmapped(client, headers, uuid4()) == []


@pytest.mark.asyncio
async def test_not_this_drops_the_candidate_and_keeps_the_question_open(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., Headers]
) -> None:
    tenant = await _tenant(db)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    gloves = await _item(client, headers, "Nitrile gloves")
    napkins = await _item(client, headers, "Napkins")
    line, review_id = await _line(
        db, tenant, "Gloves box of 100", [(gloves, "Nitrile gloves"), (napkins, "Napkins")]
    )
    never_asked, _ = await _line(db, tenant, "Never asked", None)
    url = f"/catalog-items/{line}/reject-candidate"

    response = await client.post(url, headers=headers, json={"canonical_item_id": str(gloves)})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["review_item_id"] == str(review_id)
    assert [c["canonical_item_id"] for c in body["candidates"]] == [str(napkins)]
    assert await _unmapped(client, headers, gloves) == []
    # Saying it twice changes nothing more.
    again = await client.post(url, headers=headers, json={"canonical_item_id": str(gloves)})
    assert again.status_code == 200
    assert again.json()["candidates"] == body["candidates"]
    async with with_tenant(db, tenant.id):
        review = await db.get(ReviewItem, review_id)
        assert review is not None
        await db.refresh(review)
        assert review.status == "open"
        audits = (
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.action == "review.candidate_rejected",
                    AuditLog.entity_id == review_id,
                )
            )
        ).all()
    assert len(audits) == 1

    no_question = await client.post(
        f"/catalog-items/{never_asked}/reject-candidate",
        headers=headers,
        json={"canonical_item_id": str(gloves)},
    )
    assert no_question.status_code == 409
    missing = await client.post(
        f"/catalog-items/{uuid4()}/reject-candidate",
        headers=headers,
        json={"canonical_item_id": str(gloves)},
    )
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_check_links_a_line_with_the_pack_the_items_form_offered(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., Headers]
) -> None:
    tenant = await _tenant(db)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    gloves = await _item(client, headers, "Nitrile gloves")
    box = await client.post(
        f"/items/{gloves}/packs",
        headers=headers,
        json={"pack_name": "box", "units_per_pack": "100"},
    )
    box_id = box.json()["id"]
    first, first_review = await _line(db, tenant, "Gloves box", [(gloves, "Nitrile gloves")])
    second, second_review = await _line(db, tenant, "Gloves case", [(gloves, "Nitrile gloves")])

    both = await client.post(
        f"/review/{first_review}/resolve",
        headers=headers,
        json={
            "action": "link_item",
            "canonical_item_id": str(gloves),
            "item_pack_id": box_id,
            "new_pack": {"pack_name": "case", "units_per_pack": "1000"},
        },
    )
    assert both.status_code == 422
    picked = await client.post(
        f"/review/{first_review}/resolve",
        headers=headers,
        json={"action": "link_item", "canonical_item_id": str(gloves), "item_pack_id": box_id},
    )
    assert picked.status_code == 200, picked.text
    typed = await client.post(
        f"/review/{second_review}/resolve",
        headers=headers,
        json={
            "action": "link_item",
            "canonical_item_id": str(gloves),
            "new_pack": {"pack_name": "case", "units_per_pack": "1000"},
        },
    )
    assert typed.status_code == 200, typed.text

    item = (await client.get(f"/items/{gloves}", headers=headers)).json()
    case = next(pack for pack in item["packs"] if pack["pack_name"] == "case")
    assert case["confirmed"] is True
    assert case["confirmed_by_name"] == "Test User"
    async with with_tenant(db, tenant.id):
        lines = {
            row.id: row
            for row in (
                await db.scalars(select(CatalogItem).where(CatalogItem.id.in_([first, second])))
            ).all()
        }
        for row in lines.values():
            await db.refresh(row)
    assert lines[first].canonical_item_id == gloves
    assert str(lines[first].item_pack_id) == box_id
    assert str(lines[second].item_pack_id) == case["id"]
    assert await _unmapped(client, headers, None) == []


@pytest.mark.asyncio
async def test_item_detail_carries_its_baseline_and_supplier_count(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., Headers]
) -> None:
    tenant = await _tenant(db)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    gloves = await _item(client, headers, "Nitrile gloves")

    response = await client.get(f"/items/{gloves}", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["supplier_count"] == 0
    assert body["baseline"] is None
    assert body["baseline_reason"] == "no_normalized_observation"


@pytest.mark.asyncio
async def test_rename_to_an_existing_name_is_409(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., Headers]
) -> None:
    tenant = await _tenant(db)
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    await _item(client, headers, "Nitrile gloves")
    napkins = await _item(client, headers, "Napkins")

    response = await client.put(
        f"/items/{napkins}",
        headers=headers,
        json={"name": "Nitrile gloves", "declared_annual_volume": None},
    )

    assert response.status_code == 409
    assert response.json()["type"] == "canonical_item_exists"
