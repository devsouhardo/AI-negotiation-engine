"""Tests for the 0189_roles_and_grants Alembic migration."""

import importlib
from unittest.mock import patch

migration = importlib.import_module("app.migrations.versions.20260914_0189_roles_and_grants")


def test_revision_chain() -> None:
    assert migration.revision == "0189_roles_and_grants"
    assert migration.down_revision == "0188_site"


def test_upgrade_grants() -> None:
    executed_statements: list[str] = []

    def fake_execute(sql: str) -> None:
        executed_statements.append(sql)

    with patch("alembic.op.execute", side_effect=fake_execute):
        migration.upgrade()

    full_sql = "\n".join(executed_statements)
    assert "IF NOT EXISTS" in full_sql
    assert "apron_app" in full_sql
    assert "apron_migrate" in full_sql
    assert "GRANT USAGE ON SCHEMA public TO apron_app" in full_sql
    assert "ALTER DEFAULT PRIVILEGES FOR ROLE apron_migrate IN SCHEMA public" in full_sql
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO apron_app" in full_sql
    assert "GRANT USAGE, SELECT ON SEQUENCES TO apron_app" in full_sql
    assert (
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO apron_app"
        in full_sql
    )
    assert "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO apron_app" in full_sql


def test_upgrade_grants_nothing_dangerous() -> None:
    executed_statements: list[str] = []

    def fake_execute(sql: str) -> None:
        executed_statements.append(sql)

    with patch("alembic.op.execute", side_effect=fake_execute):
        migration.upgrade()

    full_sql = "\n".join(executed_statements)
    for dangerous in (
        "BYPASSRLS",
        "SUPERUSER",
        "OWNER TO apron_app",
        "GRANT ALL",
        "TRUNCATE",
        "CREATE ON SCHEMA public TO apron_app",
        "PASSWORD",
        "TO CURRENT_USER",
    ):
        assert dangerous not in full_sql, f"upgrade() must never emit {dangerous!r}"


def test_downgrade_revokes() -> None:
    executed_statements: list[str] = []

    def fake_execute(sql: str) -> None:
        executed_statements.append(sql)

    with patch("alembic.op.execute", side_effect=fake_execute):
        migration.downgrade()

    full_sql = "\n".join(executed_statements)
    assert "REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM apron_app" in full_sql
    assert "REVOKE USAGE, SELECT ON SEQUENCES FROM apron_app" in full_sql
    assert (
        "REVOKE SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public FROM apron_app"
        in full_sql
    )
    assert "REVOKE USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public FROM apron_app" in full_sql
    assert "REVOKE USAGE ON SCHEMA public FROM apron_app" in full_sql
