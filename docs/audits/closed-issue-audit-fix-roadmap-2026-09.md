# Fix roadmap: closed-issue audit findings

`kind: doc` · `domain: [issue-audit]` · produced by `loops/issue-audit`

This is the action plan for `docs/audits/closed-issue-audit-2026-09.md` (39 issues with at least one real finding). It groups every finding into concrete fix items, then answers the two questions that matter for dispatching work: **which fixes can run at the same time on separate workers with zero file overlap**, and **which fixes must be done one after another because they touch the same file, the same Alembic migration chain, or depend on a decision that has to be made first**.

Nothing in this doc has been implemented yet. It is a plan to hand to workers, not a record of work done.

Updated 2026-09-14 after a verification pass over the audit (see that doc's "Verification pass" section). Three corrections landed here: Track A no longer tells anyone to move `ALLOW_UNSCOPED` into `config.py` (it is a deliberate guard toggle, not configuration); Phase 4's branch-protection item no longer asks for a `{owner}/{repo}` fix that was never needed; and a new **Track H** was added for the hardcoded auth-router host, a live defect the original audit misdiagnosed as a revert and therefore never turned into a fix item.

Updated again 2026-09-14: all three Phase 0 decisions are resolved (D1 nullable `audit_log.tenant_id`, chosen by the user; D2 and D3 both "no action," by default). Phase 2's migration cluster is no longer conditional on anything.

Updated again 2026-09-14: Phase 1 is implemented. All eight tracks were dispatched as parallel Codex workers, each in its own child worktree and branch, then reviewed and verified by the coordinator against a real local Postgres (not just each worker's own sandbox, which had no database). See "Phase 1 implementation record" below for branch names, what the coordinator found and fixed during review, and Verify output. None of the eight branches has been pushed or opened as a PR yet; that is the next step, pending user go-ahead.

## The one constraint that shapes everything: Alembic is linear

`uv run alembic heads` currently returns exactly one head: `0189_roles_and_grants`. Every new migration's `down_revision` must point at whatever the current head is at the moment it's authored. Two workers each branching a new migration off `0189_roles_and_grants` at the same time produces two heads and a broken chain the moment both land. **This is the single biggest parallelization hazard in this whole roadmap** and it is why Phase 2 below is one sequential worker, not several parallel ones, even though the individual fixes inside it are logically unrelated.

Everything that is pure application code, test code, docs, or config with no new migration is free of this constraint and is where the real parallelism lives.

## Phase 0: decisions (resolved 2026-09-14)

All three are now decided. Recorded here so Phase 2 has a fixed target instead of a conditional one.

| # | Decision | Resolution | Rationale | Source |
|---|---|---|---|---|
| D1 | How should a **global job** (`tenant_id is None`) record `job.failed` / `job.dead` audit rows, given `audit_log.tenant_id` is `NOT NULL`? | **Make `audit_log.tenant_id` nullable.** | User chose this over the reserved-system-tenant alternative. Consequence: Phase 2 now definitely needs one more migration (item 5 below is no longer conditional), and every existing query/report reading `audit_log` needs to already tolerate a null `tenant_id` (worth a quick grep as part of that migration's PR). | #198, #199 |
| D2 | Is the weakened PR-title regex (`.{9,}`, unbounded) the new intended policy, or should the original `.{9,98}` upper bound be restored? | **Keep it uncapped. No action.** | The commit that loosened it (`4d6bb09`, "PR title check allows long titles and Better as a proper noun") states it was fixing titles the 98-char cap was actively rejecting, not an accidental regression. Re-tightening would just reintroduce that friction with no stated benefit. | #160 |
| D3 | Is relocating `scripts/check_rls.py` / `scripts/rls_exempt.txt` to the spec's original `apps/api/scripts/` path worth doing? | **Leave it where it is. No action.** | Purely cosmetic spec-path mismatch; moving it means updating every CI/Makefile reference for zero functional benefit. | #165 |

## Phase 1: parallel-safe fixes (8 independent tracks, zero file overlap)

Each track below can be its own codex worker, dispatched simultaneously, because no two tracks touch the same file. Verified by listing every file each track writes and confirming no duplicates across the table.

| Track | Fixes | Files touched | Source issues |
|---|---|---|---|
| **A. Config boundary + tenant guard** | Declare `LOG_FORMAT` on `Settings` and stop reading it via `os.getenv` in `logging.py`; fix the tenant guard's table-name regex to catch schema-qualified references (`public.membership`, `"public"."membership"`), which currently capture `public` and silently bypass `TenantContextMissing`; make the guard's non-tenant unit test actually execute a query instead of only calling `assert_tenant_context(str(select(Tenant)))`. **Do not** try to move `ALLOW_UNSCOPED` into `config.py`: verification showed the seed and the `0188_site` migration deliberately write and restore that env var to toggle the guard for a data migration, so it is a mechanism, not configuration | `apps/api/app/config.py`, `apps/api/app/logging.py`, `apps/api/app/db/guard.py`, `apps/api/tests/unit/test_tenant_guard.py` | #150, #158, #163 |
| **B. CI and pre-commit hygiene** | Add a `make lint` (boundary check) step inside `jobs.api` in the CI workflow; broaden the no-em-dash pre-commit hook's regex to cover root-level and nested Markdown, not just `docs/[^/]+\.md` | `.github/workflows/ci.yml`, `.pre-commit-config.yaml` | #154, #157 |
| **C. Web 403 handling** | Add a 403 branch to the shared API error handler so a permission denial renders its problem-detail title without signing the user out; add the missing test | `apps/web/src/lib/apiClient.ts` (or wherever `handleApiError` lives), a new/updated web test file | #169 |
| **D. Quote line-type strictness** | Remove the `LineType.GOODS` default on `QuoteLineCreate.line_type` so a missing value is rejected instead of silently defaulted; fix the one test that currently omits it and expects 201 | `apps/api/app/schemas/quote.py`, `apps/api/tests/api/test_quotes.py` | #183 |
| **E. Default-site assignment** | Wire `default_site` assignment into quote/invoice/purchase-order/price-observation creation paths when `site_id` is omitted, and create the tenant's default site eagerly (not lazily on first settings/sites access) | `apps/api/app/services/sites.py`, `apps/api/app/services/settings.py`, `apps/api/app/routers/quotes.py`/`invoices.py`/`purchase_orders.py`/`price_observations.py` (whichever construct these rows) | #188 |
| **F. Test rigor batch** | Fix #171's cross-tenant test (writes through an uncommitted outer transaction the probe connection can't see; needs a real committed row, e.g. via the API's own transaction or an explicit commit); add a real `NOSUPERUSER NOBYPASSRLS` probe-based cross-tenant test for negotiation/approval/savings tables (#186 currently only checks `pg_policies` metadata); rename the pooled-RLS test fixture's env var (or add an alias) so the spec's documented `DATABASE_URL_POOLED` Verify command actually works instead of silently depending on `DATABASE_URL_TEST_POOLED` | `apps/api/tests/api/test_settings.py`, `apps/api/tests/api/test_negotiation_schema.py`, `apps/api/tests/rls/conftest.py` | #171, #186, #166 |
| **G. Docs and stale text** | Fix the intake checklist's stale "Gmail and Google OAuth remain pending" line now that Nylas is the path; correct the stale `expected: 12` / 12-row Verify counts in `plan/issues/022.md` and `plan/issues/025.md` to match the post-rescope 10-ID / 7-row reality; fix `docs/runbooks/database.md`'s incorrect claim that `apron_migrate` can take a complete `pg_dump` under `FORCE ROW LEVEL SECURITY` | `docs/onboarding/intake-checklist.md`, `plan/issues/022.md`, `plan/issues/025.md`, `docs/runbooks/database.md` | #170, #173, #282 |
| **H. Auth router domain** (added after verification) | Change `infra/dokploy/web.compose.yml:58` from the literal ``Host(`apron.tuiber.com`)`` to ``Host(`${WEB_DOMAIN}`)``, matching the web router at line 24, so the shared compose file serves `/api/auth` on a staging domain instead of claiming the production host. **Check the existing unmerged branch first**: `origin/farhan-9820/284-dokploy-web-service` (commit `f58a43f`) already contains exactly this one-line change plus a CI `version.json` assertion, against still-open issue #284. Reviving and merging that branch is very likely cheaper than rewriting it; strip its `Claude-Session` trailer before merge | `infra/dokploy/web.compose.yml` (one line) | #308, open #284 |

None of these eight tracks needs a new Alembic migration, so all eight can be dispatched as one parallel wave, same as the audit itself was. File-overlap was re-checked after Track H was added: no file appears in two tracks.

**Correction, found during implementation:** the file-overlap check above only covers the *files each track was told to own*, not files a track was told to *add tests to*. Track D's spec and Track E's spec both touched `apps/api/tests/api/test_quotes.py` (D to make an existing test supply the now-required `line_type`, E to add a new test proving default-site assignment). Because the two tracks ran in separate branches, this surfaced only when the coordinator reviewed Track E's diff after both workers finished: Track E's new test omitted `line_type`, which Track D's schema change (in a sibling branch) would make a 422 once both land on `main`. The coordinator fixed this directly on Track E's branch rather than re-dispatching a worker. Route future test-file assignments through one track when two fixes touch the same test file, even if their production-code targets differ.

## Phase 1 implementation record (2026-09-14)

All eight tracks were dispatched as Codex workers (`agent: codex`) via Orca orchestration, each in its own child worktree under `/Users/sou-hardo/orca/workspaces/APRON/audit-track-<letter>` on its own branch off `main`. None was pushed or opened as a PR; each stops at a local commit for review.

| Track | Branch | Commit(s) | Coordinator review outcome |
|---|---|---|---|
| A | `fix/audit-track-a-config-guard` | `7316613` | Correct as delivered. Its own `worker_done` was never accepted by the orchestration layer (a harness pane-binding bug, "caller is not the Dispatch pane," unrelated to the work itself); the coordinator verified the branch directly via `git` instead of the lifecycle signal. |
| B | `fix/audit-track-b-ci-hygiene` | `2026efa` | Correct as delivered, no changes needed. |
| C | `fix/audit-track-c-web-403` | `7c823ca` | Correct as delivered. Scope was deliberately minimal per the task spec (no new global toast/notification UI); the 403 branch returns the parsed `ApiError` for a caller to render rather than rendering anything itself, since every screen that needs to show an API error already has its own `isApiError`-based pattern (see `apps/web/src/routes/setup.mailboxes.tsx`). |
| D | `fix/audit-track-d-quote-line-type` | `1b394ab` | Correct as delivered. Found and fixed 8 quote-line payloads missing `line_type` across `test_quotes.py`, not just the one the audit named. |
| E | `fix/audit-track-e-default-site` | `72ed159`, `5c88e4b` | Correct implementation; coordinator added one follow-up commit (`5c88e4b`) fixing the cross-track `line_type` conflict with Track D described above. |
| F | `fix/audit-track-f-test-rigor` | `172311c`, `3af162a` | Implementation was correct in intent but had two real bugs the coordinator found only by running the full suite against a real Postgres (each worker's own sandbox had no database, so neither bug was caught pre-review): (1) the new `test_cross_tenant_isolation` committed a real, permanent `Site` row and never cleaned it up, which polluted `test_sites.py::test_default_site_created_once_per_tenant` because `GET /sites` has no explicit tenant filter and relies solely on RLS, which the superuser-connected local/CI test role bypasses; (2) the coordinator's first cleanup attempt deleted both tenants' rows through `with_tenant()`, which deadlocked against the `db` fixture's own still-open transaction (it holds a lock on tenant_b's row via its own insert's foreign-key reference). Fixed in `3af162a` by cleaning up only tenant_a's rows (tenant_b's roll back naturally with the `db` fixture) via the established `ALLOW_UNSCOPED` pattern instead of `with_tenant()`. |
| G | `fix/audit-track-g-docs` | `2c5234b` | Correct as delivered; also removed three pre-existing em dashes in `database.md` while in the file, satisfying the no-em-dash constraint on all four owned files. |
| H | `fix/audit-track-h-auth-router-domain` | `f06bea2` | Correct as delivered, matches the reviewed source commit `f58a43f` exactly with no attribution trailer. Docker build/version.json assertion unverified locally (this machine's Colima has no `buildx`); textually correct and will run under CI's `ubuntu-24.04` runner, which has BuildKit by default. |

**Verify performed by the coordinator**, against a local Postgres (`docker compose -f infra/docker-compose.yml up -d --wait postgres pgbouncer`, `apron_test` created fresh between runs to rule out cross-run pollution):

```
Tracks A, D, E, F: uv run pytest tests/api tests/unit -q, from each track's own worktree
  A: 312 passed, 3 pre-existing/unrelated failures (test_minio_buckets_exist: no local MinIO;
     test_exempt_table_skipped_with_reason and test_stdlib_logger_routes_through_structlog: pre-existing
     order-sensitive failures, reproduced identically on unmodified main)
  D: 309 passed, same 3 pre-existing failures
  E: 310 passed, same 3 pre-existing failures
  F: 310 passed, same 3 pre-existing failures (after the coordinator's 3af162a fix; before it,
     the suite deadlocked and, once unstuck, showed a 4th failure in test_sites.py)
Track B: python3 scripts/lint/boundaries.py, pre-commit run no-em-dash --files README.md CLAUDE.md
  docs/runbooks/database.md -- both green
Track C: pnpm -C apps/web run check (tsc + eslint) and pnpm -C apps/web run test -- 23/23 tests pass
Track G: every grep/awk command from the corrected Verify blocks re-run against the actual files,
  matches; no em dash in any of the four files
Track H: infra/dokploy/web.compose.yml line 55 uses ${WEB_DOMAIN}; commit message has no
  Claude-Session trailer; docker build unverified locally, see table above
All eight: python3 scripts/lint/boundaries.py -- green on every branch
```

Main's own baseline (`tests/api tests/unit`, unmodified): 309 passed, the same 3 pre-existing failures. None of the eight tracks introduces a new failure beyond that baseline.

## Phase 2: the migration cluster (one sequential worker, not parallel)

Seven separate findings each want a new Alembic migration. Because the chain is linear, bundling them into **one worker doing one PR with a short sequence of migrations** (or a single combined migration where the changes are related) is far cheaper than seven workers fighting over the same head. Do this as a single, focused session.

Updated 2026-09-14: implemented. One Claude Sonnet worker (`effort: high`) dispatched via Orca orchestration on branch `fix/phase2-migration-cluster` (off `main` at `34bcf17`), reviewed and verified by the coordinator against a real local Postgres. See "Phase 2 implementation record" below for what shipped, a correction to item 3 below, and the three bugs the coordinator found and fixed during review. Not pushed or opened as a PR yet, pending user go-ahead.

**Correction to item 3 below, found during implementation:** issues #182/#184's original finding is a false positive. `apps/api/app/db/base.py`'s `Base.metadata` declares a naming convention (`"ck": "ck_%(table_name)s_%(constraint_name)s"`), so `CheckConstraint(..., name="sign")` on `invoice_line` and `CheckConstraint(..., name="dates")` on `contract` were *always* resolved to `ck_invoice_line_sign` / `ck_contract_dates` in the actual database, confirmed by querying `pg_constraint` on a database migrated from unmodified `main`. The literal `name="sign"`/`"dates"` strings the audit read from the model source are pre-convention labels, never the live constraint name. The shipped migration 0192 is therefore a guarded, verified no-op on every real database (a rename that only fires if a database somehow has the literal bare name), kept for defensive/documentation value rather than because a live bug existed.

| Order | Fix | What the migration does | Source |
|---|---|---|---|
| 1 | `app_user.is_operator` default | Add `server_default=false` so raw SQL/non-ORM writers can't insert a NULL-equivalent row without the column | #161 |
| 2 | Role/privilege correction | Revoke `DELETE` (and `UPDATE`, matching the original audit-log intent) on `price_observation` and `audit_log` from the real runtime role `apron_app`, undoing what `0189_roles_and_grants`'s blanket grant introduced; write a test that proves the revoke against `apron_app` itself, not by manually re-running `REVOKE` in the test as #180's current test does | #168, #180 |
| 3 | Constraint renames | Rename the invoice-line sign check from `sign` to `ck_invoice_line_sign`, and the contract date check from `dates` to `ck_contract_dates` | #182, #184 |
| 4 | Document supplier FK | Add the missing `document.supplier_id` foreign key to `supplier.id` (the `TODO(#178)` marker is stale; the supplier table has existed since #178 merged) | #185 |
| 5 | Global job audit support (per D1) | Alter `audit_log.tenant_id` to nullable. Before landing this, grep every existing query/report over `audit_log` for an implicit assumption that `tenant_id` is always present (joins, `WHERE tenant_id = ...` without a null-check, tenant-scoped dashboards) and confirm none breaks on a null value. | #198, #199 |

Non-migration code changes that ride along with this same worker because they touch files already in motion here (avoids a second worker re-touching the same seed/model files right after):

- `apps/api/app/seed/harbor_fresh.py`: narrow `--reset` to delete only seed-owned rows (not every `TenantSettings` row for the tenant), and populate `CatalogItem.supplier_sku` from the seeded supplier catalog data (#189). This file is *also* touched by Phase 1 Track A's env-read fix, so land Track A first (it's a one-line change, trivial to rebase past) or fold both into this same worker if timing makes that easier.
- `apps/api/app/models/document.py`: change `set_status()` to call `set_status_and_audit()` (or make the audit wrapper the only public entry point) so document status transitions are actually audited, matching the FK migration above landing in the same PR (#185).
- `apps/api/app/jobs/queue.py` and `apps/api/app/jobs/worker.py`: now that `audit_log.tenant_id` is nullable (D1), fix `fail()` to actually write `job.failed`/`job.dead` audit rows for global jobs instead of returning early, and fix the unknown-handler branch in `worker.py` to go through `queue.fail()` instead of setting `dead` and committing directly (#198, #199).

## Phase 2 implementation record (2026-09-14)

One worker, `agent: claude`, `model: claude-sonnet-5`, `effort: high`, dispatched via Orca orchestration into its own child worktree, on branch `fix/phase2-migration-cluster` off `main` at `34bcf17`. Not pushed, no PR, pending user go-ahead. Five new migrations, `0190` through `0194`, chained onto the prior sole head `0189_roles_and_grants`.

| Item | Migration | What shipped | Coordinator review |
|---|---|---|---|
| 1. `is_operator` default | `0190_is_operator_default` | `server_default=sa.false()` on `app_user.is_operator`, mirrored in the model | Correct as delivered |
| 2. Role/privilege correction | `0191_role_grants_privilege` | Role-existence-guarded `REVOKE DELETE, UPDATE ON audit_log` / `REVOKE DELETE ON price_observation FROM apron_app`, matching each table's own original least-privilege intent (verified against `0004_audit_log`'s and `0008_price_observation`'s original per-table revokes, not guessed). New `tests/unit/test_role_privileges.py` proves the *actual* current `apron_app` grants via `has_table_privilege`, replacing the old test's habit of manually re-revoking on a throwaway role right before asserting denial | Correct as delivered; independently reran the 3 new tests, all pass for real (`apron_app` does exist locally, created by `0189` itself, so these do not silently skip) |
| 3. Constraint renames | `0192_constraint_renames` | Guarded, idempotent `RENAME CONSTRAINT`, a no-op on every real database (see the correction above) | Correct as delivered, but the worker's accompanying model change (setting `CheckConstraint(name=...)` to the already-fully-qualified string) was wrong and the coordinator reverted it: `Base.metadata`'s naming convention applies unconditionally to whatever `name` is given, so `name="ck_invoice_line_sign"` resolved to the double-prefixed `ck_invoice_line_ck_invoice_line_sign`, invisible to `test_no_pending_autogenerate_diff` because Alembic's autogenerate does not compare CHECK constraint names at all. Reverted the model's `name=` back to the original short labels (`"sign"`, `"dates"`), which the naming convention already correctly expands; migration `0192` itself was unaffected since it operates on the live database by literal string |
| 4. Document supplier FK | `0193_document_supplier_fk` | `fk_document_supplier_id_supplier`, verified no write path in `apps/api/app/routers/documents.py` sets `supplier_id` today so no orphan-row risk exists. Also un-exported `set_status` from `document.py`'s `__all__` (kept importable by module path for the existing deterministic-transition tests), since neither it nor `set_status_and_audit` has any production caller yet, closing the footgun before one is added | Correct as delivered |
| 5. `audit_log.tenant_id` nullable | `0194_audit_log_tenant_nullable` | Column made nullable *and* the `audit_log_tenant_isolation` policy's `WITH CHECK` widened to permit a `tenant_id IS NULL` row only when no ambient tenant context is set (`USING`/read side untouched: a NULL-tenant row is already correctly invisible to every tenant-scoped read). `AuditLog` now declares `tenant_id` itself instead of through `TenantMixin` (which hardcodes `nullable=False`); `app.db.guard.tenant_tables()` only looks for a `tenant_id` column by name, so the table stays guard- and RLS-protected. `services/audit.py::audit()` gained `global_row: bool` | Correct as delivered; independently confirmed the live policy text via `pg_policy` after migrating a fresh database, and confirmed `apps/api/app` has no query/report reading `AuditLog` outside its own model/service files (the roadmap's requested grep), so there was nothing else to fix for that concern |
| Riding along: `harbor_fresh.py` | (same PR, no migration) | `--reset` no longer deletes `TenantSettings` (not a seed-owned child row); `CatalogItem.supplier_sku` is now a deterministic function of the supplier name and item id (no such data existed anywhere to "wire through," contrary to the original finding's phrasing; it had to be invented, following this file's existing deterministic-id conventions); quote-line `supplier_sku` now reuses the catalog item's own value instead of a second hardcoded `None`. New tests prove both fixes, including that a `--reset` preserves the exact same `TenantSettings` row (not a recreated one) | Correct as delivered |
| Riding along: global job audit wiring | (same PR, migration 0194 makes it possible) | `queue.py::_audit_failure` no longer silently `return`s for a tenant-less job with no ambient context; it now writes the audited row with `tenant_id=NULL`, satisfying the Python-side tenant guard with a dummy non-`None` contextvar value (`job.id`, which carries no RLS meaning) without ever setting the Postgres `app.tenant_id` session variable, so the RLS policy's global-row branch applies. `worker.py`'s unknown-handler branch now goes through `queue.fail()` instead of a direct, unaudited status write | The coordinator found and fixed a real regression here: routing the unknown-handler branch through the unmodified `fail()` meant a permanently unfixable condition (no handler will ever appear) would retry with exponential backoff up to `_MAX_ATTEMPTS` (5, roughly 15 minutes) before dead-lettering, instead of immediately as before; the original test had quietly worked around this by pre-loading `job.attempts` to 4 before dequeuing rather than fixing the underlying behavior. Added `fail(..., permanent=True)` to skip the retry-eligible branch while still writing the audited `job.dead` row, used it at the unknown-handler call site, and simplified the test back to its natural shape |

**Verify performed by the coordinator**, against a freshly created local `apron_test` (dropped and recreated between checks):

```
uv run alembic heads                          -> single head, 0194_audit_log_tenant_nullable
uv run alembic upgrade head                   -> clean, all 5 revisions apply in order
uv run alembic downgrade base && upgrade head -> clean round-trip, no errors
uv run pytest tests/ -q                       -> 324 passed, 1 xfailed, 3 failed (same pre-existing/
                                                  unrelated failures as main's own baseline: no local
                                                  MinIO, two order-sensitive tests)
uv run mypy && uv run mypy tests              -> clean
uv run ruff check . && uv run ruff format --check . -> clean
python3 scripts/lint/boundaries.py            -> boundaries: ok
uv run python ../../scripts/check_rls.py      -> 32 tables protected, 1 exempt, audit_log included
SELECT has_table_privilege('apron_app', 'price_observation', 'DELETE')  -> false
SELECT has_table_privilege('apron_app', 'audit_log', 'DELETE'/'UPDATE') -> false / false
pg_policy on audit_log                        -> WITH CHECK widened exactly as designed, confirmed
                                                  by direct query against a migrated database
```

## Phase 3: the systemic RLS role gap (its own dedicated effort, sequenced last)

`signals/rls-role-bypasses-rls.md` and cross-cutting finding 1 in the audit doc cover this. It is deliberately not folded into Phase 1 or 2:

- **Blast radius**: swapping the dev/CI connecting role from the `apron` superuser to a real `NOSUPERUSER NOBYPASSRLS` role changes `infra/docker-compose.yml` and `.github/workflows/ci.yml`, and will likely surface currently-hidden RLS gaps in tests that have only ever passed because no second tenant's rows were ever present at query time. That is a full-suite-impacting change, not a scoped one.
- **Sequencing**: do this *after* Phases 1 and 2 land, not before or during. Doing it first would force every other in-flight fix to rebase across a period where the test suite is actively being re-verified table by table; doing it last means Phases 1 and 2 merge against a known-stable baseline, and Phase 3 only has to re-verify against the final state once.
- **Recommended shape**: one dedicated worker (or a human engineering session), not parallelized internally either, run as: (1) add the real non-superuser role to compose and CI, (2) run the full suite and catalog every test that turns red, (3) for each, add the dedicated probe-role pattern already established by #161/#163/#166/#178 etc. rather than loosening the role back to bypass. This is realistically a multi-day effort, not a single PR.
- **Production side is separate and is not a coding task at all**: #282's `apron_migrate`/`apron_app` roles exist in migration form but were never applied to the actual staging/production databases (the existing volumes predate `init-prod.sh`). That requires an operator with real Dokploy/Postgres access, tracked by open #281/#285, and is out of scope for any coding worker.

## Phase 3 implementation record (2026-09-14)

One worker, `agent: claude`, `model: claude-sonnet-5`, dispatched via Orca orchestration on branch `fix/phase3-rls-role-gap` off `main` at `950d8da`. Not pushed, no PR, pending user go-ahead. Reached the end of Stage 3 with a small, fully understood remainder; **Stage 4 (flipping the default) was not attempted** because the remainder is not zero, per this roadmap's own instruction.

**Stage 1 (separate the migration connection from the runtime connection): done.** `infra/postgres/init.sql` now also creates a local, `LOGIN`-capable `apron_app` (`NOSUPERUSER NOBYPASSRLS`, throwaway password `apron_app`), mirroring production's role design; `infra/pgbouncer/userlist.txt` gained its credentials. Local/CI deliberately keep `apron` as the migration-owning/DDL role rather than also standing up a local `apron_migrate`: production's ownership-transfer bootstrap has no local equivalent worth replicating, and the actual gap that matters for an RLS proof is specifically `apron_app` not bypassing RLS, since that is the role real request traffic maps to. `.github/workflows/ci.yml`'s `api` and `rls-pooled` jobs provision the same `apron_app` role in their existing "create test database" steps. New optional settings `DATABASE_URL_MIGRATE` (`app/config.py`, preferred by `app/migrations/env.py` over `DATABASE_URL` when present) and `DATABASE_URL_TEST_MIGRATE` (test-only, used by `tests/conftest.py`'s `engine` fixture and a new `migrate_as()` context manager) let Alembic run as a privileged role while the actual `AsyncEngine`/session queries run as whatever `DATABASE_URL`/`DATABASE_URL_TEST` names. Both default to `None`, so today's behavior (one role does both jobs) is unchanged everywhere neither is set. Verified: the full suite is exactly as green with the new plumbing in place and the default untouched (324 passed / 1 xfailed / 3 pre-existing failures, identical to unmodified `main`), and manually pointing `DATABASE_URL_TEST` at `apron_app` with `DATABASE_URL_TEST_MIGRATE` at `apron` turned the prior wall of ~150 fixture-setup `InsufficientPrivilegeError`s into real PASS/FAIL/ERROR results.

**Separate finding, raised mid-session by the coordinator and confirmed here: Doppler's `dev` config is stale, not an intentional alias.** `doppler run --project apron --config dev -- env` currently returns `DATABASE_URL`/`DATABASE_URL_POOLED`/`DATABASE_URL_TEST` pointing at a role literally named `app` (password `app`), not `apron_app`. `app` was this repo's original runtime-role name (created 2026-09-10, `0004_audit_log`/`0008_price_observation` each carry a conditional `IF EXISTS (role app)` guard); `0189_roles_and_grants` (2026-09-14) introduced `apron_app`/`apron_migrate` as the current system, and `0191`'s own docstring calls `app` "the legacy role." `infra/postgres/init-prod.sh`, the actual production bootstrap from the same date, creates only `apron_app`/`apron_migrate` -- no `app` anywhere. `app` has never actually existed as a role on local Postgres either (checked directly), so `doppler run -- make dev` would already fail authentication today, independent of anything in this session. Renaming Stage 1's local role to `app` to match Doppler would have been actively wrong, not just cosmetic: every `GRANT` in `0189`/`0191`/`0195` targets the literal name `apron_app`, so a role named `app` would receive none of them. Kept `apron_app` as designed; did not touch Doppler (editing secrets needs Doppler admin access, the same "human with real credentials" carve-out this roadmap already uses for Phase 4) and did not create a legacy `app` role locally, which would just perpetuate the stale name with grants it was never meant to have. Doppler's `dev` config needs `app`/`app` updated to `apron_app`/`apron_app` by whoever holds that access. **Resolved 2026-09-14 by the user (Doppler admin) via CLI, same session as the follow-up below.**

**Stage 2 (the real failure catalog): done, iterated three times as Stage 3 fixes landed.** Initial run with `DATABASE_URL_TEST`/`DATABASE_URL_TEST_POOLED` pointed at `apron_app`: **167 failing/erroring tests** (17 failed, 150 errors), dominated by one root cause:

- **142 of the 167**: every per-file `NOSUPERUSER NOBYPASSRLS` probe-role fixture (`_probe_role` in ~16 files following the `test_purchase_orders.py` pattern, plus `tests/rls/conftest.py`'s own `migrated_database`) created and dropped its probe role, and in a few files ran an ad hoc mid-test `alembic upgrade`/`downgrade`, over `settings.DATABASE_URL_TEST` directly. That silently assumed `DATABASE_URL_TEST` was a privileged, `CREATEROLE`-capable connection -- true only because it has always pointed at the superuser `apron`. Once it points at a real `apron_app` (no `CREATEROLE`, no table ownership), every one of these fixtures failed at setup, taking its entire module down with it (`permission denied to create role`), not just the specific isolation assertion each fixture exists to prove.
- The remaining 25 fell into five smaller buckets once the harness itself worked: raw `admin_connection` cross-tenant cleanup deletes that never set `app.tenant_id` (silently matched zero rows under real RLS, `permission denied to create role` and later `ForeignKeyViolationError`); a genuine RLS policy bug in `audit_log`'s `USING` clause; two Membership fixture-setup tests writing through `ALLOW_UNSCOPED` instead of `with_tenant()`; a schema-`CREATE`-privilege test-harness assumption; and a few environment-plumbing gaps (ad hoc `alembic_config`/`REVOKE` helpers that also assumed `DATABASE_URL_TEST` was privileged).

**Stage 3 (fix genuine gaps): fixed everything scoped enough to fix safely, catalogued the rest.** Final re-run: **16 failing/erroring tests remain** (8 failed, 8 errors), all in two catalogued buckets below plus the two pre-existing/unrelated failures this roadmap has tracked since Phase 1 (`test_minio_buckets_exist`: no local MinIO; `test_stdlib_logger_routes_through_structlog`: order-sensitive, reproduces identically on unmodified `main`).

| Fix | What shipped | Files |
|---|---|---|
| Probe-role admin connection | Every `_probe_role`/`migrated_database` fixture (and its ad hoc `command.upgrade`/`downgrade` calls, where present) now creates/drops its role and runs migrations through `settings.DATABASE_URL_TEST_MIGRATE or database_url` instead of `database_url` alone. A new `tests/conftest.py::migrate_as()` context manager centralizes the `DATABASE_URL_MIGRATE` env-var monkeypatch dance `env.py` requires (it only ever calls `get_settings()`, never reads the Alembic `Config` object) | 19 test files: `test_agent_review_schema.py`, `test_audit_log.py`, `test_contracts.py`, `test_documents.py`, `test_invoices.py`, `test_items.py`, `test_mailboxes.py`, `test_migrations.py`, `test_negotiation_schema.py`, `test_price_observations.py`, `test_purchase_orders.py`, `test_quotes.py`, `test_rfqs.py`, `test_rls_helper.py`, `test_settings.py`, `test_sites.py`, `test_suppliers.py`, `test_tenancy_models.py`, `test_tenant_context.py`, plus `tests/rls/conftest.py` |
| Cross-tenant fixture cleanup | Raw `admin_connection` DELETEs that spanned multiple tenants with no `app.tenant_id` set now run through the privileged admin/migrate connection (which correctly bypasses RLS for blanket cleanup, matching the original intent) instead of the ordinary role, which RLS now correctly filters to zero rows | `test_rls_helper.py`, `test_agent_review_schema.py`, `test_tenant_context.py`, `tests/rls/conftest.py` |
| `test_settings.py::test_cross_tenant_isolation` | `_delete_committed_tenant`'s `Site`/`TenantSettings` deletes now run inside `with_tenant()`: `ALLOW_UNSCOPED` only bypasses the Python-side guard, not RLS itself, so under a real role they previously matched zero rows and left orphans that then broke the `tenant` DELETE with a foreign key violation | `test_settings.py` |
| **Genuine RLS policy bug**: `audit_log`'s `USING` clause | Migration `0195_audit_log_global_visible`. `0194` widened `WITH CHECK` to accept a NULL-`tenant_id` row when no ambient tenant context is open, but left `USING` (the read side) unchanged. SQLAlchemy's ORM issues `INSERT ... RETURNING` to read back server-generated columns like `created_at`, and Postgres evaluates `RETURNING` against `USING`: a NULL-tenant row was never visible under the old `USING` clause, so **a global job's own audit write could never complete under any role that actually enforces RLS** -- masked since `0194` landed because the superuser `apron` unconditionally bypasses RLS. `0195` widens `USING` to match `WITH CHECK`'s NULL branch, so a tenant-scoped read (always a real ambient tenant) still cannot see the row, matching `0194`'s original design intent | new migration `0195_audit_log_global_visible.py` |
| `test_tenancy_models.py` (3 tests) | `test_membership_unique_per_tenant_user`, `test_role_check_constraint`, `test_membership_rls_hides_other_tenant` inserted `Membership` rows via a bare `session.add()`/`commit()`, relying on `ALLOW_UNSCOPED` (Python guard bypass) plus the superuser's RLS bypass. Under a real role, `membership`'s `WITH CHECK` correctly rejects any insert with no ambient tenant context. Now writes go through `with_tenant()`, like every other fixture in the codebase | `test_tenancy_models.py` |
| `test_harness.py` (2 tests) | `CREATE TABLE` needs `CREATE` on schema `public`; `apron_app` has only `USAGE` (matching production's `REVOKE CREATE ON SCHEMA public FROM apron_app`). Switched to `CREATE TEMPORARY TABLE`, which needs no such grant and still proves the same transactional-DDL-rollback behavior the tests exist to demonstrate | `test_harness.py` |
| `test_price_observations.py::test_delete_revoked` | The test's own `REVOKE DELETE ... FROM rls_probe` ran over the ordinary connection, which never made that grant and so couldn't revoke it (a silent Postgres no-op); the test's later DELETE then unexpectedly succeeded. Now revokes through the same admin/migrate role that granted it | `test_price_observations.py` |
| `test_audit_log.py::test_update_raises_and_delete_raises` | Accepts either `"permission denied"` (0191's outright `REVOKE UPDATE, DELETE` on `audit_log` from `apron_app`, which a real non-superuser role hits before the statement ever reaches the immutability trigger) or `"append-only"` (the trigger, for any role that still somehow held the grant) -- both correctly prove immutability, just at different enforcement layers that only diverge once the connecting role stops being exempt from GRANT checks the way a superuser is | `test_audit_log.py` |

**Remaining catalog (16 tests, not fixed this session, both requiring a deliberate decision this worker judged out of scope for a plumbing/test-harness pass):**

1. **`tests/api/test_seed.py` (9 tests: `test_reset_removes_only_seeded_rows`, `test_reset_preserves_tenant_settings`, `test_seed_twice_is_idempotent`, `test_counts_match_dataset`, `test_apex_do_not_cite_and_confidentiality_constraint`, `test_crestline_case_pack_unconfirmed`, `test_catalog_items_have_stable_supplier_sku`, `test_refuses_in_production`, plus a `MissingGreenlet` secondary symptom on two of them once the primary error corrupts session state)** -- all one root cause: `app/seed/harbor_fresh.py`'s `--reset` deletes `PriceObservation` rows (`_reset_seeded`), but `0191_role_grants_privilege` deliberately revokes `DELETE` on `price_observation` from `apron_app` (it is meant to be append-only, matching `audit_log`). `seed_tenant()` accepts a caller-supplied `session` (which is what every failing test passes, via the ordinary `db` fixture) as well as building its own via `get_engine()` (`DATABASE_URL_POOLED`) when none is given -- neither path has a way to reach for a privileged connection today. This never affects a live request path (no API router calls `seed_tenant`; it is a `make seed` / CLI-only tool) and only starts to matter once `DATABASE_URL_POOLED`/`DATABASE_URL_TEST` actually default to `apron_app` (Stage 4, not reached). Fixing it requires a real product decision, not a test tweak: should `--reset` always force a privileged connection for the demo-data wipe regardless of the caller-supplied session (some risk of partial-transaction/deadlock, per Phase 1 Track F's own retrospective about exactly this class of cross-connection cleanup), should it soft-delete/mark seed-owned rows instead of hard-deleting them, or should `apron_app` get a narrow, explicitly-justified `DELETE` back on `price_observation` for this one maintenance path? Left to the next session/human call.
2. ~~**`tests/rls/test_pooled_isolation.py` (4 tests...)**~~ **Resolved 2026-09-14, see the follow-up below.** This suite's entire mechanism (see its own module docstring) depends on the *pooled* connection itself being a superuser: it connects through pgbouncer as `apron`, then issues `SET LOCAL ROLE rls_probe` (a privilege only a superuser has unconditionally, without needing membership in the target role). Fixed exactly as anticipated here: a dedicated, always-superuser `DATABASE_URL_TEST_POOLED` distinct from the ordinary `apron_app` `DATABASE_URL_POOLED`.

**Default role is unchanged.** `DATABASE_URL`/`DATABASE_URL_POOLED`/`DATABASE_URL_TEST`/`DATABASE_URL_TEST_POOLED` still resolve to the superuser `apron` everywhere (local `infra/docker-compose.yml`, CI, `.env.example`) exactly as on unmodified `main`; `DATABASE_URL_MIGRATE`/`DATABASE_URL_TEST_MIGRATE` are net-new, optional, and `None` by default. **Stage 4 was not attempted**, per this roadmap's own instruction that it only happens once the catalog reaches zero.

**Stage 4 done 2026-09-14.** Both remaining catalog items closed since the record above: #368 fixed `test_seed.py`'s `price_observation` DELETE by routing `seed --reset` through the migrate role, and `tests/rls/test_pooled_isolation.py` was already resolved (dedicated always-superuser `DATABASE_URL_TEST_POOLED`, see the Phase 3 follow-up below). With the catalog at zero, `apps/api/.env.example` and `.github/workflows/ci.yml`'s `api` job now default `DATABASE_URL`/`DATABASE_URL_POOLED`/`DATABASE_URL_TEST` to `apron_app`, with `DATABASE_URL_MIGRATE`/`DATABASE_URL_TEST_MIGRATE` given real (no longer optional-and-unset) superuser values so Alembic keeps its DDL privileges. `DATABASE_URL_TEST_POOLED` stays the superuser everywhere, matching the `rls-pooled` job's own unchanged all-superuser design. Verified without Doppler (the real defaults, not an override): 394 api + 4 rls-pooled tests passed, `check_rls.py` 36/36, `make check` clean, and confirmed on real GitHub Actions (`api`, `rls-pooled`, `web`, `lint`, `web-image` all green) rather than just locally. Scoped to `apps/api`; `apps/auth`'s separate `AUTH_DATABASE_URL` was never part of this analysis and was left untouched. Local `infra/docker-compose.yml` and CI already provisioned the `apron_app` role and grants (Stage 1); nothing there needed to change, only the two files pointing `DATABASE_URL*` at it.

**Verify performed by the worker**, against a freshly created local `apron_test` (dropped and recreated between checks), with the default `DATABASE_URL_TEST` (still `apron`) unless stated otherwise:

```
uv run alembic heads                          -> single head, 0195_audit_log_global_visible
uv run alembic upgrade head                   -> clean, all 6 revisions apply in order (0190-0195)
uv run alembic downgrade base && upgrade head -> clean round-trip, no errors
uv run pytest tests/ -q  (default apron)      -> 324 passed, 1 xfailed, 3 failed (same pre-existing/
                                                  unrelated failures as main's own baseline)
uv run pytest tests/ -q  (apron_app + apron_app-pooled, DATABASE_URL_TEST_MIGRATE=apron)
                                               -> 313 passed, 6 skipped, 1 xfailed, 8 failed, 8 errors
                                                  (the 16-test catalog above; started at 167)
uv run mypy && uv run mypy tests              -> clean (mypy tests); the one pre-existing
                                                  scripts/export_openapi.py error is unchanged from
                                                  before this session started
uv run ruff check . && uv run ruff format --check . -> clean
python3 scripts/lint/boundaries.py            -> boundaries: ok
uv run python ../../scripts/check_rls.py      -> 32 tables protected, 1 exempt, unchanged
```

## Phase 3 follow-up (2026-09-14): Doppler `dev`/`dev_personal` fixed, pooled-isolation catalog item resolved

A later session validated epics #130 (Repo, tooling and CI) and #131 (Tenancy, auth and RLS) by actually running their "Done when" gates, not just checking sub-issue state. Found and fixed, with the user's explicit go-ahead as the Doppler project owner:

- **`infra/docker-compose.yml`**: `minio-init` referenced `minio/mc:latest`, a Docker Hub image MinIO has removed (client images are published only to `quay.io/minio/mc` now), so `make dev` failed pull access denied on a fresh clone or fresh volumes. Fixed, merged as #367, closed #130 (all 12 sub-issues were already closed; this was the last gap).
- **Doppler `dev`/`dev_personal`, the stale-role finding above**: `DATABASE_URL`/`DATABASE_URL_POOLED`/`DATABASE_URL_TEST` changed from `app`/`app` to `apron_app`/`apron_app`.
- **Doppler `dev`/`dev_personal`, net-new**: `DATABASE_URL_MIGRATE`/`DATABASE_URL_TEST_MIGRATE` added, pointing at the superuser `apron` (the plumbing Stage 1 built for exactly this), so `doppler run -- make test` no longer needs a privileged `DATABASE_URL_TEST` to run migrations and fixture setup.
- **Doppler `dev`/`dev_personal`, remaining catalog item 2 (`tests/rls/test_pooled_isolation.py`)**: added `DATABASE_URL_TEST_POOLED` pointing at the superuser `apron` through pgbouncer (`postgresql+asyncpg://apron:apron@localhost:6432/apron_test`), distinct from the ordinary `apron_app` `DATABASE_URL_POOLED` -- exactly the "dedicated, always-superuser pooled DSN" this catalog entry called for. That secret alone was sufficient; `tests/rls/conftest.py`'s `pooled_database_url` fixture already preferred `DATABASE_URL_TEST_POOLED` over `DATABASE_URL_POOLED` when set, no code change needed. (A `tests/conftest.py::_settings_values()` code change was tried first on the theory that it also hardcoded the pooled URL wrong; it turned out unnecessary, regressed three `test_worker.py` tests by pointing the app's general pooled engine at the wrong database, and was reverted.)
- **Doppler `dev`/`dev_personal`, separate stale-secret finding of the same shape**: `STORAGE_ACCESS_KEY`/`STORAGE_SECRET_KEY`/`STORAGE_BUCKET` were `minio`/`minio-local-only`/`apron-dev`, not matching what `infra/docker-compose.yml`'s `minio` service and `.env.example` actually provision (`apron`/`apronapron`/`apron`); fixed to match. Caught by `tests/api/test_dev_stack.py::test_minio_buckets_exist` failing `InvalidAccessKeyId` under `doppler run`.

**Verify:**

```
doppler run -- make dev                     -> clean, minio-init exits 0
doppler run -- make migrate                 -> clean, all 6 revisions apply
doppler run -- make check                   -> clean; check_rls.py: 32 tables protected, 1 exempt
doppler run -- make test                    -> 313 passed, 6 skipped, 1 xfailed, 4 failed, 8 errors
                                                (test_settings.py::test_defaults: structurally
                                                incompatible with doppler run, which always injects
                                                real values into a test asserting pydantic's bare
                                                defaults, not a bug; the 9-test test_seed.py item
                                                below, unchanged and still open)
doppler run -- uv run pytest tests/rls -q   -> 4 passed, 1 xfailed (was 4 errors before this fix)
```

Remaining catalog item 1 (`tests/api/test_seed.py`, 9 tests) is unchanged and still needs the human product decision described above. #131 closed on this basis: all 9 sub-issues were already closed, `scripts/check_rls.py` and `tests/rls -q` (the epic's own literal Done-when commands) both now pass; the seed-reset privilege question is tracked here, not as an #131 blocker (`seed_tenant` is a `make seed`/CLI tool, not part of #131's tenancy/auth/RLS scope).

## Phase 4: ops-only actions (not delegatable to a coding worker)

These require real credentials, GitHub admin access, or a cloud console, not just a code change. List them as a checklist for whoever holds those credentials; do not dispatch these as agent tasks.

| Action | Why it needs a human | Source |
|---|---|---|
| Run `scripts/protect_main.sh` against the live repo to actually enable branch protection. The script needs **no code change first**: verification confirmed its `{owner}`/`{repo}` placeholders are valid `gh api` syntax. Settle decision D2 before running, since the script pins required checks | Changes real GitHub repository settings; needs admin token and a deliberate go-ahead, not something to auto-run | #160 |
| Provision the actual staging/production Postgres roles per `init-prod.sh` and point `DATABASE_URL`/`DATABASE_URL_POOLED` at them | Needs real Dokploy/Postgres access; tracked by open #281/#285 | #282 |
| Create the `apron-staging`/`apron-production` R2 buckets, scoped tokens, apply CORS, enable versioning, run one real presigned-PUT browser check and one recovery drill | Needs Cloudflare account access; tracked by open #280/#176 | #283 |
| Capture a real Sentry event from a staging DSN with a screenshot | Needs staging credentials that weren't available at #158's original implementation time | #158 |
| Delete the now-unused Google OAuth client and its Doppler secrets | Security cleanup identified by #222; needs Google Cloud console + Doppler admin access | #222 |
| Run the real Playwright `specs/auth.spec.ts` against a seeded local stack (only skipped originally for lack of a Docker daemon in that session; can likely be delegated to a worker that has Docker, unlike the rest of this phase) | Needs a working local Docker daemon; not blocked on any external credential, just an environment gap | #169 |

## Dispatch summary

```
Phase 0 (decided 2026-09-14, no code)
   D1 nullable audit_log.tenant_id · D2 keep uncapped, no action · D3 leave script path, no action

Phase 1 (parallel: 8 workers, same wave) -- DONE 2026-09-14, see "Phase 1 implementation record"
   A - config boundary + tenant guard          branch fix/audit-track-a-config-guard
   B - CI + pre-commit hygiene                 branch fix/audit-track-b-ci-hygiene
   C - web 403 handling                        branch fix/audit-track-c-web-403
   D - quote line-type strictness               branch fix/audit-track-d-quote-line-type
   E - default-site assignment                 branch fix/audit-track-e-default-site
   F - test rigor batch                        branch fix/audit-track-f-test-rigor
   G - docs and stale text                     branch fix/audit-track-g-docs
   H - auth router domain (revived #284 branch) branch fix/audit-track-h-auth-router-domain
   All 8 verified by the coordinator against a real Postgres; none pushed or opened as a PR yet.

Phase 2 (sequential: 1 worker)
   migration 1 -> 2 -> 3 -> 4 -> 5 (audit_log.tenant_id nullable, per D1)
   + seed reset/sku fix, document audit wiring, job audit wiring (same worker)

Phase 3 (sequential: 1 dedicated effort, after Phase 1 + 2 merge) -- Stages 1-3 DONE 2026-09-14,
   Stage 4 intentionally not attempted, see "Phase 3 implementation record"
   Stage 1: apron_app real role (local init.sql + CI) + DATABASE_URL_MIGRATE/DATABASE_URL_TEST_MIGRATE
   Stage 2: catalog, 167 -> 16 failures across three re-runs as Stage 3 fixes landed
   Stage 3: 19 test files fixed (probe-role admin connections, cross-tenant cleanup, one genuine
            audit_log RLS policy bug fixed via migration 0195) + 2 catalogued items left
            (seed --reset vs. price_observation DELETE revoke; tests/rls's superuser-pooled SET ROLE
            mechanism) needing a product/design decision, not a coding worker
   Stage 4: DONE 2026-09-14 -- both catalog items closed (#368, pooled-isolation), default role
            flipped to apron_app in apps/api/.env.example and CI's api job, verified on real CI

Phase 4 (human, any time, no code dependency on the above)
   branch protection · prod DB roles · R2 buckets · Sentry staging proof · Google OAuth cleanup · live Playwright auth run
```

Total: 8 parallel-safe fixes, 1 chained migration cluster covering 9 findings, 1 dedicated high-blast-radius effort covering the single biggest systemic gap, and 6 ops actions that were never going to be a coding task in the first place.
