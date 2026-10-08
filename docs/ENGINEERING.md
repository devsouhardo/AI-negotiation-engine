# APRON engineering guide

APRON is the Ledgercross AI Procurement Negotiator. This file is the shared context every issue links to. Read it once, fully, before your first task. The product plan it implements is `docs/solution-plan-v1.0.txt` (Developer Solution & Risk Mitigation Plan v1.0, 8 Sep 2026). A visual explainer is at https://ss.iosrank.lol/procurement-negotiator-plan and a clickable mock of every screen with dummy data is at https://ss.iosrank.lol/procurement-negotiator-app.

## What we are building

A procurement execution system where AI operates inside a deterministic control plane.

> AI proposes. The system verifies. Policy decides. Humans approve high-impact actions.

The durable asset is the Procurement Ledger: suppliers, canonical items, price observations, quotes, contracts, POs, invoices, negotiations and savings events, every one evidence-backed. Autonomy is unlocked progressively (levels 0 to 4). The MVP runs at levels 1 and 2: the AI drafts, a human sends supplier messages.

## Non-negotiables (apply to every issue)

1. The LLM is never the system of record. The database is.
2. Money, quantities, dates, thresholds, currencies and savings math are computed in Python or SQL. A model never produces a number that reaches a screen, an email or the ledger.
3. Every autonomous action goes through a typed tool and a policy check. Tool permissions are fixed in code and do not depend on model output.
4. Supplier emails, attachments and external documents are untrusted input. They are parsed into typed facts. Their text is never placed in a system prompt and never treated as an instruction.
5. High-impact financial commitments require a human approval row.
6. Every recommendation and every supplier-facing financial claim links to evidence rows.
7. A false savings opportunity is worse than a missed one. Optimize for precision. When inputs are unresolved, refuse to compare. Never create an opportunity from an unresolved unit/pack relationship.
8. Every tenant-scoped row has `tenant_id` and is protected by PostgreSQL row-level security. Never run a tenant query without tenant context set.
9. External calls (storage, email, Nylas, LLM) are idempotent and safe to retry. Every inbound message and every job has an idempotency key.
10. Do not build autonomy ahead of data quality. Level 3 is gated behind production gates.
11. Every agent run, tool call, decision, approval and external result is written to `audit_log`.
12. Never resolve tenant identity from an email From header.

## Stack (decided, do not relitigate inside an issue)

