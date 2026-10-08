---
kind: domain
domain: nasifsafwan-runner
status: active
goal: Ship every open issue assigned to nasifsafwan, two at a time, merged to main.
cadence: manual
---

# nasifsafwan-runner: drains the nasifsafwan issue queue in pairs

Consumes: `gh issue list --assignee nasifsafwan --state open` (epics excluded). Each pair runs as two Claude Code subagents (opus, low effort) in their own git worktrees off `origin/main`; pairs are chosen so the two issues touch different screens. Local `make check` and DB-touching tests are serialized through `flock /tmp/apron-localtest.lock` so the two workers never test at the same time.
Produces: one PR per issue, merged to main by the coordinator. Per user instruction, GitHub CI runs on the PR and on main are cancelled; local `make check` and the worker's named tests are the gate.

## Current focus
Idle: queue drained 2026-10-08 (only epic #138 remains assigned). Nothing from this run has CI or e2e proof.

## Backlog
- [ ] Run `make e2e` on a fresh stack to prove the specs touched by PRs #736 #738 #740 #743 #748 #749 #750 (polish.spec.ts now fails on any UUID in page text)
- [ ] #612 asked for a seeded long filename in `e2e/specs/polish.spec.ts`; not added
- [ ] #603: the IT allow-list guide link points at the private repo unless `VITE_IT_GUIDE_URL` is set; decide where the guide is published
- [ ] `GET /items` runs a baseline lookup per row (#641); measure at pilot scale
- [ ] Shared fixed ports for api/auth/web block parallel e2e stacks in worktrees (sign-in 500 seen on #613); use crabbox for parallel e2e

## Evidence & analysis
[[parallel-worktrees-share-dev-postgres]]

## Timeline
2026-10-08 | run 1 (15 opus-low subagents, two in flight, tests serialized by flock /tmp/apron-localtest.lock on per-worktree infra): all 15 nasifsafwan issues merged as PRs #736-#750 with GitHub CI cancelled per user instruction; gate was worker-local make check (RLS on 47 tables from #650 on) + named tests. Doppler was rescoped to the ledgercross-team token for APRON paths mid-run; port 5432 is squatted by another project, so DB commands go through `scripts/dev-local.sh run`. 4 PRs needed rebases (#738 #740 #748 #749), 3 were sent back for incomplete scope (#747 #749 #750).
