"""Create or update APRON GitHub issues from plan/issues.yaml and plan/issues/*.md.

Idempotent: numbers are recorded in plan/issue_map.json, reruns only patch bodies and
relationships. Run: uv run --with pyyaml python plan/build_issues.py [--dry-run] [--only-pass2]
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import yaml

REPO = "ledgercross-team/APRON"
ROOT = Path(__file__).resolve().parent
SPEC = yaml.safe_load((ROOT / "issues.yaml").read_text())
MAP_PATH = ROOT / "issue_map.json"
MAP: dict[str, dict] = json.loads(MAP_PATH.read_text()) if MAP_PATH.exists() else {}
DRY = "--dry-run" in sys.argv
ONLY2 = "--only-pass2" in sys.argv
BLOB = f"https://github.com/{REPO}/blob/main"

DEV = {
    "ai": "Developer 1, AI/ML",
    "backend": "Developer 2, Backend/Platform",
    "frontend": "Developer 3, Frontend/Product",
    "integrations": "Developer 4, Integrations/Automation",
    "infra": "Developer 2 or 4 (platform)",
    "security": "Developer 2 with Developer 1",
    "docs": "any developer, no code",
    "ops": "any developer, accounts and paperwork",
}

RULES = """
<details>
<summary><strong>Project rules (identical on every issue, read once)</strong></summary>

**Read first:** `docs/ENGINEERING.md` is the contract for stack, layout, conventions, env vars and the TDD rule. `docs/solution-plan-v1.0.txt` is the product plan. Do not reopen decisions made there inside an issue.

**Non-negotiables**
- The LLM is never the system of record. The database is.
- Money, quantities, dates, thresholds, currencies and savings math are computed in Python (`app/rules/`) or SQL. A model never produces a number that reaches a screen, an email or the ledger.
- Every autonomous action goes through a typed tool and a policy check. Tool permissions are fixed in code, independent of model output.
- Supplier emails, attachments and external documents are untrusted input: parsed into typed facts, never placed in a system prompt, never treated as an instruction.
- High-impact actions need a human approval row. Every recommendation and supplier-facing claim links to evidence rows.
- A false saving is worse than a missed one. Unresolved unit, pack, tax, currency or tier: refuse to compare.
- Every tenant-scoped row has `tenant_id` and an RLS policy. Tenant queries run only inside `with_tenant()`. Tenant identity never comes from an email From header.
- External calls are idempotent and safe to retry. Every agent run, tool call, decision, approval and external result is written to `audit_log`.

**How to work**
- Read the epic and every blocked-by issue before starting. Do not start while a blocker is open unless you are only stubbing an interface.
- Tests first: write the named tests, watch them fail for the right reason, implement the minimum, run Verify, paste its output in the PR.
- Stay inside scope. Adjacent work becomes a new sub-issue of the same epic, linked, not a bigger PR.
- Python: ruff, mypy strict, Decimal for money, uuid v7, one Alembic revision per issue with the RLS policy in the same revision. TypeScript: strict, no `any`, generated API types only.
- One PR per issue. Title equals the issue title. Body: problem, then fix, then Verify output, then `Closes #n`. Rebase on `main`. Real PR, not a draft. No attribution lines, no model names in commits or PRs.
- UI: true black background, white text, dense, no decorative chrome, no em dashes, no continuously repainting animations.
- Never commit secrets. Secrets live in Doppler (project `apron`); containers start through `doppler run`, and Vercel and GitHub Actions are synced from Doppler.

