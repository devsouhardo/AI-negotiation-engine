"""Pure date math for contract renewal and expiry alerts. No I/O, no DB."""

import calendar
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal, Protocol

RENEWAL_WINDOW_DAYS = 30
EXPIRY_WINDOW_DAYS = 45


class RenewalConstraint(Protocol):
    """Duck-typed shape of one contract constraint row this rule reads."""

    kind: str
    value: dict[str, object]
    needs_review: bool


class DatedContract(Protocol):
    """Duck-typed shape of one contract row this rule reads."""

    expires_at: date | None


@dataclass(frozen=True)
class Alert:
    """One renewal or expiry alert due within its window."""

    kind: str
    deadline: date
    days_left: int
    missed: bool


def alerts_for(
    contract: DatedContract,
    constraints: Sequence[RenewalConstraint],
    today: date,
) -> list[Alert]:
    """Return the renewal and expiry alerts due for one contract on ``today``."""

    expires_at = contract.expires_at
    if expires_at is None or today > expires_at:
        return []

    alerts: list[Alert] = []
    for constraint in constraints:
        if constraint.kind != "renewal" or constraint.needs_review:
            continue
        notice_days = constraint.value.get("notice_days")
        if not isinstance(notice_days, int):
            continue
        notice_deadline = expires_at - timedelta(days=notice_days)
        days_left = (notice_deadline - today).days
        if days_left <= RENEWAL_WINDOW_DAYS:
            alerts.append(
                Alert(
                    kind="contract_renewal",
                    deadline=notice_deadline,
                    days_left=days_left,
                    missed=today > notice_deadline,
                )
            )

    expiry_days_left = (expires_at - today).days
    if expiry_days_left <= EXPIRY_WINDOW_DAYS:
        alerts.append(
            Alert(
                kind="contract_expiry",
                deadline=expires_at,
                days_left=expiry_days_left,
                missed=False,
            )
        )

    return alerts


ExpiryStatus = Literal["active", "expired", "auto_renewed"]


@dataclass(frozen=True)
class ExpiryState:
    """Where a contract stands against its expiry date on one day.

    ``notice_due`` is the last day to give notice against an auto-renewal (#798), and
    ``expiring_soon`` puts an active contract inside the expiry alert's window.
    """

    status: ExpiryStatus
    renewed_until: date | None
    notice_missed: bool
    notice_due: date | None = None
    expiring_soon: bool = False


def _non_negative_int(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _add_months(start: date, months: int) -> date:
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def expiry_state(
    expires_at: date | None,
    constraints: Sequence[RenewalConstraint],
    today: date,
) -> ExpiryState:
    """Classify a contract as active, expired or auto-renewed on ``today``.

    Only an accepted auto-renewal clause with ``notice_days`` counts. Past expiry,
    such a clause means the notice window closed without notice on record; with a
    ``term_months`` the contract rolled into a new term ending at ``renewed_until``.
    """

    notice_days: int | None = None
    term_months: int | None = None
    for constraint in constraints:
        if constraint.kind != "renewal" or constraint.needs_review:
            continue
        if constraint.value.get("auto") is not True:
            continue
        notice_days = _non_negative_int(constraint.value.get("notice_days"))
        if notice_days is None:
            continue
        term = _non_negative_int(constraint.value.get("term_months"))
        term_months = term if term else None
        break

    if expires_at is None:
        return ExpiryState(status="active", renewed_until=None, notice_missed=False)

    notice_due = None if notice_days is None else expires_at - timedelta(days=notice_days)
    notice_missed = notice_due is not None and today > notice_due
    if today <= expires_at:
        return ExpiryState(
            status="active",
            renewed_until=None,
            notice_missed=notice_missed,
            notice_due=notice_due,
            expiring_soon=(expires_at - today).days <= EXPIRY_WINDOW_DAYS,
        )
    if notice_days is None or term_months is None:
        return ExpiryState(
            status="expired", renewed_until=None, notice_missed=notice_missed, notice_due=notice_due
        )

    renewed_until = expires_at
    terms = 0
    while renewed_until < today:
        terms += 1
        renewed_until = _add_months(expires_at, term_months * terms)
    return ExpiryState(
        status="auto_renewed",
        renewed_until=renewed_until,
        notice_missed=True,
        notice_due=notice_due,
    )


__all__ = ["Alert", "ExpiryState", "ExpiryStatus", "alerts_for", "expiry_state"]
