# Alerts

Alert rules against `GET /metrics-lite` (issue 201). The endpoint is
unauthenticated from the Dokploy stack's own Docker network, or reachable
from outside it with `X-Metrics-Token`. Expanded with delivery channels and
on-call routing in issue 287.

| Rule | Condition | Why |
|---|---|---|
| Dead jobs present | `dead_jobs > 0` for 15 minutes straight | A dead job exhausted its retries and needs a human: `POST /jobs/{id}/retry` after fixing the cause, or it sits forever. |
| Queue backing up | `oldest_queued_seconds > 900` (15 min) | The oldest queued job should be claimed within seconds under normal load; a growing age means the worker is slow, stuck, or down. |
| Worker silent | `worker_last_seen_seconds > 120` (2 min, heartbeat interval is 30s) | No worker has written a heartbeat recently: the process is down, wedged, or was never started. To a buyer this looks like "nothing happened" after they act on a recommendation. |

## Reading the counters

```sh
curl -s -H "X-Metrics-Token: $METRICS_TOKEN" https://api.example.com/metrics-lite
# {"dead_jobs": 0, "queued_jobs": 3, "oldest_queued_seconds": 4, "worker_last_seen_seconds": 12}
```

`worker_last_seen_seconds` reads as a very large number (not zero) when no
worker has ever reported, so a fresh or fully-down deployment alerts instead
of looking healthy.
