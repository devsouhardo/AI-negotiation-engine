---
kind: domain
domain: quote-comparison
status: archived
goal: Ship every issue under Epic #139 (Quote extraction, normalization and comparison) from docs/roadmaps/sou-hardo.md and plan/issues.yaml, one PR per issue.
cadence: manual
---

# quote-comparison: Epic #139 issue runner

Consumes: open GitHub issues under Epic #139 that are unblocked per `docs/roadmaps/sou-hardo.md` layer ordering. Every issue here was originally jabir02's on the cross-person split, but #233 was self-assigned to Sou-hardo since its blockers were all closed and it was the hard blocker on our own #234 (layer 4).
Produces: one merged PR per issue, title equal to the issue title, body ending `Closes #n`.

## Current focus
Done: Epic #139 is closed; #232 (PR #524), #233 and #234 all merged. History follows.

#233 merged PR #422 2026-09-15 (run `run_40f7181219eb`, task `task_0634e3410b0e`, dispatch `ctx_2a60f163ad21`, sonnet high effort). Hit a real infra gap on merge: the PR's branch predated #250/#255/#233-sibling merges and had a genuine conflict with `main.py` (both #255's approvals router and #233's compare router landed in the same import block) — GitHub silently never ran CI at all for a conflicting PR (0 check runs, 0 statuses, not even queued) rather than reporting a failed check, which looked like a stuck webhook until `mergeStateStatus: CONFLICTING` explained it. Fixed coordinator-side: rebased onto main, resolved the one-line import ordering, regenerated `apps/web/src/api/types.ts` via `pnpm gen:api` (byte-identical to git's auto-merge, confirming no drift), force-pushed, CI then ran and went green. This is a repo-wide lesson: **a PR CONFLICTING with main gets zero CI signal, not a failing one — check `mergeStateStatus` before assuming a stuck workflow.**
#234 (quote comparison screen) dispatched 2026-09-15 to a codex worker via orchestration: run `run_40f7181219eb`, task `task_85817ffcff6b`, dispatch `ctx_d34cc29f7e5b`, worktree `sou-hardo-234-compare-screen`. This is a screen issue, so the worker was briefed to run `/verify` (or drive a real browser manually) before opening its PR, not just Vitest.

## Backlog
- [x] #232 feat(api): purchase request to RFQ creation and RFQ email draft (autonomy level 1) — PR #524 merged; was open with CI green on 57865f1 (run `run_790e8781f80a`, tasks `task_418c682fc3a8` + follow-up `task_b53bc11e2e82`, sonnet high). Awaiting review/merge.
- [x] #233 feat(api): quote comparison API per RFQ and per canonical item — merged PR #422; unblocked #234 and the rest of #236
- [x] #234 feat(web): quote comparison screen — merged PR #423 (run_40f7181219eb / task_85817ffcff6b, codex; retried once on `ctx_3d2129d05a8c` after the first attempt's CORS escalation). Real-browser verification via Chromium confirmed normalized/raw toggle, blocked reasons, inputs table, true-black rendering, no console/network findings once #427 (CORS fix) landed. Named e2e spec (`e2e/flows/compare.spec.ts`) was written but cannot execute until #291 builds `apps/api/app/routers/testing.py` — structural, applies to every web-screen issue before #291, not a defect. A second environment gap (stale `normalize_observations` job idempotency key blocking repeat manual pack-confirmation verification) recorded as [[normalize-job-idempotency-blocks-repeat-local-verification]], not fixed (out of scope, didn't block the actual verification). Coordinator also fixed a real type gap on merge: the branch predated #236's `CompareBaseline.observation_id`/`Comparison.baseline_reason` schema additions, breaking `tsc`.

## Evidence & analysis
None yet.

## Metrics
`metrics/`: TBD. Candidate: issues shipped per run, CI red-to-green cycles per PR.

## Timeline
2026-09-15 | test run: dispatched #233 to a sonnet-high-effort worker (worktree `sou-hardo-233-compare-api`, orchestration run `run_40f7181219eb`, alongside #255 under `negotiation-copilot`) after self-assigning the issue off jabir02, since it had sat open with all blockers closed and was itself the premise gap blocking #236 (opportunity-evidence loop) and #234 (this epic). Run in progress at time of this loop's creation; outcome to be recorded on the next Timeline entry.
2026-09-27 | #232 run: sonnet worker built RFQ creation + per-supplier mailto drafts tests-first (7 named tests red then green; coordinator had to redirect it once, it wrote implementation before the test file, and again to capture the red run with implementation stashed). Coordinator review caught two real defects before merge: (1) the invented-number gate used substring containment, so a model-invented "5" passed whenever "0.52" or "500" was in the source; fixed to whole-token set against the buyer's notes only, with a unit test; (2) #522 landed a migration on the same parent, giving two Alembic heads and failing contract/rls-pooled/cross-tenant-fuzz. The cross-tenant sweep also requires every new route in its PATH_PARAM_TABLE. Seed gained a fourth gloves catalog supplier (Crestline) so the done-when holds; e2e stayed green. PR #524, all 11 checks green.
2026-10-06 | sync (dogfood loop): backlog checked against GitHub; #232 (PR #524) merged and Epic #139 closed; archived.
