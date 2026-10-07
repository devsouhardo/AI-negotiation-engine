# API and worker deploy (Dokploy)

The API and worker run from the same runtime image, built by CI and addressed by
an immutable Git commit tag. Dokploy deploys the image from
`infra/dokploy/compose.yml`; the web, auth and pgbouncer services remain in
`infra/dokploy/web.compose.yml`, and Postgres is a Dokploy database service. Both compose projects join the external
`dokploy-network`, so the API and worker use the existing `apron-pgbouncer` service for
runtime database access.

This document separates repository code from operations that require access to a
real Dokploy server, DNS provider, GHCR package settings or Doppler workspace.
The latter cannot be verified from this repository. Issue #285 is the future
pipeline owner for the automated steps.

## Layout

Create one Dokploy project named `apron` with two environments:

| Environment | Compose service | Compose file | API domain |
|---|---|---|---|
| staging | `apron` | `infra/dokploy/compose.yml` | `api-staging.<domain>` |
| production | `apron` | `infra/dokploy/compose.yml` | `api.<domain>` |

Each environment uses the same compose file and has its own values. Set
`API_DOMAIN` to the environment's API hostname and `IMAGE_TAG` to a full Git
commit SHA. The `apron-api` service is the only Traefik-routed service. The `apron-worker`
service has no published ports and is monitored through the worker heartbeat
reported by `/metrics-lite`.

The API and worker compose file does not define Postgres or pgbouncer a second
time. The services in `web.compose.yml` own that database stack. Ensure the
`apron-pgbouncer` service is attached to `dokploy-network` in Dokploy, alongside its
compose-private network, before starting the API/worker service. Runtime
`DATABASE_URL_POOLED` must therefore use `apron-pgbouncer:6432`; direct
`DATABASE_URL` remains reserved for migrations and administrative tooling.

Every compose service name is prefixed `apron-`. On `dokploy-network` a service name is a
DNS alias shared with every other project on the host, so a bare `api` or `web` is
resolved by neighbours too (a `keptcash` container once reached this API as `api`). The
Dokploy domain records for both composes point at the prefixed names.

## One-time human and ops setup

These steps need credentials or console access and are not performed by the
repository CI job.

1. Provision the US Dokploy host. Restrict SSH to keys, allow only ports 22, 80
   and 443 at the host firewall, enable automatic security updates, protect the
   Dokploy UI with its own authentication and, in production, Cloudflare Access
   or an IP allowlist. Leave the Docker daemon's log config alone on a shared
   host: every service in both compose files rotates its own `json-file` log
   (`x-logging`: `max-size: 20m`, `max-file: 5`).

2. In Dokploy, create project `apron`, environments `staging` and `production`,
   and one Compose service named `apron` in each environment. Point both at
   this repository and `infra/dokploy/compose.yml`. Turn off an independent
   git auto-deploy trigger; deployment should happen after CI and the API
   deploy call described below.

3. Create or confirm the external Docker network `dokploy-network`. Attach the
   API and worker services to it through this compose file. Attach the existing
   `apron-pgbouncer` service from `web.compose.yml` to the same network while keeping
   its private database network. Do not publish Postgres or pgbouncer ports.

4. Add a Dokploy GHCR pull credential for `ghcr.io` and associate it with the
   `apron` project or both Compose services, according to the Dokploy version.
   Use a least-privilege GitHub token that can read the private package, and
   store the value only in the Dokploy credential store. The credential name,
   token value and any generated Docker config must never appear in this repo,
   compose interpolation, build arguments or CI logs.

5. Create the Doppler project `apron` and the `stg` and `prd` configs if they do
   not exist. Populate each config with the API settings named in
   `apps/api/app/config.py` and the matching environment's database, storage,
   auth, AI, email and observability values. The Google service-account JSON is
   a Doppler secret; the runtime integration must expose it as the configured
   credential file without placing it in this repository.

6. Configure Doppler's Dokploy integration so `stg` syncs into Dokploy's
   staging environment and `prd` syncs into production. The integration is the
   source of the container environment; there is no `env_file` and no Doppler
   CLI in the image. Set these compose-only values per environment:

   - `API_DOMAIN`: the hostname used by the Traefik rule.
   - `IMAGE_TAG`: an immutable Git SHA; the future deploy pipeline updates this.
   - `WORKER_CONCURRENCY` and `WORKER_POLL_INTERVAL`: optional operational
     tuning values, defaulting to `4` and `1.0` in the compose file.

### Settings and secret classification

The compose environment passes every setting declared in `app/config.py` to
both services. Values marked secret must be stored in Doppler and are never
written into Dokploy compose YAML.

