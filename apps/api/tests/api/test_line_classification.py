"""Line classification through persistence and the real normalization gates."""

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, cast
from uuid import uuid4

import pytest
from app.db.tenant import with_tenant
from app.jobs.normalize import _load_rows
from app.models.enums import LineType
from app.models.item import CanonicalItem
from app.models.quote import QuoteLine, SupplierQuote
from app.models.review import ReviewItem
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.models.tenant_settings import TenantSettings
from app.rules.fx import Converted
from app.rules.types import NormalizedPrice, Unresolved
from app.schemas.quote_extraction import ExtractedLine, SpanRef
from app.services.line_classification import classify_lines
from app.services.normalization import normalize_row
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from app.ai.provider import Provider


class _FakeProvider:
    def __init__(self, line_type: str = "goods", confidence: float = 0.5) -> None:
        self.line_type = line_type
        self.confidence = confidence

    async def complete_structured(self, **kwargs: object) -> object:
        del kwargs
        decision = type(
            "Decision",
            (),
            {"index": 0, "line_type": self.line_type, "confidence": self.confidence},
        )()
        return type("Result", (), {"value": [decision]})()


def _line(description: str, price: str, quantity: str | None = "10") -> ExtractedLine:
    return ExtractedLine(
        description=description,
        quoted_price=price,
        quoted_unit="each",
        quantity=quantity,
        currency="USD",
        tax_included="false",
        confidence=95,
        evidence=SpanRef(page=1, char_start=0, char_end=len(description), quoted_text=description),
    )


@pytest.mark.asyncio
async def test_low_confidence_marks_other_and_reviews(db: AsyncSession) -> None:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(f"Line type {suffix}", f"line-type-{suffix}")
    db.add(tenant)
    await db.commit()
    async with with_tenant(db, tenant.id):
        lines = [_line("Unclear adjustment", "4.00")]
        await classify_lines(db, cast("Provider", _FakeProvider()), lines, subject_id=tenant.id)
        [review] = list(await db.scalars(select(ReviewItem)))
        assert lines[0].line_type == "other"
        assert lines[0].meta["line_type_source"] == "model"
        assert review.kind == "low_confidence_extraction"
        assert review.reason == "line_type"


@pytest.mark.asyncio
async def test_quote_line_without_quantity_is_goods(db: AsyncSession) -> None:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(f"Line type {suffix}", f"line-type-{suffix}")
    db.add(tenant)
    await db.commit()
    async with with_tenant(db, tenant.id):
        lines = [_line("Roma tomatoes 25 lb case", "31.50", quantity=None)]
        await classify_lines(
            db, cast("Provider", _FakeProvider(confidence=0.95)), lines, subject_id=tenant.id
        )
        assert lines[0].line_type == "goods"
        assert list(await db.scalars(select(ReviewItem))) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("quantity", ["0", "-2"])
async def test_non_positive_quantity_is_other_and_reviewed(db: AsyncSession, quantity: str) -> None:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(f"Line type {suffix}", f"line-type-{suffix}")
    db.add(tenant)
    await db.commit()
    async with with_tenant(db, tenant.id):
        lines = [_line("Roma tomatoes 25 lb case", "31.50", quantity=quantity)]
        await classify_lines(
            db, cast("Provider", _FakeProvider(confidence=0.95)), lines, subject_id=tenant.id
        )
        [review] = list(await db.scalars(select(ReviewItem)))
        assert lines[0].line_type == "other"
        assert review.reason == "line_type"


@pytest.mark.asyncio
async def test_only_goods_lines_produce_observations(db: AsyncSession) -> None:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(f"Line gate {suffix}", f"line-gate-{suffix}")
    db.add(tenant)
    await db.commit()
    async with with_tenant(db, tenant.id):
        supplier = Supplier.new(tenant_id=tenant.id, name="Supplier", normalized_name="supplier")
        item = CanonicalItem.new(tenant_id=tenant.id, name="Widget", base_unit="each")
        db.add_all([supplier, item, TenantSettings.new(tenant.id)])
        await db.flush()
        quote = SupplierQuote.new(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            quoted_at=date(2026, 9, 27),
            currency="USD",
        )
        db.add(quote)
        await db.flush()
        goods = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=quote.id,
            line_no=1,
            supplier_description="Widget",
            quoted_price=Decimal("0.55"),
            quoted_unit="each",
            currency="USD",
            line_type=LineType.GOODS,
            canonical_item_id=item.id,
            quantity=Decimal("1000"),
            tax_included=False,
            tax_rate=Decimal("0"),
        )
        freight = QuoteLine.new(
            tenant_id=tenant.id,
            supplier_quote_id=quote.id,
            line_no=2,
            supplier_description="Shipping",
            quoted_price=Decimal("30.00"),
            quoted_unit="each",
            currency="USD",
            line_type=LineType.FREIGHT,
            canonical_item_id=item.id,
            quantity=Decimal("1000"),
            tax_included=False,
            tax_rate=Decimal("0"),
        )
        db.add_all([goods, freight])
        await db.flush()

        def fx(amount: Decimal, _from: str, _to: str, _date: date) -> Converted:
            return Converted(
                amount=amount,
                rate=Decimal("1"),
                source="identity",
                rate_date=date(2026, 9, 27),
            )

        result = await normalize_row(db, goods, fx, "USD")
        assert isinstance(result, NormalizedPrice)
        assert result.landed_unit_price == Decimal("0.550000")
        rows = await _load_rows(
            db,
            {"observation_ids": [str(goods.id), str(freight.id)]},
        )
        assert [row.id for row in rows] == [goods.id]
        freight_result = await normalize_row(db, freight, fx, "USD")
        assert isinstance(freight_result, Unresolved)
        assert freight_result.reasons == ("line_type_not_goods",)
        assert freight.normalized_unit_price is None
        assert freight.normalization_status != "normalized"


COVERS: list[str] = []
