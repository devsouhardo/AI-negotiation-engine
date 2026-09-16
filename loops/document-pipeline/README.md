---
kind: domain
domain: document-pipeline
status: active
goal: Ship every issue under Epic #136 (AI provider, document pipeline and retrieval) from plan/issues.yaml (E07), one PR per issue.
cadence: manual
---

# document-pipeline: Epic #136 issue runner

Consumes: open GitHub issues under Epic #136 / spec epic E07 (`plan/issues.yaml`), unblocked per each issue's own `blocked_by`. Not covered by an existing person roadmap (`docs/roadmaps/jabir02.md`, `docs/roadmaps/sou-hardo.md`) at the time this loop was created — #204 through #210 are unclaimed there.
Produces: one merged PR per issue, title equal to the issue title, body ending `Closes #n`.

## Current focus
#204 (PDF text extraction with page and bbox spans) dispatched via orchestration to a codex worker 2026-09-16. Blocked-by #190 confirmed closed. #208 (review queue, needed for the no-text-layer routing path) already merged. First dispatch (`ctx_0b80421c4a2b`) failed immediately with codex's refresh token revoked (`your refresh token was revoked, please log out and sign in again`) — no code written, worktree stayed clean; released (retained, `identity_unproven`, benign — terminal already closed). Retried on the same still-`ready` task with a fresh codex worker: `run_42d55da5d0f8` / `task_27ab4d0b0cbd` / `ctx_40362999870c`, worktree `apron-204-pdf-extract-r2`.

## Backlog
- [ ] #202 feat(ai): provider abstraction with structured outputs, retries, cost and agent_run logging — code merged (PR #402/#409) but issue intentionally left open pending a real Vertex AI cassette recording (see issue-runner loop notes); not this loop's to close
- [ ] #203 feat(ai): prompt files with versions and a prompt registry test — blocked_by #202 (open)
- [ ] #204 feat(integrations): PDF text extraction with page and bbox spans — dispatched, in flight
- [ ] #205 feat(ai): chunking and Vertex AI embeddings into document_chunk — blocked_by #204
- [ ] #206 feat(api): tenant-scoped retrieval endpoint and service (vector + keyword) — blocked_by #205
- [ ] #207 feat(ai): document classification with golden set — blocked_by #203 (open), #204
- [ ] #210 feat(api): document processing pipeline job chain (parse, classify, embed, extract) — blocked_by #204, #205, #207
- [x] #208 feat(api): review queue API (list, resolve, reassign) and routing helper — already merged before this loop existed

## Evidence & analysis

## Metrics
`metrics/`: TBD.

## Timeline
2026-09-16 | test run: loop created; dispatched #204 (PDF text extraction) to a codex worker via orchestration.
