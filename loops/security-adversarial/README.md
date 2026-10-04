---
kind: domain
domain: security-adversarial
status: active
goal: Ship every open issue under Epic #146 (Security and adversarial testing), one PR per issue, with budgets and adversarial checks proven by a real run rather than asserted.
cadence: manual
---

# security-adversarial: Epic #146 issue runner

Consumes: open GitHub issues under Epic #146 (`plan/issues.yaml`, bodies in `plan/issues/`), unblocked per each issue's `Blocked by`.
Produces: one PR per issue (title equals the issue title, body ends `Closes #n`), plus a committed report under `docs/reports/` when the issue measures something.
Tools: `dev-local` (or `crabbox` when the local stack is shared), k6 (`infra/load/`), Doppler `apron`/`dev` for seeded accounts and the ingest HMAC secret (`docs/integrations/doppler.md`), `gh`.

## Current focus
#278 load test on ingestion, comparison and opportunities endpoints with budgets.

## Backlog
- [ ] #278: k6 scripts, README, manual-dispatch workflow, `docs/reports/load-2026-10-04.md` (PR open)
- [ ] #556 retry a 429 from `/ingest/email` in the email worker instead of bouncing
- [ ] #557 decide the per-tenant rate limit for 50 concurrent buyers, then re-run the reads at `THINK_S=1`
- [ ] #558 batch the tabular import and decide on queue priority, then re-run `import.js`
- [ ] #278 rerun against staging once it exists (Dokploy `staging` environment, #286 runbook); the first report is a local-stack run by exception
- [ ] #543 drop the miniflare pnpm overrides once vitest-pool-workers ships clean deps (filed under this epic by parallel-wave)

## Evidence & analysis
[[load-2026-10-04]] (`docs/reports/load-2026-10-04.md`) · [[parallel-worktrees-share-dev-postgres]]

## Metrics
`metrics/`: TBD. Candidates are the per-endpoint p95 and peak `queued_jobs` from each load report.

## Timeline
2026-10-04 | test run (#278): k6 scripts for compare, opportunities, ingest and import under `infra/load/`, run on the local stack because staging does not exist. Reads and ingest met budget at limiter-safe pacing. Import meets 90 s on a clear queue (66.3 s under the compare load) and misses behind a pipeline backlog or a second import. Filed #556 (a 429 bounces supplier mail), #557 (600/min per tenant vs 50 buyers) and #558 (import round trips and FIFO queue). Report: docs/reports/load-2026-10-04.md.
