"""Prove 0191_role_grants_least_privilege's revokes actually took effect on apron_app.

Unlike a test that manually re-runs ``REVOKE`` on a throwaway role right before
asserting denial (which only proves Postgres privilege revocation works in
general), this checks the real, current privileges of ``apron_app`` itself
against a migrated database. ``has_table_privilege`` only inspects the grant,
not the connection identity, so this works whether or not ``apron_app`` has
``LOGIN``.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def _apron_app_exists(db: AsyncSession) -> bool:
    return bool(
        await db.scalar(
            text("SELECT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app')")
        )
    )


async def test_apron_app_cannot_delete_price_observation(db: AsyncSession) -> None:
    if not await _apron_app_exists(db):
        pytest.skip("apron_app role does not exist in this environment")
    allowed = await db.scalar(
        text("SELECT has_table_privilege('apron_app', 'price_observation', 'DELETE')")
    )
    assert allowed is False


async def test_apron_app_cannot_delete_or_update_audit_log(db: AsyncSession) -> None:
    if not await _apron_app_exists(db):
        pytest.skip("apron_app role does not exist in this environment")
    can_delete = await db.scalar(
        text("SELECT has_table_privilege('apron_app', 'audit_log', 'DELETE')")
    )
    can_update = await db.scalar(
        text("SELECT has_table_privilege('apron_app', 'audit_log', 'UPDATE')")
    )
    assert can_delete is False
    assert can_update is False


async def test_apron_app_retains_select_insert_on_both_tables(db: AsyncSession) -> None:
    """The revoke is narrow: apron_app still needs SELECT and INSERT to function."""

    if not await _apron_app_exists(db):
        pytest.skip("apron_app role does not exist in this environment")
    for table in ("audit_log", "price_observation"):
        for privilege in ("SELECT", "INSERT"):
            allowed = await db.scalar(
                text(f"SELECT has_table_privilege('apron_app', '{table}', '{privilege}')")
            )
            assert allowed is True, f"expected apron_app to retain {privilege} on {table}"
