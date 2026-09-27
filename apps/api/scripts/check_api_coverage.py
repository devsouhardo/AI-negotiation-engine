"""Check that every OpenAPI operation has a matching API test request."""

import argparse
import ast
import json
import os
import re
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, cast

API_ROOT = Path(__file__).resolve().parents[1]
HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "options", "head"})
REQUEST_METHOD_AND_PATH_ARGS = 2

_DUMMY_SETTINGS = {
    "DATABASE_URL": "postgresql://apron:apron@localhost:5432/apron",
    "DATABASE_URL_POOLED": "postgresql://apron:apron@localhost:6432/apron",
    "DATABASE_URL_TEST": "postgresql://apron:apron@localhost:5432/apron_test",
    "AUTH_JWKS_URL": "http://auth.example.test/.well-known/jwks.json",
    "AUTH_ISSUER": "http://auth.example.test",
    "AUTH_AUDIENCE": "http://api.example.test",
    "INBOUND_EMAIL_HMAC_SECRET": "unused-openapi-schema",
    "INBOUND_EMAIL_DOMAIN": "ingest.example.test",
    "AI_MODEL": "unused-openapi-schema",
    "ENV": "local",
    "APP_BASE_URL": "http://localhost:8000",
    "WEB_BASE_URL": "http://localhost:5173",
}


def _openapi_from_application() -> dict[str, object]:
    os.environ.update(_DUMMY_SETTINGS)
    if str(API_ROOT) not in sys.path:
        sys.path.insert(0, str(API_ROOT))

    # Import after setting harmless schema-generation defaults; app.main creates its
    # module-level application when imported, but does not open a database connection.
    from app.config import Settings  # noqa: PLC0415
    from app.main import create_app  # noqa: PLC0415

    # Settings is the Pydantic environment boundary, where each declared field has its own type.
    settings = Settings(_env_file=None, **cast("dict[str, Any]", _DUMMY_SETTINGS))
    document = create_app(settings).openapi()
    return cast("dict[str, object]", document)


def _operation_set(spec: dict[str, object]) -> set[str]:
    paths = spec.get("paths")
    if not isinstance(paths, dict):
        raise ValueError("OpenAPI document has no paths object")

    operations: set[str] = set()
    for path, path_item in paths.items():
        if not isinstance(path, str) or not isinstance(path_item, dict):
            continue
        for method, operation in path_item.items():
            if method.lower() in HTTP_METHODS and isinstance(operation, dict):
                operations.add(f"{method.upper()} {path}")
    return operations


def _path_matches(template: str, request_path: str) -> bool:
    template_parts = template.split("?", 1)[0].split("/")
    request_parts = request_path.split("?", 1)[0].split("/")
    if len(template_parts) != len(request_parts):
        return False
    return all(
        (
            re.fullmatch(r"\{[^/{}]+\}", template_part) is not None
            if "__COVERS_PARAM__" in request_part
            else re.fullmatch(r"\{[^/{}]+\}", template_part) is not None
            or template_part == request_part
        )
        for template_part, request_part in zip(template_parts, request_parts, strict=True)
    )


def _string_values(node: ast.expr, assigned: dict[str, set[str]]) -> set[str]:
    values: set[str] = set()
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        values.add(node.value)
    elif isinstance(node, ast.Name):
        values.update(assigned.get(node.id, set()))
    elif isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            elif isinstance(value, ast.FormattedValue):
                parts.append("__COVERS_PARAM__")
            else:
                parts = []
                break
        if parts:
            values.add("".join(parts))
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _string_values(node.left, assigned)
        right = _string_values(node.right, assigned)
        values.update(f"{a}{b}" for a in left for b in right)
    elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        values.update(value for item in node.elts for value in _string_values(item, assigned))
    return values


def _assignments(tree: ast.Module) -> dict[str, set[str]]:
    assigned: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        targets: Iterable[ast.expr] = ()
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = (node.target,)
            value = node.value
        if value is None:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                assigned.setdefault(target.id, set()).update(_string_values(value, assigned))
    return assigned


