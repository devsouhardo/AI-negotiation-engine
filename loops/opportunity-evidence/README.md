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
#235 (feat(api): evidence model, evidence links and builder API) merged as PR #405. Next: #236 (baseline price selection rules), still blocked on jabir02's #231.

## Backlog
- [x] #235 feat(api): evidence model, evidence links and builder API — merged PR #405; unblocks jabir02's #238 and #242
- [ ] #236 feat(api): baseline price selection rules (layer 3, blocked on jabir02's #231 + closed prereqs)
- [ ] #237 feat(api): cheaper-quote opportunity detector (layer 4, blocked on #236 + jabir02's #229/#230; #235 now closed)
- [ ] #241 feat(api): opportunity model, scan job and API (layer 5)
- [ ] #243 feat(api): do-not-cite enforcement in the evidence builder (layer 6, blocked on jabir02's #242; #235 now closed)

## Evidence & analysis
[[parallel-worktrees-share-dev-postgres]] — this run's shared-Postgres collision (twice: first #248's migration, then #217's) hit this loop's worker directly.

## Metrics
`metrics/`: TBD. Candidate: issues shipped per run, CI red-to-green cycles per PR.

## Timeline
2026-09-15 | test run: dispatched #235 to an Orca claude/sonnet-high-effort worker (worktree `issue-235`, orchestration run `run_681be5edf596`) as part of a 4-way parallel layer-0 dispatch alongside #215/#217/#248 (each a separate epic loop). Worker delivered cleanly: `evidence`/`evidence_link` tables with tenant RLS plus a database-level delete-guard trigger (`source_id` is polymorphic, no FK possible), `services/evidence.py` (create/link/build_chain), GET-only `/evidence` routes. Rebased its migration's `down_revision` twice as #248's then #217's migrations landed ahead of it, and fixed one CI-caught stale `apps/web/src/api/types.ts`. All 12 named tests plus ruff/mypy/boundaries/check_rls green, `make check` green, PR #405 merged (squashed), issue closed.
