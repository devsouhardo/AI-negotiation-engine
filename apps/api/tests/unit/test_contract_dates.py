"""Pure contract date-math tests: no I/O, no DB."""

from dataclasses import dataclass, field
from datetime import date

from app.rules.contract_dates import alerts_for, expiry_state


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


def test_expired_auto_renew_contract_reports_notice_missed_and_renewed_term() -> None:
    constraints = [
        _Constraint(kind="renewal", value={"auto": True, "term_months": 12, "notice_days": 60})
    ]

    state = expiry_state(date(2026, 9, 30), constraints, date(2026, 10, 6))

    assert state.status == "auto_renewed"
    assert state.renewed_until == date(2027, 9, 30)
    assert state.notice_missed is True


def test_expired_contract_without_auto_renewal_is_expired() -> None:
    state = expiry_state(date(2026, 9, 30), [], date(2026, 10, 6))

    assert state.status == "expired"
    assert state.renewed_until is None
    assert state.notice_missed is False


def test_auto_renewal_without_term_is_expired_with_notice_missed() -> None:
    constraints = [_Constraint(kind="renewal", value={"auto": True, "notice_days": 60})]

    state = expiry_state(date(2026, 9, 30), constraints, date(2026, 10, 6))

    assert state.status == "expired"
    assert state.notice_missed is True


def test_auto_renewal_rolls_over_several_terms_and_clamps_month_end() -> None:
    constraints = [
        _Constraint(kind="renewal", value={"auto": True, "term_months": 1, "notice_days": 10})
    ]

    state = expiry_state(date(2026, 1, 31), constraints, date(2026, 3, 15))

    assert state.status == "auto_renewed"
    assert state.renewed_until == date(2026, 3, 31)


def test_active_contract_inside_notice_window_is_active_and_missed() -> None:
    constraints = [_Constraint(kind="renewal", value={"auto": True, "notice_days": 60})]

    state = expiry_state(date(2026, 9, 30), constraints, date(2026, 9, 9))

    assert state.status == "active"
    assert state.renewed_until is None
    assert state.notice_missed is True


def test_review_pending_renewal_clause_is_ignored_after_expiry() -> None:
    constraints = [
        _Constraint(
            kind="renewal",
            value={"auto": True, "term_months": 12, "notice_days": 60},
            needs_review=True,
        )
    ]

    state = expiry_state(date(2026, 9, 30), constraints, date(2026, 10, 6))

    assert state.status == "expired"
    assert state.notice_missed is False


def test_notice_due_and_expiring_soon_follow_the_alert_windows() -> None:
    """The record says when notice was due and whether expiry is near (#798)."""

    constraints = [_Constraint(kind="renewal", value={"auto": True, "notice_days": 60})]

    near = expiry_state(date(2026, 11, 10), constraints, date(2026, 10, 12))
    edge = expiry_state(date(2026, 11, 26), [], date(2026, 10, 12))
    far = expiry_state(date(2026, 11, 27), [], date(2026, 10, 12))
    expired = expiry_state(date(2026, 10, 1), constraints, date(2026, 10, 12))

    assert (near.notice_due, near.notice_missed, near.expiring_soon) == (
        date(2026, 9, 11),
        True,
        True,
    )
    assert (edge.notice_due, edge.expiring_soon) == (None, True)
    assert far.expiring_soon is False
    assert (expired.notice_due, expired.expiring_soon) == (date(2026, 8, 2), False)
