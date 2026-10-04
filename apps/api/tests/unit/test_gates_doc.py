"""docs/GATES.md (#294): every plan gate is a row and every row points at real, marked tests."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import gates  # type: ignore[import-not-found]

PLAN: Path = gates.ROOT / "docs" / "solution-plan-v1.0.txt"

# Plan section 16 wraps its table across lines, so the nine area names are listed here
# and each is checked against the section text below.
SECTION_16 = (
    "Quote extraction",
    "Unit/pack normalization",
    "Financial calculations",
    "Evidence",
    "Policy",
    "Tenant isolation",
    "Prompt injection",
    "Savings",
    "Human override",
)


def _section(start: str, end: str) -> list[str]:
    lines = PLAN.read_text(encoding="utf-8").splitlines()
    first = next(i for i, line in enumerate(lines) if line.strip().startswith(start))
    last = next(i for i, line in enumerate(lines) if line.strip().startswith(end))
    return lines[first + 1 : last]


def _gate_names() -> set[str]:
    return {row.gate for row in gates.parse_rows(gates.GATES_DOC)}


def test_every_gate_row_points_at_existing_marked_tests() -> None:
    rows = gates.parse_rows(gates.GATES_DOC)
    assert rows
    assert all(row.proofs for row in rows), [row.gate for row in rows if not row.proofs]
    assert gates.problems(rows) == []


def test_problems_catches_missing_and_unmarked_tests() -> None:
    row = gates.Row(
        gate="x",
        plan="§0",
        proofs=(
            "tests/unit/test_gates_doc.py::test_no_such_test",
            "tests/unit/test_gates_doc.py::test_problems_catches_missing_and_unmarked_tests",
            "e2e/flows/no-such.spec.ts",
        ),
        jobs="api",
    )
    found = gates.problems([row])
    assert len(found) == 3, found


def test_every_plan_section_16_gate_present() -> None:
    section = " ".join(_section("16. AI Evaluation", "17. Revised"))
    names = _gate_names()
    for name in SECTION_16:
        assert name in section, name
        assert name in names, name


def test_every_section_21_item_present() -> None:
    items = [
        line.strip().split(" ", 1)[1].strip()
        for line in _section("21. Definition of Done", "22. Final")
        if line.strip() and not line.startswith("===")
    ]
    assert len(items) == 12, items
    names = _gate_names()
    for item in items:
        assert item in names, item
    assert "No 5xx anywhere, and problem details on every 4xx." in names


def test_spec_outcomes_reads_playwright_json() -> None:
    report = {
        "suites": [
            {
                "file": "flows/a.spec.ts",
                "specs": [{"file": "flows/a.spec.ts", "ok": True, "tests": []}],
            },
            {
                "file": "flows/b.spec.ts",
                "suites": [
                    {
                        "specs": [
                            {"file": "flows/b.spec.ts", "ok": True, "tests": []},
                            {"file": "flows/b.spec.ts", "ok": False, "tests": []},
                        ]
                    }
                ],
            },
            {
                "file": "flows/c.spec.ts",
                "specs": [
                    {"file": "flows/c.spec.ts", "ok": True, "tests": [{"status": "skipped"}]}
                ],
            },
        ]
    }
    outcomes: dict[str, list[str]] = {}
    gates._spec_outcomes(report, outcomes)
    assert {spec: gates._outcome(found) for spec, found in outcomes.items()} == {
        "e2e/flows/a.spec.ts": gates.PASS,
        "e2e/flows/b.spec.ts": gates.FAIL,
        "e2e/flows/c.spec.ts": gates.SKIP,
    }
