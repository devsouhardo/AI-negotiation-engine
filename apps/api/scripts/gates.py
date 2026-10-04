"""Run every production-gate proof listed in docs/GATES.md and write a report (#294).

    gates.py [--skip-e2e] [--report gates-report.json]

Checks the table first: every pytest proof must exist and carry ``@pytest.mark.gate``, every
e2e proof must be a spec file. Then runs the pytest proofs with ``-m gate``, grouped the way
CI runs them, and the e2e specs through ``make e2e`` against the running seeded stack. Prints
one PASS/FAIL/SKIP line per row and exits 0 only when every row passed. The JSON report is
what set_gates_passed.py reads; ``--skip-e2e`` marks the e2e rows SKIP, so it is never green.
"""

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

API = Path(__file__).resolve().parents[1]
ROOT = API.parents[1]
GATES_DOC = ROOT / "docs" / "GATES.md"
E2E_RESULTS = ROOT / "e2e" / "test-results" / "results.json"

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"

# Same flags as the CI job that runs each directory (Makefile test-api, ci.yml contract).
_API_FLAGS = (
    "-W",
    "ignore:No path_separator found in configuration:DeprecationWarning",
    "--override-ini",
    "asyncio_default_fixture_loop_scope=session",
    "--override-ini",
    "asyncio_default_test_loop_scope=session",
)
PYTEST_GROUPS: dict[str, tuple[str, ...]] = {
    "unit": _API_FLAGS,
    "api": _API_FLAGS,
    "golden": _API_FLAGS,
    "rls": (),
    "security": (),
    "contract": ("-n", "4", "--hypothesis-max-examples=50"),
}


@dataclass(frozen=True)
class Row:
    gate: str
    plan: str
    proofs: tuple[str, ...]
    jobs: str


def parse_rows(path: Path) -> list[Row]:
    """The five-column gate rows of GATES.md; other tables and the header rows are skipped."""

    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 5 or cells[0] == "Gate" or set(cells[0]) <= {"-"}:  # noqa: PLR2004
            continue
        rows.append(Row(cells[0], cells[1], tuple(re.findall(r"`([^`]+)`", cells[2])), cells[3]))
    return rows


def _marked(path: Path) -> dict[str, bool]:
    """Top-level test functions in ``path`` and whether each carries the gate marker."""

    tree = ast.parse(path.read_text(encoding="utf-8"))
    module_marked = any(
        isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets)
        and "pytest.mark.gate" in ast.unparse(node.value)
        for node in tree.body
    )
    return {
        node.name: module_marked
        or any(ast.unparse(d) == "pytest.mark.gate" for d in node.decorator_list)
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }


def problems(rows: Iterable[Row]) -> list[str]:
    """Every proof that does not exist, is not a test, or lacks ``@pytest.mark.gate``."""

    found = []
    for row in rows:
        for proof in row.proofs:
            if "::" in proof:
                file, name = proof.split("::", 1)
                path = API / file
                if not path.is_file():
                    found.append(f"{row.gate}: {proof}: no such file")
                elif name not in (tests := _marked(path)):
                    found.append(f"{row.gate}: {proof}: no such test")
                elif not tests[name]:
                    found.append(f"{row.gate}: {proof}: missing @pytest.mark.gate")
            elif proof.startswith("e2e/") and proof.endswith(".spec.ts"):
                if not (ROOT / proof).is_file():
                    found.append(f"{row.gate}: {proof}: no such spec")
            else:
                found.append(f"{row.gate}: {proof}: not a pytest id or an e2e spec")
    return found


def _outcome(outcomes: list[str]) -> str:
    if not outcomes or FAIL in outcomes:
        return FAIL
    return SKIP if SKIP in outcomes else PASS


