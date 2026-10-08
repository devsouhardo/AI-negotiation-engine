"""Request values PostgreSQL cannot store are 422s, not 500s (found by the contract fuzz, #675)."""

from decimal import Decimal

import pytest
from app.schemas.contract import RenewalConstraint
from app.schemas.site import SitePatch
from pydantic import ValidationError


def test_nul_inside_json_is_rejected() -> None:
    with pytest.raises(ValidationError):
        SitePatch(address={"line\x00": "1 Dock Road"})
    with pytest.raises(ValidationError):
        SitePatch(address={"lines": ["1 Dock\x00 Road"]})
    assert SitePatch(address={"lines": ["1 Dock Road"]}).address == {"lines": ["1 Dock Road"]}


def _renewal(**fields: object) -> dict[str, object]:
    return {"kind": "renewal", "value": {"auto": False}, "clause_text": "Renews yearly", **fields}


def test_page_past_int32_is_rejected() -> None:
    with pytest.raises(ValidationError):
        RenewalConstraint.model_validate(_renewal(page=2**31))
    assert RenewalConstraint.model_validate(_renewal(page=2**31 - 1)).page == 2**31 - 1


def test_confidence_beyond_its_column_scale_is_rejected() -> None:
    with pytest.raises(ValidationError):
        RenewalConstraint.model_validate(_renewal(extraction_confidence="1.8e-103"))
    constraint = RenewalConstraint.model_validate(_renewal(extraction_confidence="0.875"))
    assert constraint.extraction_confidence == Decimal("0.875")
