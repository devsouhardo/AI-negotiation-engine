---
kind: domain
domain: opportunity-evidence
status: active
goal: Ship every issue under Epic #140 (Opportunity engine, evidence and contracts) from docs/roadmaps/sou-hardo.md and plan/issues.yaml, one PR per issue.
cadence: manual
---

# opportunity-evidence: Epic #140 issue runner

Consumes: open GitHub issues under Epic #140 that are unblocked per `docs/roadmaps/sou-hardo.md` layer ordering.
Produces: one merged PR per issue, title equal to the issue title, body ending `Closes #n`.

## Current focus
#245 (contract renewal/expiry alerts) implemented on branch `feat/245-contract-renewal-and-expiry-alerts`, not yet PR'd (coordinator opens the PR). #235 merged as PR #405. #236 (baseline price selection rules) dispatched 2026-09-15 (run `run_40f7181219eb`, task `task_ed4621808d63`, dispatch `ctx_ce431005a9f6`, sonnet high effort). **BLOCKED, not merged — reported to user 2026-09-15.** The worker delivered `apps/api/app/rules/baseline.py` (15/15 unit tests, `select()` pure) but the issue's own Deliverables also require `apps/api/app/services/baseline.py::for_item` and rewiring `apps/api/app/routers/compare.py` to drop its "latest invoice" stub, plus 2 named API tests (`tests/api/test_compare_baseline.py`, 17 tests total per the issue's Verify block). The worker deferred those, reasoning jabir02's #233 (`GET /compare` per-RFQ endpoint) is still open with nothing to wire into — confirmed true: #233 is OPEN, no PR exists, `apps/api/app/routers/compare.py` does not exist on `main`. So #236's own spec has a premise gap: it assumes #233's stub already exists to replace, but #233 (a hard prerequisite in substance, though not listed in the roadmap's "Waits on" line) hasn't been built. PR #419 is open but not merged and does NOT close #236 — per the roadmap's hard rule (never close on partial credit) and the issue's own "Done when" checklist (compare.py stub removed, 17/17 tests, gloves-seed 0.520 via `GET /compare`), none of which are met yet. #237 stays blocked on #236's real completion, not just PR #419.

## Backlog
- [x] #235 feat(api): evidence model, evidence links and builder API — merged PR #405; unblocks jabir02's #238 and #242
- [x] #236 feat(api): baseline price selection rules — merged PR #419 (run_40f7181219eb / task_b2a8456c487f / ctx_a361a6d2c69a, sonnet high effort, reused worktree). `services/baseline.py::for_item` wired into `services/comparison.py`, replacing #233's interim fallback with the real rules-based `select()`; also found and fixed (coordinator-approved via ask) a real seed-data bug where `INV-8812` was unpaid in `harbor_fresh.py`, which under the already-correct strict paid-invoice rule would have resolved the gloves baseline to the wrong tier (0.470 PO instead of the issue-mandated 0.520 invoice). 17/17 named tests, full suite (600 api + 66 web/auth) green.
- [x] #240 feat(api): deterministic savings calculation (rules/savings.identified/agreed/realized) — merged PR #424 (run_40f7181219eb / task_013f9e4b72b9 / ctx_c32b2e1c5b52, sonnet high effort). Also shipped the migration + item schema/PUT endpoint for `declared_annual_volume`, both explicitly named in the issue's own Deliverables (not scope creep). 25/25 named tests including 6 hypothesis property tests, full suite (625 api + 60 web + 6 auth) green.
- [x] #237 feat(api): cheaper-quote opportunity detector — merged PR #425 (run_40f7181219eb / task_fca4a50fc0d7 / ctx_8d1d5c2bfba5, codex). Pure Decimal detect_cheaper.py; blocked/unverified candidates never emitted as opportunities. 15/15 tests including 100-example hypothesis properties.
- [ ] #241 feat(api): opportunity model, scan job and API (layer 5, blockers #237 now closed + jabir02's #238/#240 — #240 also closed, check #238)
- [ ] #241 feat(api): opportunity model, scan job and API (layer 5)
- [ ] #243 feat(api): do-not-cite enforcement in the evidence builder (layer 6, blocked on jabir02's #242; #235 now closed)
- [x] #245 feat(api): contract renewal and expiry alerts as review items — `rules/contract_dates.py::alerts_for` (pure), `jobs/contract_alerts.py` (cron 05:00, tenant-fanout via `with_tenant`), `review_item.audience` (migration `0281_review_item_audience`), `acknowledge`/`notice_sent` resolve actions. 6/6 named tests, full api+web suite green.

## Evidence & analysis
[[parallel-worktrees-share-dev-postgres]] — this run's shared-Postgres collision (twice: first #248's migration, then #217's) hit this loop's worker directly.

## Metrics
`metrics/`: TBD. Candidate: issues shipped per run, CI red-to-green cycles per PR.

## Timeline
2026-09-15 | test run: dispatched #235 to an Orca claude/sonnet-high-effort worker (worktree `issue-235`, orchestration run `run_681be5edf596`) as part of a 4-way parallel layer-0 dispatch alongside #215/#217/#248 (each a separate epic loop). Worker delivered cleanly: `evidence`/`evidence_link` tables with tenant RLS plus a database-level delete-guard trigger (`source_id` is polymorphic, no FK possible), `services/evidence.py` (create/link/build_chain), GET-only `/evidence` routes. Rebased its migration's `down_revision` twice as #248's then #217's migrations landed ahead of it, and fixed one CI-caught stale `apps/web/src/api/types.ts`. All 12 named tests plus ruff/mypy/boundaries/check_rls green, `make check` green, PR #405 merged (squashed), issue closed.
2026-09-27 | dispatched #245 (task `task_0a1a0b4885a3`, dispatch `ctx_172edfa9ed12`) directly on branch `feat/245-contract-renewal-and-expiry-alerts`, no worktree. Built `rules/contract_dates.py::alerts_for` (frozen `Alert`, pure date math: 30-day renewal window off `notice_deadline = expires_at - notice_days`, 45-day expiry window, `needs_review` constraints ignored, expired contracts return `[]`), `jobs/contract_alerts.py` (tenant-fanout job matching the `supplier_score.py` pattern, dedupe by `kind:contract_id:expires_at`, skips when a review item with that dedupe key already exists so a rerun never duplicates or overwrites a resolved item), migration `0281_review_item_audience` (down_revision confirmed via `alembic heads` = `0280_contract_review`, no collision), `review_item.audience` (buyer/admin, check constraint), and `acknowledge`/`notice_sent` resolve actions (no domain change, same as `discard` but resolves instead of dismisses). Regenerated `apps/web/src/api/types.ts` via the repo's own generator and fixed one web test fixture missing the new required `audience` field. 6/6 named tests, full api suite (1039 passed/6 skipped) and web suite (103 passed/1 skipped) green; `make check` green except the repo's `lint` target under this machine's bare `python3` (3.9.6, pre-existing, unrelated — `uv run python3 scripts/lint/boundaries.py` at 3.12 is clean).