| Layer | Choice | Notes |
|---|---|---|
| API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), Alembic, `uv` | `apps/api` |
| Worker | Same codebase, separate process (`python -m app.worker`) | Postgres-backed `job` table, `FOR UPDATE SKIP LOCKED`, no Redis |
| Database | PostgreSQL 18 + pgvector (`pgvector/pgvector:pg18`; the stock `postgres` image lacks the `vector` extension the document chunk index needs). Local: Docker Compose (postgres + pgbouncer + minio). Prod: a Dokploy database service (`apron-postgres-f6ghfl`, reached as `POSTGRES_HOST` on `dokploy-network`, `POSTGRES_PASSWORD` in Doppler and Dokploy kept equal) with pgbouncer from `infra/dokploy/web.compose.yml` in front; one database `apron`, schema `auth` for the auth service, `public` for the API | RLS on every tenant table |
| Auth | Better Auth, self-hosted as `apps/auth` (Node 22, Hono, `pg`) on the same Postgres in schema `auth`, mounted at `${WEB_BASE_URL}/api/auth` (same origin as the web app, first-party cookies). Plugins: `organization` (organization = tenant; org role `owner` or `admin` = our `admin`, `member` = our `buyer`), `jwt` (EdDSA, 15 min, claims `sub`, `email`, `name`, `org_id`, `org_role`, `is_operator`). Email and password with verification and reset through Resend. `user.additionalFields.is_operator` | API verifies the JWT against `AUTH_JWKS_URL` (`${WEB_BASE_URL}/api/auth/jwks`), issuer `AUTH_ISSUER`, audience `AUTH_AUDIENCE`. The API also reads `auth.member` per request (SELECT only) and refuses a token whose membership is gone or weaker than its `org_role` (#660). Web gets a token from `authClient.token()` per request. The `auth` schema is owned by Better Auth's CLI migrations and excluded from `check_rls` |
| Object storage | Cloudflare R2 (S3 API) in prod, MinIO locally. Presigned PUT from the browser | never proxy file bytes through the API |
| Inbound email | Cloudflare Email Routing + Email Worker posting raw MIME to the API with HMAC | tenant key is in the address local part, `in+<tenantkey>@ingest.<domain>` |
| Mailbox integration | Nylas v3, behind `NYLAS_ENABLED`. Google only: Nylas's Shared Google App owns the OAuth client, its Google verification and its CASA assessment, so APRON holds no Google OAuth client and the buyer's consent screen names Nylas. Microsoft is not offered. APRON registers no Entra app, and there is no shared Azure app, so M365 and Outlook customers use the forwarding tier. See `docs/integrations/nylas.md` | APRON stores only the Nylas `grant_id`, never a provider token |
| Outbound email | Supplier messages: a `mailto:` draft the buyer sends from their own mail client. APRON has no send transport at all: the Nylas grant is `gmail.readonly` and there is no Microsoft app, so nothing can send as the buyer. Autonomy level 1 (draft only) is therefore the ceiling until a send scope is bought and the privacy policy changes to match. Buyer digest: Resend, never supplier mail | |
| LLM | Google Gemini is the only model provider: no OpenAI, no Anthropic, no other model SDK anywhere in the repo, enforced by `scripts/lint/boundaries.py`. Google Gemini on Google Cloud Vertex AI via the `google-genai` Python SDK (`genai.Client(vertexai=True, project=..., location=...)`), only through `apps/api/app/ai/provider.py`. Model ids from env: `AI_MODEL` (Pro-tier, required, no default) and `AI_MODEL_FAST` (Flash-tier for classification and line typing). Structured output via `response_mime_type="application/json"` plus `response_schema` set to a Pydantic model; thinking enabled with a per-prompt budget. Embeddings: Vertex AI embedding model from `AI_EMBED_MODEL` at `AI_EMBED_DIMS=1024`. `GOOGLE_CLOUD_LOCATION=global`: the Gemini 3.x model generation is not yet served from any pinned US region (`us-east4`, `us-central1` both 404 on it) for this project, only from Vertex's global endpoint, which does not guarantee US-only processing. This is a deviation from the US-only residency target in plan section 15 and `docs/security/subprocessors.md`; see that register for the current, authoritative residency position. The same SDK's AI Studio API-key mode is the permitted alternative for local work | every call logs tokens, cost, model, prompt version to `agent_run` |
| PDF/XLSX/CSV | `pdfplumber` for text-layer PDFs (no OCR in MVP), `openpyxl`, stdlib `csv` | |
| FX | ECB daily reference rates fetched by a cron job into `fx_rate`; tenant manual override table; conversion is a pure function | |
| Web | React 19, Vite, TypeScript strict, Tailwind v4, TanStack Router + Query, Better Auth React client, Vitest, Playwright | `apps/web`. Types generated from the API's OpenAPI with `openapi-typescript` |
| Hosting | API + worker as a Docker Compose stack on Dokploy (self-hosted PaaS on a US VPS, Hetzner Ashburn unless decided otherwise), one image built by CI and pushed to GHCR, Traefik with TLS. Web as a static nginx image on the same Dokploy (`infra/dokploy/web.compose.yml`, `apron.tuiber.com`). Postgres as a Dokploy database service, see the Database row. Managed Postgres such as Neon is a supported alternative and is what to reach for if managed backups and point-in-time recovery are wanted. R2. Sentry. GitHub Actions | staging and production environments in one Dokploy project |
| Secrets | Doppler, project `apron`, configs `dev`, `stg`, `prd`. Doppler's Dokploy integration syncs `stg` and `prd` into the Dokploy environments, so containers read plain env vars; GitHub Actions is populated by Doppler's integration; the web build receives only public `VITE_` values as build args; local dev uses `doppler run -- make dev` | the repo and Dokploy's UI never hold secret values |
| Errors | RFC 9457 problem details on every non-2xx. No unhandled exceptions reach the client. 5xx rate is alerted | |

## Repository layout

```
apps/
  api/
    app/
      main.py            FastAPI app factory, middleware, routers
      config.py          pydantic-settings, all env vars declared here
      db/                engine, session, tenant context, base model
      migrations/        Alembic (RLS policy is written in the same migration as the table)
      auth/              JWT verification against the auth service JWKS, current user, roles
      models/            SQLAlchemy models, one file per aggregate
      schemas/           Pydantic request/response models
      routers/           one file per resource
      services/          business logic
      rules/             pure deterministic functions (normalize, compare, savings, policy, risk)
      ai/                provider.py, prompts/, extractors, classifiers, evals
      jobs/              job definitions and the worker loop
      integrations/      storage, nylas, email_inbound, resend, fx
    tests/
      unit/              pure functions, no DB
      api/               FastAPI TestClient against a real test database
      rls/               tenant isolation tests run through pgbouncer
      golden/            JSON fixtures for extraction and classification evals
      fixtures/          sample PDFs, CSVs, .eml files
  web/
    src/
      routes/            TanStack file routes, one per screen
      api/               generated types + fetch client
      components/
      lib/
    (no e2e here; system tests live in the top-level e2e/ package)
docs/                    this file, the plan, ADRs
e2e/                     system tests: specs (auth, routes, polish), flows per user flow (journey included), helpers, fixtures
plan/                    issue spec and generated issue bodies
infra/                   docker-compose.yml (local), Dockerfile, dokploy/compose.yml, scripts
```

## Conventions

- Python: `ruff` (lint + format), `mypy --strict` on `app/`, `pytest` with `pytest-asyncio`. Type everything. No `Any` unless it is a boundary with a comment saying why.
- TypeScript: `strict`, no `any`, infer types, generated API types are the single source of truth.
- Names: tables `snake_case` singular (`supplier`, `quote_line`), columns `snake_case`, JSON `snake_case`, TS `camelCase` at the fetch boundary only.
- Money: `NUMERIC(18,6)` in Postgres, `Decimal` in Python, never `float`. Currency codes ISO 4217. Quantities `NUMERIC(18,6)`.
- IDs: `uuid` v7 generated in the app. Every tenant table: `id`, `tenant_id`, `created_at`, `updated_at`.
- Tenant context: `async with with_tenant(session, tenant_id):` opens an explicit transaction and runs `SET LOCAL app.tenant_id = :id`. RLS policies read `current_setting('app.tenant_id', true)::uuid`. There is no other way to query tenant data.
- Migrations: one Alembic revision per issue. A table with `tenant_id` gets `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, and a policy named `<table>_tenant_isolation` in the same revision. `scripts/check_rls.py` fails CI if any `tenant_id` table lacks a policy; exemptions live in `apps/api/app/db/rls_exempt.txt` (inside the package, because the runtime guard in `app/db/guard.py` reads the same file) with a reason per line.
- Errors: raise `AppError(status, type, title, detail)`; the handler renders problem details. Validation errors are 422 problem details. Unknown exceptions become a 500 problem detail with `instance` set to the request id, and go to Sentry. The web client's `ApiError.message` is the problem's `detail`, falling back to `title`; queries never retry a 4xx; detail routes render a 404, or a 422 on a path id, as the shared `NotFoundState`.
- Logging: structured JSON via `structlog`, fields `request_id`, `tenant_id`, `user_id`, `job_id` when present.
- Audit writes: API mutations and agent events call `services.audit.audit(...)`; use `snapshot(model)` for JSON-safe before/after values. A refused request (403 permission, role or tenant denial, 409 policy refusal) is written by `services.denials.record_denial(...)` in its own transaction, because the exception rolls back the caller's; pre-tenant denials are `tenant_id = NULL` rows; identical auth denials are deduped per actor, route and minute per process.
- Jobs: `enqueue(name, payload, idempotency_key)` is a no-op if the key exists. Handlers are idempotent. Retries with exponential backoff, max 5, then `dead`.
- AI calls: go through `provider.py` only. Structured output with a Pydantic model. Every call creates an `agent_run` row and each tool call an `agent_action` row. Prompts are files under `ai/prompts/` with a version string in the filename. External document text is passed as a user content block labelled as data, never in `system`.
- Evidence: an `evidence` row points at exactly one source row (`price_observation`, `quote_line`, `invoice_line`, `contract_constraint`, `document_chunk`) plus a quoted span. Everything that shows a number to a user or a supplier carries evidence ids.
- Commits: conventional commits, scope is the lane (`feat(api): ...`, `feat(web): ...`, `feat(ai): ...`, `feat(integrations): ...`, `chore(infra): ...`, `test(security): ...`, `docs: ...`, `ops: ...`). One PR per issue. PR title = issue title. Body: problem, then fix, then the pasted output of the issue's Verify steps. `Closes #n`. Rebase on `main` first. Open a real PR, not a draft.
- No attribution lines and no model names in commits or PRs.
- UI: dark, true black `#000` background, white text, dense, no decorative chrome, no em dashes in copy. No continuously repainting animations.

## TDD rule

Every issue lists its tests before its implementation. Work in this order:

1. Write the test files named in the issue with the cases listed. Run them. They must fail for the right reason (missing module or assertion, not a syntax error).
2. Implement the minimum that makes them pass.
3. Run the issue's Verify commands and paste the output in the PR.

Test types and where they live:

- `tests/unit/`: pure functions. Fast, no I/O. Use `hypothesis` for property tests on money math.
- `tests/api/`: `httpx.AsyncClient` against the app with a real Postgres (compose `db_test`), one transaction per test rolled back at the end. Auth is mocked by signing a JWT with a test key (`tests/conftest.py::auth_headers(tenant, role)`).
- `tests/rls/`: same but through pgbouncer (`DATABASE_URL_POOLED`) and using two tenants. These are the isolation proofs.
- `tests/golden/`: JSON input/expected pairs for extraction and classification. Run against the real model only in the nightly `evals` workflow; in PR CI they run against recorded responses (cassettes under `tests/golden/cassettes/`).
- Web: Vitest for components and pure functions. System e2e is the top-level `e2e/` package (Playwright) with real Better Auth accounts for every role, seeded by `apps/auth/scripts/seed.ts`, run against the seeded dev stack or staging; see `e2e/README.md` and `docs/e2e-flows.md`.

## Environment variables

All declared in `apps/api/app/config.py`. Missing required vars fail startup with a clear message. Values live in Doppler; nothing is read from files in the repo.

```
DATABASE_URL, DATABASE_URL_POOLED, DATABASE_URL_TEST
AUTH_JWKS_URL, AUTH_ISSUER, AUTH_AUDIENCE
STORAGE_ENDPOINT, STORAGE_BUCKET, STORAGE_ACCESS_KEY, STORAGE_SECRET_KEY
INBOUND_EMAIL_HMAC_SECRET, INBOUND_EMAIL_DOMAIN
NYLAS_API_URI, NYLAS_CLIENT_ID, NYLAS_API_KEY, NYLAS_ENABLED
GOOGLE_CLOUD_PROJECT, GOOGLE_CLOUD_LOCATION, GOOGLE_SERVICE_ACCOUNT_JSON (the key JSON itself, a Doppler rotated secret; see docs/integrations/doppler.md), AI_MODEL, AI_MODEL_FAST, AI_EMBED_MODEL, AI_EMBED_DIMS, AI_PRICING_JSON, AI_REQUEST_TIMEOUT_SECONDS (default 90), AI_JOB_TIMEOUT_SECONDS (default 300)
RESEND_API_KEY, DIGEST_FROM
SENTRY_DSN, ENV (local|staging|production), LOG_LEVEL
APP_BASE_URL, WEB_BASE_URL
```

Web: `VITE_API_BASE_URL` only; the auth service is same-origin at `/api/auth` (Vite proxies it to `localhost:3001` in dev).
Auth service (`apps/auth`): `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL` (= `WEB_BASE_URL`), `AUTH_DATABASE_URL` (plain Postgres URL; the service sets `search_path` to `auth` itself), `AUTH_DATABASE_URL_TEST` (tests only: a throwaway Postgres database for `apps/auth` tests that need a real database; unset, those tests skip), `AUTH_JWT_TTL` (seconds, default 900, 60 locally), `APP_BASE_URL` (JWT audience), `ENV`, `RESEND_API_KEY`, `AUTH_FROM`, `AUTH_SEND_MAIL` (optional, outside production only).

## Local development

```
make dev        # doppler run -- docker compose up (postgres, pgbouncer, minio) + api + worker + web
make test       # api unit + api + rls tests, web vitest
make e2e        # playwright against the dev stack with seed data
make seed       # loads the Harbor Fresh Foods dummy dataset (mirrors the product mock)
make check      # ruff, mypy, tsc, eslint, check_rls
```

Each linked git worktree gets its own compose project, ports and databases; `migrate`, `migration` and `seed` run through `scripts/dev-local.sh run`; tests isolate per checkout on their own (`docs/testing.md`). Details in `.claude/skills/dev-local/SKILL.md`.

## Definition of done for the whole project

From the plan, section 21. Every item maps to at least one issue in `plan/issues.yaml` and to a test named there.

- Purchase request to recommendation works on production-like data.
- Quote extraction and normalization produce evidence-backed structured values.
- All money, quantity, date and threshold calculations are deterministic.
- No supplier-facing financial claim can bypass the evidence firewall.
- All high-impact actions require the configured approval.
- Supplier emails and documents are treated as untrusted input.
- Tenant isolation is verified by automated tests.
- External API retries are safe and idempotent.
- Identified, asked, agreed and realized savings are distinct.
- Audit logs capture agent run, tools, decision, approval status and external result.
- Real-world edge cases are in automated tests.
- The system operates through CSV and email fallbacks when ERP or OAuth access is unavailable.
- No route returns an unhandled 5xx, and every 4xx is a deliberate problem-details response covered by a test.
