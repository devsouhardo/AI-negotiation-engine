---
kind: domain
domain: document-pipeline
status: archived
goal: Ship every issue under Epic #136 (AI provider, document pipeline and retrieval) from plan/issues.yaml (E07), one PR per issue.
cadence: manual
---

# document-pipeline: Epic #136 issue runner

Consumes: open GitHub issues under Epic #136 / spec epic E07 (`plan/issues.yaml`), unblocked per each issue's own `blocked_by`. Not covered by an existing person roadmap (`docs/roadmaps/jabir02.md`, `docs/roadmaps/sou-hardo.md`) at the time this loop was created — #204 through #210 are unclaimed there.
Produces: one merged PR per issue, title equal to the issue title, body ending `Closes #n`.

## Current focus
Done: Epic #136 is closed and every backlog issue below is closed (#202, #203, #207, #210 shipped after this loop's last run). History follows.

#204 merged as PR #430 (squash, `ab35e3b`) 2026-09-16. #205 shipped as PR #485 (merged, Sou-hardo) 2026-09-22. #206 (retrieval) merged as PR #518 (squash, `a6c6839`) 2026-09-27. #228 (item matching, Epic #139 but assigned nasifsafwan, not part of Sou-hardo's `quote-comparison` split) merged as PR #522 (squash, `ec41f3a`) 2026-09-27, logged here since it's the same unclaimed-nasifsafwan-work lane #206 landed in, not #136. #226 (line-type classifier, also Epic #139/nasifsafwan) merged as PR #535 (squash, `a66302f`) 2026-09-27. Next: #207 once #203 closes, then #210.

## Done: #204 run notes
Dispatched via orchestration to a codex worker: `run_42d55da5d0f8` / `task_27ab4d0b0cbd`. First dispatch (`ctx_0b80421c4a2b`) failed immediately with codex's refresh token revoked — no code written, worktree stayed clean, released (benign `identity_unproven`). Retried fresh (`ctx_40362999870c`, worktree `apron-204-pdf-extract-r2`).

Worker shipped `apps/api/app/integrations/pdf.py` (pdfplumber extraction, layout-preserving page text, sequential word offsets/bboxes, 20-char text-layer threshold, 200-page cap, empty-password encryption handling) and `apps/api/app/jobs/parse_document.py` (idempotent job, PDF/tabular/email MIME dispatch, review routing for no_text_layer/too_many_pages/encrypted, failed-state metadata). Two real, approved scope extensions: (1) pdfplumber (runtime) and reportlab (dev) added to pyproject.toml/uv.lock, both named explicitly in the issue; (2) job registered in app/worker.py.

One real bug found and fixed with coordinator authorization: installing pdfplumber makes Pillow importable, which narrows google-genai's SDK type union and exposes a pre-existing List-invariance mypy error in `app/ai/provider.py:363` that was previously masked (verified myself: clean on main with cache cleared, fails identically on the branch) — fixed with a type-only cast at that one call site, no runtime change, called out in the PR body.

PR #430's title ("feat(integrations): PDF text extraction with page and bbox spans") tripped the repo's PR-title case check since "PDF" wasn't in `scripts/check_pr_title.py`'s acronym allowlist (same class of gap as past CSV/FX fixes) — fixed on main directly (`601ed02`), rebased the PR branch onto it (clean, no conflicts), force-pushed.

Verified independently before merge, not just on the worker's say-so: reran the 8 named tests against the worktree's own isolated Postgres (its `--setup run` step had started an isolated `apron-204-postgres`/`apron-204-minio` pair on host port 55432 — port 5432 on this machine is squatted by an unrelated non-APRON project, `acroa-postgres` — worth remembering for future runs on this machine). My own attempt at a full local `make check` in that worktree threw two false failures purely from my shell's environment (system `python3` is 3.9.6, too old for `boundaries.py`'s 3.12 syntax; my manual DB override pointed `check_rls.py` at a fresh unmigrated database) — not real, the worker's own in-environment `make check`/`make test` output pasted in the PR body was trustworthy and CI confirmed all 7 required checks green after the rebase. Squash-merged, both worktrees and their docker containers cleaned up.

## Backlog
- [x] #202 feat(ai): provider abstraction with structured outputs, retries, cost and agent_run logging — code merged (PR #402/#409) but issue intentionally left open pending a real Vertex AI cassette recording (see issue-runner loop notes); not this loop's to close
- [x] #203 feat(ai): prompt files with versions and a prompt registry test — blocked_by #202 (open)
- [x] #204 feat(integrations): PDF text extraction with page and bbox spans — merged PR #430
- [x] #205 feat(ai): chunking and Vertex AI embeddings into document_chunk — merged PR #485
- [x] #206 feat(api): tenant-scoped retrieval endpoint and service (vector + keyword) — merged PR #518
- [x] #207 feat(ai): document classification with golden set — blocked_by #203 (open), #204
- [x] #210 feat(api): document processing pipeline job chain (parse, classify, embed, extract) — blocked_by #204, #205, #207
- [x] #208 feat(api): review queue API (list, resolve, reassign) and routing helper — already merged before this loop existed
- [x] #228 feat(api): canonical item matching (catalog_item to canonical_item) with confidence and review below threshold — Epic #139, assigned nasifsafwan not Sou-hardo's `quote-comparison` split; merged PR #522
- [x] #226 feat(ai): line-type classifier (goods, freight, discount, tax, other) with golden set — Epic #139, assigned nasifsafwan; merged PR #535

