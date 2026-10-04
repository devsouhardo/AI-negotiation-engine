---
kind: domain
domain: e2e-done
status: active
goal: The whole e2e/ suite is a required, green CI check with zero test.fixme left (epic #148, definition of done).
cadence: manual
---

# e2e-done: the full e2e suite as a required, fixme-free gate

Consumes: open issues in epic #148 (e2e and definition of done), `test.fixme` markers in `e2e/`, CI e2e runs on `main`.
Produces: one PR per issue (CI wiring, fixme clearance), signals for flaky or slow specs.
Differs from `issue-runner` and `parallel-wave`: scoped to the e2e gate only, and owns keeping it green and inside its 20-minute budget.

## Current focus
#479: split `flows/journey.spec.ts` into its own fast job, run the rest as `e2e (full)`, fail on any remaining `test.fixme`.

## Backlog
- [ ] #479 job split and fixme-count gate: PR open, `e2e (full)` stays red until #551 lands.
- [x] #551 (PR #555, merged): clear `flows/review-queue.spec.ts` admin-audience (#245, needs the contract_alerts cron run in e2e) and `flows/negotiation.spec.ts` Apex do-not-cite (#477, needs a recorded `draft_ask` cassette).
- [ ] After the gate is green on `main`: a repo admin adds `e2e (journey)` and `e2e (full)` to required checks.
- [ ] Then #294 (gates), which needs staging.

## Evidence & analysis
The `e2e` job already runs the whole tree via `make e2e` since #505; the last green run on `main` (47ba704) took 13.5 minutes of a 20-minute budget, so sharding is not needed yet.

## Timeline
2026-10-04 | test run: #479 split `e2e` into `e2e (journey)` and `e2e (full)` with a JSON-report fixme gate (proved on a dummy suite: 2 fixme counted, journey excluded); cleared the stale #270 fixmes (`/` pending, overview error states via roles); filed #551 for the #245 and #477 leftovers. Local stack belongs to the main checkout, so CI is the proof.
2026-10-04 | CI on #552: `e2e (journey)` green; `e2e (full)` 137 passed, 2 skipped (#551), 2 failed: polish phone overflow on `/`, newly swept once un-pended. Cause: overview activity rows on a fixed 9rem+8rem grid with snake_case kinds and long reason tokens. Stacked rows on phone, wrapped long tokens.
2026-10-04 | #552 rerun: tests all green (138 passed, 1 flaky), fixme gate failed on exactly the two #551 fixmes as designed. #555 cleared them and merged; #552 rebased on it.
