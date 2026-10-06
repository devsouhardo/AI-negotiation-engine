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
Epic #146 is closed; #278, #556 and #543 are closed. Only open item: rerun the load test against staging once it exists.

## Backlog
- [x] #278: k6 scripts, README, manual-dispatch workflow, `docs/reports/load-2026-10-04.md` (PR open)
- [x] #556 retry a 429 from `/ingest/email` in the email worker instead of bouncing
- [x] #557 decide the per-tenant rate limit for 50 concurrent buyers, then re-run the reads at `THINK_S=1` (3,000/min; re-run met budget)
- [x] #558 batch the tabular import, then re-run `import.js` (met 90 s alone and under compare load; queue priority not done, not re-measured behind a backlog)
- [ ] #278 rerun against staging once it exists (Dokploy `staging` environment, #286 runbook); the first report is a local-stack run by exception
- [x] #543 drop the miniflare pnpm overrides once vitest-pool-workers ships clean deps (filed under this epic by parallel-wave)

## Evidence & analysis
[[load-2026-10-04]] (`docs/reports/load-2026-10-04.md`) · [[load-2026-10-04-rerun]] (`docs/reports/load-2026-10-04-rerun.md`) · [[parallel-worktrees-share-dev-postgres]]

## Metrics
`metrics/`: TBD. Candidates are the per-endpoint p95 and peak `queued_jobs` from each load report.

## Timeline
2026-10-04 | test run (#278): k6 scripts for compare, opportunities, ingest and import under `infra/load/`, run on the local stack because staging does not exist. Reads and ingest met budget at limiter-safe pacing. Import meets 90 s on a clear queue (66.3 s under the compare load) and misses behind a pipeline backlog or a second import. Filed #556 (a 429 bounces supplier mail), #557 (600/min per tenant vs 50 buyers) and #558 (import round trips and FIFO queue). Report: docs/reports/load-2026-10-04.md.
2026-10-04 | re-run after #557 and #558 on an isolated local stack from `main` (own database, migrated to 0558): compare p95 357.0 ms and opportunities p95 304.7 ms at `THINK_S=1`, 0 failed and 0 429 over 13,128 and 13,433 requests. Import 79.2 s and 79.3 s alone, 28.1 s during compare, all under 90 s. Not re-measured behind a pipeline backlog. Report: docs/reports/load-2026-10-04-rerun.md.
2026-10-06 | sync (dogfood loop): backlog checked against GitHub; #278, #556, #543 closed, Epic #146 closed.