def _call_route_values(call: ast.Call, assigned: dict[str, set[str]]) -> set[tuple[str, str]]:
    function = call.func
    if not isinstance(function, ast.Attribute):
        return set()
    method = function.attr.lower()
    args = call.args
    if method == "request":
        if len(args) < REQUEST_METHOD_AND_PATH_ARGS:
            return set()
        methods = _string_values(args[0], assigned)
        paths = _string_values(args[1], assigned)
        return {
            (request_method.upper(), path)
            for request_method in methods
            if request_method.lower() in HTTP_METHODS
            for path in paths
        }
    if method not in HTTP_METHODS or not args:
        return set()
    return {(method.upper(), path) for path in _string_values(args[0], assigned)}


def _request_operations(tree: ast.Module, operations: set[str]) -> set[str]:
    assigned = _assignments(tree)
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for method, request_path in _call_route_values(node, assigned):
            matches = [
                operation
                for operation in operations
                if operation.split(" ", 1)[0] == method
                and _path_matches(operation.split(" ", 1)[1], request_path)
            ]
            if matches:
                exact = next(
                    (
                        operation
                        for operation in matches
                        if operation.split(" ", 1)[1].split("?", 1)[0]
                        == request_path.split("?", 1)[0]
                    ),
                    None,
                )
                found.add(exact if exact is not None else sorted(matches)[0])
    return found


def _module_claims(tree: ast.Module) -> list[str] | None:
    for node in tree.body:
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            if any(
                isinstance(target, ast.Name) and target.id == "COVERS" for target in node.targets
            ):
                value = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "COVERS"
        ):
            value = node.value
        if value is None:
            continue
        try:
            claims = ast.literal_eval(value)
        except (ValueError, TypeError):
            return None
        if not isinstance(claims, list) or not all(isinstance(claim, str) for claim in claims):
            return None
        return claims
    return None


def _check_modules(tests_dir: Path, operations: set[str]) -> tuple[set[str], list[str]]:
    covered: set[str] = set()
    errors: list[str] = []
    test_modules = sorted(tests_dir.glob("*.py"))
    if not test_modules:
        return covered, [f"no API test modules found in {tests_dir}"]

    for module_path in test_modules:
        try:
            tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
        except (OSError, SyntaxError) as error:
            errors.append(f"{module_path.name}: could not read Python module: {error}")
            continue
        claims = _module_claims(tree)
        if claims is None:
            errors.append(f"{module_path.name}: missing or invalid module-level COVERS list")
            continue
        exercised = _request_operations(tree, operations)
        for claim in claims:
            if claim not in operations:
                errors.append(f"{module_path.name}: COVERS claims unknown operation {claim}")
            elif claim not in exercised:
                errors.append(f"{module_path.name}: claimed operation is not exercised: {claim}")
            else:
                covered.add(claim)
    return covered, errors


def _read_spec(path: Path | None) -> dict[str, object]:
    if path is None:
        return _openapi_from_application()
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("OpenAPI document must be a JSON object")
    return cast("dict[str, object]", document)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--openapi", type=Path, help="OpenAPI JSON file (defaults to the app schema)"
    )
    parser.add_argument("--tests-dir", type=Path, default=API_ROOT / "tests" / "api")
    args = parser.parse_args(argv)

    try:
        operations = _operation_set(_read_spec(args.openapi))
    except (OSError, json.JSONDecodeError, ValueError, RuntimeError) as spec_error:
        print(f"API coverage: unable to load OpenAPI spec: {spec_error}")
        return 1

    covered, errors = _check_modules(args.tests_dir, operations)
    uncovered = sorted(operations - covered)
    for operation in uncovered:
        print(f"API coverage: uncovered operation {operation}")
    for coverage_error in sorted(errors):
        print(f"API coverage: {coverage_error}")
    if uncovered or errors:
        return 1

    print(f"API coverage: {len(covered)}/{len(operations)} operations covered")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
