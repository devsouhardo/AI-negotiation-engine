# Fix roadmap: closed-issue audit findings

`kind: doc` · `domain: [issue-audit]` · produced by `loops/issue-audit`

This is the action plan for `docs/audits/closed-issue-audit-2026-09.md` (39 issues with at least one real finding). It groups every finding into concrete fix items, then answers the two questions that matter for dispatching work: **which fixes can run at the same time on separate workers with zero file overlap**, and **which fixes must be done one after another because they touch the same file, the same Alembic migration chain, or depend on a decision that has to be made first**.

Nothing in this doc has been implemented yet. It is a plan to hand to workers, not a record of work done.

Updated 2026-09-14 after a verification pass over the audit (see that doc's "Verification pass" section). Three corrections landed here: Track A no longer tells anyone to move `ALLOW_UNSCOPED` into `config.py` (it is a deliberate guard toggle, not configuration); Phase 4's branch-protection item no longer asks for a `{owner}/{repo}` fix that was never needed; and a new **Track H** was added for the hardcoded auth-router host, a live defect the original audit misdiagnosed as a revert and therefore never turned into a fix item.

Updated again 2026-09-14: all three Phase 0 decisions are resolved (D1 nullable `audit_log.tenant_id`, chosen by the user; D2 and D3 both "no action," by default). Phase 2's migration cluster is no longer conditional on anything.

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

## Phase 2: the migration cluster (one sequential worker, not parallel)

Seven separate findings each want a new Alembic migration. Because the chain is linear, bundling them into **one worker doing one PR with a short sequence of migrations** (or a single combined migration where the changes are related) is far cheaper than seven workers fighting over the same head. Do this as a single, focused session.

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

## Phase 3: the systemic RLS role gap (its own dedicated effort, sequenced last)

`signals/rls-role-bypasses-rls.md` and cross-cutting finding 1 in the audit doc cover this. It is deliberately not folded into Phase 1 or 2:

- **Blast radius**: swapping the dev/CI connecting role from the `apron` superuser to a real `NOSUPERUSER NOBYPASSRLS` role changes `infra/docker-compose.yml` and `.github/workflows/ci.yml`, and will likely surface currently-hidden RLS gaps in tests that have only ever passed because no second tenant's rows were ever present at query time. That is a full-suite-impacting change, not a scoped one.
- **Sequencing**: do this *after* Phases 1 and 2 land, not before or during. Doing it first would force every other in-flight fix to rebase across a period where the test suite is actively being re-verified table by table; doing it last means Phases 1 and 2 merge against a known-stable baseline, and Phase 3 only has to re-verify against the final state once.
- **Recommended shape**: one dedicated worker (or a human engineering session), not parallelized internally either, run as: (1) add the real non-superuser role to compose and CI, (2) run the full suite and catalog every test that turns red, (3) for each, add the dedicated probe-role pattern already established by #161/#163/#166/#178 etc. rather than loosening the role back to bypass. This is realistically a multi-day effort, not a single PR.
- **Production side is separate and is not a coding task at all**: #282's `apron_migrate`/`apron_app` roles exist in migration form but were never applied to the actual staging/production databases (the existing volumes predate `init-prod.sh`). That requires an operator with real Dokploy/Postgres access, tracked by open #281/#285, and is out of scope for any coding worker.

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

Phase 1 (parallel: 8 workers, same wave)
   A - config boundary + tenant guard
   B - CI + pre-commit hygiene
   C - web 403 handling
   D - quote line-type strictness
   E - default-site assignment
   F - test rigor batch
   G - docs and stale text
   H - auth router domain (revive unmerged #284 branch)
   (all land independently, any order, no shared files)

Phase 2 (sequential: 1 worker)
   migration 1 -> 2 -> 3 -> 4 -> 5 (audit_log.tenant_id nullable, per D1)
   + seed reset/sku fix, document audit wiring, job audit wiring (same worker)

Phase 3 (sequential: 1 dedicated effort, after Phase 1 + 2 merge)
   real non-superuser dev/CI role → full-suite re-verification → per-table probe tests

Phase 4 (human, any time, no code dependency on the above)
   branch protection · prod DB roles · R2 buckets · Sentry staging proof · Google OAuth cleanup · live Playwright auth run
```

Total: 8 parallel-safe fixes, 1 chained migration cluster covering 9 findings, 1 dedicated high-blast-radius effort covering the single biggest systemic gap, and 6 ops actions that were never going to be a coding task in the first place.
