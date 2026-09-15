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
#217 (feat(integrations): inbound email endpoint with HMAC, idempotency by Message-ID, raw .eml to storage) merged as PR #403. Next: #219 (forwarded .eml unwrap), now unblocked.

## Backlog
- [x] #217 feat(integrations): inbound email endpoint with HMAC, idempotency by Message-ID, raw .eml to storage — merged PR #403
- [ ] #219 feat(integrations): forwarded .eml unwrap — sou-hardo's, next in this epic, now unblocked
- [ ] Remaining Epic #138 issues (#212, #218, #221, #223, #224, #277, #278 per #217's Blocks list) — some are jabir02's or later milestones; check `gh issue list` scoped to the epic before assuming this loop's backlog is exhaustive

## Evidence & analysis
(none yet)

## Metrics
`metrics/`: TBD. Candidate: issues shipped per run, CI red-to-green cycles per PR.

## Timeline
2026-09-15 | test run: dispatched #217 to an Orca claude/sonnet-high-effort worker (worktree `issue-217`, orchestration run `run_681be5edf596`) as part of a 4-way parallel layer-0 dispatch alongside #215/#235/#248 (each a separate epic loop). Worker delivered cleanly end to end on its own: constant-time HMAC auth, tenant resolution strictly from the ingest-key recipient local part (never From, per golden rule 8), Message-ID idempotency with a sha256 surrogate fallback, raw `.eml` storage, and the required `document`/`audit_log`/`parse_document` enqueue chain. Also handled real necessary side effects itself — added `python-multipart`, wired the new required `INBOUND_EMAIL_HMAC_SECRET`/`INBOUND_EMAIL_DOMAIN` config into CI and the OpenAPI export script, regenerated `apps/web/src/api/types.ts` — and rebased its migration's `down_revision` correctly when main moved under it. All 12 named tests plus the full suite (478 passed) green, `make check` green, PR #403 opened, one CI run fixed (missing CI env vars) and rewatched to fully green, merged. Issue closed.
