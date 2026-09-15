---
kind: domain
domain: inbound-email
status: active
goal: Ship every issue under Epic #138 (Inbound email) from docs/roadmaps/sou-hardo.md and plan/issues.yaml, one PR per issue.
cadence: manual
---

# inbound-email: Epic #138 issue runner

Consumes: open GitHub issues under Epic #138 that are unblocked per `docs/roadmaps/sou-hardo.md` layer ordering.
Produces: one merged PR per issue, title equal to the issue title, body ending `Closes #n`.

## Current focus
#217 (feat(integrations): inbound email endpoint with HMAC, idempotency by Message-ID, raw .eml to storage) dispatched to an Orca `claude`/sonnet high-effort worker in worktree `issue-217`, orchestration run `run_681be5edf596`. Flagged high-effort in the roadmap because it is the tenant-resolution boundary (tenant identity must never come from a From header, golden rule 8) — worth extra scrutiny on review before merge. Tests-first, `make check`, PR, CI-green, merge — the worker owns implementation; this loop's README/Timeline/LOG.md entries stay coordinator-owned.

## Backlog
- [ ] #217 feat(integrations): inbound email endpoint with HMAC, idempotency by Message-ID, raw .eml to storage — in flight, see Current focus
- [ ] #219 feat(integrations): forwarded .eml unwrap (layer 1, blocked on #217 closing) — sou-hardo's, next in this epic once #217 merges
- [ ] Remaining Epic #138 issues (#212, #218, #221, #223, #224, #277, #278 per #217's Blocks list) — some are jabir02's or later milestones; check `gh issue list` scoped to the epic before assuming this loop's backlog is exhaustive

## Evidence & analysis
(none yet)

## Metrics
`metrics/`: TBD. Candidate: issues shipped per run, CI red-to-green cycles per PR.

## Timeline
2026-09-15 | test run: dispatched #217 to an Orca claude/sonnet-high-effort worker (worktree `issue-217`, orchestration run `run_681be5edf596`) as part of a 4-way parallel layer-0 dispatch alongside #215/#235/#248 (each a separate epic loop). Awaiting worker_done.
