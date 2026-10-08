"""Unit tests for denial audit writing and deduplication."""

from collections.abc import Iterator
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from app.services import denials
from app.services.denials import record_denial


@pytest.fixture(autouse=True)
def _clear_recent() -> Iterator[None]:
    denials._recent.clear()
    yield
    denials._recent.clear()


@pytest.mark.asyncio
async def test_dedupe_skips_same_key_same_minute_and_resets_next_minute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_mock = AsyncMock()
    monkeypatch.setattr(denials, "_write", write_mock)

    current_time = 1000.0
    monkeypatch.setattr(denials, "_now", lambda: current_time)

    session = AsyncMock()
    user_id = uuid4()
    dedupe_key = ("auth.denied", str(user_id), "GET /test", "policy.write")

    # 1st call -> writes
    await record_denial(
        session,
        action="auth.denied",
        tenant_id=uuid4(),
        actor=None,
        entity_type="app_user",
        entity_id=user_id,
        details={"route": "GET /test"},
        dedupe_key=dedupe_key,
    )
    assert write_mock.call_count == 1

    # 2nd call, same minute -> skipped
    await record_denial(
        session,
        action="auth.denied",
        tenant_id=uuid4(),
        actor=None,
        entity_type="app_user",
        entity_id=user_id,
        details={"route": "GET /test"},
        dedupe_key=dedupe_key,
    )
    assert write_mock.call_count == 1

    # 3rd call, same minute -> skipped
    await record_denial(
        session,
        action="auth.denied",
        tenant_id=uuid4(),
        actor=None,
        entity_type="app_user",
        entity_id=user_id,
        details={"route": "GET /test"},
        dedupe_key=dedupe_key,
    )
    assert write_mock.call_count == 1

    # Advance time by 60 seconds (next minute bucket) -> writes
    current_time = 1060.0
    await record_denial(
        session,
        action="auth.denied",
        tenant_id=uuid4(),
        actor=None,
        entity_type="app_user",
        entity_id=user_id,
        details={"route": "GET /test"},
        dedupe_key=dedupe_key,
    )
    assert write_mock.call_count == 2

    # Different dedupe key in the same minute -> writes
    diff_key = ("auth.denied", str(user_id), "GET /other", "policy.write")
    await record_denial(
        session,
        action="auth.denied",
        tenant_id=uuid4(),
        actor=None,
        entity_type="app_user",
        entity_id=user_id,
        details={"route": "GET /other"},
        dedupe_key=diff_key,
    )
    assert write_mock.call_count == 3


@pytest.mark.asyncio
async def test_failed_write_does_not_raise_and_is_not_deduped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_mock = AsyncMock(side_effect=RuntimeError("db error"))
    monkeypatch.setattr(denials, "_write", write_mock)

    session = AsyncMock()
    user_id = uuid4()
    dedupe_key = ("auth.denied", str(user_id), "GET /test", "policy.write")

    # Should not raise any exception
    await record_denial(
        session,
        action="auth.denied",
        tenant_id=uuid4(),
        actor=None,
        entity_type="app_user",
        entity_id=user_id,
        details={"route": "GET /test"},
        dedupe_key=dedupe_key,
    )
    assert write_mock.call_count == 1
    # Key was not cached because write failed
    assert dedupe_key not in denials._recent

    # Fix the mock so next write succeeds
    write_mock.side_effect = None
    await record_denial(
        session,
        action="auth.denied",
        tenant_id=uuid4(),
        actor=None,
        entity_type="app_user",
        entity_id=user_id,
        details={"route": "GET /test"},
        dedupe_key=dedupe_key,
    )
    assert write_mock.call_count == 2
    assert dedupe_key in denials._recent