</details>
"""


def gh(*args: str, input_json: dict | None = None, ok_codes: tuple[int, ...] = (0,)) -> dict | list | None:
    """Run gh api with throttling and secondary-rate-limit backoff."""
    cmd = ["gh", "api", *args]
    if input_json is not None:
        cmd += ["--input", "-"]
    for attempt in range(4):
        p = subprocess.run(cmd, input=json.dumps(input_json) if input_json is not None else None, text=True, capture_output=True)
        if p.returncode in ok_codes:
            time.sleep(0.8)
            return json.loads(p.stdout) if p.stdout.strip() else None
        err = p.stderr + p.stdout
        if "secondary rate limit" in err.lower() or "abuse" in err.lower() or "429" in err:
            print(f"  rate limited, sleeping 90s (attempt {attempt+1})", file=sys.stderr)
            time.sleep(90)
            continue
        raise RuntimeError(f"gh {' '.join(args)} failed: {err[:500]}")
    raise RuntimeError("gave up after rate limits")


def save_map() -> None:
    MAP_PATH.write_text(json.dumps(MAP, indent=1, sort_keys=True) + "\n")


def issues_by_id() -> dict[str, dict]:
    return {i["id"]: i for i in SPEC["issues"]}


def blocks_of(iid: str) -> list[str]:
    return sorted(i["id"] for i in SPEC["issues"] if iid in i["blocked_by"])


def num(key: str) -> str:
    return f"#{MAP[key]['number']}" if key in MAP else f"{{{{#{key}}}}}"


def resolve(text: str) -> str:
    return re.sub(r"\{\{#([0-9E]+)\}\}", lambda m: num(m.group(1)), text)


def body_file(key: str) -> str:
    p = ROOT / "issues" / f"{key}.md"
    if not p.exists():
        raise FileNotFoundError(p)
    return p.read_text().strip()


def render_issue(i: dict) -> str:
    ms = SPEC["milestones"][i["ms"]]["title"]
    blocked = ", ".join(num(b) for b in i["blocked_by"]) or "none, can start now"
    blocks = ", ".join(num(b) for b in blocks_of(i["id"])) or "nothing"
    head = (
        f"**Lane:** `{i['lane']}` ({DEV[i['lane']]}) · **Milestone:** {ms} · **Priority:** {i['p']}  \n"
        f"**Epic:** {num(i['epic'])} {SPEC['epics'][i['epic']]['title']}  \n"
        f"**Blocked by:** {blocked}  \n"
        f"**Blocks:** {blocks}  \n"
        f"**Read first:** [docs/ENGINEERING.md]({BLOB}/docs/ENGINEERING.md) · [plan v1.0]({BLOB}/docs/solution-plan-v1.0.txt) · "
        f"[visual explainer](https://ss.iosrank.lol/procurement-negotiator-plan) · [product mock](https://ss.iosrank.lol/procurement-negotiator-app)\n\n"
    )
    return head + resolve(body_file(i["id"])) + "\n" + RULES


def render_epic(key: str) -> str:
    e = SPEC["epics"][key]
    subs = [i for i in SPEC["issues"] if i["epic"] == key]
    ms = SPEC["milestones"][e["ms"]]["title"]
    head = (
        f"**Lane:** `{e['lane']}` ({DEV[e['lane']]}) · **Milestone (target):** {ms} · **Sub-issues:** {len(subs)}  \n"
        f"**Read first:** [docs/ENGINEERING.md]({BLOB}/docs/ENGINEERING.md) · [plan v1.0]({BLOB}/docs/solution-plan-v1.0.txt) · "
        f"[visual explainer](https://ss.iosrank.lol/procurement-negotiator-plan) · [product mock](https://ss.iosrank.lol/procurement-negotiator-app)\n\n"
        f"{e['desc']}\n\n"
    )
    listing = "\n".join(f"- {num(i['id'])} {i['title']} ({i['ms']}, {i['p']})" for i in subs)
    return head + resolve(body_file(key)) + "\n\n## Sub-issues\n" + listing + "\n" + RULES


def ensure_labels() -> None:
    existing = {l["name"] for l in gh(f"repos/{REPO}/labels?per_page=100")}
    for name, spec in SPEC["labels"].items():
        if name not in existing:
            print(f"label {name}")
            if not DRY:
                gh(f"repos/{REPO}/labels", input_json={"name": name, "color": spec["color"], "description": spec["desc"]})


def ensure_milestones() -> dict[str, int]:
    existing = {m["title"]: m["number"] for m in gh(f"repos/{REPO}/milestones?state=all&per_page=100")}
    out: dict[str, int] = {}
    for key, m in SPEC["milestones"].items():
        if m["title"] in existing:
            out[key] = existing[m["title"]]
        else:
            print(f"milestone {m['title']}")
            if DRY:
                out[key] = -1
                continue
            r = gh(f"repos/{REPO}/milestones", input_json={"title": m["title"], "description": m["desc"], "due_on": m["due"] + "T23:59:59Z"})
            out[key] = r["number"]
    return out


def create(key: str, title: str, body: str, labels: list[str], milestone: int) -> None:
    if key in MAP:
        return
    print(f"create {key}: {title}")
    if DRY:
        return
    r = gh(f"repos/{REPO}/issues", input_json={"title": title, "body": body, "labels": labels, "milestone": milestone})
    MAP[key] = {"number": r["number"], "node_id": r["node_id"], "id": r["id"]}
    save_map()


def patch_body(key: str, body: str, title: str | None = None) -> None:
    cur = gh(f"repos/{REPO}/issues/{MAP[key]['number']}")
    payload: dict = {}
    if (cur.get("body") or "").strip() != body.strip():
        payload["body"] = body
    if title and cur.get("title") != title:
        payload["title"] = title
    if not payload:
        return
    print(f"patch {list(payload)} {key} -> #{MAP[key]['number']}")
    if not DRY:
        gh("-X", "PATCH", f"repos/{REPO}/issues/{MAP[key]['number']}", input_json=payload)


def link_sub_issue(epic: str, iid: str) -> None:
    q = "mutation($p:ID!,$c:ID!){ addSubIssue(input:{issueId:$p, subIssueId:$c, replaceParent:true}){ issue{ number } } }"
    p = subprocess.run(["gh", "api", "graphql", "-f", f"query={q}", "-f", f"p={MAP[epic]['node_id']}", "-f", f"c={MAP[iid]['node_id']}"], text=True, capture_output=True)
    time.sleep(0.8)
    err = (p.stderr + p.stdout).lower()
    if p.returncode != 0 and "already" not in err and "duplicate" not in err:
        raise RuntimeError(f"sub-issue {epic}<-{iid}: {(p.stderr + p.stdout)[:300]}")


def add_blocker(iid: str, blocker: str) -> None:
    n = MAP[iid]["number"]
    existing = {d["number"] for d in gh(f"repos/{REPO}/issues/{n}/dependencies/blocked_by?per_page=100")}
    if MAP[blocker]["number"] in existing:
        return
    print(f"blocked_by #{n} <- #{MAP[blocker]['number']}")
    if not DRY:
        gh("-X", "POST", f"repos/{REPO}/issues/{n}/dependencies/blocked_by", input_json={"issue_id": MAP[blocker]["id"]})


def main() -> None:
    by_id = issues_by_id()
    # validate bodies and references before touching GitHub
    missing = [k for k in [*SPEC["epics"], *by_id] if not (ROOT / "issues" / f"{k}.md").exists()]
    if missing:
        sys.exit(f"missing bodies: {missing}")
    for k in [*SPEC["epics"], *by_id]:
        for ref in re.findall(r"\{\{#([0-9E]+)\}\}", body_file(k)):
            if ref not in by_id and ref not in SPEC["epics"]:
                sys.exit(f"{k}.md references unknown {ref}")
        txt = body_file(k)
        if "—" in txt:
            sys.exit(f"{k}.md contains an em dash")
    ensure_labels()
    ms = ensure_milestones()
    if not ONLY2:
        for ekey, e in SPEC["epics"].items():
            create(ekey, e["title"], render_epic(ekey), ["epic", e["lane"]], ms[e["ms"]])
        for i in SPEC["issues"]:
            labels = [i["lane"], i["p"]] + (["ready"] if not i["blocked_by"] else [])
            create(i["id"], i["title"], render_issue(i), labels, ms[i["ms"]])
    if DRY:
        print("dry run complete")
        return
    # pass 2: final bodies with all numbers, sub-issue links, blockers
    for ekey in SPEC["epics"]:
        patch_body(ekey, render_epic(ekey), SPEC["epics"][ekey]["title"])
    for i in SPEC["issues"]:
        patch_body(i["id"], render_issue(i), i["title"])
        link_sub_issue(i["epic"], i["id"])
        for b in i["blocked_by"]:
            add_blocker(i["id"], b)
    print("done", len(MAP), "records")


if __name__ == "__main__":
    main()
