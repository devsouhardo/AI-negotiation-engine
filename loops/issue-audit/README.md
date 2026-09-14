---
kind: domain
domain: issue-audit
status: paused
goal: Audit every closed-as-completed GitHub issue's actual implementation against its spec, and record what was missed, deferred, regressed, backlogged, or left unverified.
cadence: manual
---

# issue-audit: closed-issue implementation audit

Consumes: the 46 issues closed with reason `COMPLETED` (of 175 total closed; 129 were closed `NOT_PLANNED` and are out of scope), their spec bodies in `plan/issues.yaml`/`plan/issues/`, their merged PRs, current `main`, and existing knowledge (`LOG.md`, `signals/`).
Produces: one report doc, `docs/audits/closed-issue-audit-2026-09.md`, with a detailed section per issue: what shipped, what the spec asked for, and any gap (missed scope, deferred-to-later, regression introduced by a later change, backlogged follow-up, or claims never actually verified by a real test/CI run).

## Current focus
First and only planned run: dispatch one investigation worker per epic (E01, E02, E03, E04, E06, E09, E14, E18) over the 46 completed issues, each worker diffing the issue's spec against its merged PR and current `main`, then assemble the single mega-doc.

## Backlog
- [x] Scope the audit: 175 closed issues total, 129 `NOT_PLANNED` excluded, 46 `COMPLETED` in scope, single mega-doc output, one-time run (confirmed with user 2026-09-14)
- [x] Dispatch per-epic investigation workers (codex via orchestration): 7 workers, run `run_d797684a4e7b`, all succeeded
- [x] Assemble `docs/audits/closed-issue-audit-2026-09.md` from worker findings
- [x] Cross-check systemic findings already on record (e.g. [[rls-role-bypasses-rls]]) against every issue they touch, rather than re-discovering them per issue: folded into the doc's "Cross-cutting findings" section
- [x] Deliver report to user
- [x] Trim the audit doc to only the 39 issues with a real finding, dropping the 7 fully-delivered ones (#149, #151, #152, #178, #179, #181, #187) since they need no attention
- [x] Write `docs/audits/closed-issue-audit-fix-roadmap-2026-09.md`: phase every finding into decisions-needed, parallel-safe fixes, the chained migration cluster, the dedicated RLS-role effort, and ops-only actions
- [ ] Not part of this loop's scope, but surfaced and worth a human decision: open a tracking issue for the #180/#353 append-only DELETE-privilege regression, the orphaned #167/#168 `auth.denied` deferral, and the never-applied #160 branch protection (see doc's cross-cutting findings 1-6)
- [x] Verification pass over the workers' own output: re-checked every cited SHA for existence and `main` ancestry, reproduced all 9 cross-cutting findings from source, and read the load-bearing per-issue claims directly out of the files. Found 3 real errors plus 1 citation-hygiene issue; corrected both docs in place and reclassified #308
- [ ] Not yet done: actually dispatching Phase 1's 8 parallel fix workers, or Phase 2's migration-cluster worker, described in the roadmap. The roadmap is a plan, not executed work.

Status set back to `paused`: the audit and its roadmap are both one-time deliverables per the user's explicit scope choice, not a recurring loop. Revisit only if asked to re-audit a future batch of closed issues, or to actually execute the roadmap's phases.

