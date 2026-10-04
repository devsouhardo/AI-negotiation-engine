# infra/load

k6 scripts that hold the pilot-load budgets. Each script encodes its budget as a threshold, so `k6 run` exits non-zero on a miss. Never point them at production.

| Script | Load | Budget (threshold) |
|---|---|---|
| `compare.js` | 50 VUs at one request per 6 s, 5 min, `GET /compare` per RFQ and per canonical item | p95 < 800 ms, 0 failed requests |
| `opportunities.js` | 50 VUs at one request per 6 s, 5 min, `GET /opportunities` (default, `status=open`, page 2) | p95 < 500 ms, 0 failed requests |
| `ingest.js` | 45 emails/min, 5 min, `POST /ingest/email`, each a new Message-ID | p95 < 300 ms (accept path only, the parse pipeline runs later), 0 failed requests |
| `import.js` | one 5,000-row PO CSV: presign, PUT, document, mapping, import, poll | done in < 90 s from `POST /imports` |

`compare.js`, `opportunities.js` and `ingest.js` also sample `/metrics-lite` every 5 s; peak queue depth is `queued_jobs` max in the summary.

## The rate limiter caps the load

`app/middleware/limits.py` (#279) is a token bucket: 3,000 requests/minute per tenant for authenticated calls (600 until #557) and 60/minute per client IP for unauthenticated ones (`/ingest/email`, `/metrics-lite`). All 50 buyers share one tenant, so they can make 50 requests/s between them, and ingest from one IP stays under 1/s. `THINK_S=1` fits; faster pacing measures 429s, not the endpoint. `docs/reports/load-2026-10-04-rerun.md` has the `THINK_S=1` run.

"Failed" is any non-2xx response, so 0 failed also means 0 5xx. The scripts send no requests that should get a 4xx.

## Run

Each script signs in once in `setup()` with `EMAIL` and `PASSWORD`, then every VU fetches its own JWT from `/api/auth/token` every 30 s. Dev JWTs live 60 s. Passing `TOKEN` instead uses a fixed bearer token.

```sh
# local stack (make dev), accounts and secrets from Doppler dev
doppler run -- sh -c 'k6 run -e EMAIL=$E2E_BUYER_EMAIL -e PASSWORD=$E2E_BUYER_PASSWORD infra/load/compare.js'
doppler run -- sh -c 'k6 run -e EMAIL=$E2E_BUYER_EMAIL -e PASSWORD=$E2E_BUYER_PASSWORD infra/load/opportunities.js'
doppler run -- sh -c 'k6 run -e INGEST_SECRET=$INBOUND_EMAIL_HMAC_SECRET -e INGEST_ADDRESS=$E2E_INGEST_ADDRESS infra/load/ingest.js'
# admin only (mappings), and it writes 5,000 PO lines: use the Nordic Test tenant, not Harbor Fresh
doppler run -- sh -c 'k6 run -e EMAIL=$E2E_OTHER_ADMIN_EMAIL -e PASSWORD=$E2E_OTHER_ADMIN_PASSWORD infra/load/import.js'
```

For the budget run, start `import.js` about a minute into `compare.js` so the import lands during the read load. `.github/workflows/load.yml` does that against staging; start it with manual dispatch.

| Env | Default | Note |
|---|---|---|
| `BASE_URL` | `http://localhost:8000` | API |
| `AUTH_URL` | `http://localhost:3001` | auth service |
| `WEB_URL` | `http://localhost:5173` | sent as `origin` on sign-in |
| `VUS`, `DURATION` | `50`, `5m` | read scripts; `DURATION` also sets the ingest run length |
| `THINK_S` | `6` | seconds between one buyer's requests; 50 buyers on one tenant need 1 or more (rate limiter, above) |
| `RATE` | `45` | ingest emails per minute; each one runs the document pipeline, model classification included |
| `ROWS` | `5000` | import size |
| `METRICS_TOKEN` | none | needed for `/metrics-lite` from a non-private IP |

Results go in `docs/reports/load-<date>.md`. If a budget is missed, open one issue per endpoint with a flame graph or `EXPLAIN ANALYZE` attached, link it from the report, fix, and re-run. Don't relax a budget to make a run pass.
