"""Pure date math for contract renewal and expiry alerts. No I/O, no DB."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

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


__all__ = ["Alert", "alerts_for"]
