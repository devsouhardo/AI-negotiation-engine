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
#235 (feat(api): evidence model, evidence links and builder API) dispatched to an Orca `claude`/sonnet high-effort worker in worktree `issue-235`, orchestration run `run_681be5edf596`. Flagged high-effort in the roadmap because this is the evidence firewall's foundation — every later E11/E12 issue writes through this module, so a schema gap here (e.g. evidence without a real source) is expensive rather than merely annoying. Tests-first, `make check`, PR, CI-green, merge — the worker owns implementation; this loop's README/Timeline/LOG.md entries stay coordinator-owned.

## Backlog
- [ ] #235 feat(api): evidence model, evidence links and builder API — in flight, see Current focus
- [ ] #236 feat(api): baseline price selection rules (layer 3, sou-hardo's, blocked on #231 jabir02's + closed prereqs)
- [ ] #237 feat(api): cheaper-quote opportunity detector (layer 4, sou-hardo's, blocked on #236 + jabir02's #229/#230 + #235)
- [ ] #241 feat(api): opportunity model, scan job and API (layer 5, sou-hardo's)
- [ ] #243 feat(api): do-not-cite enforcement in the evidence builder (layer 6, sou-hardo's, blocked on #235 + jabir02's #242)
- [ ] Unblocks jabir02's #238 and #242 once #235 closes — see docs/roadmaps/sou-hardo.md

## Evidence & analysis
(none yet)

## Metrics
`metrics/`: TBD. Candidate: issues shipped per run, CI red-to-green cycles per PR.

## Timeline
2026-09-15 | test run: dispatched #235 to an Orca claude/sonnet-high-effort worker (worktree `issue-235`, orchestration run `run_681be5edf596`) as part of a 4-way parallel layer-0 dispatch alongside #215/#217/#248 (each a separate epic loop). Awaiting worker_done.