def _run_pytest(proofs: set[str]) -> dict[str, str]:
    """Run the pytest proofs group by group and return each proof's outcome."""

    by_group: dict[str, set[str]] = {}
    for proof in proofs:
        by_group.setdefault(proof.split("/")[1], set()).add(proof.split("::")[0])
    cases: dict[str, list[str]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for group, files in sorted(by_group.items()):
            junit = Path(tmp) / f"{group}.xml"
            command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "gate"]
            command += [*PYTEST_GROUPS[group], f"--junitxml={junit}", *sorted(files)]
            env = dict(os.environ)
            if group == "contract":
                # As ci.yml's contract job: migrate once so the xdist workers do not race the
                # upgrade, and keep the schema so no worker downgrades it under the others.
                migrate = env.get("DATABASE_URL_TEST_MIGRATE") or env["DATABASE_URL_TEST"]
                subprocess.run(
                    [sys.executable, "-m", "alembic", "upgrade", "head"],
                    cwd=API,
                    env=env | {"DATABASE_URL_MIGRATE": migrate},
                    check=True,
                )
                env["APRON_TEST_KEEP_SCHEMA"] = "1"
            print(f"$ pytest -m gate {' '.join(sorted(files))}", flush=True)
            subprocess.run(command, cwd=API, env=env, check=False)  # noqa: S603
            if not junit.is_file():
                continue
            for case in ET.parse(junit).iter("testcase"):  # noqa: S314 -- our own pytest output
                key = f"{case.get('classname', '').replace('.', '/')}.py::{case.get('name', '')}"
                children = {child.tag for child in case}
                outcome = FAIL if children & {"failure", "error"} else PASS
                if "skipped" in children:
                    outcome = SKIP
                cases.setdefault(key.split("[", maxsplit=1)[0], []).append(outcome)
    return {proof: _outcome(cases.get(proof, [])) for proof in proofs}


def _spec_outcomes(node: dict[str, object], out: dict[str, list[str]]) -> None:
    for suite in node.get("suites", []):  # type: ignore[attr-defined]
        for spec in suite.get("specs", []):
            skipped = any(test.get("status") == "skipped" for test in spec.get("tests", []))
            outcome = SKIP if skipped else PASS if spec.get("ok") else FAIL
            out.setdefault(f"e2e/{spec['file']}", []).append(outcome)
        _spec_outcomes(suite, out)


def _run_e2e(specs: set[str]) -> dict[str, str]:
    """Run the e2e specs through ``make e2e`` and read Playwright's JSON report."""

    E2E_RESULTS.unlink(missing_ok=True)
    args = " ".join(sorted(spec.removeprefix("e2e/") for spec in specs))
    print(f"$ make e2e ARGS='{args}'", flush=True)
    subprocess.run(["make", "e2e", f"ARGS={args}"], cwd=ROOT, check=False)  # noqa: S603, S607
    outcomes: dict[str, list[str]] = {}
    if E2E_RESULTS.is_file():
        _spec_outcomes(json.loads(E2E_RESULTS.read_text(encoding="utf-8")), outcomes)
    return {spec: _outcome(outcomes.get(spec, [])) for spec in specs}


def _git(*args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", type=Path, default=API / "gates-report.json")
    parser.add_argument("--skip-e2e", action="store_true", help="run only the pytest proofs")
    args = parser.parse_args()

    rows = parse_rows(GATES_DOC)
    if found := problems(rows):
        print("docs/GATES.md references proofs that cannot run:", *found, sep="\n  ")
        return 1
    sha, dirty = _git("rev-parse", "HEAD"), bool(_git("status", "--porcelain"))

    proofs = {proof for row in rows for proof in row.proofs}
    outcomes = _run_pytest({proof for proof in proofs if "::" in proof})
    specs = {proof for proof in proofs if "::" not in proof}
    outcomes |= dict.fromkeys(specs, SKIP) if args.skip_e2e else _run_e2e(specs)

    report_rows = [
        {
            "gate": row.gate,
            "plan": row.plan,
            "jobs": row.jobs,
            "status": _outcome([outcomes[proof] for proof in row.proofs]),
            "proofs": {proof: outcomes[proof] for proof in row.proofs},
        }
        for row in rows
    ]
    passed = all(row["status"] == PASS for row in report_rows)
    report = {
        "sha": sha,
        "dirty": dirty,
        "generated_at": datetime.now(UTC).isoformat(),
        "passed": passed,
        "rows": report_rows,
    }
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"\n{'status':<6}  gate")
    for row in report_rows:
        print(f"{row['status']:<6}  {row['gate']}")
        for proof, outcome in row["proofs"].items():  # type: ignore[attr-defined]
            if outcome != PASS:
                print(f"        {outcome}  {proof}")
    verdict = "all gates PASS" if passed else "gates NOT passed"
    print(f"\n{verdict} at {sha}{' (dirty tree)' if dirty else ''}; report {args.report}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