## Evidence & analysis

## Metrics
`metrics/`: TBD.

## Timeline
2026-09-16 | test run: loop created; dispatched #204 (PDF text extraction) to a codex worker via orchestration.
2026-09-16 | #204 merged as PR #430 after a codex-login retry, a coordinator-authorized narrow mypy fix (Pillow transitively narrowing google-genai's type union), and a PR-title allowlist fix (PDF). CI green, worktrees cleaned up. Next: #205.
2026-09-27 | #206 dispatched via orchestration (`run_3e69baa0f8ca` / `task_8db3732f4715` / `ctx_031dc6d06f26`, codex, worktree `apron-206-retrieval`). Worker opened PR #518: one commit `7d7bfbb` authored and committed by nasifsafwan, no trailers; 7 named tests pass, pooled RLS isolation test passes, worker's `make check` and `make test` clean. Coordinator re-read the service and router against the issue's Do/Don't list (RLS-only tenancy, quarantine filter, no query text logged, RRF k=60) and checked authorship on GitHub. Worker released. Machine note again: port 5432 is squatted, worker used isolated ports 55432/56432/59000.
2026-09-27 | #206 merged as PR #518 after all 11 CI jobs went green on the exact head commit; worktree, branch removed.
2026-09-27 | #228 dispatched via orchestration (`run_3e69baa0f8ca` / `task_bab6c9397edb`, codex). First dispatch `ctx_b8ef53d3c42a` failed on `operator_close` (terminal closed under a usage limit) after leaving substantial uncommitted progress in the worktree (models, schemas, service, migration, prompt, tests) — retried the same Task fresh in the same existing worktree (no `--retry-of`; the Task itself was still `ready`, not `failed`, so a plain `worker-start --task` sufficed) rather than starting over in a new one. Second dispatch `ctx_63f9e6b2d69d` resumed and opened PR #522: one commit `73def0e` authored and committed by nasifsafwan, no trailers. Coordinator independently read `item_matching.py`, `match_item.py`, the review-action wiring and the migration against the issue's Do/Don't list before approving: auto-link only ever fires the automatic path (never creates a canonical item there), the model tiebreak hard-rejects any candidate index outside the supplied list, and `test_never_creates_canonical_item` proves a second tenant's identical-embedding canonical item never surfaces as a candidate. Worker's own design call, disclosed in the PR: added a nullable `payload` JSONB column to `review_item` for structured mid-confidence candidates rather than encoding them into the human-readable `reason`. Golden set: 100% precision / 87.5% recall at the 0.92 threshold on 40 cases; both named seed descriptions link to the same item at confidence 1.0. 47 tests pass (46 named + 1 extra). All 11 CI jobs green on the exact head commit before merge. Worker released, worktree/branch removed, both orphaned docker containers (`apron228-minio`, `apron228-postgres`) stopped and removed.
2026-09-27 | #226 dispatched via orchestration (`run_3e69baa0f8ca` / `task_c775492c564b` / `ctx_ae05f366d9dd`, codex, worktree `apron-226-line-type`). Worker opened PR #535: rules-first classifier (`app/rules/line_type.py`, single canonical `LineType`, now re-exported by `app/models/enums.py` instead of duplicated), model tiebreak batched to 40 lines, `line_classification.py` forcing `other` plus review routing below 0.8 confidence, wired into both `extract_quote` code paths only (invoice left untouched, disclosed), and real `goods`-only gates added to `comparison.py`/`normalization.py`/`opportunities.py`. One commit `f1992b5`, nasifsafwan/nasifsafwan, no trailers. Coordinator hit a real false alarm before merging: diffing the worktree's local `origin/main` ref against HEAD showed a large, undisclosed-looking revert of `extract_contract.py`'s golden-rule-6 span-verification logic — traced to a stale local ref (12+ commits behind actual origin/main, from an unrelated FX PR landing mid-run), not a real defect; resolved by trusting `gh pr diff --name-only`, GitHub's own authoritative diff, which lists only the 29 files that belong to #226. Also independently confirmed via the real CI log (not just the worker's local run, which had reported an anomalous `RLS check: 0 tables protected, 0 exempt` from hitting an unmigrated DB) that CI's own migrated-DB run printed the expected `46 tables protected, 1 exempt`. Golden set: 50/50 rule, 10/10 model, 28 goods cases, zero goods misclassified as freight/discount; 66 tests pass. Worker flagged the Meridian fixture stores freight as a header-level amount on the one goods row rather than as two separate QuoteLines, so it persists one goods line, not the two the issue's "Done when" literally describes — a fixture-shape mismatch, not a classifier bug, disclosed in the PR. All 11 CI jobs green; merged as PR #535 (`a66302f`) only after explicitly telling the user first, per their instruction this round. Worker released, worktree/branch removed, orphaned `apron226-pg` container stopped and removed.
2026-10-06 | sync (dogfood loop): backlog checked against GitHub; #202, #203, #207 and #210 are closed and Epic #136 is closed; archived.
