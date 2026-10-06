---
kind: signal
category: friction
frequency: 1
sources: [issue-234, "PR #423"]
domain: [quote-comparison]
status: closed
---

After confirming a quote line's pack in the local seeded stack (Harbor Fresh Foods, RFQ-2031, Crestline), the `normalize_observations` job re-enqueue was silently skipped: an earlier, already-`done` run of that job has the same date-scoped idempotency key, so the worker never re-normalizes the now-pack-confirmed line. The row stays `pack_unresolved` in the UI even after a correct pack confirmation and a real 200 from the confirm endpoint. `apps/api/app/seed/harbor_fresh.py --reset` (or the equivalent seed reset) restores `pack=false` on the row but does not clear the job-queue rows from a prior run, so the stale idempotency key persists across reseeds within the same local Postgres.

This doesn't block automated tests (they each get a fresh transaction/schema), but it blocks *manual* real-browser re-verification of any flow that re-triggers `normalize_observations` more than once against the same shared local dev Postgres — exactly the kind of check `/verify` and real-browser QA depend on. Found while verifying #234's pack-confirmation flow by hand; the worker correctly did not try to work around it by editing job-queue rows itself (out of its scope) and flagged it as an escalation instead.

Candidate fix: either scope the job's idempotency key to include a job-run generation/seed-epoch marker that changes on reseed, or have the seed reset script also delete completed `job` rows for the jobs it re-triggers (`normalize_observations` at least), so a reseed always leaves the queue in a state that will actually re-run.

## Timeline
2026-09-15 | #234's worker hit this while doing real-browser verification of pack confirmation; noted as a known environment gap, not fixed (out of scope, and not blocking since the underlying code correctness was otherwise verified through Vitest and the rest of the manual walkthrough).
2026-10-06 | dogfood loop: no longer reproducible by reading: `services/normalization.py:299` builds its key through `queue.rerun_key`, which takes a fresh key once a previous run with the same base key has started or finished, so a pack confirmation after a done run re-enqueues. Closed.
