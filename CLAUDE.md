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
| Layers and request paths | `docs/ARCHITECTURE.md` |
| Test types, fixtures, cassettes, golden sets | `docs/testing.md` |
| Every user flow and the spec that proves it | `docs/e2e-flows.md`, `e2e/README.md` |
| Domain words (canonical item, pack, normalization, confidence, evidence, firewall, stages) | `docs/glossary.md` |
| Runbooks, deploying, database | `docs/runbooks/` (`deploy.md`, `database.md`), `docs/integrations/doppler.md` |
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
make check   # ruff, mypy, tsc, eslint, check_rls, apps/api/scripts/check_ai_imports.py, scripts/lint/boundaries.py
make test    # api unit + api + rls, web vitest
make e2e     # the e2e/ suite with real accounts against the seeded stack
make seed    # Harbor Fresh Foods dataset
```

Parts that do not exist yet are skipped with a notice; the commands are the contract the issues fill in.

## Pitfalls that cost time (read before running the app or tests)

Running the stack locally:
- tmux windows inherit the tmux SERVER's env, not your shell's. Start on a fresh server so Doppler reaches api and auth: `TMUX_TMPDIR=/tmp/<tag>-tmux AI_CASSETTES=replay doppler run --project apron --config dev -- scripts/dev-local.sh up` (otherwise "Missing required setting"). Without `AI_CASSETTES=replay` the stack calls Gemini live.
- A new worktree: `doppler setup -p apron -c dev`, then `up`, `scripts/dev-local.sh migrate`, `make seed TENANT=harbor-fresh` (creates the auth tables and e2e accounts), then `down` and `up` again: auth started before its tables existed.
- Ports 8000, 5173 and 3001 are fixed: one checkout serves the app at a time. Check `lsof -iTCP -sTCP:LISTEN` and stop the other stack first.
- API tests from a worktree: run them through `scripts/dev-local.sh run ...` so they use that worktree's Postgres and MinIO; `make test-api` rewrites `apps/api/report.xml` (restore it before committing).
- e2e: `rm -rf e2e/.auth` and clear `auth."rateLimit"` before a run (sign-ins are rate limited). A failing test restarts the worker, which reseeds the tenant, so later tests in the same file fail for unrelated reasons: fix the first failure first. Tests inside a file share state in order: a test that needs the seed as written should call `freshSeed()` itself (see the counter test in `negotiation.spec.ts`, #780).

Code traps already hit:
- React Query v5 reports a disabled query as `isPending`: use `isLoading` when a query can be disabled, or the screen shows "Loading" forever.
- The query cache is persisted per tab (`lib/bootCache.ts`) and a booted reload holds every query until membership is confirmed. A screen must render cached data immediately; never gate on `isFetching`.
- Better Auth's `$store.listen` calls the listener once at registration. TanStack `Link` sets `aria-current` on fuzzy matches unless `activeOptions={{ exact: true }}`.
- The router shares one search type across routes: give a route's params unique names (`review_kind`, `run_kind`) instead of reusing `kind` or `status`.
- Tailwind only generates class names that appear literally; map tones to full class strings, never build `text-${tone}`.
- Color means status only (sky working, gray queued, amber needs a person next to its button, red held or failed, green done); no spinners, pulses, shimmer or infinite animations. Kit: `apps/web/src/components/ui/`.
- FastAPI matches routes in order: declare `/documents/counts` before `/documents/{document_id}`.
- A migration's data step must set `ALLOW_UNSCOPED=1` (see `apps/api/app/migrations/README.md`), or the test session's teardown downgrade trips the tenant guard.
- After changing an endpoint or its docstring, run `doppler run -- pnpm -C apps/web gen:api` or `check:api-types` fails in CI.

## Deploy (production is live)

- Production runs on Dokploy (`tuiber.com`, project APRON, environment `production`): API compose `infra/dokploy/compose.yml` (apron-migrate, apron-api, apron-worker), web compose `infra/dokploy/web.compose.yml` (apron-web, apron-auth, apron-pgbouncer); the prefix keeps the shared dokploy-network's DNS aliases unique per project, Postgres as a Dokploy database service on `pgvector/pgvector:pg18` reached as `POSTGRES_HOST`. Details and ids: `docs/runbooks/deploy.md`, `docs/runbooks/database.md`, `docs/integrations/doppler.md`.
- To deploy: merge to `main`, then push a `v*` tag. `.github/workflows/deploy.yml` builds the image to GHCR, writes `IMAGE_TAG` into the Dokploy env, deploys the API compose (migrations run first as the `migrate` service), deploys web, and smoke-tests. `main` pushes target staging, which does not exist yet, so they skip.
- Merge only when CI is green on the exact commit. Never merge a red PR to fix it forward.
- Doppler `prd` is the only source of configuration. Every `${VAR}` in both compose files must exist in `prd` (blank allowed; blank means unset), or Dokploy's Doppler vault provider fails the deploy. Compose-only values (`API_DOMAIN`, `WEB_DOMAIN`, `POSTGRES_*`, `WORKER_*`) live there too.
- `IMAGE_TAG` and `GIT_SHA` are pipeline-owned literal lines in the Dokploy env, never Doppler names: the Doppler fetch step injects every prd name into the job env and would overwrite the tag being deployed. Any change to a Dokploy env goes through `scripts/dokploy_env.py`, which merges; `compose.update` replaces the whole env.
- The runtime image has no repo checkout: anything code reads at runtime must ship inside the `app` package (`pyproject.toml` package-data). `scripts/` and `tests/` are not there.
- Never change the Postgres image, roles or `DATABASE_URL*` without `docs/runbooks/database.md`; migrations must be reachable from `DATABASE_URL_MIGRATE` as `apron_migrate`.

## Knowledge base (model: `loops/ARCHITECTURE.md`)
Artifacts are global, foldered by kind: `signals/` (feedback, ideas, friction, observations; deduped, frequency-counted) and `docs/` (durable knowledge with `kind: doc` frontmatter beside the engineering docs). Committed work starts as a backlog line in the owning loop's README; promote to a `task` kind only once that outgrows the README. `domain:` is a frontmatter field (a list), never a folder. Loops (`loops/*/`) are agent workstreams whose README holds the loop's state: goal, current focus, backlog, a `## Timeline`, and links to its artifacts. Each folder's README is its schema.

Reuse before creating: start with `signal` and `doc`; add a kind only when it has its own status machine, queryable fields and body shape. Add a loop only for a separable workstream with its own cadence (run `/new-loop`); otherwise tag an existing one.

`LOG.md`: global feed; append one entry right before the commit or PR that ships a run (`## YYYY-MM-DD · title · #tags`, then `What:` and `Refs:`). Detail goes in each artifact's `## Timeline`.

Kinds (now): signal, doc. Loops (now): one folder per loop under `loops/`; check their `status:` before starting work, and run `/new-loop` only for a new workstream.