## Evidence & analysis
[[rls-role-bypasses-rls]]: Postgres role `apron` used in dev/CI is a superuser with BYPASSRLS, so RLS has never been exercised by ordinary endpoint tests for any issue that claims an RLS policy as a deliverable (#161, #163-168, #178-189, #198 and others). Load-bearing for this audit: any issue whose "done" claim rests on an RLS test passing is unverified by that fact alone, independent of the issue's own code quality.

`docs/audits/closed-issue-audit-fix-roadmap-2026-09.md`: the fix plan for every finding in the audit doc, phased by dependency (decisions needed, parallel-safe fixes, the chained Alembic migration cluster, the dedicated RLS-role effort, and ops-only actions).

## Metrics
None: this is a one-time qualitative audit, not a recurring measured loop.

## Timeline
2026-09-14 | scoped the audit with the user (46 completed issues, single mega-doc, one-time run); read `signals/rls-role-bypasses-rls.md` and `LOG.md` for already-known findings before dispatching workers.
2026-09-14 | ran the audit: 7 codex workers dispatched in parallel via Orca orchestration (run `run_d797684a4e7b`, one per epic, E04 and the E06/E09/E14/E18 tail split further for balance), each independently diffing its batch's issues against spec, merged PR, current `main`, git history, `LOG.md` and `signals/`. All 7 succeeded (one hit a transient Orca pane-binding glitch on its `worker_done` and self-recovered by rebinding and resending). Result: of 46 completed issues, only 7 (15%) were fully clean; 26 partially delivered, 4 regressed, 4 unverified, 5 cleanly superseded/dropped. Assembled `docs/audits/closed-issue-audit-2026-09.md` with 9 cross-cutting findings (systemic RLS-bypass-role gap, unapplied branch protection, a live WEB_DOMAIN routing regression, a live append-only DELETE-privilege regression, commit-hygiene violations, an orphaned audit-log deferral, constraint-naming drift, two "done" infra issues with no provisioned cloud resources, and the clean Nylas pivot). Loop paused after this one-time run per the user's explicit scope choice.
2026-09-14 | follow-up per user request: trimmed the audit doc down to the 39 issues with a real finding (dropped the 7 fully-delivered ones since they need no action), and wrote `docs/audits/closed-issue-audit-fix-roadmap-2026-09.md`. The roadmap's central finding is that Alembic's history is linear (one head, `0189_roles_and_grants`, confirmed via `alembic heads`), which is why 9 of the migration-touching findings (#161, #168, #180, #182, #184, #185, plus #189's seed fix riding along) are bundled into one sequential worker rather than parallelized, while 7 other fixes with zero file overlap (#150/#158/#163 config+guard, #154/#157 CI+pre-commit, #169 web 403, #183 quote line-type, #188 default-site, #171/#186/#166 test rigor, #170/#173/#282 docs) can run as one parallel wave. The systemic RLS-role swap (dev/CI superuser to real non-bypass role) is called out as its own dedicated, non-parallel effort sequenced last because of its full-suite blast radius, and 6 ops-only items (branch protection, prod DB roles, R2 buckets, staging Sentry proof, Google OAuth cleanup, live Playwright run) are flagged as needing a human with real credentials rather than a coding worker. Nothing in the roadmap has been executed yet.
2026-09-14 | verification pass over the workers' own findings, at the user's request, rather than trusting them. Method: extracted every commit SHA cited in the audit doc and tested each for existence and `git merge-base --is-ancestor ... HEAD`; reproduced all 9 cross-cutting findings from source; read the subtle per-issue claims (false-positive tests, missing defaults, missing FKs, job-audit gaps, regex scope, constraint names) directly out of the files; and confirmed all 7 referenced follow-up issues are genuinely open. The SHA-ancestry sweep is what caught the main error: 3 of 41 cited SHAs are not on `main`, and while the audit correctly flagged one (`c5f291c`, the Entra guide), it had silently treated `f58a43f` as merged. That commit lives only on the unmerged branch for open issue #284, so #308's "WEB_DOMAIN was reverted by #353" regression claim was false; the hardcoded auth-router host is instead an original, never-fixed defect from #308, with the one-line fix already written and waiting on that branch. Two further errors: `{owner}/{repo}` in `scripts/protect_main.sh` is valid `gh api` placeholder syntax, not the defect #160 claimed (verified empirically), and #150's `ALLOW_UNSCOPED` citations are a deliberate guard-bypass toggle rather than a config-boundary violation. `2c8b49a` in #282 is a pre-squash branch SHA whose content did reach main, citation hygiene only. Corrected both docs in place, reclassified #308 from Regressed to Partially delivered (tally now 27/3/4/5), added a "Verification pass" section to the audit, and added roadmap Track H for the auth-router fix the misdiagnosis had caused the roadmap to omit entirely.
