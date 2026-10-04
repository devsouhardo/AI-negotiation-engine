"""set_gates_passed.py (#294): GATES_PASSED only from a green gates report of this commit."""

import hashlib
import json
import sys
from pathlib import Path

import pytest
from app.models.audit import AuditLog
from app.models.platform_flag import GATES_PASSED, PlatformFlag
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import set_gates_passed  # type: ignore[import-not-found]

COVERS: list[str] = []
SHA = "a" * 40


def _report(tmp_path: Path, **overrides: object) -> Path:
    report = {"sha": SHA, "passed": True, "rows": [{"gate": "Savings", "status": "PASS"}]}
    report.update(overrides)
    path = tmp_path / "gates-report.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    return path


async def _flag(db: AsyncSession) -> PlatformFlag | None:
    flag: PlatformFlag | None = await db.scalar(
        select(PlatformFlag).where(PlatformFlag.name == GATES_PASSED)
    )
    return flag


@pytest.mark.parametrize(
    "overrides",
    [
        {"passed": False},
        {"sha": "b" * 40},
        {"rows": [{"gate": "Savings", "status": "SKIP"}]},
        {"rows": []},
        {"dirty": True},
    ],
    ids=["failed", "other-commit", "skipped-row", "no-rows", "dirty-tree"],
)
async def test_refuses_without_green_report(
    db: AsyncSession, tmp_path: Path, overrides: dict[str, object]
) -> None:
    with pytest.raises(set_gates_passed.NotGreenError):
        await set_gates_passed.set_gates_passed(db, _report(tmp_path, **overrides), head_sha=SHA)
    assert await _flag(db) is None


async def test_refuses_without_report_file(db: AsyncSession, tmp_path: Path) -> None:
    with pytest.raises(set_gates_passed.NotGreenError):
        await set_gates_passed.set_gates_passed(db, tmp_path / "missing.json", head_sha=SHA)
    assert await _flag(db) is None


async def test_sets_flag_with_sha_and_audit(
    db: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _report(tmp_path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()

    message = await set_gates_passed.set_gates_passed(db, path, head_sha=SHA)

    assert message == f"GATES_PASSED set at {SHA}"
    flag = await _flag(db)
    assert flag is not None
    assert flag.value is True
    assert flag.note == f"sha={SHA} report_sha256={digest}"
    monkeypatch.setenv("ALLOW_UNSCOPED", "1")  # read the global audit row outside with_tenant
    audit = await db.scalar(
        select(AuditLog).where(
            AuditLog.action == "platform_flag.set", AuditLog.entity_type == "platform_flag"
        )
    )
    assert audit is not None
    assert audit.tenant_id is None
    assert audit.after == {
        "name": GATES_PASSED,
        "value": True,
        "sha": SHA,
        "report_sha256": digest,
    }

    # Running again on a later green report replaces the row rather than failing.
    await set_gates_passed.set_gates_passed(db, path, head_sha=SHA)
    assert (await _flag(db)) is not None
