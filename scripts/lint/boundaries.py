"""Custom lints that encode the golden rules from CLAUDE.md as mechanical checks.

Each finding prints the file, the rule, and the remediation. Exit 1 on any finding.
Runs from the repo root: python3 scripts/lint/boundaries.py. Passes when apps/api/app does not exist yet.
"""
from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
API = ROOT / "apps" / "api"
APP = API / "app"
WEB_SRC = ROOT / "apps" / "web" / "src"

# (path prefix under app/, forbidden import prefix, remediation)
FORBIDDEN_IMPORTS: list[tuple[str, str, str]] = [
    ("rules/", "app.db", "app/rules must stay pure: pass rows in as dataclasses, do the query in a service."),
    ("rules/", "app.models", "app/rules must stay pure: convert models to rule inputs in the calling service."),
    ("rules/", "app.ai", "app/rules never calls a model: numbers come from code, the model only proposes."),
    ("rules/", "app.integrations", "app/rules must stay pure: inject FX and other lookups as callables."),
    ("ai/", "app.routers", "app/ai must not reach routers: return a proposal, let the service act on it."),
    ("ai/", "app.services.negotiations", "app/ai must not mutate negotiations: the state machine is called by services, never by the model layer."),
    ("ai/", "app.services.approvals", "app/ai must not create or decide approvals: the approval engine is deterministic code."),
    ("ai/", "app.tools", "app/ai must not call tools directly: tool permissions are fixed in code and applied by the control plane."),
    ("routers/", "google.genai", "Routers never call the model: use app.ai.provider through a service."),
    ("services/", "google.genai", "Only app/ai/provider.py imports the model SDK: call Provider.complete_structured."),
    ("jobs/", "google.genai", "Only app/ai/provider.py imports the model SDK: call Provider.complete_structured."),
]

# Modules allowed to import the model SDK at all.
SDK_ALLOWED = {"ai/provider.py"}
# Modules allowed to import a mail send function.
SEND_ALLOWED = {"tools/send.py"}

# Google Gemini is the only model provider, on Vertex AI or AI Studio. Any other
# model SDK is a finding everywhere, provider.py included: this is a ban, not an
# allowlist with an exemption like SDK_ALLOWED above.
BANNED_SDKS = (
    "openai",
    "anthropic",
    "litellm",
    "langchain",
    "cohere",
    "mistralai",
    "ollama",
    "boto3.bedrock",
    "transformers",
)

# Rule 11: model ids come from AI_MODEL, AI_MODEL_FAST and AI_EMBED_MODEL in Doppler.
# A real Gemini or Vertex embedding id in code, tests or cassettes is a finding.
MODEL_ID_PATTERN = re.compile(
    r"\b(?:gemini-(?:\d|embedding|flash|pro)|text(?:-multilingual)?-embedding-\d|textembedding-gecko)[\w.-]*"
)

FLOAT_PATTERN = re.compile(r"\bfloat\(|:\s*float\b|->\s*float\b")
EMDASH = "—"


def rel(p: Path) -> str:
    return str(p.relative_to(APP)).replace("\\", "/")


def imports_of(tree: ast.AST) -> list[str]:
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
            names += [f"{node.module}.{a.name}" for a in node.names]
    return names


def lint_api() -> list[str]:
    findings: list[str] = []
    if not APP.exists():
        print("apps/api/app not present yet; boundary lint has nothing to check")
        return findings
    for path in APP.rglob("*.py"):
        r = rel(path)
        try:
            tree = ast.parse(path.read_text(), filename=str(path))
        except SyntaxError as e:
            findings.append(f"{r}: syntax error {e}. Fix the file before linting.")
            continue
        imps = imports_of(tree)
        for prefix, forbidden, fix in FORBIDDEN_IMPORTS:
            if r.startswith(prefix) and any(i == forbidden or i.startswith(forbidden + ".") for i in imps):
                findings.append(f"{r}: imports {forbidden}, which is not allowed under {prefix}. {fix}")
        if any(i.startswith("google.genai") or i == "google" for i in imps) and r not in SDK_ALLOWED:
            findings.append(f"{r}: imports the model SDK. Only ai/provider.py may; call Provider.complete_structured or the provider's embedder instead.")
        banned = sorted({b for b in BANNED_SDKS for i in imps if i == b or i.startswith(b + ".")})
        if banned:
            findings.append(f"{r}: imports {', '.join(banned)}. Google Gemini is the only model provider; route model calls through ai/provider.py.")
        if any(i.endswith("send_mail") for i in imps) and r not in SEND_ALLOWED:
            findings.append(f"{r}: imports send_mail. The only send path is tools/send.py (tools.send_supplier_message); route through it.")
        if r.startswith("rules/") and FLOAT_PATTERN.search(path.read_text()):
            findings.append(f"{r}: uses float in app/rules. Money and quantities are Decimal; use Decimal and quantize at the end.")
    return findings


def lint_model_ids() -> list[str]:
    """Every tracked or new file under apps/api that names a real model id."""
    files = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "."],
        cwd=API, capture_output=True, text=True, check=True,
    ).stdout.split("\0")
    findings: list[str] = []
    for name in filter(None, files):
        path = API / name
        try:
            text = path.read_text()
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if m := MODEL_ID_PATTERN.search(line):
                findings.append(
                    f"{path.relative_to(ROOT)}:{n}: names model id {m.group(0)!r}. Rule 11: read it from settings, use a placeholder id in tests."
                )
    return findings


def lint_web() -> list[str]:
    findings: list[str] = []
    if not WEB_SRC.exists():
        print("apps/web/src not present yet; copy lint has nothing to check")
        return findings
    for path in WEB_SRC.rglob("*.ts*"):
        text = path.read_text()
        if EMDASH in text and "u2014" not in text:
            findings.append(f"{path.relative_to(ROOT)}: contains an em dash. Use a comma, period or colon in copy.")
    return findings


def main() -> int:
    findings = lint_api() + lint_model_ids() + lint_web()
    for f in findings:
        print(f"boundaries: {f}")
    if findings:
        print(f"boundaries: {len(findings)} finding(s)")
        return 1
    print("boundaries: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
