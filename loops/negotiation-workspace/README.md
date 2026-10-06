---
kind: domain
domain: negotiation-workspace
status: archived
goal: Ship every issue under Epic E16 (Web negotiation and savings screens, GH #145) from both docs/roadmaps/sou-hardo.md and docs/roadmaps/jabir02.md and plan/issues.yaml, one PR per issue.
cadence: manual
---

# negotiation-workspace: Epic E16 issue runner

Ships the negotiation workspace, approvals, policy, savings, digest preview, overview
dashboard and AI activity screens (negotiations list/detail, approvals queue, policy
settings, savings dashboard, digest preview, overview, AI activity log). Consumes `ready`
issues tagged `epic: E16` in `plan/issues.yaml`, drawn from either roadmap list
(sou-hardo.md's #261/#234/etc or jabir02.md's #262/#269) since E16 issues are split across
both. Produces one PR per issue via `/orchestration` dispatch to the worker named on the
owning roadmap, proven with `/verify` before merge.

## Current focus
Done: Epic #145 is closed; #261, #262 and #269 (PR #454) all merged. History follows.

#261 (sou-hardo's) — negotiations list and workspace, dispatched, awaiting worker_done/CI.
#269 (jabir02's) — feat(web): savings screen (four-stage bars and events table). Waits on
#169, #266 (sou-hardo's, layer 11) — both confirmed CLOSED on GitHub. Worker: codex, per
jabir02.md layer 12. Implementation committed as c0aaf7f in worktree
apron-negotiation-workspace-269. Worker settled with outcome failed because the required
Playwright run is blocked by missing /testing/ping and the current seed lacks the four mock
summary figures. PR #454 is open and non-draft; full acceptance remains outstanding while
CI and the external Playwright prerequisites are unresolved.

## Backlog
- [x] #261 feat(web): negotiations list and workspace — dispatched (run_cf0f239784d5 / task_61792e91d64e / ctx_4e32e0d50606), sonnet high effort, worktree apron-negotiation-workspace-261; awaiting worker_done and green CI before merge
- [x] #269 feat(web): savings screen (four-stage bars and events table) — implementation commit c0aaf7f; PR #454 open, non-draft; worker settled failed because required Playwright evidence is blocked by shared API /testing/ping 404 and incomplete seed figures; CI pending
- [x] #262 feat(web): approvals screen (jabir02's, layer 4, worker: codex, waits on #169, #255) — not yet dispatched
- [x] remaining E16 issues (epic closed) (policy settings, digest preview, overview, AI activity) — not yet itemized from plan/issues.yaml

## Evidence & analysis
(none yet)

## Metrics
`metrics/`: TBD.

## Timeline
2026-09-22 | test run: scaffolded loop from docs/roadmaps/sou-hardo.md E16 (GH epic #145). Confirmed all 8 blockers on #261 closed (#169, #252, #253, #254, #255, #256, #258, #259). Dispatched #261 via /orchestration to a sonnet high-effort worker in a new top-level worktree (run_cf0f239784d5, task_61792e91d64e, dispatch ctx_4e32e0d50606) — tests-first, make check, /verify, PR with Closes #261; coordinator watching for worker_done and CI.
2026-09-22 | test run: confirmed #169 and #266 closed, then dispatched #269 via /orchestration to a Codex worker in a new top-level worktree (run_cf0f239784d5, task_29127642a34c, dispatch ctx_0956e9496794) — tests-first, make check, /verify, PR with Closes #269; coordinator watching for worker_done and CI.
2026-09-22 | result: #269 implementation committed as c0aaf7f; make check, full make test, savings Vitest, e2e typecheck and web build passed, but Playwright acceptance was blocked by shared API /testing/ping 404 and the current seed exposing only SE-77. Worker settled failed and was released; PR remains outstanding.
2026-09-22 | result: opened non-draft PR #454 from #269 commit c0aaf7f with Problem, Fix, Verify output, and the explicit Playwright blocker; GitHub CI is queued.
2026-10-06 | sync (dogfood loop): backlog checked against GitHub; #261, #262, #269 closed and Epic #145 closed; archived.
