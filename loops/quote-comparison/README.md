---
kind: domain
domain: quote-comparison
status: active
goal: Ship every issue under Epic #139 (Quote extraction, normalization and comparison) from docs/roadmaps/sou-hardo.md and plan/issues.yaml, one PR per issue.
cadence: manual
---

# quote-comparison: Epic #139 issue runner

Consumes: open GitHub issues under Epic #139 that are unblocked per `docs/roadmaps/sou-hardo.md` layer ordering. Every issue here was originally jabir02's on the cross-person split, but #233 was self-assigned to Sou-hardo since its blockers were all closed and it was the hard blocker on our own #234 (layer 4).
Produces: one merged PR per issue, title equal to the issue title, body ending `Closes #n`.

## Current focus
#233 (feat(api): quote comparison API per RFQ and per canonical item) self-assigned to Sou-hardo 2026-09-15 (reassigned off jabir02) since all four blockers (#229 comparison blocking rules, #230 confidence assignment, #231 normalization job, #183 quotes) are closed and jabir02 hadn't started it. Dispatched to a sonnet-high-effort worker via orchestration — coordinator-side only, per "use the loop skill at coordinator not worker": run `run_40f7181219eb`, task `task_0634e3410b0e`, dispatch `ctx_2a60f163ad21`, worktree `sou-hardo-233-compare-api`. Using the issue's own documented interim fallback (latest normalized invoice observation as baseline) since our sibling issue #236 (Epic #140, baseline price selection rules) has only landed its pure `rules/baseline.py` so far (PR #419, not yet merged as "Closes #236" — see `loops/opportunity-evidence/README.md`) and doesn't yet have the services/router wiring #233 would otherwise consume. #234 (our own layer-4 issue, quote comparison screen) is blocked until #233 merges; #236's remaining deliverables (services/baseline.py + routers/compare.py wiring) become buildable once #233 lands too, since that's the router #236 needs to wire into.

## Backlog
- [ ] #233 feat(api): quote comparison API per RFQ and per canonical item — dispatched (run_40f7181219eb / task_0634e3410b0e / ctx_2a60f163ad21), awaiting worker_done then CI green before merge; unblocks #234 and the rest of #236
- [ ] #234 feat(web): quote comparison screen (layer 4, blocked on #233 in flight)

## Evidence & analysis
None yet.

## Metrics
`metrics/`: TBD. Candidate: issues shipped per run, CI red-to-green cycles per PR.

## Timeline
2026-09-15 | test run: dispatched #233 to a sonnet-high-effort worker (worktree `sou-hardo-233-compare-api`, orchestration run `run_40f7181219eb`, alongside #255 under `negotiation-copilot`) after self-assigning the issue off jabir02, since it had sat open with all blockers closed and was itself the premise gap blocking #236 (opportunity-evidence loop) and #234 (this epic). Run in progress at time of this loop's creation; outcome to be recorded on the next Timeline entry.
