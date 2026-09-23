"""Prove by import graph that model-layer code cannot reach a mutating path (#275).

Walks every module under ``app/`` with ``ast`` (never a runtime import, so a
lazy import inside a function is still an edge) and asserts:

* no module under ``app/ai`` reaches, transitively, a purchase-order, policy or
  contract mutation, a router, or the send tool;
* the only module that calls ``send_mail`` or imports ``smtplib`` is the typed
  send tool ``app.tools.send`` (today nothing does: APRON has no transport).

Run from ``apps/api``: ``uv run python scripts/check_ai_imports.py``. Exit 1 on
any finding. ``tests/unit/test_tool_permissions_static.py`` imports this
module so the test and the ``make check`` gate cannot drift.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

# Modules (or package prefixes) that app/ai must never reach, even transitively.
FORBIDDEN = (
    "app.services.purchase_orders",
    "app.services.policy",
    "app.services.contracts",
    "app.routers",
    "app.tools.send",
)
SEND_ALLOWED = frozenset({"app.tools.send"})


def module_name(path: Path) -> str:
    parts = path.relative_to(APP.parent).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _matches(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def import_graph() -> dict[str, set[str]]:
    """Module name -> the ``app.*`` modules it imports, anywhere in its body."""

    known = {module_name(path) for path in APP.rglob("*.py")}
    graph: dict[str, set[str]] = {}
    for path in APP.rglob("*.py"):
        edges: set[str] = set()
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            if isinstance(node, ast.Import):
                edges.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                edges.add(node.module)
                # ``from app.x import y`` is an edge to app.x.y when y is a module.
                edges.update(
                    f"{node.module}.{alias.name}"
                    for alias in node.names
                    if f"{node.module}.{alias.name}" in known
                )
        graph[module_name(path)] = {edge for edge in edges if edge.startswith("app.")}
    return graph


def reachable(graph: dict[str, set[str]], start: str) -> set[str]:
    seen: set[str] = set()
    stack = [start]
    while stack:
        current = stack.pop()
        for edge in graph.get(current, ()):
            if edge not in seen:
                seen.add(edge)
                stack.append(edge)
    return seen


def forbidden_edges(graph: dict[str, set[str]], roots: tuple[str, ...] = ("app.ai",)) -> list[str]:
    """``"<root module> -> <forbidden module>"`` for every violation."""

    findings: list[str] = []
    for module in sorted(graph):
        if not any(_matches(module, root) for root in roots):
            continue
        for target in sorted(reachable(graph, module)):
            if any(_matches(target, prefix) for prefix in FORBIDDEN):
                findings.append(f"{module} -> {target}")
    return findings


def send_callers() -> set[str]:
    """Modules that call ``send_mail`` or import ``smtplib``."""

    callers: set[str] = set()
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            is_send_call = (
                isinstance(node, ast.Call)
                and isinstance(node.func, (ast.Attribute, ast.Name))
                and (node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id)
                == "send_mail"
            )
            is_smtplib = isinstance(node, (ast.Import, ast.ImportFrom)) and any(
                _matches(name, "smtplib")
                for name in (
                    [alias.name for alias in node.names]
                    if isinstance(node, ast.Import)
                    else [node.module or ""]
                )
            )
            if is_send_call or is_smtplib:
                callers.add(module_name(path))
    return callers


def main() -> int:
    findings = forbidden_edges(import_graph())
    findings += [
        f"{module} calls send_mail or imports smtplib; only app.tools.send may"
        for module in sorted(send_callers() - SEND_ALLOWED)
    ]
    for finding in findings:
        print(f"check_ai_imports: {finding}")
    if findings:
        print(f"check_ai_imports: {len(findings)} forbidden edge(s)")
        return 1
    print("ai import graph clean: 0 forbidden edges")
    return 0


if __name__ == "__main__":
    sys.exit(main())
