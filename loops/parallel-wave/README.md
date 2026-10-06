---
kind: domain
domain: parallel-wave
status: active
goal: Ship a conflict-free set of open issues at once, one supervised Orca worker per issue, with the coordinator owning review, PRs and docs (merging is left to the user).
cadence: manual
---

# parallel-wave: several open issues per run, one worker each, coordinator ships

Consumes: open, unblocked GitHub issues, triaged into a wave whose file footprints do not overlap (backend vs web vs infra vs e2e).
Produces: one PR per issue, opened (not merged) by the coordinator after review; loop README, `LOG.md` and signals written only by the coordinator.
Differs from `issue-runner` (one issue per run): this loop's unit is the wave, and its work is conflict triage, shared-resource scheduling and review.

## Rules
- One Orca Run per wave; one worker per issue, each in its own top-level worktree off `main`.
- Workers implement tests-first, run `make check` and the issue's Verify, commit and push their branch. They never open a PR, never merge, never edit `LOG.md`, `loops/` or `signals/`.
- Shared local resources are scheduled by the coordinator: each worker runs API tests against its own `apron_test_<issue>` database; the local stack (`make dev`, `make e2e`, `/verify`) is one slot, granted by `ask` and released by message.
- The coordinator reviews every diff and reruns Verify before opening the PR. The coordinator does not merge: an opened PR is the deliverable (user instruction, 2026-09-30).

## Current focus
No wave in flight. Every wave 1 PR has merged and wave 2's #479 shipped; #294 is the only open item. History follows.

Wave 1 (2026-09-30) is complete: six PRs open, none merged (by instruction): #540 (#488), #541 (#539), #544 (#503), #545 (#504), #546 (#267), #547 (#508, stacked on #541). Nothing can go green until GitHub Actions starts runs again (every run is `startup_failure` since 2026-09-27). Next: wave 2 (#479) after #503 and #504 merge.

## Backlog
- [x] Retarget #547 to `main` once #541 merges (both merged).
- [x] Wave 2: #479 (fixme-count check, required e2e job) once #503 and #504 merge; clear the stale fixmes tagged #477, #245, #270 in the same PR.
- [ ] Then #294 (gates), which needs staging.
- [x] #542 (embed model id literal plus lint), #543 (miniflare overrides) from wave 1 (both closed).
- [ ] Worker brief: tell workers pnpm lives in mise node (`pnpm@10.15.0`) and to send heartbeats; both were missed in wave 1.
- [ ] Worker brief: per-worker test DB needs DATABASE_URL_TEST and _MIGRATE with `doppler run --preserve-env`; workers waiting on a grant must ack each delivery as they process it, and the coordinator sends grants by message and terminal prompt.

## Evidence & analysis
Conflict triage for wave 1: #503 and #504 both touch `apps/web`; #504 owns `AppShell.tsx` and `SettingsForm.tsx`, #503 must not restyle them. #488 and #479 share `.github/workflows/ci.yml` (different jobs). #267 is the only migration in wave 1.

