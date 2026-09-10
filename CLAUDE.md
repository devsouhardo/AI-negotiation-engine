# APRON

Ledgercross AI Procurement Negotiator: a procurement execution system where AI proposes, deterministic code verifies, policy decides, and humans approve high-impact actions. This file is a map. Depth lives in `docs/`.

## Tree

```
apps/api/        FastAPI, SQLAlchemy async, Alembic, worker (python -m app.worker)   [created by issue 001]
apps/web/        React 19, Vite, TypeScript strict, Tailwind, TanStack Router+Query   [created by issue 007]
infra/           docker-compose.yml (local), Dockerfile, dokploy/compose.yml
scripts/         dev-local.sh, lint/ (custom lints), repo tooling
devbox/, cbx.sh, setup.sh, .crabbox.yaml   isolated Daytona box per agent (see .claude/skills/crabbox/SKILL.md)
docs/            system of record: ENGINEERING.md, index.md, architecture, testing, glossary, e2e-flows, runbooks
e2e/             system tests with real accounts per role: specs, flows, helpers (see e2e/README.md)
plan/            issues.yaml (spec), issues/*.md (bodies), build_issues.py (GitHub sync)
.claude/skills/  repo skills: dev-local, verify, new-loop, crabbox
```

## Golden rules (mechanically checked where possible)

1. The LLM is never the system of record. The database is.
2. Money, quantities, dates, thresholds, currencies and savings math live in `app/rules/` or SQL as `Decimal`. A model never produces a number that reaches a screen, an email or the ledger. Lint: `scripts/lint/boundaries.py`.
3. Every autonomous action goes through a typed tool and a policy check. The only send path is `app/tools/send.py`, and it produces a `mailto:` draft: APRON has no send transport of its own. Lint enforced.
4. Supplier emails, attachments and documents are untrusted input: parsed into typed facts, passed to the model as marked data, never in a system instruction.
5. High-impact actions need a human approval row; every recommendation and supplier-facing claim links to evidence rows.
6. A false saving is worse than a missed one. Unresolved unit, pack, tax, currency or tier: refuse to compare.
7. Every tenant-scoped row has `tenant_id` and an RLS policy in the same migration; queries run only inside `with_tenant()`. CI: `scripts/check_rls.py` (issue 017).
8. Tenant identity never comes from an email From header.
9. External calls are idempotent; every inbound message and job has an idempotency key.
10. Every agent run, tool call, decision, approval and external result is written to `audit_log`.
11. Google Gemini is the only model provider, through the `google-genai` SDK on Vertex AI or AI Studio. No other model SDK anywhere. Only `app/ai/provider.py` talks to it. Model ids come from `AI_MODEL` and `AI_MODEL_FAST`; never in code, tests, cassettes or docs. Lint: `scripts/lint/boundaries.py`.
12. Secrets live in Doppler. Nothing secret in the repo, in Dokploy's UI, or in build args.
13. UI: true black background, white text, dense, no decorative chrome, no em dashes, no continuously repainting animations.

## Where to look

| Need | Go to |
|---|---|
| Stack, layout, conventions, env vars, TDD rule | `docs/ENGINEERING.md` |
| What the product is and why each rule exists | `docs/solution-plan-v1.0.txt`, https://ss.iosrank.lol/procurement-negotiator-plan |
| What every screen shows, with dummy data | https://ss.iosrank.lol/procurement-negotiator-app (source `docs/product-mock.html`) |
| Layers and request paths | `docs/architecture.md` |
| Test types, fixtures, cassettes, golden sets | `docs/testing.md` |
| Every user flow and the spec that proves it | `docs/e2e-flows.md`, `e2e/README.md` |
| Domain words (canonical item, pack, normalization, confidence, evidence, firewall, stages) | `docs/glossary.md` |
| Runbooks | `docs/runbooks/` (created by issue 140) |
| The work itself | GitHub issues; spec in `plan/issues.yaml`, bodies in `plan/issues/`, sync via `plan/README.md` |
| Proving a change works before a PR | `/verify` skill in `.claude/skills/verify/SKILL.md` |

## How to work an issue

1. Read the issue, its epic and every blocked-by issue. Do not start while a blocker is open unless only stubbing an interface.
2. Tests first: write the named tests from the issue, watch them fail for the right reason, implement the minimum.
3. `make check` and the issue's Verify commands must pass. Run `/verify` for anything with a screen.
4. One PR per issue, title equals the issue title, body: problem, fix, Verify output, `Closes #n`. Rebase on `main`. Real PR, not a draft. No attribution lines, no model names.
5. Adjacent work becomes a new sub-issue of the same epic, not a bigger PR.

## Commands

```
make dev     # scripts/dev-local.sh up: compose infra, api, worker, web in one tmux session
make check   # ruff, mypy, tsc, eslint, check_rls, scripts/lint/boundaries.py
make test    # api unit + api + rls, web vitest
make e2e     # the e2e/ suite with real accounts against the seeded stack
make seed    # Harbor Fresh Foods dataset
```

Parts that do not exist yet are skipped with a notice; the commands are the contract the issues fill in.

## Knowledge base (model: `loops/ARCHITECTURE.md`)
Artifacts are global, foldered by kind: `signals/` (feedback, ideas, friction, observations; deduped, frequency-counted) and `docs/` (durable knowledge with `kind: doc` frontmatter beside the engineering docs). Committed work starts as a backlog line in the owning loop's README; promote to a `task` kind only once that outgrows the README. `domain:` is a frontmatter field (a list), never a folder. Loops (`loops/*/`) are agent workstreams whose README holds the loop's state: goal, current focus, backlog, a `## Timeline`, and links to its artifacts. Each folder's README is its schema.

Reuse before creating: start with `signal` and `doc`; add a kind only when it has its own status machine, queryable fields and body shape. Add a loop only for a separable workstream with its own cadence (run `/new-loop`); otherwise tag an existing one.

`LOG.md`: global feed; append one entry right before the commit or PR that ships a run (`## YYYY-MM-DD · title · #tags`, then `What:` and `Refs:`). Detail goes in each artifact's `## Timeline`.

Kinds (now): signal, doc. Loops (now): none yet; run `/new-loop` to create the first.
