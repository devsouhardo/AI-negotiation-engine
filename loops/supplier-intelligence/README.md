---
kind: domain
domain: supplier-intelligence
status: active
goal: Ship every issue under Epic #137 (Supplier intelligence, price history and FX) from docs/roadmaps/sou-hardo.md and plan/issues.yaml, one PR per issue.
cadence: manual
---

# supplier-intelligence: Epic #137 issue runner

Consumes: open GitHub issues under Epic #137 that are unblocked per `docs/roadmaps/sou-hardo.md` layer ordering.
Produces: one merged PR per issue, title equal to the issue title, body ending `Closes #n`.

## Current focus
#215 (feat(api): supplier score v1 — deterministic weighted inputs, nightly recompute) dispatched to an Orca `codex` worker in worktree `issue-215`, orchestration run `run_681be5edf596`, coordinated from the main `sou-hardo` roadmap session. Tests-first, `make check`, PR, CI-green, merge — the worker owns implementation; this loop's README/Timeline/LOG.md entries stay coordinator-owned.

## Backlog
- [ ] #215 feat(api): supplier score v1 (deterministic weighted inputs) and nightly recompute — in flight, see Current focus
- [ ] Remaining Epic #137 issues not yet in `docs/roadmaps/sou-hardo.md`'s layer-0 through layer-13 lists (if any exist on the jabir02 side or a later milestone) — check `gh issue list` scoped to the epic before assuming this loop's backlog is exhaustive

## Evidence & analysis
(none yet)

## Metrics
`metrics/`: TBD. Candidate: issues shipped per run, CI red-to-green cycles per PR.

## Timeline
2026-09-15 | test run: dispatched #215 to an Orca codex worker (worktree `issue-215`, orchestration run `run_681be5edf596`) as part of a 4-way parallel layer-0 dispatch alongside #217/#235/#248 (each a separate epic loop). Worker flagged that loop/LOG ownership belongs to the coordinator, not the worker — confirmed and corrected via broadcast to all four workers. Awaiting worker_done.
