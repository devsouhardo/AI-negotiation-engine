"""Set the global GATES_PASSED platform flag from a green gates report (#294).

    set_gates_passed.py --report gates-report.json

Admin only: connects through DATABASE_URL_MIGRATE, the operator credential, never the runtime
role. Refuses unless the report from gates.py passed every row, was produced on a clean tree,
and is for the commit checked out here. Writes the flag with the commit sha and the report's
sha256, plus a global audit row. GATES_PASSED unlocks autonomy level 3 (#260); never set it
by hand in the database.
"""

import argparse
import asyncio
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.engine import get_migrate_engine
from app.db.guard import current_tenant_id
from app.db.session import SessionLocal
from app.models.platform_flag import GATES_PASSED, PlatformFlag
from app.services.audit import audit
from app.services.platform_flags import reset_cache
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession


class NotGreenError(Exception):
    """The report does not prove every gate passed on this commit."""


def _check(report: object, head_sha: str) -> None:
    if not isinstance(report, dict):
        raise NotGreenError("report is not a gates.py report")
    rows = report.get("rows")
    if not rows or not isinstance(rows, list):
        raise NotGreenError("report has no gate rows")
    if report.get("passed") is not True or any(row.get("status") != "PASS" for row in rows):
        failing = [row.get("gate") for row in rows if row.get("status") != "PASS"]
        raise NotGreenError(f"gates did not all pass: {failing}")
    if report.get("dirty"):
        raise NotGreenError("report was produced on a tree with uncommitted changes")
    if report.get("sha") != head_sha:
        raise NotGreenError(f"report is for {report.get('sha')}, this checkout is {head_sha}")


async def set_gates_passed(session: AsyncSession, report_path: Path, *, head_sha: str) -> str:
    """Validate the report, then upsert the flag and its audit row in ``session``'s transaction."""

    try:
        raw = report_path.read_bytes()  # noqa: ASYNC240 -- one small local file, CLI only
        report = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise NotGreenError(f"cannot read report {report_path}: {exc}") from exc
    _check(report, head_sha)

    digest = hashlib.sha256(raw).hexdigest()
    values = {
        "value": True,
        "set_by": "scripts/set_gates_passed.py",
        "note": f"sha={head_sha} report_sha256={digest}",
    }
    statement = insert(PlatformFlag).values(name=GATES_PASSED, **values)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[PlatformFlag.name], set_={**values, "set_at": statement.excluded.set_at}
        )
    )
    # Same as the worker's global job audit (app/jobs/queue.py): the statement guard wants a
    # non-empty context to touch audit_log; no app.tenant_id is set on the connection, so RLS
    # still sees a NULL-tenant global row.
    guard_token = current_tenant_id.set(uuid4())
    try:
        await audit(
            session,
            action="platform_flag.set",
            entity_type="platform_flag",
            entity_id=None,
            after={"name": GATES_PASSED, "value": True, "sha": head_sha, "report_sha256": digest},
            global_row=True,
        )
        await session.flush()
    finally:
        current_tenant_id.reset(guard_token)
    reset_cache()
    return f"GATES_PASSED set at {head_sha}"


async def _main(report_path: Path, head_sha: str) -> str:
    async with SessionLocal(bind=get_migrate_engine()) as session, session.begin():
        return await set_gates_passed(session, report_path, head_sha=head_sha)


def main() -> int:
    parser = argparse.ArgumentParser(description="Set GATES_PASSED from a green gates report")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    head_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    try:
        print(asyncio.run(_main(args.report, head_sha)))
    except NotGreenError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