## Timeline
2026-09-30 | wave 1 dispatched: Run `run_b97f4425a5fd`, five claude opus/medium workers in top-level worktrees: #267 `ctx_d4064f1b1401`, #488 `ctx_4aea7a95acae`, #503 `ctx_94b93b9f7e26`, #504 `ctx_98ca4d9b708f`, #508 `ctx_7f2c3f4b55aa`. Workers push branches only; stack slot and PRs held by the coordinator.
2026-09-30 | blockers: Docker daemon stopped (user not in `docker` group) and Doppler CLI missing, so no Postgres or stack; user fixing locally. #504 picked A+T1 (collapsed menu shell, in-container table scroll). #508 found embed cassettes keyed on the model id plus no embed env in CI: filed #539 (user chose a separate issue), dispatched `ctx_944321a884da`; #508 waits on it.
2026-09-30 | #488 done (overrides scoped to Miniflare, full-workspace audit), reviewed, PR #540 opened by coordinator; worker released.
2026-09-30 | env fixed with the user: docker socket opened, Doppler logged in and scoped to ~/orca (apron/dev), compose infra up. Stack slot granted to #503 first.
2026-09-30 | Orca main process died mid-wave (runtime socket gone, `stale_bootstrap`); a transient btrfs ENOSPC hit git writes at the same time and then cleared. Relaunched the stalled app instance; the PTY daemons and all six workers survived. Resent "postgres up" to every worker. Stack slot queue: #503 (granted), then #504, then #508 (after #539).
2026-09-30 | #539 done (model id out of the embed cassette key, placeholder embed env in CI), reviewed, PR #541 opened; worker released; #508 rebasing onto it. Found GitHub Actions ending every run in `startup_failure` (0 s, "BuildFailed") since 2026-09-27, main included, so no PR can go green; waiting on the user (billing or Actions settings).
2026-09-30 | dev-local.sh port checks need lsof (not installed), so #503's 'up' recreated shared postgres (about 10 s blip). Added an lsof stand-in at ~/.local/bin/lsof (ss-based); real fix: pacman -S lsof.
2026-09-30 | closed gaps the workers reported after finishing: installed pnpm 10.15.0 globally (npm -g, mise node); #539 check-web/auth/email-worker pass; #488 test-web 122 passed, full `doppler run -- make check` exit 0 (RLS 46/1). PR bodies updated. Follow-ups filed: #542 (real embed model id literal in test_provider.py plus lint), #543 (drop the miniflare overrides later).
2026-09-30 | #503 released the stack (notes: start auth after seed; restart kills tsx). Slot granted to #504; #508 next.
2026-09-30 | #503 done: POST /tenant/provision (owner only, JWT org only, idempotent, audited, no migration) plus /provision web step; coordinator re-ran 38 API tests on an isolated DB, web 126, make check; PR #544. Found that 'doppler run' overrides DATABASE_URL_TEST and _MIGRATE (shared apron_test), so the per-worker DB rule needs --preserve-env; told the running workers.
2026-09-30 | removed the #539 and #488 worktrees (clean, fully pushed; branches remain on origin for PRs #541 and #540).
2026-09-30 | #504 stalled after its code was done: its watcher never saw the grant because 'check' replays the oldest unacked delivery first. Woke it with a terminal prompt ('orca terminal send'). #504 released the stack; granted to #508 by message and by terminal prompt.
2026-09-30 | #504 done (A+T1, 21 tables in scroll containers); coordinator checked screenshots, -w diff, web 153, make check; PR opened.
2026-09-30 | #508 released the stack; the slot is free (no other worker needs it).
2026-09-30 | #267 brief: all deliverables, 7/7 named, full suite CI-style 1274 passed, 6 skipped, 0 failed; every extra file justified; pushing.
2026-09-30 | #267 done; coordinator reviewed the rule, weights, migration and route, re-ran 27 targeted tests, 1274 full, make check; PR opened with 5 review decisions (incumbent price, customised weights, evidence by reference, exclusivity scope, GET writes). #504 PR got its screenshots via the pr-evidence release.
2026-09-30 | #508 done: spec picks the supplier and records classify, embed and extract cassettes (model redacted, 0 Doppler model ids in the diff). Coordinator re-ran the spec in replay on a fresh seed (2 passed, 0 CassetteMissing), PR #547 stacked on #541. Wave 1 closed: 6 PRs, 3 follow-up issues (#539 fixed in-wave, #542, #543), 0 merges.
2026-09-30 | combined check: all six PR branches merge onto main with no conflicts; the merged api types.ts equals a fresh regeneration; check-web plus check-api pass; web 157 passed. Only #547 needs ordering (after #541).
2026-10-06 | sync (dogfood loop): backlog checked against GitHub; #541, #547 merged; #479, #542, #543 closed.
