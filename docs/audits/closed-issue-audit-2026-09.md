# Closed-issue implementation audit: September 2026

`kind: doc` · `domain: [issue-audit]` · produced by `loops/issue-audit`

Scope: the 46 GitHub issues closed with reason `COMPLETED` between 2026-09-09 and 2026-09-14 (of 175 total closed issues; the other 129 were closed `NOT_PLANNED` and are out of scope for this audit). For each, this doc compares what the issue's spec (`plan/issues/<id>.md`) asked for against what actually merged, what the current state of `main` is (later commits can regress or silently undo earlier work), and whether the issue's own "done" claims were ever really exercised by a real test or CI run.

Method: seven codex workers, dispatched in parallel via Orca orchestration (one per epic, split further where an epic had many issues), each independently audited its batch against the issue spec, the merging PR's diff and recorded CI status (`gh pr view --json statusCheckRollup`), current `main`, `git log`/`git blame` history, and this repo's own `LOG.md` and `signals/`. No code was changed; this is a read-only investigation. Full per-worker output: `loops/issue-audit/findings/*.md` (that raw output still includes the fully-delivered issues, in case anyone needs to re-check them later).

**Note:** the 7 issues that came back fully clean (**#149, #151, #152, #178, #179, #181, #187**) are omitted below, table and detail both, since they need no attention. Everything documented past this point is something with at least one real finding. See `docs/audits/closed-issue-audit-fix-roadmap-2026-09.md` for how to actually fix what's listed here, including which fixes are safe to parallelize and which must be chained.

## Verification pass (2026-09-14)

The worker output above was independently re-checked against the live repo and GitHub rather than taken on trust. Every commit SHA cited in this doc was tested for existence and for ancestry of `HEAD`; every cross-cutting finding was reproduced from source; and the load-bearing per-issue claims (false-positive tests, missing defaults, missing FKs, audit gaps, regex scope, constraint names) were read directly out of the files.

**Result: the audit is substantially accurate, with 3 errors and 1 citation-hygiene issue found and corrected in place.**

| # | What was wrong | Correction | Impact |
|---|---|---|---|
| 1 | #308 / cross-cutting 3 claimed the auth router's `${WEB_DOMAIN}` fix was merged (`f58a43f`, "PR #284") and then reverted by #353 | `f58a43f` is not on `main`; it is on the unmerged branch for open **issue** #284. `git log -S 'apron-auth.rule'` returns only `5a4ca73`, this issue's own PR. Nothing was reverted: it is an original defect never fixed | #308 reclassified **Regressed to Partially delivered**; tally now 27/3/4/5. The live defect is real, only its cause was wrong |
| 2 | #160 / cross-cutting 2 claimed `scripts/protect_main.sh` is broken for using literal `{owner}/{repo}` | Those are documented `gh api` placeholders. `gh api "repos/{owner}/{repo}"` returns `ledgercross-team/APRON`. The script is correct | Removes a phantom code fix; #160's real gap (never run) is unchanged |
| 3 | #150 listed `ALLOW_UNSCOPED` usage in `guard.py`, the site migration and the seed as config-boundary violations alongside `LOG_FORMAT` | Those deliberately write and restore an env toggle to bypass the tenant guard during data migration. That is a mechanism, not configuration; `config.py` is the wrong remedy | Narrows the fix to `LOG_FORMAT` only; avoids a wrong refactor |
| 4 | #282 cites `2c8b49a` as if it were a `main` commit | It is a pre-squash branch SHA. The content did reach `main` via #353's squash merge (`git diff 2c8b49a HEAD -- infra/postgres/init-prod.sh` is empty) | None substantive; citation only |

Everything else held up. Specifically re-confirmed from source: the `apron` superuser role in both `infra/docker-compose.yml` and CI with a genuine `NOSUPERUSER NOBYPASSRLS` probe role (cross-cutting 1); branch protection 404 with `allow_merge_commit`/`allow_rebase_merge` both true (2); the blanket `GRANT ... DELETE ... TO apron_app` against #180's revoke of only the legacy `app` role (4); all three commit trailers (5); four live `TODO(#168)` markers with `auth.denied` appearing nowhere but in those comments (6); `name="sign"` and `name="dates"` (7); no `migrate` service and no R2 IaC (8). Also confirmed: #171's cross-tenant test really is a false positive (it writes through the uncommitted `db` fixture and probes from a separate connection, so transaction isolation, not RLS, guarantees the empty result); #180's `test_delete_revoked` really does `REVOKE ... FROM rls_probe` itself immediately before asserting; #186's RLS test really is `pg_class`/`pg_policies` metadata only with no probe usage; `set_status_and_audit` really has zero callers; and #189's idempotency test really covers only 6 models. All seven referenced follow-up issues (#342, #280, #281, #285, #193, #192, #176) are genuinely open with the titles cited.

## Result at a glance

| Status | Count | Meaning |
|---|---|---|
| Partially delivered | 27 | Shipped, but with at least one missed-scope, deferred, backlogged, or unverified gap |
| Regressed | 3 | Something this issue delivered was later undone, weakened, or contradicted by a later commit |
| Unverified | 4 | The issue's own "done" bar (a specific test, a specific CI check, a live proof) was never actually exercised, independent of code quality |
| Superseded/dropped | 5 | Closed as completed but the underlying work was intentionally replaced or canceled by a later product decision (Nylas over direct Gmail/Entra) |

39 of the original 46 audited issues appear below (7 fully-delivered issues were dropped as needing no action). Every remaining issue has at least one gap between what was claimed and what is actually true on `main` today.

## Cross-cutting findings (read this first)

These recur across many individual issues below; each issue section cites this doc rather than re-deriving it, per the instructions the audit workers were given.

**1. RLS is unproven for ordinary application traffic, repo-wide.** The Postgres role the API connects as in dev and CI (`apron`) is a database superuser with `BYPASSRLS` (`signals/rls-role-bypasses-rls.md`, first surfaced during #189). Postgres superusers unconditionally bypass row-level security. Every issue whose "done" bar is an ordinary endpoint test showing tenant isolation (as opposed to a dedicated `NOSUPERUSER NOBYPASSRLS` probe role from `tests/rls/probe.py`) has not actually proven RLS: it has only proven the query didn't error. Some issues built and used the real probe-role mechanism correctly (#161, #163, #164, #166, #178, #179, #181, #182, #183, #184, #185, #187, #188, #221/#222's replacement); others' RLS claims ride the superuser connection and are unverified (#162, #171's cross-tenant test additionally has a second, independent bug, see #171 below, #186, #198, #199). **#282** (production Postgres roles) shipped the `apron_migrate`/`apron_app` role split in code and migration form, but the actual staging/production databases still run on the pre-existing superuser bootstrap, so this gap is not just a dev/CI convenience: it is live in the deployed environment today.

**2. Branch protection on `main` was never applied.** #160 shipped the CODEOWNERS file, PR template, and title-check workflow, but explicitly skipped running `scripts/protect_main.sh` against the live repository ("intentionally skipped"). `gh api repos/ledgercross-team/APRON/branches/main/protection` returns 404 today: no required checks, no code-owner review requirement, and `allow_merge_commit`/`allow_rebase_merge` are both still `true` contrary to the spec's squash-only requirement. No follow-up issue tracks applying it.

Correction from verification: the original audit additionally claimed the script is broken because it "still uses literal `{owner}/{repo}` placeholders". **That is wrong.** `{owner}`, `{repo}` and `{branch}` are documented `gh api` placeholders that it substitutes from the current repository; running `gh api "repos/{owner}/{repo}"` here returns `ledgercross-team/APRON`. The script is correct as written. The only thing wrong with #160's protection work is that nobody ever ran it.

**3. A production compose defect is live (corrected during verification).** `infra/dokploy/web.compose.yml:58` pins the auth router to the literal `Host(\`apron.tuiber.com\`)` while the web router beside it at line 24 correctly uses `Host(\`${WEB_DOMAIN}\`)`. The shared compose file therefore serves no `/api/auth` on a staging domain and claims the production host in Traefik.

The original audit reported this as a regression, claiming commit `f58a43f` fixed it and that #353 later reverted it. **That is wrong and was corrected on re-verification.** `f58a43f` was never merged: it exists only on the unmerged branch `origin/farhan-9820/284-dokploy-web-service`. `git log -S 'apron-auth.rule'` returns exactly one commit, `5a4ca73` (#308's own PR #309), so the hardcoded host has been there continuously since #308 shipped and nothing ever reverted anything. The original report also cited "PR #284"; 284 is an **open issue**, not a PR. So this is an original, never-fixed defect in #308, and the fix is written but sitting unmerged on the branch for still-open **#284**. Getting that branch reviewed and merged is the whole fix.

**4. An append-only guarantee has a live privilege regression.** #180's price-observation migration conditionally revokes `DELETE` from a legacy role named `app`. #353's later role migration (`0189_roles_and_grants`) grants `DELETE` on every public table, including `price_observation`, to the actual runtime role `apron_app`. The intended immutable-fact guarantee (rule 6 in `CLAUDE.md`: a false saving is worse than a missed one) is currently not enforced at the database level for the role the application actually uses, and the issue's own test proves the revoke by manually re-running it rather than by proving the migration's grant.

**5. Repository commit-hygiene rule is violated by several of the earliest, highest-trust merges.** CLAUDE.md's own workflow rule ("no attribution lines, no model names") is violated by the merge commits of #155 (`Co-authored-by` trailer), #156 (`Co-Authored-By` + `Claude-Session` trailers), and #157 (`Claude-Session` trailer). These are cosmetic but are exactly the kind of rule this audit was asked to check for silent non-compliance.

**6. An orphaned deferral: `auth.denied` audit logging.** #167 explicitly deferred writing `auth.denied` audit rows on every permission/role denial to #168. #168 shipped only the generic `audit()` helper and never wired the denial call sites; both issues are now closed, `TODO(#168)` comments remain live in `apps/api/app/auth/deps.py` and `principal.py`, and no third issue owns finishing this. Permission denials in production are not being audited today, contrary to CLAUDE.md rule 10. Fixed by #590.

**7. Constraint-naming drift from spec.** #182 and #184 both shipped the correct runtime behavior but named their database check constraints `sign` and `dates` instead of the spec's explicit `ck_invoice_line_sign` and `ck_contract_dates`. Low risk alone, but a pattern worth naming since it means anything that keys off constraint names (introspection tooling, future migrations) will not find what the spec promised.

**8. Two "infrastructure done" issues shipped policy/code but no actual cloud resources.** #283 (Cloudflare R2 buckets) and, more narrowly, #282 (production Postgres roles) merged runbooks, CORS JSON, migrations and bootstrap scripts (real and correct as artifacts), but the PRs explicitly flagged that the human provisioning steps (creating the actual buckets/tokens, running the bootstrap against the real staging/production databases) were left pending, and no run of the described browser-upload or seeded-role checks exists. The issues are closed as completed; the infrastructure they describe is not yet live.

**9. The Google-to-Nylas mailbox pivot (#175, #221, #222, #305) is a clean, well-documented product decision, not a silent regression:** each was correctly superseded and the replacement code (`#341`) uses the real probe-role RLS test. The one loose end: #222 identifies that the now-unused Google OAuth client and its Doppler secrets should be deleted as a security cleanup, and no issue tracks that. The actual live Nylas account/connector setup remains open in **#342**.

## Full status table

| Issue | Title | Status |
|---|---|---|
| [#150](https://github.com/ledgercross-team/APRON/issues/150) | feat(api): FastAPI app factory, settings and /healthz /readyz | Regressed |
| [#153](https://github.com/ledgercross-team/APRON/issues/153) | test(api): pytest harness with transactional DB fixtures, factories and auth header helper | Partially delivered |
| [#154](https://github.com/ledgercross-team/APRON/issues/154) | chore(infra): ruff, mypy strict, pre-commit and make check | Partially delivered |
| [#155](https://github.com/ledgercross-team/APRON/issues/155) | chore(web): Vite React TypeScript Tailwind scaffold with TanStack Router and Query | Partially delivered |
| [#156](https://github.com/ledgercross-team/APRON/issues/156) | chore(web): OpenAPI to TypeScript type generation and typed fetch client | Partially delivered |
| [#157](https://github.com/ledgercross-team/APRON/issues/157) | chore(infra): GitHub Actions CI for api (ruff, mypy, pytest with services) and web (tsc, eslint, vitest) | Partially delivered |
| [#158](https://github.com/ledgercross-team/APRON/issues/158) | feat(api): structured logging with request id, tenant id and Sentry integration | Partially delivered |
| [#159](https://github.com/ledgercross-team/APRON/issues/159) | feat(api): RFC 9457 problem-details error envelope and exception handlers | Partially delivered |
| [#160](https://github.com/ledgercross-team/APRON/issues/160) | chore(infra): PR template, CODEOWNERS, branch protection and conventional commit check | Regressed |
| [#161](https://github.com/ledgercross-team/APRON/issues/161) | feat(api): tenant, user and membership models with first RLS migration | Partially delivered |
| [#162](https://github.com/ledgercross-team/APRON/issues/162) | feat(api): JWT verification dependency against the auth service JWKS resolving current user, tenant and role | Unverified |
| [#163](https://github.com/ledgercross-team/APRON/issues/163) | feat(api): with_tenant() explicit transaction setting app.tenant_id for RLS | Partially delivered |
| [#164](https://github.com/ledgercross-team/APRON/issues/164) | feat(api): RLS policy helper for Alembic migrations | Partially delivered |
| [#165](https://github.com/ledgercross-team/APRON/issues/165) | chore(infra): CI check that every tenant_id table has an RLS policy | Partially delivered |
| [#166](https://github.com/ledgercross-team/APRON/issues/166) | test(security): RLS isolation tests through pgbouncer transaction pooling | Partially delivered |
| [#167](https://github.com/ledgercross-team/APRON/issues/167) | feat(api): role-based permission dependency (admin, buyer) with problem-details 403 | Partially delivered |
| [#168](https://github.com/ledgercross-team/APRON/issues/168) | feat(api): audit_log model and write helper for every mutation and agent event | Partially delivered |
| [#169](https://github.com/ledgercross-team/APRON/issues/169) | feat(web): Better Auth client, sign-in and sign-up screens, organization switcher, protected routes and auth header on API calls | Partially delivered |
| [#170](https://github.com/ledgercross-team/APRON/issues/170) | docs: customer intake checklist and tenant onboarding form | Partially delivered |
| [#171](https://github.com/ledgercross-team/APRON/issues/171) | feat(api): tenant_settings model and API for week-1 decisions | Unverified |
| [#173](https://github.com/ledgercross-team/APRON/issues/173) | docs: NDA, DPA templates, subprocessor register and security package skeleton | Unverified |
| [#174](https://github.com/ledgercross-team/APRON/issues/174) | ops: start Google OAuth app verification for Gmail scopes (non-blocking) | Superseded/dropped |
| [#175](https://github.com/ledgercross-team/APRON/issues/175) | ops: Microsoft Entra app registration (dropped 2026-09-10) | Superseded/dropped |
| [#180](https://github.com/ledgercross-team/APRON/issues/180) | feat(api): price_observation append-only model and API | Regressed |
| [#182](https://github.com/ledgercross-team/APRON/issues/182) | feat(api): invoice and invoice_line models and API | Partially delivered |
| [#183](https://github.com/ledgercross-team/APRON/issues/183) | feat(api): rfq, rfq_line, supplier_quote and quote_line models and API | Partially delivered |
| [#184](https://github.com/ledgercross-team/APRON/issues/184) | feat(api): contract and contract_constraint models and API | Partially delivered |
| [#185](https://github.com/ledgercross-team/APRON/issues/185) | feat(api): document and document_chunk models with pgvector | Partially delivered |
| [#186](https://github.com/ledgercross-team/APRON/issues/186) | feat(api): negotiation, negotiation_message, approval and savings_event schema | Unverified |
| [#188](https://github.com/ledgercross-team/APRON/issues/188) | feat(api): site (legal entity) model, optional site_id on lines, compare-within-site default | Partially delivered |
| [#189](https://github.com/ledgercross-team/APRON/issues/189) | feat(api): Harbor Fresh Foods seed dataset and make seed | Partially delivered |
| [#198](https://github.com/ledgercross-team/APRON/issues/198) | feat(api): job table with enqueue, SKIP LOCKED dequeue, retries and idempotency keys | Partially delivered |
| [#199](https://github.com/ledgercross-team/APRON/issues/199) | feat(api): worker process entrypoint with handler registry, tenant context and graceful shutdown | Partially delivered |
| [#221](https://github.com/ledgercross-team/APRON/issues/221) | feat(integrations): Microsoft Graph client (superseded by Nylas 2026-09-10) | Superseded/dropped |
| [#222](https://github.com/ledgercross-team/APRON/issues/222) | feat(integrations): Gmail OAuth scaffold (superseded by Nylas 2026-09-10) | Superseded/dropped |
| [#282](https://github.com/ledgercross-team/APRON/issues/282) | chore(infra): production Postgres service on Dokploy with app and migrate roles, URLs and migration step | Partially delivered |
| [#283](https://github.com/ledgercross-team/APRON/issues/283) | chore(infra): Cloudflare R2 buckets and CORS for presigned browser PUT | Partially delivered |
| [#305](https://github.com/ledgercross-team/APRON/issues/305) | ops: Gmail OAuth console steps (superseded by Nylas 2026-09-10) | Superseded/dropped |
| [#308](https://github.com/ledgercross-team/APRON/issues/308) | feat(auth): Better Auth service with organization and JWT plugins on Postgres, seed script, image and compose | Partially delivered |

## Per-issue detail, by epic

## E01: Repo, tooling and CI

## #150: feat(api): FastAPI app factory, settings and /healthz /readyz
**Epic:** E01 - Repo, tooling and CI
**Spec:** plan/issues/002.md
**PR:** #297 (merged 2026-09-09)
**Status:** Regressed

**Spec asked for:** A cached Pydantic settings object declaring the environment contract with readable fail-fast validation, a single FastAPI app factory, hidden `/healthz` and DB-backed `/readyz` probes, and eight settings/health tests. The implementation was also required to keep all environment reads inside `config.py`.
**Shipped:** PR #297 added `Settings`, `get_settings`, `create_app`, the probe router/schemas, `.env.example`, and the named tests; its PR body recorded eight tests, missing-setting startup output, a 200 health probe, and clean Ruff/mypy. The current app factory and shared-engine readiness probe remain present, and the later Clerk-to-Better-Auth rename was propagated into current settings. The original environment-read boundary no longer holds on current `main`.

**Findings:**
- Missed scope: none found
- Deferred: none found
- Regression: the genuine case is #158's `apps/api/app/logging.py:84`, which reads `LOG_FORMAT` via `os.getenv` while current `Settings` declares no `LOG_FORMAT` field (`apps/api/app/config.py`), so that setting bypasses the configuration object entirely. **Partial correction from verification:** the original audit also listed `ALLOW_UNSCOPED` in `db/guard.py:86`, `20260913_0188_site.py:30-31,82-84` and `seed/harbor_fresh.py:796-817` as the same violation. Those are a different thing: the migration and seed *write* `os.environ["ALLOW_UNSCOPED"]` and restore the prior value in a `finally`, deliberately toggling the tenant guard for a data migration, and `guard.py` reads that toggle. That is a guard-bypass mechanism, not application configuration, so "move it into `config.py`" is the wrong remedy for it. If it is worth changing at all, the fix is to give the guard a proper context-manager API instead of an environment-variable toggle. Only `LOG_FORMAT` belongs in `Settings`.
- Backlogged: no follow-up issue was found to restore the all-environment-reads-through-`config.py` invariant
- Unverified: none found

**Evidence:** [PR #297](https://github.com/ledgercross-team/APRON/pull/297), merge commit `3644666`; `apps/api/app/main.py:35-60`, `apps/api/app/routers/health.py:19-31`; `LOG.md:43-45`; `git log -- apps/api/app/config.py apps/api/app/routers/health.py` shows later auth and engine changes; final PR status had `lint` SUCCESS and `doppler-wiring` SKIPPED, with no API/web jobs yet.

## #153: test(api): pytest harness with transactional DB fixtures, factories and auth header helper
**Epic:** E01 - Repo, tooling and CI
**Spec:** plan/issues/005.md
**PR:** #314 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** Shared settings/engine/app/client/JWKS fixtures, a per-test outer transaction with savepoints and rollback, flush-only SQLAlchemy factories, stable tenant IDs, an EdDSA test JWT helper, and a `make test` API invocation. The six harness tests and the complete API test target had to pass without leaked rows.
**Shipped:** PR #314 added the migration lifecycle, NullPool test engine, savepoint fixture, MockTransport JWKS, Ed25519 signing helper, `TenantIds`, `BaseFactory`, and the API pytest target. Its focused harness command and repeat run passed, and the post-run schema check showed no leaked rows. However, the PR's own `make test` output reported 39 passed plus failures in `tests/unit/test_layout.py` and `tests/unit/test_logging.py`.

**Findings:**
- Missed scope: the issue's full-suite acceptance was not met at merge: the PR body explicitly records two `make test` failures, including the still-unresolved order-sensitive `test_logging.py` failure
- Deferred: the layout failure was called pre-existing and was only repaired later when #157 changed the Makefile back to a bare `check:` recipe; no explicit repair was recorded for the logging failure
- Regression: #154's `Makefile` target shape caused the `test_layout.py` failure observed by this PR; later #157 (`0ec4d00`) restored a bare `check:` target, but no later commit touches `tests/unit/test_logging.py`
- Backlogged: no tracking issue was found for the remaining full-suite logging failure
- Unverified: only the focused six harness tests were green; the PR's own full `make test` output was not green, and its GitHub rollup had only `lint` SUCCESS plus `doppler-wiring` SKIPPED

**Evidence:** [PR #314](https://github.com/ledgercross-team/APRON/pull/314), merge commit `3045718`; `apps/api/tests/conftest.py:83-123,152-226`, `apps/api/tests/api/test_harness.py:10-80`; PR #314 Verify section records `39 passed` with the two failures; `LOG.md:75-77,87-89`; `git log -- apps/api/tests/unit/test_logging.py` has no fix after #158.

## #154: chore(infra): ruff, mypy strict, pre-commit and make check
**Epic:** E01 - Repo, tooling and CI
**Spec:** plan/issues/006.md
**PR:** #301 (merged 2026-09-09)
**Status:** Partially delivered

**Spec asked for:** Strict Ruff/mypy configuration, pre-commit hooks, fast `make check`/`check-api`/`check-web`/`fmt` targets, a no-em-dash staged-file hook, and four configuration tests. The hook had to scan staged Markdown, Python, TypeScript, and TSX files.
**Shipped:** PR #301 added the required Ruff families, strict mypy settings and overrides, pre-commit hooks, Makefile checks/formatting, README install guidance, and four lint-config tests. Its PR body recorded green `make check`, all four tests, and `pre-commit run --all-files`. The current Makefile later gained RLS and boundary checks, while the original lint policy remains active.

**Findings:**
- Missed scope: `.pre-commit-config.yaml:19-26` limits the no-em-dash hook to `docs/[^/]+\.md` and `apps/...`, so it does not scan root Markdown such as `README.md`/`CLAUDE.md` or nested Markdown such as `docs/runbooks/*.md`, despite the spec requiring staged `.md` files generally
- Deferred: none found
- Regression: the PR's `check: check-api check-web` change temporarily broke #149's exact bare-target layout test; #157 later repaired the target shape, but the issue's own Verify did not run the full test suite
- Backlogged: no issue was found for broadening the Markdown hook's file coverage
- Unverified: the reported pre-commit all-files run could not prove coverage for files excluded by its own regex; the PR status had only `lint` SUCCESS and `doppler-wiring` SKIPPED

**Evidence:** [PR #301](https://github.com/ledgercross-team/APRON/pull/301), merge commit `321e2bb`; `.pre-commit-config.yaml:19-26`; `apps/api/tests/unit/test_lint_config.py:45-75`; `apps/api/tests/unit/test_layout.py:45-49`; #157 fix `0ec4d00`; `LOG.md:79-85,87-91`.

## #155: chore(web): Vite React TypeScript Tailwind scaffold with TanStack Router and Query
**Epic:** E01 - Repo, tooling and CI
**Spec:** plan/issues/007.md
**PR:** #302 (merged 2026-09-09)
**Status:** Partially delivered

**Spec asked for:** A strict Vite/React 19/Tailwind v4 web scaffold with TanStack Router/Query, dark true-black theme tokens, Vitest/Testing Library, ESLint em-dash enforcement, Playwright config/smoke test, and the APRON root route. The named unit and smoke tests had to pass.
**Shipped:** PR #302 added the Vite config, strict TS settings, Tailwind tokens, router/query setup, root route, tests, Playwright config, and smoke flow. The PR body and `LOG.md` record independent local verification of install, check, three Vitest tests, build, smoke e2e, and the em-dash rejection. Current later auth-shell changes preserve the black theme and APRON root heading.

**Findings:**
- Missed scope: the merged commit contains a prohibited `Co-authored-by` attribution trailer, contrary to the repository's no-attribution-lines rule
- Deferred: none found
- Regression: none found
- Backlogged: none found
- Unverified: none found

**Evidence:** [PR #302](https://github.com/ledgercross-team/APRON/pull/302), merge commit `edfd855`; `git show -s --format='%B' edfd855` contains `Co-authored-by: Nasif Safwan <nasifsafwan@Nasifs-Mac-mini.local>`; `apps/web/src/styles.css:1-25`, `apps/web/src/routes/index.tsx:1-9`, `e2e/flows/smoke.spec.ts:1-7`; `LOG.md:47-49,85`.

## #156: chore(web): OpenAPI to TypeScript type generation and typed fetch client
**Epic:** E01 - Repo, tooling and CI
**Spec:** plan/issues/008.md
**PR:** #317 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** Deterministic API OpenAPI export, committed generated TypeScript types with stale-checking, a typed `openapi-fetch` wrapper, auth/request-id middleware, typed RFC 9457/network errors, a `/version` route, and nine named tests. The generated types had to remain the web source of truth.
**Shipped:** PR #317 added the export script, `/version`, generation/check script, generated `types.ts`, typed client, and seven client plus two API tests. Its PR body and `LOG.md` record real generation, stale checking, API tests, web tests, and green `ci / api`, `ci / web`, and lint checks after rebasing over #162. The current generated types continue to be updated by later route work.

**Findings:**
- Missed scope: the merge commit includes prohibited `Co-Authored-By` and `Claude-Session` attribution/model-name trailers, violating the repository rule that commits and PRs contain no attribution lines or model names
- Deferred: none found
- Regression: none found
- Backlogged: none found
- Unverified: none found

**Evidence:** [PR #317](https://github.com/ledgercross-team/APRON/pull/317), merge commit `8c94b99`; `git show -s --format='%B' 8c94b99` contains `Co-Authored-By: Claude Sonnet 5`, `Claude-Session`, and co-author trailers; `apps/web/scripts/gen-api-types.sh:1-47`, `apps/web/src/api/client.ts:1-167`, `apps/api/scripts/export_openapi.py:1-38`; `LOG.md:79-81,93-94`; PR rollup had API/web/lint SUCCESS and `doppler-wiring` SKIPPED.

## #157: chore(infra): GitHub Actions CI for api (ruff, mypy, pytest with services) and web (tsc, eslint, vitest)
**Epic:** E01 - Repo, tooling and CI
**Spec:** plan/issues/009.md
**PR:** #316 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** Pull-request and main CI with API/web jobs, PostgreSQL/pgvector, transaction-mode pgbouncer, MinIO, uv/pnpm caches, migrations, Makefile check/test targets, warning-as-error pytest reporting, and documented required checks. The API job specifically had to run the boundary `make lint` step.
**Shipped:** PR #316 added reusable setup actions, API/web jobs and services, migration/test/report steps, concurrency/timeouts, split Makefile targets, CI config tests, and `docs/ci.md`. Its recorded GitHub run had `api`, `web`, and `lint` SUCCESS with `doppler-wiring` SKIPPED, and the PR body reported 62 API tests plus web tests. Current workflow keeps the service topology and real API/web jobs.

**Findings:**
- Missed scope: `.github/workflows/ci.yml` has no `make lint` step inside `jobs.api` (`:132-143` runs `make check-api`, Alembic, and `make test-api` only); the only top-level `lint` job is separate, so the API job does not satisfy the spec's required dedicated boundary-lint step
- Deferred: none found
- Regression: the merge commit contains a `Claude-Session` model-name trailer, violating the no-model-names/no-attribution-lines repository rule
- Backlogged: no issue was found to add the required API-job-local boundary lint step or clean the prohibited trailer
- Unverified: none found for the API/web CI runs themselves; the missing step is a scope gap rather than a skipped check

**Evidence:** [PR #316](https://github.com/ledgercross-team/APRON/pull/316), merge commit `0ec4d00`; `.github/workflows/ci.yml:22-23,132-143`; `docs/ci.md:1-33`; `git show -s --format='%B' 0ec4d00` contains `Claude-Session: https://claude.ai/...`; PR #316 status rollup had `api`, `web`, `lint` SUCCESS and `doppler-wiring` SKIPPED; `LOG.md:79-81,90-92`.

## #158: feat(api): structured logging with request id, tenant id and Sentry integration
**Epic:** E01 - Repo, tooling and CI
**Spec:** plan/issues/010.md
**PR:** #303 (merged 2026-09-09)
**Status:** Partially delivered

**Spec asked for:** Structlog JSON/console configuration, stdlib routing, request/tenant/user/job contextvars, pure-ASGI request-id middleware, query-free access logs, and guarded Sentry initialization/scrubbing. The ten logging/request-id tests and a real staging-DSN Sentry event with screenshot were part of the done-when bar.
**Shipped:** PR #303 added all named modules, middleware wiring, context helpers, request-id validation/echoing, probe suppression, Sentry integrations and ten tests. Its PR body records the ten tests and local logging check, but explicitly says the staging-DSN event and screenshot were skipped because credentials were unavailable. The current implementation also directly reads `LOG_FORMAT` from the process environment instead of the settings object.

**Findings:**
- Missed scope: `apps/api/app/logging.py:84` uses `os.getenv("LOG_FORMAT")`; `LOG_FORMAT` is not declared in `apps/api/app/config.py`, violating the project rule that application environment reads live only in `config.py`
- Deferred: the required staging-DSN Sentry test event and screenshot were explicitly deferred due to unavailable credentials
- Regression: none found
- Backlogged: no tracking issue was found for the staging Sentry proof or the `LOG_FORMAT` settings-field cleanup
- Unverified: the done-when Sentry event/tag claim was never proven; PR status had only `lint` SUCCESS and `doppler-wiring` SKIPPED, and the PR body explicitly records the missing staging proof

**Evidence:** [PR #303](https://github.com/ledgercross-team/APRON/pull/303), merge commit `8715d5c`; `apps/api/app/logging.py:79-107`, `apps/api/app/observability/sentry.py:23-61`, `apps/api/tests/unit/test_logging.py:71-97`; PR #303 Verify text states the staging event/screenshot were skipped; `LOG.md:51-57,79-82`; `apps/api/app/config.py:48-53` has no `LOG_FORMAT`.

## #159: feat(api): RFC 9457 problem-details error envelope and exception handlers
**Epic:** E01 - Repo, tooling and CI
**Spec:** plan/issues/011.md
**PR:** #312 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** Typed RFC 9457 application errors/schemas, handlers for app/validation/HTTP/unknown exceptions, safe 500 responses with Sentry capture, Bearer challenges, and OpenAPI 4XX/5XX problem references. It also explicitly required regenerating the web `types.ts` in this PR and proving the web freshness check.
**Shipped:** PR #312 added the error classes, strict schemas, four handlers, OpenAPI post-processing, and nine named unit/API tests. The PR body records those nine tests and a problem+json 404, while noting the API suite had 39 passes, two skips, and three unrelated pre-existing failures. Current handlers remain wired through `main.py`, and generated web types were eventually added by #156.

**Findings:**
- Missed scope: PR #312 did not regenerate or include `apps/web/src/api/types.ts`, despite the spec's explicit “Regenerate `types.ts` in this PR” requirement
- Deferred: the PR explicitly deferred `pnpm -C apps/web run check:api-types` because pnpm/the generation script was not present; this was later handled by #156 / PR #317
- Regression: none found
- Backlogged: none found; the missing generation work is now present in #156, but it was not delivered by #159
- Unverified: the required web API-types freshness check never ran for #159; PR #312's status rollup had only `lint` SUCCESS and `doppler-wiring` SKIPPED

**Evidence:** [PR #312](https://github.com/ledgercross-team/APRON/pull/312), merge commit `c46cc4d`; `apps/api/app/handlers.py:28-129`, `apps/api/app/errors.py:23-107`, `apps/api/tests/api/test_errors.py:73-161`; PR #312 Verify text says `pnpm -C apps/web run check:api-types` could not run because the script was not present; [PR #317](https://github.com/ledgercross-team/APRON/pull/317) later added `apps/web/src/api/types.ts`; `LOG.md:75-81`.

## #160: chore(infra): PR template, CODEOWNERS, branch protection and conventional commit check
**Epic:** E01 - Repo, tooling and CI
**Spec:** plan/issues/012.md
**PR:** #318 (merged 2026-09-10)
**Status:** Regressed

**Spec asked for:** Mechanical PR template/CODEOWNERS/title enforcement plus live `main` branch protection requiring `ci / api`, `ci / web`, `pr-title / title`, one code-owner review, linear history, and squash-only merges. The protection script had to apply these settings idempotently, and the done-when checks covered actual merge-button behavior.
**Shipped:** PR #318 added CODEOWNERS, the template, title workflow/validator/tests, and a shell script containing the intended protection payload. Its PR body only ran syntax validation for the script and explicitly says live application was intentionally skipped. Current GitHub state confirms the protection was never applied.

**Findings:**
- Missed scope: live branch protection and repository merge settings were never delivered; the read-only API checks currently return branch-protection 404 plus `allow_merge_commit=true`, `allow_rebase_merge=true`, and `delete_branch_on_merge=false`. **Correction:** the original audit also claimed `scripts/protect_main.sh:5,29` is defective for using literal `repos/{owner}/{repo}`; that is wrong, those are documented `gh api` placeholders substituted from the current repo (verified: `gh api "repos/{owner}/{repo}"` returns `ledgercross-team/APRON`). The script is correct; it was simply never run.
- Deferred: the PR explicitly deferred running `scripts/protect_main.sh` against the live repository; no follow-up issue was found
- Regression: later #169 fix `4d6bb09` changed the title regex from the specified `.{9,98}` upper-bounded subject to unbounded `.{9,}`, weakening the rule; `LOG.md:87-89` documents that change
- Backlogged: no tracking issue was found for applying the protection or restoring/documenting the weakened title-length policy
- Unverified: the branch-protection/merge-button done-when claims were never proven; PR #318 recorded only `bash -n scripts/protect_main.sh`, and `gh api repos/ledgercross-team/APRON/branches/main/protection` currently returns 404

**Evidence:** [PR #318](https://github.com/ledgercross-team/APRON/pull/318), merge commit `4ad55d7`; `scripts/protect_main.sh:1-39`; `scripts/check_pr_title.py:10-12`; read-only `gh api repos/ledgercross-team/APRON/branches/main/protection` returned HTTP 404, while `gh api repos/ledgercross-team/APRON` returned `{"allow_merge_commit":true,"allow_rebase_merge":true,"allow_squash_merge":true,"delete_branch_on_merge":false}`; later `4d6bb09`; `LOG.md:87-89,95-99`.

## E02: Tenancy, auth and row-level security

## #161: feat(api): tenant, user and membership models with first RLS migration
**Epic:** E02 - Tenancy, auth and row-level security
**Spec:** plan/issues/013.md
**PR:** #313 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** The first `tenant`, `app_user` and `membership` tables, with `membership` as the first RLS-protected table, a citext email, role checks, generated ingest keys, and seven real model/migration tests. The `app_user.is_operator` column was required to be non-null with a database default of false, and the PR was expected to have its Verify output and seven tests pass in CI.
**Shipped:** PR #313 added the three models and revision 0002, including citext, unique organization and ingest keys, role validation, and the membership RLS policy. Revision 0002 is now wired to the shared helper by #164, and `test_tenancy_models.py` has the seven named tests; its isolation assertions use a dedicated `NOSUPERUSER NOBYPASSRLS` probe role, so that particular RLS proof is real. The PR body reports seven tests and `make check` locally, but its GitHub rollup contains only `lint` success and `doppler-wiring` skipped, with no API test job.

**Findings:**
- Missed scope: `app_user.is_operator` is `NOT NULL` but has no database/server default of false in the migration (`apps/api/app/migrations/versions/20260910_0002_tenancy.py:45-60`); the model's Python-side `default=False` (`apps/api/app/models/tenant.py:55-64`) does not supply a default to raw SQL or other writers.
- Deferred: none found
- Regression: none found
- Backlogged: The dev and CI application role is still the `apron` superuser with `BYPASSRLS`; the gap is recorded in `signals/rls-role-bypasses-rls.md` and the later role-separation work in #353 does not change the local/CI URLs.
- Unverified: The seven-test Verify claim was not exercised by a GitHub API check on PR #313; only the local output in the PR body is recorded. No test checks insertion without `is_operator` and therefore the missing database default was not caught.

**Evidence:** [PR #313](https://github.com/ledgercross-team/APRON/pull/313); commit `38eb0cc`; `apps/api/app/migrations/versions/20260910_0002_tenancy.py:45-60`; `apps/api/app/models/tenant.py:55-64`; `apps/api/tests/api/test_tenancy_models.py:6-12,227-260` documents and uses the dedicated probe role. PR #313's `statusCheckRollup` was `lint: SUCCESS`, `doppler-wiring: SKIPPED`; `LOG.md:75-76` records the merge, and `signals/rls-role-bypasses-rls.md` explains why ordinary `apron` endpoint tests are not RLS proof.

## #162: feat(api): JWT verification dependency against the auth service JWKS resolving current user, tenant and role
**Epic:** E02 - Tenancy, auth and row-level security
**Spec:** plan/issues/014.md
**PR:** #315 (merged 2026-09-10)
**Status:** Unverified

**Spec asked for:** The API had to verify EdDSA JWTs against a cached auth-service JWKS with issuer, audience, time and claim checks, resolve the organization to a provisioned tenant, upsert the local user and membership, map Better Auth roles, expose `/me`, and return the required 401/403 problem details. Nine named tests, the claims documentation, and a real `/me` request using a token from the local auth service were required.
**Shipped:** `apps/api/app/auth/jwt.py` implements an EdDSA-only JWKS cache with an unknown-`kid` refresh and issuer/audience/time validation. `principal.py` resolves `org_id`, upserts `AppUser`, maps owner/admin/member, and exposes `/me`; #163 later moved the membership upsert into `with_tenant`, removing the TODO left by this PR. The nine API tests and claims section in `docs/integrations/auth.md` exist, but PR #315's recorded rollup has only `lint` success and `doppler-wiring` skipped, while its body reports a local run and three unrelated full-suite failures.

**Findings:**
- Missed scope: none found
- Deferred: none found
- Regression: none found
- Backlogged: Ordinary API auth requests still use the `apron` superuser in dev/CI, so their membership queries do not prove database RLS; the role gap is tracked in `signals/rls-role-bypasses-rls.md` and the later #163/#166 probe tests are the real cross-role proofs.
- Unverified: PR #315 has no GitHub API test check, and no recorded live local-auth-service `/me` request; the tests use the conftest EdDSA key and mocked JWKS transport. Thus the spec's “nine tests pass in CI” and live auth integration acceptance rest on PR-local claims rather than this PR's status checks.

**Evidence:** [PR #315](https://github.com/ledgercross-team/APRON/pull/315); commit `88cea11`; `apps/api/app/auth/jwt.py:43-169`; `apps/api/app/auth/principal.py:50-145`; `apps/api/tests/api/test_auth.py:1-220`; `docs/integrations/auth.md:19-33`. PR #315's `statusCheckRollup` was `lint: SUCCESS`, `doppler-wiring: SKIPPED`; #320 later changed `principal.py` to use `with_tenant`. `LOG.md:79-80` describes the run, while `signals/rls-role-bypasses-rls.md` distinguishes ordinary superuser traffic from dedicated RLS proofs.

## #163: feat(api): with_tenant() explicit transaction setting app.tenant_id for RLS
**Epic:** E02 - Tenancy, auth and row-level security
**Spec:** plan/issues/015.md
**PR:** #320 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** A mandatory async `with_tenant()` transaction context that uses transaction-local tenant state, supports same-tenant nesting and rejects mismatches, plus a FastAPI dependency and a SQLAlchemy guard that rejects every tenant-table query outside the context. Seven tests were required, including a real dependency isolation request and the cleared transaction setting.
**Shipped:** `app/db/tenant.py` opens an explicit transaction, sets the tenant with local `set_config`, handles nesting, binds logging context, and provides `tenant_session`; `app/db/guard.py` installs an engine-wide listener. The PR expanded the requested tests to 16, and the dependency isolation test uses the dedicated `NOSUPERUSER NOBYPASSRLS` role; the API and web checks passed in the PR rollup. #164 subsequently moved the policy to the shared helper and consolidated the probe-role utility.

**Findings:**
- Missed scope: the guard's regex only captures an unqualified table token (`apps/api/app/db/guard.py:41-46`), so `FROM public.membership` or `FROM "public"."membership"` is seen as `public` and bypasses `TenantContextMissing`; this does not satisfy the spec's compiled-statement table-name guard. The named non-tenant test also only calls `assert_tenant_context(str(select(Tenant)))` (`apps/api/tests/unit/test_tenant_guard.py:14-18`) and never executes a database query as its name/spec describes.
- Deferred: none found
- Regression: none found
- Backlogged: The dedicated dependency probe is real, but ordinary API traffic still connects as the RLS-bypassing `apron` role in dev/CI; the unresolved role issue is recorded in `signals/rls-role-bypasses-rls.md` and role setup was later handled separately by #353.
- Unverified: No test covers a schema-qualified tenant reference or verifies that logging/audit tenant context is limited to the block; the PR's 16 tests and `make check` output are local claims, although the GitHub API and web checks themselves passed.

**Evidence:** [PR #320](https://github.com/ledgercross-team/APRON/pull/320); commit `15d57c0`; `apps/api/app/db/tenant.py:38-71`; `apps/api/app/db/guard.py:41-107`; `apps/api/tests/unit/test_tenant_guard.py:9-50`; `apps/api/tests/api/test_tenant_context.py:124-208` uses `tests.rls.probe`. PR #320 had `lint: SUCCESS`, `api: SUCCESS`, `web: SUCCESS`, and `doppler-wiring: SKIPPED`; #164 later changed the policy helper and probe organization. The superuser caveat is documented in `signals/rls-role-bypasses-rls.md`.

## #164: feat(api): RLS policy helper for Alembic migrations
**Epic:** E02 - Tenancy, auth and row-level security
**Spec:** plan/issues/016.md
**PR:** #321 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** One validated, quoted Alembic helper that enables and forces tenant RLS, creates the exact isolation policy, supports downgrade, and is used by membership instead of inline SQL. The issue also required migration documentation for the non-superuser application role in production and compose, five tests, and a real cross-tenant select/insert proof.
**Shipped:** `app/migrations/rls.py` validates identifiers, emits enable/force/policy SQL, and provides the downgrade helper; revisions 0002 and 0003 use it. The five named tests pass in the PR's recorded output, and the isolation tests run through the dedicated `NOSUPERUSER NOBYPASSRLS` probe rather than the local superuser. The migration README documents the helper and exemption mechanism, but not the requested production/compose role setup.

**Findings:**
- Missed scope: the PR did not document the required application-role setup for the production Postgres service and compose environment; its changed files are limited to the helper, migrations, tests, probe utility and migration README. At the time, `infra/docker-compose.yml` and `.github/workflows/ci.yml` still ran as `apron`, the bootstrap superuser.
- Deferred: role separation was left to later database work (#282/#353), rather than being delivered with this issue; `docs/runbooks/database.md` and `infra/postgres/init-prod.sh` now cover production bootstrap, but the original #164 PR did not.
- Regression: none found in the helper or membership policy
- Backlogged: Dev/CI still use `apron` with `BYPASSRLS`, so ordinary endpoint traffic remains an unverified RLS path; this is recorded in `signals/rls-role-bypasses-rls.md`. Production role separation exists in #353, but a deployed end-to-end `tests/rls` run is explicitly not supported by the current runbook.
- Unverified: The PR's dedicated policy isolation test is a real probe-role test, but no production/compose role setup or non-superuser deployment check was run as part of #321; the status rollup only proves the API/web CI checks, with `doppler-wiring` skipped.

**Evidence:** [PR #321](https://github.com/ledgercross-team/APRON/pull/321); commit `7b70c7f`; `apps/api/app/migrations/rls.py:1-87`; `apps/api/app/migrations/README.md:7-46`; `apps/api/tests/api/test_rls_helper.py:1-214` uses `tests.rls.probe`. The PR changed no infra role files; current dev/CI credentials remain in `infra/docker-compose.yml:4-17` and `.github/workflows/ci.yml:60-81`. PR #321 had `lint: SUCCESS`, `api: SUCCESS`, `web: SUCCESS`, and `doppler-wiring: SKIPPED`; #353 later added `docs/runbooks/database.md` and production role bootstrap. `signals/rls-role-bypasses-rls.md` is the known systemic caveat.

## #165: chore(infra): CI check that every tenant_id table has an RLS policy
**Epic:** E02 - Tenancy, auth and row-level security
**Spec:** plan/issues/017.md
**PR:** #323 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** A catalog-backed `check_rls.py`, explicit reasoned exemptions, a CI step after migrations, Makefile wiring, and six tests. The deliverable path was `apps/api/scripts/check_rls.py`; the integration test was to create an unprotected `tmp.bad` table in a temporary schema, and Done-when required proving the CI job fails on an unprotected table with a linked red scratch-branch run.
**Shipped:** The repository-level `scripts/check_rls.py` checks public `tenant_id` tables for enabled and forced RLS and a policy whose `qual` references `app.tenant_id`; it returns exit 1 for failures and exit 2 for connection errors. The six tests, CI migration step and `make check` wiring exist, and PR #323's API job passed with the checker after migrations. Its test creates and drops a relation named `"tmp.bad"`, however, not a `bad` table in a temporary `tmp` schema.

**Findings:**
- Missed scope: the checker and exemption file were delivered at repository-level `scripts/check_rls.py` and `scripts/rls_exempt.txt`, not the specified `apps/api/scripts/` paths. The test's `CREATE TABLE "tmp.bad"` (`apps/api/tests/unit/test_check_rls.py:17-31`) creates a public table literally named `tmp.bad`, not `tmp.bad` in a temporary schema as requested.
- Deferred: none found
- Regression: none found
- Backlogged: none found for the catalog gate itself; the separate RLS enforcement role gap remains recorded in `signals/rls-role-bypasses-rls.md` because this checker proves catalog state, not an ordinary-role isolation query.
- Unverified: Done-when required a deliberately failing CI job and a linked red run in the PR; PR #323 contains no such link or red run, only the green six-test/API output. The GitHub API job did run the checker on the final database, but no evidence proves branch protection would reject a deliberately unprotected schema.

**Evidence:** [PR #323](https://github.com/ledgercross-team/APRON/pull/323); commit `b7ea801`; `scripts/check_rls.py:34-58,176-213`; `apps/api/tests/unit/test_check_rls.py:17-120`; `.github/workflows/ci.yml:132-143`; `Makefile:62-67`. PR #323 had `api: SUCCESS`, `web: SUCCESS`, `lint: SUCCESS`, title checks successful, and `doppler-wiring: SKIPPED`; its body has no red-run link. The known role limitation is documented in `signals/rls-role-bypasses-rls.md`.

## #166: test(security): RLS isolation tests through pgbouncer transaction pooling
**Epic:** E02 - Tenancy, auth and row-level security
**Spec:** plan/issues/018.md
**PR:** #324 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** Pooled RLS tests had to use the pgbouncer transaction-pooling DSN with a one-slot pool, interleave two tenants 50 times, prove fresh sessions have no tenant setting, prove no-context reads return zero rows, and include the strict-xfail plain-`SET` demonstration. The Verify command explicitly supplies `DATABASE_URL_POOLED`, and the pooled job had to be a required CI check.
**Shipped:** `tests/rls/conftest.py` creates a one-slot pooled engine and rejects a pooled URL that resolves to the direct port; `test_pooled_isolation.py` has the five named tests, 50 interleavings, barriers, and strict xfail. The tests issue `SET LOCAL ROLE` for a dedicated `NOSUPERUSER NOBYPASSRLS` probe, so the RLS assertions are not vacuous despite the pgbouncer login role being `apron`; PR #324's `rls-pooled` check passed with four tests and one xfail.

**Findings:**
- Missed scope: the fixture reads `settings.DATABASE_URL_TEST_POOLED` (`apps/api/tests/rls/conftest.py:59-71`), not the spec's `DATABASE_URL_POOLED`. Running the exact Verify command from `plan/issues/018.md` with only `DATABASE_URL_POOLED` set therefore skips because `DATABASE_URL_TEST_POOLED` is absent; CI succeeds only because it sets both names.
- Deferred: none found
- Regression: none found
- Backlogged: none found in the pooled test implementation; the dedicated probe is a real mechanism proof, while ordinary API traffic remains on the superuser role documented in `signals/rls-role-bypasses-rls.md`.
- Unverified: The PR's CI job passed against its test-specific variables, but the issue's exact standalone Verify invocation was not proven and no live staging/production run exists. The current production runbook explicitly says the suite cannot run directly against deployed environments.

**Evidence:** [PR #324](https://github.com/ledgercross-team/APRON/pull/324); commit `45b89b8`; `apps/api/tests/rls/conftest.py:3-19,59-71,114-124`; `apps/api/tests/rls/test_pooled_isolation.py:77-163`; `.github/workflows/ci.yml:151-218`. PR #324's `rls-pooled`, API, web and lint/title checks were successful; `doppler-wiring` was skipped. `docs/runbooks/database.md:304-317` documents that this mechanism proof is not a live deployed-environment run, and `signals/rls-role-bypasses-rls.md` covers ordinary superuser traffic.

## #167: feat(api): role-based permission dependency (admin, buyer) with problem-details 403
**Epic:** E02 - Tenancy, auth and row-level security
**Spec:** plan/issues/019.md
**PR:** #319 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** A complete role-to-permission table, reusable `require()` and `require_role()` dependencies, an authenticated `/me/permissions` endpoint, problem-details 403 responses, and audit logging of every denial as `auth.denied`. Seven named tests were required, including a denial that writes an audit row.
**Shipped:** The permission enum and exhaustive admin/buyer mapping exist, as do both dependency factories and `/me/permissions`; the API/web checks passed in the PR rollup. The PR body explicitly says audit logging is deferred to #168 and omits the seventh audit test, leaving six tests in the changed test file. #168 later added the helper, but the denial paths still have their original TODOs.

**Findings:**
- Missed scope: denied permission/role requests and the no-organization/unknown-tenant 403s do not call `audit()` with `auth.denied`; the required seventh test is absent.
- Deferred: The PR explicitly deferred `auth.denied` to #168, but #168 shipped only the generic helper and did not consume the deferral; current `apps/api/app/auth/deps.py:19-21,35-37` and `apps/api/app/auth/principal.py:50-65` still carry `TODO(#168)`, so the follow-up is orphaned after #168 closed.
- Regression: none found
- Backlogged: no separate tracking issue was found for completing the now-closed #168 deferral
- Unverified: The Verify command's expected seven tests were not run; the PR body reports six tests and the API rollup is green only for those six.

**Evidence:** [PR #319](https://github.com/ledgercross-team/APRON/pull/319); commit `cd10727`; `apps/api/app/auth/permissions.py:14-47`; `apps/api/app/auth/deps.py:13-37`; `apps/api/app/auth/principal.py:50-65`; `apps/api/tests/api/test_require_permission.py:1-101`. PR #319's API and web checks passed, `lint` passed, and `doppler-wiring` was skipped; its body explicitly says “Audit logging is intentionally deferred because #168 is still open” and “six applicable named tests.” PR #325/#168 later added `app/services/audit.py` but no denial wiring.

## #168: feat(api): audit_log model and write helper for every mutation and agent event
**Epic:** E02 - Tenancy, auth and row-level security
**Spec:** plan/issues/020.md
**PR:** #325 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** An append-only, tenant-scoped `audit_log` with RLS, indexes, privilege revocation and an immutable trigger, plus a transaction-local `audit()` helper, safe JSON snapshots, actor/request/job context, and six tests. The helper was intended to identify a principal, then an agent run, then system from contextvars, and the Verify block required the RLS checker to report `audit_log` protected.
**Shipped:** Revision 0004 creates the full audit schema, indexes, RLS policy, conditional legacy `app`-role revoke, and update/delete trigger; `app/services/audit.py` supplies transactional rows and Decimal/UUID/datetime-safe snapshots with secret-key rejection. The six API tests pass in the PR's recorded output, and the RLS test uses the dedicated `NOSUPERUSER NOBYPASSRLS` probe, so that isolation assertion is real. However, the PR body explicitly says `scripts/check_rls.py` was not runnable in its checkout because #165 was parallel, and the current helper has no agent context fallback.

**Findings:**
- Missed scope: there is no agent-run contextvar or fallback. `apps/api/app/logging.py:13-16` defines request, tenant, user and job context only, while `apps/api/app/services/audit.py:97-106` chooses explicit actor, user context, or system; an agent is recorded only when callers explicitly pass a UUID.
- Deferred: none found for the missing agent contextvar
- Regression: Later migration `0189_roles_and_grants` grants `SELECT, INSERT, UPDATE, DELETE` on every public table to `apron_app` (`apps/api/app/migrations/versions/20260914_0189_roles_and_grants.py:62-64`), while revision 0004 conditionally revokes UPDATE/DELETE only from the legacy role `app` (`apps/api/app/migrations/versions/20260910_0004_audit_log.py:61-73`). The trigger still blocks mutation, but the explicit least-privilege revoke no longer applies to the current runtime role.
- Backlogged: updating the audit migration/role grants for `apron_app` has no tracking issue found; the related `auth.denied` wiring remains the orphaned #167/#168 follow-up described above.
- Unverified: The PR's required `uv run python scripts/check_rls.py` Verify step was explicitly not run, despite the later #165 merge; the PR rollup proves API/web checks but not the checker result. No test exercises default agent actor selection, and ordinary API audit traffic remains subject to the superuser RLS caveat in `signals/rls-role-bypasses-rls.md`.

**Evidence:** [PR #325](https://github.com/ledgercross-team/APRON/pull/325); commit `7a7f7e1`; `apps/api/app/services/audit.py:79-141`; `apps/api/app/models/audit.py:14-45`; `apps/api/app/migrations/versions/20260910_0004_audit_log.py:22-93`; `apps/api/tests/api/test_audit_log.py:153-207`; `apps/api/app/logging.py:13-16`. PR #325's body says the checker was “Not runnable in this checkout,” while its API/web checks passed and `doppler-wiring` was skipped. Current privilege drift is in #353/commit `8ed8a8b`; `LOG.md:83-84` records the audit/RLS chain and `signals/rls-role-bypasses-rls.md` records the ordinary-role limitation.

## #308: feat(auth): Better Auth service with organization and JWT plugins on Postgres, seed script, image and compose
**Epic:** E02 - Tenancy, auth and row-level security
**Spec:** plan/issues/148.md
**PR:** #309 (merged 2026-09-09)
**Status:** Partially delivered (reclassified from "Regressed" during verification, see the Regression line below)

**Spec asked for:** A self-hosted Better Auth service had to provide email/password verification and reset, organization memberships and invitations, EdDSA JWT/JWKS claims, local-only outbox/testing routes, an idempotent five-account seed, image/compose deployment under the web-domain auth path, documentation, and local-dev integration. The organization plugin was explicitly required to set `allowUserToCreateOrganization: true`; `make seed` was to run the auth seed after the API seed, and the full Verify block included migration/seed, live JWKS/token curls, image build and compose validation.
**Shipped:** `apps/auth` contains the Better Auth/Hono service, claims builder, Resend mail/outbox, migration and seed scripts, tests, Dockerfile and documentation; the PR body reports local migration/seed, sign-in/JWKS/PyJWT checks, image build and compose validation. The implementation includes the organization/JWT plugins, but `auth.ts` does not set `allowUserToCreateOrganization`, and `Makefile:57-60` invokes the auth seed before the API seed. The current main also has the auth Traefik router hardcoded to `apron.tuiber.com`, which verification shows has been true continuously since this issue shipped.

**Findings:**
- Missed scope: `apps/auth/src/auth.ts:77-90` omits the required `allowUserToCreateOrganization: true` option, so the specified new-owner organization flow is not configured. `make seed` runs `pnpm -C apps/auth seed` before `apps/api` seed (`Makefile:57-60`), contrary to the required after-API-seed ordering.
- Deferred: no tracking issue was found for the missing organization-creation option or the seed ordering
- Regression: **none. The original audit's regression claim here was wrong and is retracted.** It said `f58a43f` / "PR #284" parameterized the router to `${WEB_DOMAIN}` and that `8ed8a8b` / #353 reverted it. Verification shows `f58a43f` is not on `main` at all (it lives only on the unmerged branch `origin/farhan-9820/284-dokploy-web-service`), 284 is an open **issue** rather than a PR, and `git log -S 'apron-auth.rule' -- infra/dokploy/web.compose.yml` returns exactly one commit, `5a4ca73`, which is this issue's own PR #309. Nothing was ever reverted.
- Missed scope (the real form of the above): `infra/dokploy/web.compose.yml:58` has pinned the auth router to the literal `Host(\`apron.tuiber.com\`)` since #308 shipped, while line 24's web router uses `Host(\`${WEB_DOMAIN}\`)`. The shared compose file serves no `/api/auth` on a staging domain. This is an original defect of this issue, never fixed on `main`; a fix is written and waiting on the unmerged #284 branch.
- Backlogged: Production mail-dependent flows still wait on an empty `RESEND_API_KEY`, as recorded in `LOG.md:71-72`; this is an environment/deployment prerequisite rather than a secret to commit. No follow-up issue was found for the missing organization option.
- Unverified: PR #309's rollup has only `lint: SUCCESS` and `doppler-wiring: SKIPPED`; it has no auth build, compose, image, migration/seed, or live endpoint check. The six tests are in `claims.test.ts` and `app.test.ts`, not the specified `auth.test.ts`/`server.test.ts`, and do not invoke the real Better Auth `definePayload` callback; those acceptance claims appear only in the PR's local Verify text.

**Evidence:** [PR #309](https://github.com/ledgercross-team/APRON/pull/309); commit `5a4ca73`; `apps/auth/src/auth.ts:34-101`; `apps/auth/src/claims.ts:16-29`; `apps/auth/src/app.ts:18-39`; `apps/auth/scripts/seed.ts:47-60`; `Makefile:57-60`; `infra/dokploy/web.compose.yml:30-62`; `docs/integrations/auth.md:19-47`. Verification evidence for the retraction: `git merge-base --is-ancestor f58a43f HEAD` fails, `git branch -a --contains f58a43f` returns only `origin/farhan-9820/284-dokploy-web-service`, `git log -S 'apron-auth.rule' -- infra/dokploy/web.compose.yml` returns only `5a4ca73`, and `gh pr view 284` errors while `gh issue view 284` returns an open issue. `LOG.md:63-72` records the auth build/deploy and the still-empty Resend prerequisite.

## E03: Pilot qualification, tenant config and paperwork

## #170: docs: customer intake checklist and tenant onboarding form
**Epic:** E03 - Pilot qualification, tenant config and paperwork
**Spec:** plan/issues/022.md
**PR:** #296 (merged 2026-09-09)
**Status:** Partially delivered

**Spec asked for:** Two onboarding documents with thirteen plan-section-20 decisions, the final checklist IDs, paperwork and mail/ERP guidance, and a 100-line sample request. After the #344 product rescope the final checklist has ten IDs, but the spec still contains stale references to twelve IDs and a twelve-row setup screen.
**Shipped:** PR #296 added both documents and its body reported the file, heading, decision-table, checklist-ID, tax-column, and em-dash checks. Commit #344 later changed the intake document from M365/direct Google OAuth to forwarding/Nylas and replaced the obsolete IDs with `mailbox_connected`. Current main has the thirteen decision rows, seven headings, ten current IDs, and the requested sample columns and tax question.

**Findings:**
- Missed scope: The substantive documents are present, but the intake text still says “Gmail and Google OAuth remain pending” at `docs/onboarding/intake-checklist.md:38`, although the current integration record says direct Google OAuth is superseded by Nylas.
- Deferred: Google mailbox availability remains dependent on the Nylas account setup tracked in open issue #342; forwarding is the available pilot path.
- Regression: none found; #344's change was an intentional product rescope, not a silent revert.
- Backlogged: Nylas application, connector, and end-to-end mailbox setup remain open in #342, reflected by the `NYLAS_ENABLED` condition at `docs/onboarding/intake-checklist.md:31`.
- Unverified: PR #296's pasted `make check` output was `check: not wired yet, see plan/issues` rather than a green check. After #344 changed the checklist to ten IDs, the current Verify command still says `expected: 12` at `plan/issues/022.md:48-49` and the command returns 10; no post-rescope Verify output is recorded.

**Evidence:** [PR #296](https://github.com/ledgercross-team/APRON/pull/296), merge commit `0af7e36`; `docs/onboarding/intake-checklist.md:3-61`; `docs/onboarding/sample-request.md:3-13`; rescope commit `daca03c`; `plan/issues/022.md:7-8,27,36,48-60`; `LOG.md:35-37`.

## #171: feat(api): tenant_settings model and API for week-1 decisions
**Epic:** E03 - Pilot qualification, tenant config and paperwork
**Spec:** plan/issues/023.md
**PR:** #328 (merged 2026-09-10)
**Status:** Unverified

**Spec asked for:** A tenant-scoped settings row and migration with typed defaults, checks, forced RLS, audit-backed admin-only GET/PUT routes, idempotent region locking, and a real cross-tenant isolation test. The current spec's `Do` list has ten final checklist IDs, but its response/test prose and expected test count still say twelve keys and fifteen tests.
**Shipped:** PR #328 added the model, `0005` migration, schemas, service, routes, generated API types, and ten API plus five unit tests, with green `api`, `rls-pooled`, `web`, `web-image`, and `lint` checks in its status rollup. Commit #344 later reduced the checklist enum and added a compatibility test for obsolete stored keys; #351 added the unrelated `compare_across_sites` setting. The migration still defines defaults, checks, forced RLS, and the `tenant_settings_tenant_isolation` policy.

**Findings:**
- Missed scope: none found in the shipped model, routes, defaults, constraints, or audit path.
- Deferred: none found.
- Regression: none found; later checklist and site-setting changes are intentional extensions or rescoping.
- Backlogged: none found.
- Unverified: The named cross-tenant test uses a real `NOSUPERUSER NOBYPASSRLS` role from `tests/rls/probe.py`, but it writes tenants through the API fixture's uncommitted outer transaction (`apps/api/tests/conftest.py:107-137`) and queries from a separate probe connection (`apps/api/tests/api/test_settings.py:232-263`). The probe therefore cannot see those rows due to transaction visibility, so `rows == []` does not prove RLS; the API requests themselves use the `apron` superuser connection described by `signals/rls-role-bypasses-rls.md`. The PR's 15-pass output predates #344's added test and checklist rescope, while the current files contain 16 named tests and still have stale twelve-key/fifteen-test expectations.

**Evidence:** [PR #328](https://github.com/ledgercross-team/APRON/pull/328), merge commit `bd924a7`; `apps/api/app/migrations/versions/20260910_0005_tenant_settings.py:22-103`; `apps/api/app/services/settings.py:23-127`; `apps/api/tests/api/test_settings.py:22-44,232-263`; `apps/api/tests/conftest.py:107-137`; `apps/api/tests/rls/probe.py:1-10,50-70`; `signals/rls-role-bypasses-rls.md`; rescope commit `daca03c`; `plan/issues/023.md:20,24,37,52-60`.

## #173: docs: NDA, DPA templates, subprocessor register and security package skeleton
**Epic:** E03 - Pilot qualification, tenant config and paperwork
**Spec:** plan/issues/025.md
**PR:** #298 (merged 2026-09-09)
**Status:** Unverified

**Spec asked for:** Seven security-package files covering the current managed services, five data-flow paths, retention, complete NDA/DPA fields and disclaimers, and a managed-service change checklist. Its current Context lists seven final services, but the tests and Done-when section still require an eleven-row register and a Google row from the pre-Nylas stack.
**Shipped:** PR #298 added all seven files, an eleven-row register for the then-current stack, complete template field lists, five flow headings, retention language, and the checklist. #307, #341, and #344 later removed obsolete Clerk, Vercel, Neon, Microsoft Graph, and direct Gmail entries and updated the package for Better Auth, self-hosted Postgres, and Nylas. Current main has seven data rows, each with all nine columns, and the templates still have matching fields and counsel disclaimers.

**Findings:**
- Missed scope: none found relative to the final seven-service stack; the current register covers Hetzner/Postgres, Cloudflare, Doppler, Vertex AI, Resend, Sentry, and Nylas.
- Deferred: none found.
- Regression: none found; the row removals were deliberate stack decisions in #307/#341/#344.
- Backlogged: The PR-template checkbox remains in the README until issue #160 lands, as documented at `docs/security/README.md:24-28`; #160 is still open.
- Unverified: The current Verify command at `plan/issues/025.md:47-48` still expects 12 table lines, but `docs/security/subprocessors.md` now returns 8 (header plus seven rows) after the intentional rescope. PR #298 also pasted `make check` as `check: not wired yet, see plan/issues`, and no post-#344 run of the corrected acceptance criteria is recorded.

**Evidence:** [PR #298](https://github.com/ledgercross-team/APRON/pull/298), merge commit `7f957ff`; `docs/security/README.md:5-28`; `docs/security/subprocessors.md:3-15`; `docs/security/data-flow.md:5-33`; `docs/security/templates/nda.md:1-13`; `docs/security/templates/dpa.md:1-13`; rescope commits `8f27ab6`, `87f3511`, `daca03c`; `plan/issues/025.md:5,21,36-40,47-64`; `LOG.md:39-41`.

## #174: ops: start Google OAuth app verification for Gmail scopes (non-blocking)
**Epic:** E03 - Pilot qualification, tenant config and paperwork
**Spec:** plan/issues/026.md
**PR:** #306 (merged 2026-09-09)
**Status:** Superseded/dropped

**Spec asked for:** Direct Gmail OAuth verification preparation and console handoff, a five-section integration record, a single-source public privacy page with test, and a Dokploy web image/compose deployment whose public `/privacy` URL is reachable without blocking pilots. The direct Google work was deliberately superseded on 2026-09-10 when Nylas's Shared Google App became the chosen mailbox path.
**Shipped:** PR #306 added `gmail.md`, the privacy route and test, policy source, static web image, Dokploy compose, and related documentation updates; its body included local Vitest, Docker, compose, secret-scan, and check output, while the PR status rollup had only `lint` success and `doppler-wiring` skipped. Commit #310 later recorded the public homepage and privacy URL live at 200. Commit #341 moved mailbox access to Nylas, fixed the signed-out privacy/homepage auth gate and missing Limited Use policy text, and added route-guard tests; current main reflects those fixes.

**Findings:**
- Missed scope: none found after the explicit supersession; direct Google console submission was intentionally canceled, not silently omitted.
- Deferred: The replacement Nylas application, Shared Google App purchase, connector, Doppler values, and mailbox connection moved to open issue #342.
- Regression: #326 (`827c180`) temporarily put `/privacy` and `/` behind the auth gate, so a signed-out Google reviewer was redirected to `/sign-in`; #341 (`87f3511`) fixed this and added `apps/web/src/routes/__root.test.tsx:46-68`. No current regression remains.
- Backlogged: #342 remains open, and `docs/integrations/nylas.md:21-39,62` says no Nylas account or end-to-end mailbox exists yet.
- Unverified: none found in the current state; #306 only demonstrated a local container response, but #310 later recorded the deployed public 200 and #341 added the missing signed-out behavior test. The `doppler-wiring` check was skipped because the staging secret was absent, not failed.

**Evidence:** [PR #306](https://github.com/ledgercross-team/APRON/pull/306), merge commit `cc90c9e`; `infra/web.Dockerfile:1-27`; `infra/dokploy/web.compose.yml:11-28`; `apps/web/src/routes/privacy.tsx:1-56`; `apps/web/src/routes/privacy.test.tsx:1-20`; `LOG.md:59-61,71-73,102-104`; commits `b7ee10f`, `827c180`, `87f3511`; [open issue #342](https://github.com/ledgercross-team/APRON/issues/342).

## #175: ops: Microsoft Entra app registration (dropped 2026-09-10)
**Epic:** E03 - Pilot qualification, tenant config and paperwork
**Spec:** plan/issues/027.md
**PR:** NONE; product decision dropped Entra work; an old guide exists only on unmerged branch commit `c5f291c`.
**Status:** Superseded/dropped

**Spec asked for:** Nothing to build after the 2026-09-10 decision: APRON registers no Entra app, Microsoft 365/Outlook customers use forwarding, and the consequence is recorded in the engineering and Nylas integration docs.
**Shipped:** There is no merged PR and `docs/integrations/m365.md` is absent from current main; `c5f291c` remains only on remote branch `origin/MIMohit/issue-175-m365`. The issue closure comment records the no-Entra/no-Graph decision and its forwarding/mailto consequences, while current `docs/ENGINEERING.md:38-39` and `docs/integrations/nylas.md:13,25,52,70` record the same decision.

**Findings:**
- Missed scope: none found; the issue was explicitly dropped and its required consequence is documented.
- Deferred: none found; Microsoft support is intentionally not planned, and forwarding is the stated fallback.
- Regression: none found.
- Backlogged: none found.
- Unverified: none found; this issue has no implementation or test bar after the product decision.

**Evidence:** [issue #175](https://github.com/ledgercross-team/APRON/issues/175) and its closure comment; `c5f291c` (`origin/MIMohit/issue-175-m365`, not `main`); `docs/ENGINEERING.md:34,38-39`; `docs/integrations/nylas.md:13,25,52,70`; `plan/issues/027.md:1-14`.

## #305: ops: Gmail OAuth console steps (superseded by Nylas 2026-09-10)
**Epic:** E03 - Pilot qualification, tenant config and paperwork
**Spec:** plan/issues/147.md
**PR:** NONE; direct Google console work was superseded; replacement code shipped in #341 and remaining account work moved to open #342.
**Status:** Superseded/dropped

**Spec asked for:** Nothing after the Nylas decision: do not create or submit APRON's Google project/client/verification, record the existing Google-side state in `gmail.md`, and follow the Nylas checklist instead.
**Shipped:** No PR was merged for #305; its closure comment records the Shared Google App decision and identifies #341's mailbox code as the replacement. Current `docs/integrations/gmail.md:1-33,66-70` records the existing project/client defects and explicitly says never to submit verification, while `docs/integrations/nylas.md:21-39,55-62` records the replacement checklist and its still-unstarted state.

**Findings:**
- Missed scope: none found; the issue was explicitly superseded and its required no-console-work decision is recorded.
- Deferred: Nylas account creation, Shared Google App purchase, connector setup, Doppler values, and one real mailbox connection were moved to #342.
- Regression: none found.
- Backlogged: open issue #342 remains incomplete; `docs/integrations/nylas.md:62` says no Nylas account has been created.
- Unverified: none found for this superseded issue; the current Gmail record includes the external verification procedure and a dated `superseded` status row.

**Evidence:** [issue #305](https://github.com/ledgercross-team/APRON/issues/305) and its closure comment; replacement commit `87f3511` (`Refs #305`); `docs/integrations/gmail.md:7-24,26-70`; `docs/integrations/nylas.md:5-15,21-39,55-72`; [open issue #342](https://github.com/ledgercross-team/APRON/issues/342); `LOG.md:102-108`.

## E04: Procurement Ledger models

## #180: feat(api): price_observation append-only model and API
**Epic:** E04 - Procurement Ledger models
**Spec:** plan/issues/032.md
**PR:** #346 (merged 2026-09-13)
**Status:** Regressed

**Spec asked for:** An append-only, tenant-isolated price fact table with all normalization inputs, source idempotency, filters, RLS, an immutable-fact trigger, and a database DELETE revoke. The API had to expose insert/list/detail only, keep normalization pending, validate references, and audit creation.
**Shipped:** `20260913_0008_price_observation.py` adds the full fact schema, checks, indexes, RLS, append-only trigger, and a conditional DELETE revoke; the router and schemas implement Decimal-only insert/list/detail behavior and audit creation. The named 12-test file exists, and the GitHub rollup for PR #346 was green for API, pooled-RLS, web, web-image, lint, and title, with `doppler-wiring` skipped; its local DB run failed at setup because PostgreSQL was unavailable, while `LOG.md:118-120` records the later real Postgres full-suite verification. The current main role migration grants DELETE on all tables to `apron_app`, while this issue's migration only revokes DELETE from a legacy role named `app`.

**Findings:**
- Missed scope: none found
- Deferred: no explicit follow-up was found for updating the append-only revoke when the runtime role was renamed
- Regression: `8ed8a8b` / PR #353's `0189_roles_and_grants` grants `SELECT, INSERT, UPDATE, DELETE` on all public tables to `apron_app` (`apps/api/app/migrations/versions/20260914_0189_roles_and_grants.py:62-64`), but the price-observation revision only conditionally revokes DELETE from `app` (`apps/api/app/migrations/versions/20260913_0008_price_observation.py:124-133`)
- Backlogged: the `apron_app`-specific price-observation DELETE revoke is still absent; no tracking issue was found
- Unverified: `test_delete_revoked` manually executes `REVOKE DELETE ON price_observation FROM rls_probe` immediately before asserting denial (`apps/api/tests/api/test_price_observations.py:425-459`), so no test proves the migration's own revoke against its intended application role

**Evidence:** [PR #346](https://github.com/ledgercross-team/APRON/pull/346); `apps/api/app/migrations/versions/20260913_0008_price_observation.py:101-196`; `apps/api/tests/api/test_price_observations.py:25-51,462-510` uses `rls_probe` for cross-tenant isolation, but the privilege test is the manual-revoke case above. `git log -- apps/api/app/migrations/versions/20260913_0008_price_observation.py apps/api/tests/api/test_price_observations.py` shows no later fix; `LOG.md:118-120` records the later chain verification. `signals/rls-role-bypasses-rls.md` documents that ordinary dev/CI API traffic still uses the superuser `apron`, so ordinary endpoint traffic is not RLS proof.

## #182: feat(api): invoice and invoice_line models and API
**Epic:** E04 - Procurement Ledger models
**Spec:** plan/issues/034.md
**PR:** #347 (merged 2026-09-13)
**Status:** Partially delivered

**Spec asked for:** Tenant-scoped invoices and invoice lines with the shared `LineType`, paid-date validation, sign checks, duplicate handling, filters, audit behavior, and no line-edit/delete routes. The migration's database sign constraint was explicitly required to be named `ck_invoice_line_sign`.
**Shipped:** The invoice migration/model/schema/router implement the requested two tables, Decimal fields, shared enum, sign behavior, payment patch/audit, duplicate conflict, filters, and RLS. The named 12 API tests were added; PR #347's GitHub API, pooled-RLS, web, web-image, lint, and title checks passed (with `doppler-wiring` skipped), while its local live DB run was unavailable and `LOG.md:118-120` records later real-suite verification. The sign behavior exists, but the current migration names the required check `sign`, not `ck_invoice_line_sign`.

**Findings:**
- Missed scope: the explicit done-when identifier `ck_invoice_line_sign` was not shipped; `apps/api/app/migrations/versions/20260913_0182_invoice.py:88-92` uses `name="sign"`
- Deferred: none found
- Regression: none found
- Backlogged: no issue tracking a rename to the specified constraint name was found
- Unverified: `test_db_check_rejects_positive_discount` proves behavior only and does not assert the required database constraint name

**Evidence:** [PR #347](https://github.com/ledgercross-team/APRON/pull/347); `plan/issues/034.md:73-75`; `apps/api/app/migrations/versions/20260913_0182_invoice.py:83-96`; `apps/api/tests/api/test_invoices.py:228-257,378-414` (the latter uses `rls_probe` for cross-tenant proof). `git blame` attributes the wrong `sign` name to the PR's merge commit `a80c608`; no later target-file commit changes it. The ordinary API role caveat is documented in `signals/rls-role-bypasses-rls.md`.

## #183: feat(api): rfq, rfq_line, supplier_quote and quote_line models and API
**Epic:** E04 - Procurement Ledger models
**Spec:** plan/issues/035.md
**PR:** #349 (merged 2026-09-13)
**Status:** Partially delivered

**Spec asked for:** RFQ, supplier quote, and quote-line storage had to preserve every canonical-item mapping field plus evidence metadata, use the shared `LineType`, enforce RFQ-line ownership, and keep quote data exactly as quoted. Although the database column defaults to goods, the spec explicitly says the API must require `line_type`.
**Shipped:** `20260913_0183_rfq_quote.py` creates all four tables with the complete quote-line field set, checks, indexes, foreign keys, and RLS; the routers preserve raw values, validate RFQ-line mismatch, audit mutations, and support the requested filters/status patch. PR #349 recorded 12 tests passing and all GitHub API, pooled-RLS, web, web-image, lint, and title checks green, with `doppler-wiring` skipped; #351 later added the intended site foreign keys without changing quote semantics. The API schema nevertheless defaults omitted `QuoteLineCreate.line_type` to `goods`, so a missing line type is accepted.

**Findings:**
- Missed scope: `apps/api/app/schemas/quote.py:39-40` declares `line_type: LineType = LineType.GOODS`, contrary to the spec's “Do require `line_type`”; `test_create_crestline_quote_unresolved_pack` omits the field and still expects 201 (`apps/api/tests/api/test_quotes.py:218-243`)
- Deferred: none found
- Regression: none found
- Backlogged: making `line_type` required has no tracking issue found
- Unverified: no negative test proves an omitted `line_type` is rejected; the shipped unresolved-pack test proves the opposite

**Evidence:** [PR #349](https://github.com/ledgercross-team/APRON/pull/349); `plan/issues/035.md:42-44`; `apps/api/app/migrations/versions/20260913_0183_rfq_quote.py:117-214`; `apps/api/app/routers/quotes.py:181-220`; `apps/api/tests/api/test_quotes.py:22-48,536-581` uses `rls_probe` for cross-tenant proof. `git log --follow -- apps/api/app/schemas/quote.py` has no later fix; `LOG.md:118-120` records the rechain and full verification. The ordinary API role caveat is documented in `signals/rls-role-bypasses-rls.md`.

## #184: feat(api): contract and contract_constraint models and API
**Epic:** E04 - Procurement Ledger models
**Spec:** plan/issues/036.md
**PR:** #339 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** Contracts and typed, evidence-bearing constraints needed tenant RLS, discriminated value validation, active-date filtering, audit behavior, and a confidentiality side effect that sets `supplier.do_not_cite` true transactionally. The contract date check was explicitly required to be named `ck_contract_dates`.
**Shipped:** `20260910_0007_contract.py` creates both tables with the requested fields, indexes, checks, and RLS; the typed schemas and service implement all eight constraint kinds, Decimal fractions, inline/add/delete routes, audits, and the confidentiality flag side effect. PR #339 recorded the 12 named tests passing and green API, pooled-RLS, web, web-image, lint, and title checks, with `doppler-wiring` skipped; its body did not run a direct `alembic upgrade head`, but `LOG.md:99-101` records the later full chain downgrade/upgrade verification. The date behavior exists, but the current migration names the required check `dates`, not `ck_contract_dates`.

**Findings:**
- Missed scope: the explicit done-when identifier `ck_contract_dates` was not shipped; `apps/api/app/migrations/versions/20260910_0007_contract.py:33-36` uses `name="dates"`
- Deferred: none found
- Regression: none found
- Backlogged: no issue tracking a rename to the specified constraint name was found
- Unverified: `test_expires_before_effective_422` proves the API/DB rejection behavior but does not assert the required constraint name; the direct PR Verify `alembic upgrade head` was also not run, though the later full-chain cycle was recorded in `LOG.md`

**Evidence:** [PR #339](https://github.com/ledgercross-team/APRON/pull/339); `plan/issues/036.md:21-23,78-80`; `apps/api/app/migrations/versions/20260910_0007_contract.py:17-53`; `apps/api/app/services/contracts.py:19-83`; `apps/api/tests/api/test_contracts.py:31-57,404-443` uses `rls_probe` for cross-tenant proof. `git log -- apps/api/app/migrations/versions/20260910_0007_contract.py apps/api/app/routers/contracts.py` shows no later fix; `LOG.md:99-101` records the rechain/full migration verification. The ordinary API role caveat is documented in `signals/rls-role-bypasses-rls.md`.

## #185: feat(api): document and document_chunk models with pgvector
**Epic:** E04 - Procurement Ledger models
**Spec:** plan/issues/037.md
**PR:** [#334](https://github.com/ledgercross-team/APRON/pull/334) (merged 2026-09-10) | Added the document models, migration, routes, and tests.
**Status:** Partially delivered

**Spec asked for:** Add tenant-scoped `document` and `document_chunk` models with the specified metadata, status pipeline, vector/text-search fields, constraints, routes, and status audit behavior. The spec also required a nullable foreign key from documents to suppliers and eight tests, including cross-tenant document/chunk isolation.
**Shipped:** PR #334 added the models, pgvector migration, indexes, list/detail/delete routes, and the status transition helper. The document RLS test uses the dedicated `tests.rls.probe` NOSUPERUSER role and checks rows from two tenants, so this particular RLS claim is genuinely exercised. CI checks for lint, title, API, pooled RLS, web, and web image passed; `doppler-wiring` was skipped.

**Findings:**
- Missed scope: The `document.supplier_id` column is not a foreign key, despite the spec requiring one. `set_status()` itself only mutates the document; the required audit write exists only in a separate `set_status_and_audit()` wrapper with no callers found, and the tests exercise `set_status()` without asserting an audit row.
- Deferred: The migration retains `TODO(#178)` to add the supplier foreign key once the supplier migration lands; the supplier migration is now present, but no follow-up migration or issue was found.
- Regression: none found
- Backlogged: none found
- Unverified: none found for the cross-tenant RLS test; the status-audit requirement is unverified as part of the missed implementation above.

**Evidence:** [PR #334](https://github.com/ledgercross-team/APRON/pull/334), commit `24fd64e`; `apps/api/app/migrations/versions/20260910_0185_document.py:30-31,137-138`; `apps/api/app/models/document.py:127,235-297`; `apps/api/tests/api/test_documents.py:62-75,195-226`; `LOG.md:91-92`.

## #186: feat(api): negotiation, negotiation_message, approval and savings_event schema
**Epic:** E04 - Procurement Ledger models
**Spec:** plan/issues/038.md
**PR:** [#350](https://github.com/ledgercross-team/APRON/pull/350) (merged 2026-09-13) | Added all four schema models, constraints, migration, RLS policies, and tests.
**Status:** Unverified

**Spec asked for:** Add schema-only models and migrations for negotiation, negotiation messages, approvals, and savings events, with all fields from plan section 12, numeric/check constraints, indexes, tenant RLS, and six named tests. Negotiation and agent logic were explicitly out of scope for this issue.
**Shipped:** PR #350 created all four tables and corresponding SQLAlchemy models, including the savings fields, foreign keys, checks, indexes, and tenant policies. The six targeted tests passed and the PR reported real CI green; lint, title, API, pooled RLS, web, and web image checks succeeded, while `doppler-wiring` was skipped. Its RLS test only queries `pg_class`/`pg_policies` metadata through an ordinary `AsyncSession`, not cross-tenant rows through a non-bypass role.

**Findings:**
- Missed scope: none found
- Deferred: none found
- Regression: none found
- Backlogged: none found
- Unverified: The named RLS test verifies that policies are declared and forced, but does not prove tenant isolation. It runs on the ordinary `apron` connection, which is a superuser with BYPASSRLS; no dedicated NOSUPERUSER cross-tenant probe was added for these four tables.

**Evidence:** [PR #350](https://github.com/ledgercross-team/APRON/pull/350), commit `e3757ee`; `apps/api/app/migrations/versions/20260913_0186_negotiation_approval_savings.py:18-264`; `apps/api/tests/api/test_negotiation_schema.py:197-223`; `signals/rls-role-bypasses-rls.md:10-17`.

## #188: feat(api): site (legal entity) model, optional site_id on lines, compare-within-site default
**Epic:** E04 - Procurement Ledger models
**Spec:** plan/issues/040.md
**PR:** [#351](https://github.com/ledgercross-team/APRON/pull/351) (merged 2026-09-13) | Added the site schema, backfill, settings flag, routes, and tests; import mapping was left for the later import-mapping issue.
**Status:** Partially delivered

**Spec asked for:** Add tenant-scoped sites, nullable site foreign keys on quote/invoice/purchase-order lines and price observations, migration backfill, site CRUD, a single-site/default-site policy, and `compare_across_sites=false`. New lines were to default to the tenant's default site, and import mapping was to accept an optional site target and default unmapped lines.
**Shipped:** PR #351 added the site table, tenant setting, line foreign keys/indexes, migration backfill, CRUD routes, default-site service, and the comparison setting. Existing unassigned lines are backfilled, and the RLS test uses the dedicated NOSUPERUSER probe role for a real cross-tenant read. Targeted tests and CI passed (lint, title, API, pooled RLS, web, and web image); `doppler-wiring` was skipped.

**Findings:**
- Missed scope: New quote, invoice, purchase-order, and price-observation creation paths continue to pass nullable `site_id` from the payload and never assign `default_site`; the default site is created lazily when settings/sites are accessed, not on tenant creation. No import-mapping `site` target or unmapped-line default behavior shipped.
- Deferred: Import-mapping support is identified for issue #193, but that issue is still open and blocked by #192; no tracking issue was found for the missing default assignment/tenant-creation hook.
- Regression: none found
- Backlogged: #193 remains open (and blocked by #192), while #194 and #195 depend on that import-mapping work.
- Unverified: none found for the RLS and migration-backfill tests; the missing default-site behavior has no test proving new records inherit the default.

**Evidence:** [PR #351](https://github.com/ledgercross-team/APRON/pull/351), commit `c7385e9`; `apps/api/app/migrations/versions/20260913_0188_site.py:27-132`; `apps/api/app/services/sites.py:12-38`; `apps/api/app/services/settings.py:23-51`; `apps/api/app/routers/sites.py:45-191`; `apps/api/app/models/purchase.py:246-276`, `invoice.py:147-180`, `quote.py:213-289`, and `price_observation.py:137-180`; `apps/api/tests/api/test_sites.py:206-223`; `LOG.md:122-127`; [issue #193](https://github.com/ledgercross-team/APRON/issues/193).

## #189: feat(api): Harbor Fresh Foods seed dataset and make seed
**Epic:** E04 - Procurement Ledger models
**Spec:** plan/issues/041.md
**PR:** [#352](https://github.com/ledgercross-team/APRON/pull/352) (merged 2026-09-13) | Added the Harbor Fresh Foods constants, typed/idempotent loader, CLI, Make target, and seed tests.
**Status:** Partially delivered

**Spec asked for:** Seed the product-mock Harbor Fresh Foods tenant data, including six suppliers/items with packs, observations, quotes, contracts, invoices, and one open negotiation, with stable idempotency, a `make seed` command, production refusal, and reset limited to rows owned by the seed. Tests were to prove the full seeded dataset and that running the seed twice does not duplicate any table.
**Shipped:** PR #352 added deterministic UUID5 keys, typed dataset constants and loader logic, the CLI and Make target, production refusal, and the requested supplier/item/quote/contract/invoice/negotiation data. Its verification seeded twice and reported no changes, and six tests plus CI passed; lint, title, API, pooled RLS, web, and web image checks succeeded while `doppler-wiring` was skipped. The merge-time seed fixture pollution was fixed before merge, as recorded in the project log.

**Findings:**
- Missed scope: Seeded `CatalogItem` rows all set `supplier_sku=None`, so the requested links from each supplier SKU to its canonical item are absent. The reset implementation also deletes by broad parent/tenant selectors, including all `TenantSettings` for the tenant, rather than only rows owned by the seed; a tenant customization or manually added child linked to a seeded parent can be removed.
- Deferred: none found
- Regression: none found
- Backlogged: none found
- Unverified: The idempotency test compares counts for only six models (`Supplier`, `CanonicalItem`, `SupplierQuote`, `Contract`, `Negotiation`, and `SavingsEvent`), not contacts, packs, catalog items, observations, invoices/lines, RFQs/lines, quote lines, negotiation messages, or settings. Consequently the spec's full-table no-duplicate claim and reset safety claim were not proven by the recorded test run.

**Evidence:** [PR #352](https://github.com/ledgercross-team/APRON/pull/352), commit `d45c4c0`; `apps/api/app/seed/harbor_fresh.py:945-975,1183-1207,1393-1456`; `apps/api/tests/api/test_seed.py:50-71`; `docs/product-mock.html:101-184`; `LOG.md:130-132`.

## E06: Jobs and worker

## #198: feat(api): job table with enqueue, SKIP LOCKED dequeue, retries and idempotency keys
**Epic:** E06 - Jobs and worker
**Spec:** plan/issues/050.md
**PR:** #333 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** A Postgres-backed `job` table and queue primitives with idempotent enqueue, `FOR UPDATE SKIP LOCKED` dequeue, stale-lock reclaim, exponential retry through five attempts, 4 KB error truncation, and `job.failed`/`job.dead` audit rows. The issue also required the nullable `tenant_id`/cross-tenant worker exemption and named API/concurrency tests.
**Shipped:** PR #333 added `Job`, migration `0006`, `enqueue`, `dequeue`, `complete`, `fail`, the `job` exemption, and seven named tests. The PR body records the queue tests passing, the two-worker test repeated 10 times, and the corrected root-relative RLS checker passing; current `main` has no later commit modifying these queue paths. CI's API, lint, pooled-RLS, web, web-image, and title checks passed, while `doppler-wiring` was skipped.

**Findings:**
- Missed scope: `fail()` does not write the required `job.failed`/`job.dead` audit row for a valid global job with `tenant_id=None`: `_audit_failure()` returns when neither tenant context nor `tenant_id_var` exists (`apps/api/app/jobs/queue.py:111-117`). `AuditLog.tenant_id` is non-null, so this is an unresolved design gap, and no queue test asserts either audit event.
- Deferred: none found
- Regression: none found
- Backlogged: No tracking issue found for the global-job audit design required by the spec
- Unverified: The spec's exact RLS Verify command points to nonexistent `apps/api/scripts/check_rls.py` (`plan/issues/050.md:35-40`); the PR used the valid `../../scripts/check_rls.py`, so the equivalent check did run. The named RLS test only checks the exemption text, not cross-role isolation; this table is intentionally exempt, so `signals/rls-role-bypasses-rls.md` does not invalidate the exemption claim.

**Evidence:** [PR #333](https://github.com/ledgercross-team/APRON/pull/333), commit `ca38f53`; `plan/issues/050.md:15-18,26-45`; `apps/api/app/jobs/queue.py:111-165`; `apps/api/app/models/audit.py:14-18,88-95`; `apps/api/tests/api/test_job_queue.py:171-175`; `scripts/check_rls.py`; `signals/rls-role-bypasses-rls.md`; `LOG.md` 2026-09-10 entry for #198.

## #199: feat(api): worker process entrypoint with handler registry, tenant context and graceful shutdown
**Epic:** E06 - Jobs and worker
**Spec:** plan/issues/051.md
**PR:** #338 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** `python -m app.worker` was to poll registered jobs, run tenant jobs inside `with_tenant`, renew locks, heartbeat every 30 seconds, handle unknown jobs, and drain on SIGTERM within 25 seconds, failing timed-out jobs for retry and exiting 0. The issue required seven fake-handler tests plus a compose-stack/noop verification.
**Shipped:** PR #338 added the typed registry, worker loop, per-job sessions, tenant context, Sentry failure capture, lock renewal, heartbeat upsert, shutdown drain/requeue, noop entrypoint handler, migration, and seven tests. Its body records the tests, manual noop completion, heartbeat writes, and lint/mypy/RLS checks; current `main` has no later commit modifying the worker paths. CI's API, lint, pooled-RLS, web, web-image, and title checks passed, while `doppler-wiring` was skipped; the PR also disclosed ten unrelated pre-existing RLS test failures.

**Findings:**
- Missed scope: The unknown-handler branch directly sets `dead` and commits (`apps/api/app/jobs/worker.py:113-122`) instead of calling queue `fail()`, so it emits no required `job.dead` audit row. The named `test_unknown_job_name_marked_dead` checks only status and error (`apps/api/tests/api/test_worker.py:132-141`), not the audit event.
- Deferred: none found
- Regression: none found
- Backlogged: No tracking issue found for auditing unknown-handler dead letters
- Unverified: The required process Verify run records `exit 124`, not the specified exit 0, because GNU `timeout` reports 124 after signaling its child even though the worker logs graceful shutdown (`plan/issues/051.md:39-50`; PR #338 Verify body). The tenant-context test asserts only `current_setting` on the ordinary `db` fixture (`apps/api/tests/api/test_worker.py:106-129`), not cross-tenant RLS with `tests/rls/probe.py`; the superuser/BYPASSRLS caveat in `signals/rls-role-bypasses-rls.md` therefore leaves any implied isolation unproven.

**Evidence:** [PR #338](https://github.com/ledgercross-team/APRON/pull/338), commit `73f557f`; `plan/issues/051.md:11-23,30-50`; `apps/api/app/jobs/worker.py:107-141`; `apps/api/app/worker.py:18-43`; `apps/api/app/models/worker_heartbeat.py:11-22`; `apps/api/app/migrations/versions/20260910_0007_worker_heartbeat.py:20-45`; `apps/api/tests/api/test_worker.py:106-141`; `signals/rls-role-bypasses-rls.md`; `LOG.md` 2026-09-10 entries for #199.

## E09: Inbound email

## #221: feat(integrations): Microsoft Graph client (superseded by Nylas 2026-09-10)
**Epic:** E09 - Inbound email
**Spec:** plan/issues/073.md
**PR:** NONE; intentionally closed as superseded; the replacement mailbox path shipped in PR #341
**Status:** Superseded/dropped

**Spec asked for:** The final spec explicitly superseded the original Graph-client deliverable and asked for no work after the Nylas decision. It records the replacement bar as a tenant-RLS `mailbox_connection`, `/mailboxes` routes, and `sync_mailbox` built against Nylas, with no Graph client or Microsoft delta query.
**Shipped:** PR #341 added the typed Nylas client, mailbox model/migration, connect/callback/folder/disconnect routes, sync job and worker handler behind `NYLAS_ENABLED`. The mailbox isolation test uses the dedicated `NOSUPERUSER NOBYPASSRLS` probe role, so this replacement's RLS claim is genuinely exercised rather than riding the API superuser. The replacement PR's API, lint, pooled-RLS, web, web-image, and title checks passed, with only `doppler-wiring` skipped; current `main` has no later code regression.

**Findings:**
- Missed scope: none relative to the final superseded spec; the absent Graph client/delta query is an intentional product decision documented in #175/#027, not an accidentally dropped implementation.
- Deferred: Microsoft mailbox support was deliberately dropped under #175/#027; customers use forwarding and no Graph follow-up is planned. Nylas account setup was moved to open issue #342.
- Regression: none found; later #344 only propagated the intentional no-Entra/Nylas-only decision through config and docs.
- Backlogged: Open #342 still covers creating the Nylas app/add-on/connector, setting credentials and connecting one real mailbox; `NYLAS_ENABLED` remains false in `docs/integrations/nylas.md:21-30,55-72`.
- Unverified: The provider path is not live-verified: PR #341 uses mocked Nylas transports and the real account does not yet exist, as explicitly recorded in #342. This is an intentional staged follow-up, not a missing test of the superseded issue; the replacement's cross-role RLS test is real (`apps/api/tests/api/test_mailboxes.py:361-415`).

**Evidence:** [Issue #221](https://github.com/ledgercross-team/APRON/issues/221) supersession comments; [PR #341](https://github.com/ledgercross-team/APRON/pull/341), commit `87f3511`; `plan/issues/073.md:1-12`; `apps/api/app/integrations/nylas.py:1-12`; `apps/api/app/migrations/versions/20260910_0007_mailbox_connection.py:20-65`; `apps/api/tests/api/test_mailboxes.py:107-134,361-415`; `docs/integrations/nylas.md:21-30,55-72`; open [issue #342](https://github.com/ledgercross-team/APRON/issues/342); `LOG.md` 2026-09-10 entries; `signals/rls-role-bypasses-rls.md` (caveat does not apply to the probe-backed mailbox test).

## #222: feat(integrations): Gmail OAuth scaffold (superseded by Nylas 2026-09-10)
**Epic:** E09 - Inbound email
**Spec:** plan/issues/074.md
**PR:** NONE; intentionally closed as superseded; Gmail access is provided through the Nylas path in PR #341
**Status:** Superseded/dropped

**Spec asked for:** The final spec superseded the direct `GmailClient`, Google OAuth settings, history-ID sync, seven-day gap fallback, and direct Gmail tests. The replacement is the shared `/mailboxes` and `sync_mailbox` path with `NYLAS_ENABLED`, no `GMAIL_ENABLED`, and no APRON-held provider token.
**Shipped:** PR #341 supplies Google mailbox access through Nylas hosted auth, stores only `grant_id`, pages folder messages with a Nylas cursor, and queues idempotent ingest jobs. Its unit/API tests cover the Nylas client, routes, sync paging and duplicate behavior, including a real probe-role mailbox RLS test; `docs/integrations/gmail.md` records that the old direct client and verification were intentionally abandoned. CI's API, lint, pooled-RLS, web, web-image, and title checks passed, with `doppler-wiring` skipped.

**Findings:**
- Missed scope: none relative to the final superseded spec; no direct `GmailClient`, `historyId`/`delta_link` branch, or `test_gmail.py` shipped by design.
- Deferred: Direct Gmail OAuth and Google verification were intentionally replaced by Nylas; Nylas account setup was moved to open #342.
- Regression: none found; #344's removal of direct Google settings and change to `NYLAS_ENABLED` is the intended supersession, not a regression.
- Backlogged: #342 tracks the Nylas account, connector, credentials and end-to-end mailbox setup. Separately, `docs/integrations/gmail.md:30-33` identifies deleting the now-unused Google OAuth client and removing its Doppler secrets, but no dedicated tracking issue for that security cleanup was found.
- Unverified: The direct Gmail Verify/test suite was never run because that implementation was dropped; the replacement tests use mocked Nylas responses and live mailbox access remains off (`NYLAS_ENABLED=false`) pending #342. The old Google client is documented as never submitted for verification, so no claim of direct Gmail production readiness was made.

**Evidence:** [Issue #222](https://github.com/ledgercross-team/APRON/issues/222) supersession comments; [PR #341](https://github.com/ledgercross-team/APRON/pull/341), commit `87f3511`; `plan/issues/074.md:1-14,37-50`; `apps/api/app/jobs/sync_mailbox.py:1-118`; `apps/api/tests/api/test_mailboxes.py:361-415`; `docs/integrations/gmail.md:1-5,26-33,62-70`; `docs/integrations/nylas.md:21-30,55-72`; open [issue #342](https://github.com/ledgercross-team/APRON/issues/342); `LOG.md` 2026-09-10 entries; `signals/rls-role-bypasses-rls.md`.

## E14: Web foundation and ledger screens

## #169: feat(web): Better Auth client, sign-in and sign-up screens, organization switcher, protected routes and auth header on API calls
**Epic:** E14 - Web foundation and ledger screens
**Spec:** plan/issues/021.md
**PR:** #326 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** A Better Auth React client with organization and JWT plugins, owned sign-in/sign-up/verification/password/invitation/organization screens, an active-organization route guard, and a typed API client that requests a fresh JWT for every call. It also required 401 sign-out and redirect behavior, 403 problem-title rendering without sign-out, four named Vitest tests, and three real seeded-stack Playwright auth tests.
**Shipped:** PR #326 added `authClient`, `useRole`, `isAdmin`, and `guardState`, all seven auth routes, the organization switcher and user menu in `AppShell`, the root session/organization guard, and `getToken: () => authClient.token()` wiring. The four named unit tests are present and the PR reported 15 web tests, build, and `make check` passing; current main retains the implementation, with later #341 adding the signed-out `/` and `/privacy` exceptions and #343 adding the Mailboxes nav link. GitHub checks were green for lint, title, api, rls-pooled, and web, while `doppler-wiring` was skipped.

**Findings:**
- Missed scope: The shared API error path handles only 401. `handleApiError` and the API response hook have no 403 branch, and there is no test that renders a 403 problem-detail title without signing out; only the later mailbox screen has page-specific error formatting.
- Deferred: The required real Playwright `specs/auth.spec.ts` run was explicitly deferred in PR #326 because no local Docker daemon was available; no follow-up issue for running it was found.
- Regression: No current regression remains, but the original #326 guard omitted `/` and `/privacy` from `PUBLIC_PATHS`, so signed-out visitors were redirected from both; later commit `87f3511` (#341) repaired this and added regression tests.
- Backlogged: No tracking issue was found for the missing 403 behavior or the deferred real-stack auth run; both remain gaps beyond the four unit tests.
- Unverified: The PR's e2e command never ran, and CI's web job runs only typecheck, lint, and Vitest, not Playwright. The 403 requirement is also unverified and absent from the named tests; `doppler-wiring` was skipped.

**Evidence:** PR #326 https://github.com/ledgercross-team/APRON/pull/326; merge `827c180`; `apps/web/src/lib/auth.ts:1-59`, `apps/web/src/lib/authRedirect.ts:32-39`, `apps/web/src/lib/apiClient.ts:12-19`, `apps/web/src/lib/query.ts:5-11`, `apps/web/src/lib/auth.test.tsx:21-98`, `apps/web/src/routes/__root.tsx:40-111`; later `87f3511` and `6de2aa5`; `LOG.md:87-89` and `LOG.md:102-104`.

## E18: Hosting, release and operations

## #282: chore(infra): production Postgres service on Dokploy with app and migrate roles, URLs and migration step
**Epic:** E18 - Hosting, release and operations
**Spec:** plan/issues/134.md
**PR:** #353 (merged 2026-09-14)
**Status:** Partially delivered

**Spec asked for:** Provision staging and production Postgres with `apron_migrate` owning the database and `apron_app` as a non-owner, non-BYPASSRLS runtime role, enable pgvector, put the direct and pooled URLs in Doppler, decide and implement the migration path and pooling, and record the operations runbook. The issue required real seeded-database checks proving `apron_app` sees zero rows without tenant context and a successful migration through the chosen path.
**Shipped:** PR #353 added a fresh-volume bootstrap script, Alembic revision `0189_roles_and_grants`, a transaction-mode pgbouncer service/config, and `docs/runbooks/database.md`; it also fixed the bootstrap's role-password interpolation and ownership-reassignment defects in `2c8b49a`. A fresh local pgvector container, local Alembic upgrade, and migration unit tests were recorded as passing, but the runbook explicitly says the in-stack `migrate` service is not present and the production/staging bootstrap and Doppler secrets were not applied. GitHub checks were green for lint, title, api, rls-pooled, web, and web-image, with `doppler-wiring` skipped; the PR's local `make check` still ended with the live-DB RLS check failing because `DATABASE_URL` was unset.

**Findings:**
- Missed scope: The actual staging and production roles, vector extension, and `DATABASE_URL`/`DATABASE_URL_POOLED` values were not provisioned; the issue comment states both existing volumes predate `init-prod.sh`, so deployed traffic still uses superuser `apron`. The selected in-stack migration path was only documented: no `migrate` service exists in this repository, and the separate #281 API/worker stack still has to wire access to the pgbouncer service.
- Deferred: Live bootstrap and the five Doppler secrets were explicitly left as operator work; the migration service is deferred to open #281 and its deploy trigger to open #285.
- Regression: None found after merge `8ed8a8b`; `git log` shows no later change to the roles migration, bootstrap, pgbouncer config, compose file, or database runbook.
- Backlogged: Open #280 still owns backups, restore drill, and the dump-role correction. The runbook currently says `apron_migrate` can take a complete `pg_dump`, but the #282 issue comment records that this is false with FORCE RLS and must be corrected before #280. Shared-network reachability for pgbouncer also remains to be resolved by #281 because `web.compose.yml:86-112` attaches pgbouncer only to the compose-private `default` network while the API/worker stack is separate.
- Unverified: None of #282's Verify commands ran against deployed staging or production. The PR's shown SQL checks connect as superuser `apron`; CI's `rls-pooled` job is the generic dedicated probe-role suite, not an `apron_app` deployment check. `signals/rls-role-bypasses-rls.md` records that ordinary dev/CI API traffic uses superuser `apron`, so its green endpoint tests do not prove deployed RLS; the issue comment's asserted seeded `apron_app` check has no command output or CI artifact.

**Evidence:** PR #353 https://github.com/ledgercross-team/APRON/pull/353; merge `8ed8a8b`, fix `2c8b49a`; `infra/postgres/init-prod.sh:1-66`, `infra/dokploy/web.compose.yml:64-112`, `apps/api/app/migrations/versions/20260914_0189_roles_and_grants.py:26-64`, `apps/api/tests/unit/test_roles_and_grants_migration.py:13-78`, `docs/runbooks/database.md:133-165`, `docs/runbooks/database.md:249-317`; issue comment https://github.com/ledgercross-team/APRON/issues/282#issuecomment-5658779791; open issues #280, #281, #285; `LOG.md:106-108`; `signals/rls-role-bypasses-rls.md:10-14`.

## #283: chore(infra): Cloudflare R2 buckets and CORS for presigned browser PUT
**Epic:** E18 - Hosting, release and operations
**Spec:** plan/issues/135.md
**PR:** #331 (merged 2026-09-10)
**Status:** Partially delivered

**Spec asked for:** Create `apron-staging` and `apron-production` R2 buckets with per-bucket read/write/delete tokens and Doppler names, apply browser CORS for the staging and production web origins, enable object versioning or build a documented backup-copy fallback, and write the storage runbook. The done criteria required real browser uploads on preview/staging and an executed recovery check.
**Shipped:** PR #331 committed `infra/r2-cors.json` with the requested origins, PUT/GET/HEAD methods, headers, ETag exposure, and 3600-second max age, plus a 228-line runbook covering key layout, token scope, Doppler names, CORS application, versioning/fallback instructions, no lifecycle rules, private reads, and recovery steps. Local JSON/title/boundary/make checks and GitHub lint, title, api, rls-pooled, web, and web-image checks passed; `doppler-wiring` was skipped. No Cloudflare or Doppler state was changed by the PR.

**Findings:**
- Missed scope: The buckets, scoped API tokens, Doppler entries, applied CORS, object versioning, and no-lifecycle configuration were not provisioned; the repository contains only policy/runbook text and no Cloudflare/IaC provisioning. The required presigned PUT/browser 200 checks and recovery drill were not executed, and the documented backup-bucket fallback has no worker cron implementation.
- Deferred: PR #331 explicitly marks all human Cloudflare/Doppler provisioning, CORS listing, presigned upload, browser upload, and recovery checks as pending; no separate tracking issue for completing them was found.
- Regression: None found; `git log` shows no later change after `1f3b209` to `infra/r2-cors.json` or `docs/runbooks/storage.md`.
- Backlogged: Open #280 / `plan/issues/132.md` still owns the restore drill and depends on R2 versioning; open #176 still owns application retention deletion rather than a Cloudflare lifecycle rule.
- Unverified: `wrangler r2 bucket cors list apron-staging` has no recorded output, and there is no evidence of either bucket existing, tokens working, Doppler secrets being set, versioning enabled, a staging presigned PUT returning 200, a browser network PUT returning 200, or a deleted-object recovery. CI had no Cloudflare credentials and skipped `doppler-wiring`.

**Evidence:** PR #331 https://github.com/ledgercross-team/APRON/pull/331; merge `1f3b209`; `infra/r2-cors.json:1-26`, `docs/runbooks/storage.md:47-228`; PR Verify section's explicit “PENDING human provisioning checks”; `loops/issue-runner/README.md:104-106`; open #176, #280, and `plan/issues/132.md`.

