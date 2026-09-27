"""Validation and response-shaping tests for tenant settings schemas."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest
from app.schemas.settings import (
    ChecklistItem,
    ChecklistStatus,
    TenantSettingsRead,
    TenantSettingsUpdate,
)
from pydantic import ValidationError


def _row(*, checklist: dict[str, str]) -> SimpleNamespace:
    return SimpleNamespace(
        id=UUID("11111111-1111-1111-1111-111111111111"),
        tenant_id=UUID("22222222-2222-2222-2222-222222222222"),
        base_currency="USD",
        region="us",
        timezone="UTC",
        region_locked_at=None,
        retention_days=365,
        tax_default="unknown",
        digest_enabled=True,
        autonomy_level=1,
        won_definition=(
            "Supplier-written confirmation; manual agreed price allowed with buyer evidence"
        ),
        single_site=True,
        checklist=checklist,
        created_at=datetime(2026, 9, 10, tzinfo=UTC),
        updated_at=datetime(2026, 9, 10, tzinfo=UTC),
    )


def test_update_rejects_retention_below_30() -> None:
    with pytest.raises(ValidationError):
        TenantSettingsUpdate(retention_days=29)


def test_update_rejects_autonomy_above_3() -> None:
    """Level 3 is gated by the service (#260); level 4 never parses."""

    assert TenantSettingsUpdate(autonomy_level=3).autonomy_level == 3
    with pytest.raises(ValidationError):
        TenantSettingsUpdate(autonomy_level=4)


def test_update_rejects_unknown_checklist_key() -> None:
    with pytest.raises(ValidationError):
        TenantSettingsUpdate(checklist={"foo": "done"})


def test_read_fills_missing_checklist_keys_as_pending() -> None:
    result = TenantSettingsRead.model_validate(_row(checklist={}))

    assert len(result.checklist) == 10
    assert set(result.checklist) == set(ChecklistItem)
    assert set(result.checklist.values()) == {ChecklistStatus.PENDING}


def test_read_drops_checklist_keys_that_no_longer_exist() -> None:
    # m365_admin_consent, ms_publisher_verified and google_oauth_verified were
    # removed when Microsoft was dropped and Nylas took over Google
    # verification. Rows written before that still carry them, and a stored
    # row must stay readable rather than failing validation.
    row = _row(
        checklist={
            "m365_admin_consent": "done",
            "ms_publisher_verified": "pending",
            "google_oauth_verified": "done",
            "nda_dpa_signed": "done",
        }
    )

    result = TenantSettingsRead.model_validate(row)

    assert set(result.checklist) == set(ChecklistItem)
    assert result.checklist[ChecklistItem.NDA_DPA_SIGNED] == ChecklistStatus.DONE
    assert result.checklist[ChecklistItem.MAILBOX_CONNECTED] == ChecklistStatus.PENDING


def test_currency_uppercased_and_three_letters() -> None:
    assert TenantSettingsUpdate(base_currency="eur").base_currency == "EUR"

    with pytest.raises(ValidationError):
        TenantSettingsUpdate(base_currency="euro")


def test_read_round_trips_timezone() -> None:
    result = TenantSettingsRead.model_validate(_row(checklist={}))

    assert result.timezone == "UTC"


def test_update_accepts_a_valid_iana_zone() -> None:
    assert TenantSettingsUpdate(timezone="Pacific/Kiritimati").timezone == "Pacific/Kiritimati"


def test_update_rejects_an_unresolvable_timezone() -> None:
    with pytest.raises(ValidationError):
        TenantSettingsUpdate(timezone="not/a/zone")
