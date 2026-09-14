"""Tests for role-based permission assignments."""

from uuid import UUID

from app.auth.permissions import ROLE_PERMISSIONS, Permission, has
from app.auth.principal import Principal, Role


def _principal(role: Role) -> Principal:
    return Principal(
        tenant_id=UUID("00000000-0000-0000-0000-000000000001"),
        user_id=UUID("00000000-0000-0000-0000-000000000002"),
        role=role,
        is_operator=False,
    )


def test_admin_has_every_permission() -> None:
    principal = _principal(Role.ADMIN)

    assert all(has(principal, permission) for permission in Permission)


def test_buyer_cannot_write_policy_or_decide_high() -> None:
    principal = _principal(Role.BUYER)

    assert not has(principal, Permission.POLICY_WRITE)
    assert not has(principal, Permission.APPROVAL_DECIDE_HIGH)
    assert has(principal, Permission.REVIEW_RESOLVE)
    assert has(principal, Permission.NEGOTIATION_WRITE)
    assert has(principal, Permission.DOCUMENT_WRITE)
    assert has(principal, Permission.APPROVAL_DECIDE_MEDIUM)


def test_every_permission_assigned_to_some_role() -> None:
    assigned = set().union(*ROLE_PERMISSIONS.values())

    assert set(Permission) <= assigned
