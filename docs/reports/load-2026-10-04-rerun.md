# Load test re-run: 2026-10-04

`kind: doc` · `domain: [security-adversarial]` · produced by `loops/security-adversarial` after #557 and #558

Re-run of the reads at `THINK_S=1` and of `import.js` after #557 (per-tenant bucket 600 to 3,000/min, PR #561) and #558 (tabular import round trips and the `0558_catalog_item_lower_desc` index, PR #562). Baseline: [load-2026-10-04.md](load-2026-10-04.md) (#278). Scripts and budgets: `infra/load/`. k6 v2.3.0. `ingest.js` was not re-run: neither fix touches the accept path.

## Stack

Same exception as the baseline: no staging exists, so this is a local run on one Apple M4 laptop (10 cores). The shared `make dev` stack on this machine was running an older checkout (600/min, no 0558), so the run used an isolated stack built from `main` at `c08bc51`:

- its own database `apron_load` in the same `infra` Postgres container, migrated to head (`0558_catalog_item_lower_desc`), seeded with `apps/auth` seed, `seed.py --tenant harbor-fresh` and `seed.py --tenant nordic-test --empty`
- api `uvicorn --reload` on :8100, one worker, auth on :3101, all under `doppler run` (`dev`), same `LOG_LEVEL` as the baseline
- k6 with `BASE_URL=http://localhost:8100 AUTH_URL=http://localhost:3101`; buyer account for the reads, Nordic Test admin for the import

The queue was clear before every run (0 due jobs).

## Results

| Script | Load | Budget | Baseline (#278) | Re-run | Requests | Failed |
|---|---|---|---|---|---|---|
| `compare.js` | 50 VUs, `THINK_S=1`, 5 min, import 1 min in | p95 < 800 ms | p95 315.0 ms at `THINK_S=6` (2,560 requests); 98.2% 429 at 1 req/s | **met**: p95 357.0 ms, median 105.8 ms, max 691.7 ms, 45.1 req/s | 13,128 compare | 0 |
| `opportunities.js` | 50 VUs, `THINK_S=1`, 5 min | p95 < 500 ms | p95 306.9 ms at `THINK_S=6` (2,560 requests); 98.9% 429 at 1 req/s | **met**: p95 304.7 ms, median 89.8 ms, max 747.8 ms, 46.1 req/s | 13,433 opportunities | 0 |
| `import.js` alone | 5,000 PO rows | done < 90 s | 68.6 s | **met**: 79.2 s (first run), 79.3 s (second run) | 1 each | 0 |
| `import.js` during `compare.js` | 5,000 PO rows, 1 min into compare | done < 90 s | 66.3 s | **met**: 28.1 s | 1 | 0 |

0 non-2xx responses in every run, so 0 429 and 0 5xx. Every import: 5,000 rows, 500 POs inserted, 4,500 lines appended, 0 rejected. Peak `queued_jobs`: 4 during compare, 2 during opportunities.

## Findings

1. **#557 holds.** 50 buyers at one request per second on one tenant (about 45 req/s with the token refreshes and the sampler) got 0 429s, against 98% 429s on the 600/min bucket. Latency stayed inside budget at five times the baseline request rate: compare p95 rose from 315 to 357 ms, opportunities stayed at 305 ms. Medians rose (39 to 106 ms, 26 to 90 ms) because the single `--reload` uvicorn process now serves 45 req/s instead of 8.4.
2. **#558: the import meets 90 s in both runs, but alone it did not get faster on this machine.** `import_run.started_at` to `finished_at` was 77.6 s and 78.5 s alone, and 26.6 s during the compare load. The job started within 1 s of `POST /imports` every time. The import was not slower under load. It was about three times faster. That points at the host, not the code. One unverified explanation is that macOS schedules an otherwise idle worker on efficiency cores. The alone numbers leave 11 s of headroom, less than the baseline's 21 s. Staging is still the place to measure this properly.
3. **Not re-run: the import behind a pipeline backlog.** The baseline miss (5 min 16 s in the queue behind 450 pipeline jobs) comes from `app/jobs/queue.py` ordering by `(run_at, id)` with no priority. #558 cut the import's own work. It did not change queue order. Neither scenario this time had a backlog (peak `queued_jobs` 4), so this run says nothing about that case.

## Re-run

On staging once it exists (`.github/workflows/load.yml`), with the read scripts at `THINK_S=1`.
