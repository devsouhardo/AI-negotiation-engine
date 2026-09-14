"""The statement guard rejects tenant-table access with no tenant context set."""

import pytest
from app.db.guard import TenantContextMissing, assert_tenant_context, tenant_tables
from app.models.tenant import Membership, Tenant
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def test_query_on_tenant_table_without_context_raises() -> None:
    with pytest.raises(TenantContextMissing, match="membership"):
        assert_tenant_context(str(select(Membership)))


async def test_query_on_non_tenant_table_without_context_ok(db: AsyncSession) -> None:
    assert "tenant" not in tenant_tables()

    await db.execute(select(Tenant))


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO membership (id, tenant_id) VALUES ($1, $2)",
        "UPDATE membership SET role = $1",
        "DELETE FROM membership WHERE id = $1",
        'SELECT a.id FROM app_user AS a JOIN "membership" AS m ON m.user_id = a.id',
        "SELECT * FROM public.membership",
        'SELECT * FROM "public"."membership"',
        'SELECT * FROM public."membership"',
    ],
)
def test_every_dml_shape_is_guarded(statement: str) -> None:
    with pytest.raises(TenantContextMissing):
        assert_tenant_context(statement)


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE membership ENABLE ROW LEVEL SECURITY",
        "CREATE POLICY membership_tenant_isolation ON membership USING (true)",
        "CREATE INDEX ix_membership_tenant_id ON membership (tenant_id)",
    ],
)
def test_ddl_is_not_guarded(statement: str) -> None:
    """Migrations create the tenant tables before any tenant context can exist."""

    assert_tenant_context(statement)


def test_allow_unscoped_env_flag_bypasses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOW_UNSCOPED", "1")

    assert_tenant_context(str(select(Membership)))
