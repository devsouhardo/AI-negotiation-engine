"""Every review, approval and run subject links to a real web route (#589)."""

import re
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.tenant import with_tenant
from app.models.contract import ConstraintKind, Contract, ContractConstraint
from app.models.document import Document
from app.models.item import CanonicalItem, CatalogItem, ItemPack
from app.models.negotiation import Negotiation, NegotiationMessage
from app.models.quote import QuoteLine, SupplierQuote
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Tenant
from app.services.review import route_to_review
from app.services.subject_link import subject_link
from sqlalchemy.ext.asyncio import AsyncSession

_ROUTE_TREE = Path(__file__).parents[4] / "apps" / "web" / "src" / "routeTree.gen.ts"


def _web_routes() -> set[str]:
    return set(re.findall(r"^  '(/[^']*)'", _ROUTE_TREE.read_text(), re.MULTILINE))


class _World:
    def __init__(self, tenant: Tenant) -> None:
        self.tenant = tenant
        self.ids: dict[str, UUID] = {}


async def _world(db: AsyncSession) -> _World:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(f"Subject link {suffix}", f"subject-link-{suffix}")
    user = AppUser(
        auth_user_id=f"subject-link-{suffix}", email=f"sl-{suffix}@example.test", name="SL"
    )
    db.add_all([tenant, user])
    await db.commit()
    world = _World(tenant)
    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(tenant_id=tenant.id, name="Acme", normalized_name="acme")
        item = CanonicalItem.new(tenant_id=tenant.id, name="Gloves", base_unit="each")
        db.add_all([supplier, item])
        await db.flush()
        pack = ItemPack.new(tenant_id=tenant.id, canonical_item_id=item.id, pack_name="box")
        negotiation = Negotiation.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            canonical_item_id=item.id,
            owner_user_id=user.id,
            currency="USD",
        )
        contract = Contract.new(
            tenant_id=tenant.id, supplier_id=supplier.id, effective_at=date(2026, 1, 1)
        )
        email = Document.new(
            tenant.id,
            id=uuid4(),
            storage_key="sl/a.eml",
            filename="a.eml",
            sha256=uuid4().hex,
            source="email",
            kind="email",
        )
        sheet = Document.new(
            tenant.id,
            id=uuid4(),
            storage_key="sl/po.csv",
            filename="po.csv",
            sha256=uuid4().hex,
            source="upload",
            kind="po",
        )
        quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            quoted_at=date(2026, 1, 1),
            currency="USD",
            document_id=email.id,
        )
        db.add_all([pack, negotiation, contract, email, sheet, quote])
        await db.flush()
        message = NegotiationMessage.new(
            tenant_id=tenant.id,
            negotiation_id=negotiation.id,
            round=1,
            direction="out",
            status="draft",
            body="ask",
        )
        constraint = ContractConstraint.new(
            tenant_id=tenant.id,
            contract_id=contract.id,
            kind=next(iter(ConstraintKind)),
            value={},
            clause_text="clause",
        )
        matched = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=quote.id,
            line_no=1,
            supplier_description="Gloves",
            quoted_price=Decimal("1.00"),
            quoted_unit="each",
            currency="USD",
            canonical_item_id=item.id,
        )
        unmatched = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=quote.id,
            line_no=2,
            supplier_description="Mystery",
            quoted_price=Decimal("1.00"),
            quoted_unit="each",
            currency="USD",
        )
        catalog = CatalogItem.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            supplier_sku=None,
            description="Unmapped gloves",
        )
        mapped_catalog = CatalogItem.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            supplier_sku=None,
            description="Mapped gloves",
            canonical_item_id=item.id,
        )
        db.add_all([message, constraint, matched, unmatched, catalog, mapped_catalog])
        await db.flush()
        await db.commit()
    world.ids = {
        "item": item.id,
        "pack": pack.id,
        "negotiation": negotiation.id,
        "message": message.id,
        "contract": contract.id,
        "constraint": constraint.id,
        "email": email.id,
        "sheet": sheet.id,
        "matched": matched.id,
        "unmatched": unmatched.id,
        "catalog": catalog.id,
        "mapped_catalog": mapped_catalog.id,
    }
    return world


@pytest.mark.asyncio
async def test_every_subject_type_links_to_a_web_route(db: AsyncSession) -> None:
    world = await _world(db)
    ids = world.ids
    opportunity, savings = uuid4(), uuid4()
    expected = {
        ("document", ids["email"]): f"/documents?highlight={ids['email']}",
        ("document", ids["sheet"]): f"/documents/{ids['sheet']}/map",
        ("negotiation", ids["negotiation"]): f"/negotiations/{ids['negotiation']}",
        ("negotiation_message", ids["message"]): f"/negotiations/{ids['negotiation']}",
        ("item", ids["item"]): f"/items/{ids['item']}",
        ("canonical_item", ids["item"]): f"/items/{ids['item']}",
        ("item_pack", ids["pack"]): f"/items/{ids['item']}",
        ("catalog_item", ids["catalog"]): "/review?review_kind=item_match",
        ("catalog_item", ids["mapped_catalog"]): f"/items/{ids['item']}",
        ("contract", ids["contract"]): f"/contracts/{ids['contract']}",
        ("contract_constraint", ids["constraint"]): f"/contracts/{ids['contract']}",
        ("quote_line", ids["matched"]): f"/compare?itemId={ids['item']}",
        ("quote_line", ids["unmatched"]): f"/documents?highlight={ids['email']}",
        ("opportunity", opportunity): f"/opportunities?id={opportunity}",
        ("savings_event", savings): "/savings",
    }
    routes = _web_routes()
    async with with_tenant(db, world.tenant.id):
        for (subject_type, subject_id), href in expected.items():
            link = await subject_link(db, subject_type, subject_id)
            assert link is not None, subject_type
            assert link.route in routes, subject_type
            assert link.href == href, subject_type
        assert await subject_link(db, "purchase_order", uuid4()) is None
        assert await subject_link(db, "negotiation_message", uuid4()) is None
        assert await subject_link(db, None, None) is None


@pytest.mark.asyncio
async def test_review_rows_carry_subject_link(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    world = await _world(db)
    tenant = world.tenant
    async with with_tenant(db, tenant.id):
        await route_to_review(
            db,
            kind="item_match",
            subject_type="item_pack",
            subject_id=world.ids["pack"],
            reason="confirm pack",
        )
        await db.commit()

    response = await client.get(
        "/review", headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    )

    assert response.status_code == 200
    [row] = response.json()
    assert row["subject_link"] == {
        "route": "/items/$id",
        "params": {"id": str(world.ids["item"])},
        "search": {},
        "href": f"/items/{world.ids['item']}",
    }


COVERS = ["GET /review"]
