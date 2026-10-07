"""check_integrations.py: one line per check, SKIP on blank keys, exit 1 on any FAIL, no secrets."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import check_integrations  # type: ignore[import-not-found]


def _boom(_env: object) -> str:
    raise RuntimeError(
        "PUT https://bucket.example/k?X-Amz-Credential=AKIA123&X-Amz-Signature=abc failed "
        "with key s3cr3t-value-123"
    )


def _wrong(_env: object) -> str:
    raise check_integrations.Fail("domain not verified")


def _skip(_env: object) -> str:
    raise check_integrations.Skip("ENV local")


def test_lines_and_exit_code(capsys: pytest.CaptureFixture[str]) -> None:
    checks = (
        ("ok", ("A",), lambda _env: "fine"),
        ("blank", ("A", "B"), lambda _env: pytest.fail("a check with a blank key must not run")),
        ("wrong", ("A",), _wrong),
        ("local", ("A",), _skip),
        ("boom", ("A",), _boom),
    )
    env = {"A": "set", "B": "", "STORAGE_SECRET_KEY": "s3cr3t-value-123"}

    assert check_integrations.run(checks, env) == 1

    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[:2] for line in lines] == [
        ["PASS", "ok"],
        ["SKIP", "blank"],
        ["FAIL", "wrong"],
        ["SKIP", "local"],
        ["FAIL", "boom"],
    ]
    assert lines[1].endswith("B blank")
    assert "s3cr3t-value-123" not in lines[4]
    assert "AKIA123" not in lines[4]
    assert "https://bucket.example/k?***" in lines[4]


def test_skips_and_passes_exit_zero(capsys: pytest.CaptureFixture[str]) -> None:
    checks = (("ok", ("A",), lambda _env: "fine"), ("blank", ("B",), lambda _env: "never"))

    assert check_integrations.run(checks, {"A": "set"}) == 0
    assert "never" not in capsys.readouterr().out
