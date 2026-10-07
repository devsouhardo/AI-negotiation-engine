"""Parallel worktrees each get their own test database (tests/conftest.py)."""

import pytest

from tests.conftest import _checkout_database_name, _per_checkout

SHARED = "postgresql+asyncpg://apron_app:apron_app@localhost:5432/apron_test"


def test_shared_test_database_becomes_per_checkout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("APRON_TEST_SHARED_DB", raising=False)

    url = _per_checkout(SHARED)

    assert url == SHARED.replace("/apron_test", f"/{_checkout_database_name()}")
    assert _checkout_database_name().startswith("apron_test_")
    assert len(_checkout_database_name()) <= 63


def test_ci_opt_out_and_explicit_names_are_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APRON_TEST_SHARED_DB", raising=False)
    monkeypatch.delenv("CI", raising=False)
    explicit = SHARED.replace("/apron_test", "/apron_test_624")
    assert _per_checkout(explicit) == explicit

    monkeypatch.setenv("APRON_TEST_SHARED_DB", "1")
    assert _per_checkout(SHARED) == SHARED

    monkeypatch.delenv("APRON_TEST_SHARED_DB")
    monkeypatch.setenv("CI", "true")
    assert _per_checkout(SHARED) == SHARED
