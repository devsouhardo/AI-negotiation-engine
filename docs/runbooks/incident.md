# Incident response

This runbook is for an API, worker, web, mailbox, storage, database or security
incident. It is written for the current Dokploy topology: the API and worker
are in `infra/dokploy/compose.yml`; the web, auth service, Postgres and
pgbouncer are in `infra/dokploy/web.compose.yml`. The release and rollback
sequence is in [release.md](release.md), and the deployment details are in
[deploy.md](deploy.md).

## Severity and escalation

Use the highest severity that applies. If the impact is unclear, start one
level higher and lower it after evidence is collected.

| Severity | Trigger | Escalation |
| --- | --- | --- |
| SEV1 | Broad outage, suspected cross-tenant exposure, data loss, credential compromise, or an unsafe financial action | Page the on-call operator, incident commander, platform owner and security owner immediately. Post in the incident channel. |
| SEV2 | Core API or worker degradation, repeated 5xx responses, queue growth, or one tenant unable to work | Page the on-call operator and service owner. Add the incident commander if it lasts more than 15 minutes or expands. |
| SEV3 | An isolated non-critical feature is failing with a safe workaround | Notify the owning team in the operations channel and open a ticket. Escalate to SEV2 if the workaround fails. |
| SEV4 | A question, planned maintenance event or low-risk defect with no customer impact | Record it in the normal backlog. No page is required. |

The alert conditions and the first three actions for each condition are in
[alerts.md](alerts.md). That file is explicit that real Sentry projects,
uptime checks, alert routing and on-call paging are not wired in this
environment. The escalation roles above are the intended roster when paging is
configured. Until then, contact the approved operations roster manually and do
not describe an alert as delivered or paged unless a human received it.

## First 15 minutes

Record the UTC start time, reporter, severity, affected environment and the
last known good release before making a change. Keep all tokens, cookies,
passwords, message bodies and customer data out of the incident channel and
notes.

### 0 to 3 minutes: acknowledge and scope

1. Assign an incident commander, communications lead and technical lead. For a
   suspected security incident, assign a security lead before inspecting data.
2. Check the configured status page, if one exists, and the Sentry project for
   the affected environment. A missing dashboard or alert notification is an
   infrastructure gap, not evidence that the service is healthy.
3. Check the API probes. Replace every angle-bracket placeholder before
   running a command.

```sh
curl --fail-with-body --silent --show-error "https://<api-host>/healthz"
curl --fail-with-body --silent --show-error "https://<api-host>/readyz"
curl --fail-with-body --silent --show-error "https://<api-host>/version"
```

Expected healthy responses are HTTP 200, `{"status":"ok"}` for `/healthz`,
and a response with `"database":"ok"` for `/readyz`. `/version` identifies
the running API release.

### 3 to 6 minutes: inspect the real metrics-lite counters

From outside the Dokploy network, `/metrics-lite` requires the environment's
`METRICS_TOKEN` in the `X-Metrics-Token` header. From an API container on the
private Docker network, the token is not needed. The endpoint is cached for up
to 10 seconds and returns exactly these fields:

| Field | Meaning |
| --- | --- |
| `dead_jobs` | Jobs that exhausted their retries and are in `dead` status. |
| `queued_jobs` | Jobs currently waiting to run. |
| `oldest_queued_seconds` | Age in seconds of the oldest queued job, or `0` when none is queued. |
| `worker_last_seen_seconds` | Age in seconds of the most recent worker heartbeat. It is `999999` when no worker has ever reported. |

```sh
curl --fail-with-body --silent --show-error \
  --header "X-Metrics-Token: <metrics-token>" \
  "https://<api-host>/metrics-lite" | jq .
```

Compare the result with [alerts.md](alerts.md): a dead job is actionable,
`oldest_queued_seconds > 900` indicates queue backing up, and
`worker_last_seen_seconds > 120` indicates a silent worker. Do not infer an API
5xx rate from this endpoint because it does not return an HTTP response count.

### 6 to 10 minutes: inspect Dokploy logs

Use an SSH account approved for the target Dokploy host. The compose file path
is the path configured for the corresponding Dokploy Compose service. The
command follows all pages that Docker has retained and includes timestamps.

