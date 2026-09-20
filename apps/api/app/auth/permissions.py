"""Role-based permissions for authenticated API principals."""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING

from app.models.tenant import Role

if TYPE_CHECKING:
    from app.auth.principal import Principal


class Permission(StrEnum):
    """Actions controlled by the two supported organization roles."""

    SETTINGS_WRITE = "settings.write"
    POLICY_WRITE = "policy.write"
    APPROVAL_DECIDE_MEDIUM = "approval.decide.medium"
    APPROVAL_DECIDE_HIGH = "approval.decide.high"
    APPROVAL_DECIDE_CRITICAL = "approval.decide.critical"
    SUPPLIER_DO_NOT_CITE_WRITE = "supplier.do_not_cite.write"
    TENANT_EXPORT = "tenant.export"
    TENANT_DELETE = "tenant.delete"
    JOBS_ADMIN = "jobs.admin"
    REVIEW_RESOLVE = "review.resolve"
    NEGOTIATION_WRITE = "negotiation.write"
    DOCUMENT_WRITE = "document.write"
    OPPORTUNITY_DISMISS = "opportunity.dismiss"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.BUYER: frozenset(
        {
            Permission.APPROVAL_DECIDE_MEDIUM,
            Permission.REVIEW_RESOLVE,
            Permission.NEGOTIATION_WRITE,
            Permission.DOCUMENT_WRITE,
            Permission.OPPORTUNITY_DISMISS,
        }
    ),
}


def has(principal: Principal, perm: Permission) -> bool:
    """Return whether the principal's role grants ``perm``."""

    return perm in ROLE_PERMISSIONS[principal.role]


__all__ = ["ROLE_PERMISSIONS", "Permission", "has"]
