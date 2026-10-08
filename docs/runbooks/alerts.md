# Alerts

Production alerts come from a cron in the Cloudflare email worker
(`infra/email-worker/src/monitor.ts`, #658). Every five minutes, from outside the
server the stack runs on, it reads `GET /readyz?deep=1`, the web root and
`GET /metrics-lite`, and emails `ALERT_EMAIL_TO` through Resend when a rule fires.
It emails again every six hours while the rule keeps firing, and once when it
resolves. Rule state lives in the worker's `MONITOR_STATE` KV namespace. There is
no Sentry: `SENTRY_DSN` stays blank by decision (2026-10-08), and unhandled
exceptions are in the API container's logs with their request id.

## Rules

| Rule | Condition | Why |
|---|---|---|
| API not ready | `/readyz?deep=1` is not 200: the database, storage (a HEAD on the bucket) or the auth service's JWKS is unreachable, or the API does not answer in 10 s | Nothing works for a buyer; the 503 body names the dependency that is down. |
| Web app down | the web root is not 200 | Buyers cannot load the app. |
| Metrics unreadable | `/metrics-lite` refuses `METRICS_TOKEN` or does not answer | The counter rules below cannot be checked; they keep their last state. |
| Dead jobs present | `dead_jobs > 0` for 15 minutes straight | A dead job exhausted its retries and needs a human: `POST /jobs/{id}/retry` after fixing the cause, or it sits forever. |
| Queue backing up | `oldest_queued_seconds > 900` (15 min) | The oldest queued job should be claimed within seconds under normal load; a growing age means the worker is slow, stuck, or down. |
| Worker silent | `worker_last_seen_seconds > 120` (2 min, heartbeat interval is 30s) | No worker has written a heartbeat recently: the process is down, wedged, or was never started. To a buyer this looks like "nothing happened" after they act on a recommendation. |
| API 5xx rate above 1% | `server_errors_5m > 0` and above 1% of `requests_5m` | A sustained server-error rate means buyers may be unable to complete procurement work. A 503 `model_unavailable` counts too: it means Vertex AI is failing. |

## Reading the counters

```sh
curl -s -H "X-Metrics-Token: $METRICS_TOKEN" https://api.example.com/metrics-lite
# {"dead_jobs": 0, "queued_jobs": 3, "oldest_queued_seconds": 4, "worker_last_seen_seconds": 12, "requests_5m": 214, "server_errors_5m": 0}
curl -s https://api.example.com/readyz?deep=1
# {"status": "ok", "database": "ok", "storage": "ok", "auth": "ok"}
```

`worker_last_seen_seconds` reads as a very large number (not zero) when no
worker has ever reported, so a fresh or fully-down deployment alerts instead
of looking healthy. `requests_5m` and `server_errors_5m` count this API
process's responses over the last five minutes; the API runs as one process, and
a restart starts them at zero.

## Wiring

The cron and the KV binding are in `infra/email-worker/wrangler.toml`
(`env.production`); the first deploy creates the namespace in the deploying
account. The worker reads five secrets, each from Doppler `prd`:

```sh
cd infra/email-worker
for name in WEB_BASE_URL METRICS_TOKEN RESEND_API_KEY ALERT_EMAIL_TO ALERT_EMAIL_FROM; do
  doppler secrets get -p apron -c prd "$name" --plain | pnpm wrangler secret put "$name" --env production
done
make -C ../.. email-worker-deploy ENV=production
```

Rotating `METRICS_TOKEN` or `RESEND_API_KEY` means putting the worker secret again
in the same window. Watch the runs with `pnpm wrangler tail --env production`:
every five minutes one `monitor` line lists each rule as `ok` or its detail.

## Test fire

Run the same `monitor()` the cron runs, with the API pointed at an address that
does not answer, so the API rules fire and one alert email goes to
`ALERT_EMAIL_TO` through the production Resend key:

```sh
doppler run -p apron -c prd -- node infra/email-worker/scripts/test-fire.ts
```

| Date | Operator | Result |
|---|---|---|
| 2026-10-08 11:27 UTC | release of v0.1.10 | Delivered to `ALERT_EMAIL_TO` through Resend: "APRON alert: API not ready, Metrics unreadable" (both `fetch failed`, as intended). The cron and its KV namespace went live with the same deploy. |
