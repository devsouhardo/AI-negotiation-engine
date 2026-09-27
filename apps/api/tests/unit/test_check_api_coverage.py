"""Tests for the API operation coverage check."""

import json
import sys
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(API_ROOT / "scripts"))
import check_api_coverage  # type: ignore[import-not-found]  # noqa: E402


def _write_spec(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "paths": {
                    "/suppliers": {
                        "get": {"operationId": "list_suppliers"},
                        "post": {"operationId": "create_supplier"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )


def test_uncovered_operation_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    spec_path = tmp_path / "openapi.json"
    tests_dir = tmp_path / "api-tests"
    tests_dir.mkdir()
    _write_spec(spec_path)
    (tests_dir / "test_suppliers.py").write_text(
        'COVERS = ["GET /suppliers"]\n'
        "async def test_list(client):\n"
        '    await client.get("/suppliers")\n',
        encoding="utf-8",
    )

    result = check_api_coverage.main(["--openapi", str(spec_path), "--tests-dir", str(tests_dir)])

    assert result == 1
    output = capsys.readouterr().out
    assert "POST /suppliers" in output


def test_claim_without_call_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    spec_path = tmp_path / "openapi.json"
    tests_dir = tmp_path / "api-tests"
    tests_dir.mkdir()
    _write_spec(spec_path)
    (tests_dir / "test_suppliers.py").write_text(
        'COVERS = ["GET /suppliers"]\n'
        "async def test_items(client):\n"
        '    await client.get("/items")\n',
        encoding="utf-8",
    )

    result = check_api_coverage.main(["--openapi", str(spec_path), "--tests-dir", str(tests_dir)])

    assert result == 1
    output = capsys.readouterr().out
    assert "GET /suppliers" in output
    assert "not exercised" in output