| Settings | Secret? |
|---|---|
| `DATABASE_URL`, `DATABASE_URL_POOLED`, `DATABASE_URL_MIGRATE`, `DATABASE_URL_TEST`, `DATABASE_URL_TEST_POOLED`, `DATABASE_URL_TEST_MIGRATE` | yes, credentials included |
| `AUTH_JWKS_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE` | no, URLs/identifiers |
| `STORAGE_ENDPOINT`, `STORAGE_BUCKET` | no |
| `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY` | yes |
| `INBOUND_EMAIL_HMAC_SECRET` | yes |
| `INBOUND_EMAIL_DOMAIN` | no |
| `NYLAS_API_URI`, `NYLAS_CLIENT_ID` | no or identifier |
| `NYLAS_API_KEY` | yes |
| `NYLAS_ENABLED` | no |
| `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `AI_MODEL`, `AI_MODEL_FAST`, `AI_EMBED_MODEL`, `AI_EMBED_DIMS`, `AI_PRICING_JSON` | no, except pricing policy should be access-controlled |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | yes |
| `RESEND_API_KEY` | yes |
| `DIGEST_FROM`, `SENTRY_DSN`, `ENV`, `LOG_LEVEL`, `LOG_FORMAT`, `APP_BASE_URL`, `WEB_BASE_URL`, `METRICS_TOKEN` | `METRICS_TOKEN` is yes; the others are no except any provider-specific DSN policy |

## Doppler service tokens and rotation

Create one read-only Doppler service token for each config, with no cross-config
access. Name the tokens for their consumer, for example `dokploy-stg` for
`apron/stg` and `dokploy-prd` for `apron/prd`. Add each token to its matching
Dokploy environment's Doppler integration, never to the repository or compose
file. GitHub Actions uses separate environment-scoped service tokens with the
same config boundary.

For a rotation, create the replacement token first, update the matching Dokploy
integration and GitHub environment secret, force a redeploy, and verify
`/readyz`, `/metrics-lite` and the worker logs. Revoke the old token only after
the new token has been observed in both consumers. Rotate `stg` and `prd`
independently. For a database or provider secret, update the corresponding
Doppler value and redeploy both API and worker so the two processes do not run
with different credentials.

## Deploying a tagged image

The code-only image check is the `image` job in `.github/workflows/ci.yml`; it
builds `infra/Dockerfile` with `GIT_SHA=test` and does not push. The real GHCR
push, `IMAGE_TAG` update, migration ordering, and smoke test are future work in
#285. Until that pipeline exists, an operator may perform the following
break-glass sequence from an authenticated environment, keeping tokens out of
shell history and logs:

1. Build and push `ghcr.io/<owner>/apron-api:<git-sha>` (`<owner>` is `GHCR_OWNER`,
   default `ledgercross-team`) using a short-lived CI identity with package write
   permission. Never use a floating tag.
2. Update `IMAGE_TAG` in the target Dokploy Compose service to that exact SHA.
3. Trigger the Dokploy compose deploy for the target compose id.
4. Watch the API healthcheck and worker logs. Verify the API's `/readyz` and
   `/version` endpoints and confirm `/metrics-lite` reports a fresh heartbeat.
5. Deploy staging first. Production requires the normal human approval and a
   previously verified image; rollback means restoring the previous SHA and
   redeploying it.

The API and worker commands do not run Alembic. The `apron-migrate` service in
`infra/dokploy/compose.yml` does: it runs `alembic upgrade head` once per deploy
as `apron_migrate` over `DATABASE_URL_MIGRATE`, and `apron-api` and `apron-worker` start
only after it exits successfully (`service_completed_successfully`). Postgres
is reachable only inside `dokploy-network`, so migrations cannot run from a
GitHub runner; `.github/workflows/deploy.yml` only updates `IMAGE_TAG` and
triggers the compose deploy. A failed migration leaves the previous api and
worker containers running on the old image.

## Dokploy API call

The future pipeline keeps `DOKPLOY_URL` and `DOKPLOY_TOKEN` in Doppler and
receives them through the GitHub Actions environment integration. They are not
stored in GitHub workflow YAML, this runbook, Dokploy compose variables or the
image. Keep separate `DOKPLOY_STAGING_COMPOSE_ID` and
`DOKPLOY_PROD_COMPOSE_ID` values in the matching GitHub environment.

The API sequence is `compose.update` for `IMAGE_TAG`, followed by
`compose.deploy` for the selected compose id. The exact endpoint path and
request body depend on the Dokploy version, but the call is a token-authenticated
POST equivalent to:

```sh
curl --fail-with-body --silent --show-error \
  --header "x-api-key: $DOKPLOY_TOKEN" \
  --header 'content-type: application/json' \
  --data '{"composeId":"'"$DOKPLOY_STAGING_COMPOSE_ID"'"}' \
  "$DOKPLOY_URL/api/compose.deploy"
```

The pipeline must wait for the compose status to become `done` and fail the
job on an unhealthy service. It must mask the token and never echo response
bodies that could contain environment values.

## Verification

Code-only checks available in this repository:

```sh
docker build -f infra/Dockerfile --build-arg GIT_SHA=local -t apron-api .
# app.main intentionally fails fast without the required #150 settings; use
# dummy values for this local import-only check, never as deployment defaults.
docker run --rm --env-file apps/api/.env.example apron-api python -c "import app.main"
docker compose -f infra/dokploy/compose.yml config
```

The real staging checks are ops-only until a Dokploy host, DNS and credentials
exist:

```sh
curl -fsS "https://api-staging.<domain>/readyz"
curl -fsS "https://api-staging.<domain>/version"
curl -fsS "https://api-staging.<domain>/metrics-lite"
```

## Not done by this code slice

This repository change does not provision a VPS or Dokploy server, create the
staging/production projects, configure DNS or TLS certificates, create a GHCR
pull credential, populate Doppler, push an image to GHCR, call a live Dokploy
API, or prove that both services are healthy on staging with TLS. Those are
human/ops steps or future #285 pipeline work, and remain explicitly open.
