"""Pure contract date-math tests: no I/O, no DB."""

from dataclasses import dataclass, field
from datetime import date

from app.rules.contract_dates import alerts_for


@dataclass
class _Contract:
    expires_at: date | None


@dataclass
class _Constraint:
    kind: str
    value: dict[str, object] = field(default_factory=dict)
    needs_review: bool = False


def test_renewal_within_30_days() -> None:
    contract = _Contract(expires_at=date(2027, 3, 1))
    constraints = [
        _Constraint(kind="renewal", value={"auto": True, "notice_days": 100}),
        # A needs_review constraint would otherwise fire; it must be ignored.
        _Constraint(kind="renewal", value={"auto": True, "notice_days": 200}, needs_review=True),
    ]
    today = date(2026, 10, 25)

    alerts = alerts_for(contract, constraints, today)

    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.kind == "contract_renewal"
    assert alert.deadline == date(2026, 11, 21)
    assert alert.days_left == 27
    assert alert.missed is False


def test_missed_notice_flagged() -> None:
    contract = _Contract(expires_at=date(2026, 9, 30))
    constraints = [_Constraint(kind="renewal", value={"auto": True, "notice_days": 60})]
    today = date(2026, 9, 9)

    alerts = alerts_for(contract, constraints, today)

    renewal = next(a for a in alerts if a.kind == "contract_renewal")
    assert renewal.deadline == date(2026, 8, 1)
    assert renewal.days_left == -39
    assert renewal.missed is True


def test_expiry_within_45_days() -> None:
    contract = _Contract(expires_at=date(2026, 10, 1))
    today = date(2026, 9, 1)

    alerts = alerts_for(contract, [], today)

    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.kind == "contract_expiry"
    assert alert.deadline == date(2026, 10, 1)
    assert alert.days_left == 30
    assert alert.missed is False


def test_expired_contract_no_alert() -> None:
    contract = _Contract(expires_at=date(2026, 1, 1))
    constraints = [_Constraint(kind="renewal", value={"auto": True, "notice_days": 60})]

    assert alerts_for(contract, constraints, date(2026, 6, 1)) == []
    assert alerts_for(_Contract(expires_at=None), constraints, date(2026, 6, 1)) == []