```sh
ssh -o BatchMode=yes -p <ssh-port> <ssh-user>@<dokploy-host> \
  "docker compose -f <remote-api-compose-file> logs --since 15m --timestamps --no-color api worker"

ssh -o BatchMode=yes -p <ssh-port> <ssh-user>@<dokploy-host> \
  "docker compose -f <remote-web-compose-file> logs --since 15m --timestamps --no-color web auth postgres pgbouncer"
```

Do not paste logs containing authorization headers, cookies, secret-shaped
environment values or supplier message bodies into an incident record. Save a
restricted copy only when the incident policy permits it.

### 10 to 15 minutes: stabilize and communicate

1. If the incident follows a release, stop further deploys and use the
   compatible rollback sequence in [release.md](release.md). Do not run an
   Alembic downgrade as an automatic rollback.
2. If only the worker is affected, preserve the queue and inspect the failed
   job before retrying it. Use `POST /jobs/{id}/retry` only after the cause is
   fixed and the job is safe to replay.
3. If a secret may be exposed, declare SEV1, preserve evidence, stop sharing
   the value, and follow [rotate-secrets.md](rotate-secrets.md). Do not delete
   evidence or rotate blindly before the incident commander records the scope.
4. Send the first update using the template below. State what is known, what is
   being checked and the next update time. Never guess an impact number.

## Communication templates

### Internal incident update

```text
Incident: <short title>
Environment: <stg or prd>
Severity: <SEV1|SEV2|SEV3|SEV4>
Started UTC: <yyyy-mm-dd hh:mm>
Incident commander: <role or name in approved roster>
Current impact: <known impact, or "under investigation">
Evidence: <probe, metric field, log time range or alert reference>
Action in progress: <one sentence>
Data or security concern: <none known, or restricted summary>
Next update UTC: <yyyy-mm-dd hh:mm>
```

### Resolution update

```text
Resolved: <short title>
Environment: <stg or prd>
Resolved UTC: <yyyy-mm-dd hh:mm>
Customer impact window: <start UTC> to <end UTC>
Fix or mitigation: <one sentence>
Verification: <HTTP status and relevant metrics fields>
Follow-up owner: <role or name in approved roster>
Postmortem due: <yyyy-mm-dd>
```

## Postmortem template

Create the postmortem after service recovery. Restrict any tenant or supplier
details to the approved incident system and use identifiers rather than names.

```text
# Postmortem: <short title>

Date: <yyyy-mm-dd>
Environment: <stg or prd>
Severity: <SEV1|SEV2|SEV3|SEV4>
Incident commander: <role or name>
Technical lead: <role or name>

## Summary
<What happened and who was affected.>

## Timeline (UTC)
- <hh:mm> <observable event>
- <hh:mm> <decision or mitigation>
- <hh:mm> <recovery verification>

## Detection
<How the incident was detected. Say explicitly if no real alert or page fired.>

## Impact
<Duration, affected capabilities and data-integrity result. Use no customer names.>

## Root cause and contributing factors
<Technical cause, process cause and why existing controls did or did not help.>

## What went well
<Specific controls or decisions that reduced impact.>

## What went poorly
<Specific gaps, including missing wiring or untested procedures.>

## Actions
- [ ] <owner> <action> <due date>

## Evidence and verification
<Links to restricted logs, release SHA, probe output and metrics output.>
```

## Verification

After mitigation, run the same probes and record the output without tokens or
private data:

```sh
curl --fail-with-body --silent --show-error "https://<api-host>/healthz"
curl --fail-with-body --silent --show-error "https://<api-host>/readyz"
curl --fail-with-body --silent --show-error \
  --header "X-Metrics-Token: <metrics-token>" \
  "https://<api-host>/metrics-lite" | jq .
```

The observable recovery result is HTTP 200 from all three probes, a ready
response with `"database":"ok"`, and `worker_last_seen_seconds` below the
silent-worker threshold. Confirm the relevant queue and dead-job counters are
stable before closing the incident.

This runbook was not executed or timed against a live staging environment in
this code-only slice.
