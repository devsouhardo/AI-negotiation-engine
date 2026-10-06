---
kind: domain
domain: supplier-intelligence
status: archived
goal: Ship every issue under Epic #137 (Supplier intelligence, price history and FX) from docs/roadmaps/sou-hardo.md and plan/issues.yaml, one PR per issue.
cadence: manual
---

# supplier-intelligence: Epic #137 issue runner

Consumes: open GitHub issues under Epic #137 that are unblocked per `docs/roadmaps/sou-hardo.md` layer ordering.
Produces: one merged PR per issue, title equal to the issue title, body ending `Closes #n`.

## Current focus
Done: Epic #137 is closed, and #401 shipped. History follows.

#215 (feat(api): supplier score v1 — deterministic weighted inputs, nightly recompute) merged as PR #407. Next: #401 (expose the weights through `PUT /tenant-settings`), then whichever Epic #137 issue is next ready per the roadmap.

## Backlog
- [x] #215 feat(api): supplier score v1 (deterministic weighted inputs) and nightly recompute — merged PR #407
- [x] #401 feat(api): expose supplier score weights through tenant_settings PUT — filed as a follow-up since #215's own Target scope correctly excluded #171's model/schema/router; blocked on #215 (closed)
- [x] Remaining Epic #137 issues (epic closed) not yet in `docs/roadmaps/sou-hardo.md`'s layer-0 through layer-13 lists (if any exist on the jabir02 side or a later milestone) — check `gh issue list` scoped to the epic before assuming this loop's backlog is exhaustive

## Evidence & analysis
[[parallel-worktrees-share-dev-postgres]] — this loop's #215 run is where the shared-Postgres collision between parallel worktrees was first hit and fixed.

## Metrics
`metrics/`: TBD. Candidate: issues shipped per run, CI red-to-green cycles per PR.

## Timeline
2026-09-15 | test run: dispatched #215 to an Orca codex worker (worktree `issue-215`, orchestration run `run_681be5edf596`) as part of a 4-way parallel layer-0 dispatch alongside #217/#235/#248 (each a separate epic loop). The codex worker surfaced several real, correctly-scoped integration gaps (seed data insufficient for the named band test, migration head needing a rebase, the job needing registration in `app/worker.py`) but, despite three rounds of explicit authorization to fix them itself, committed only the core files and reported `worker_done` asking the coordinator to finish integration. Coordinator took over directly: rewrote the seed-band test against a real per-test price/invoice/quote fixture through the actual `gather_inputs()` SQL (not a mock), added the `worker.py` registration, rebased the migration twice as #217 then #235 merged ahead of it, moved `supplier_score_history` into `app/models/` (a service-local `Table()` was invisible to the autogenerate-diff test) and added `score_weights` to the `TenantSettings` ORM model so the schema-diff test passed, regenerated `apps/web/src/api/types.ts`. Also discovered and fixed a real shared-Postgres collision affecting all four parallel worktrees — see [[parallel-worktrees-share-dev-postgres]]. `make check` and the full test suite (527 passed) both genuinely green; PR #407 opened, watched through CI (all green), merged. Issue closed.
2026-10-06 | sync (dogfood loop): backlog checked against GitHub; #401 closed and Epic #137 closed; archived.
