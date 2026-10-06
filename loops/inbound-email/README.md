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
As of 2026-10-06 every issue this loop listed is closed (#212, #218, #221, #223, #224, #277, #278). Epic #138 stays open only for #575: a real Gmail and Outlook forward to a test tenant on production, a human step now unblocked by #574. History follows.

#217 merged as PR #403. #219 (forwarded .eml unwrap) dispatched 2026-09-15 to a sonnet-high-effort worker via orchestration — coordinator-side only, per "use the loop skill at coordinator not worker": run `run_89f3b4c248a6`, task `task_1ff93e659c87`, dispatch `ctx_7392fbd933d2`. Worker built `apps/api/app/integrations/email_parse.py` (`parse_eml` + `store_parsed`): unwraps Outlook/Gmail `message/rfc822` attached forwards (innermost part wins, nested forwards handled) and inline forward markers, always reads original From/Date/Message-ID from the embedded part (never the visible body), splits attachments into child documents via `parent_document_id` (already existed from #185) deduped by `(tenant_id, sha256)`. 6 named .eml fixtures, 11 named tests (8 unit + 3 api) all passing, `doppler run -- make check`/`make test` clean. PR #418 opened, CI verified all-green by the coordinator, squash-merged 2026-09-15T20:34:35Z, issue #219 auto-closed. Layer 1 for this epic is now done; no further sou-hardo issues remain queued in `docs/roadmaps/sou-hardo.md` for Epic E09 beyond what's already tracked as "remaining" below.

## Backlog
- [x] #217 feat(integrations): inbound email endpoint with HMAC, idempotency by Message-ID, raw .eml to storage — merged PR #403
- [x] #219 feat(integrations): forwarded .eml unwrap — merged PR #418 (run_89f3b4c248a6 / task_1ff93e659c87 / ctx_7392fbd933d2)
- [x] Remaining Epic #138 issues (#212, #218, #221, #223, #224, #277, #278 per #217's Blocks list), all closed by 2026-10-06 — some are jabir02's or later milestones; check `gh issue list` scoped to the epic before assuming this loop's backlog is exhaustive

## Evidence & analysis
(none yet)

## Metrics
`metrics/`: TBD. Candidate: issues shipped per run, CI red-to-green cycles per PR.

## Timeline
2026-09-15 | test run: dispatched #217 to an Orca claude/sonnet-high-effort worker (worktree `issue-217`, orchestration run `run_681be5edf596`) as part of a 4-way parallel layer-0 dispatch alongside #215/#235/#248 (each a separate epic loop). Worker delivered cleanly end to end on its own: constant-time HMAC auth, tenant resolution strictly from the ingest-key recipient local part (never From, per golden rule 8), Message-ID idempotency with a sha256 surrogate fallback, raw `.eml` storage, and the required `document`/`audit_log`/`parse_document` enqueue chain. Also handled real necessary side effects itself — added `python-multipart`, wired the new required `INBOUND_EMAIL_HMAC_SECRET`/`INBOUND_EMAIL_DOMAIN` config into CI and the OpenAPI export script, regenerated `apps/web/src/api/types.ts` — and rebased its migration's `down_revision` correctly when main moved under it. All 12 named tests plus the full suite (478 passed) green, `make check` green, PR #403 opened, one CI run fixed (missing CI env vars) and rewatched to fully green, merged. Issue closed.
2026-10-06 | sync (dogfood loop): backlog checked against GitHub; the listed epic issues are all closed; #575 (production forwarding proof) is the epic's last open item.
