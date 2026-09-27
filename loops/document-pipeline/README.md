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
#204 merged as PR #430 (squash, `ab35e3b`) 2026-09-16. #205 shipped as PR #485 (merged, Sou-hardo) 2026-09-22. #206 (retrieval) merged as PR #518 (squash, `a6c6839`) 2026-09-27. Next: #207 once #203 closes, then #210.

## Done: #204 run notes
Dispatched via orchestration to a codex worker: `run_42d55da5d0f8` / `task_27ab4d0b0cbd`. First dispatch (`ctx_0b80421c4a2b`) failed immediately with codex's refresh token revoked — no code written, worktree stayed clean, released (benign `identity_unproven`). Retried fresh (`ctx_40362999870c`, worktree `apron-204-pdf-extract-r2`).

Worker shipped `apps/api/app/integrations/pdf.py` (pdfplumber extraction, layout-preserving page text, sequential word offsets/bboxes, 20-char text-layer threshold, 200-page cap, empty-password encryption handling) and `apps/api/app/jobs/parse_document.py` (idempotent job, PDF/tabular/email MIME dispatch, review routing for no_text_layer/too_many_pages/encrypted, failed-state metadata). Two real, approved scope extensions: (1) pdfplumber (runtime) and reportlab (dev) added to pyproject.toml/uv.lock, both named explicitly in the issue; (2) job registered in app/worker.py.

One real bug found and fixed with coordinator authorization: installing pdfplumber makes Pillow importable, which narrows google-genai's SDK type union and exposes a pre-existing List-invariance mypy error in `app/ai/provider.py:363` that was previously masked (verified myself: clean on main with cache cleared, fails identically on the branch) — fixed with a type-only cast at that one call site, no runtime change, called out in the PR body.

PR #430's title ("feat(integrations): PDF text extraction with page and bbox spans") tripped the repo's PR-title case check since "PDF" wasn't in `scripts/check_pr_title.py`'s acronym allowlist (same class of gap as past CSV/FX fixes) — fixed on main directly (`601ed02`), rebased the PR branch onto it (clean, no conflicts), force-pushed.

Verified independently before merge, not just on the worker's say-so: reran the 8 named tests against the worktree's own isolated Postgres (its `--setup run` step had started an isolated `apron-204-postgres`/`apron-204-minio` pair on host port 55432 — port 5432 on this machine is squatted by an unrelated non-APRON project, `acroa-postgres` — worth remembering for future runs on this machine). My own attempt at a full local `make check` in that worktree threw two false failures purely from my shell's environment (system `python3` is 3.9.6, too old for `boundaries.py`'s 3.12 syntax; my manual DB override pointed `check_rls.py` at a fresh unmigrated database) — not real, the worker's own in-environment `make check`/`make test` output pasted in the PR body was trustworthy and CI confirmed all 7 required checks green after the rebase. Squash-merged, both worktrees and their docker containers cleaned up.

## Backlog
- [ ] #202 feat(ai): provider abstraction with structured outputs, retries, cost and agent_run logging — code merged (PR #402/#409) but issue intentionally left open pending a real Vertex AI cassette recording (see issue-runner loop notes); not this loop's to close
- [ ] #203 feat(ai): prompt files with versions and a prompt registry test — blocked_by #202 (open)
- [x] #204 feat(integrations): PDF text extraction with page and bbox spans — merged PR #430
- [x] #205 feat(ai): chunking and Vertex AI embeddings into document_chunk — merged PR #485
- [x] #206 feat(api): tenant-scoped retrieval endpoint and service (vector + keyword) — merged PR #518
- [ ] #207 feat(ai): document classification with golden set — blocked_by #203 (open), #204
- [ ] #210 feat(api): document processing pipeline job chain (parse, classify, embed, extract) — blocked_by #204, #205, #207
- [x] #208 feat(api): review queue API (list, resolve, reassign) and routing helper — already merged before this loop existed

## Evidence & analysis

## Metrics
`metrics/`: TBD.

## Timeline
2026-09-16 | test run: loop created; dispatched #204 (PDF text extraction) to a codex worker via orchestration.
2026-09-16 | #204 merged as PR #430 after a codex-login retry, a coordinator-authorized narrow mypy fix (Pillow transitively narrowing google-genai's type union), and a PR-title allowlist fix (PDF). CI green, worktrees cleaned up. Next: #205.
2026-09-27 | #206 dispatched via orchestration (`run_3e69baa0f8ca` / `task_8db3732f4715` / `ctx_031dc6d06f26`, codex, worktree `apron-206-retrieval`). Worker opened PR #518: one commit `7d7bfbb` authored and committed by nasifsafwan, no trailers; 7 named tests pass, pooled RLS isolation test passes, worker's `make check` and `make test` clean. Coordinator re-read the service and router against the issue's Do/Don't list (RLS-only tenancy, quarantine filter, no query text logged, RRF k=60) and checked authorship on GitHub. Worker released. Machine note again: port 5432 is squatted, worker used isolated ports 55432/56432/59000.
2026-09-27 | #206 merged as PR #518 after all 11 CI jobs went green on the exact head commit; worktree, branch removed.
