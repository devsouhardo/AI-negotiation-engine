# Rotate secrets

This runbook covers the names used by the current API, auth service, Dokploy
stack and deployment workflows. Secret values never belong in this file, a
commit, a ticket or a command argument. The source of truth for API settings is
[`apps/api/app/config.py`](../../apps/api/app/config.py). The Doppler project
is `apron` with `dev`, `stg` and `prd` configs, as described in
[`docs/integrations/doppler.md`](../integrations/doppler.md).

## Preconditions

Only an operator with access to the relevant provider, Doppler config and
Dokploy environment may rotate a value. Work on one environment at a time.
Keep the old provider credential active until the new value has been deployed
and verified, unless the incident requires immediate revocation.

The normal consumer sequence is: update the value in Doppler, let Doppler's
Dokploy and GitHub integrations propagate it, redeploy every consumer, then
verify. Follow the actual deployment mechanics in
[`deploy.md`](deploy.md) and [`release.md`](release.md). Doppler does not
update an already-running process until that process is redeployed.

Required tools are `doppler`, `curl`, `jq`, `psql` and `docker`; use the vendor
installation instructions for the current operating system. For Debian or
Ubuntu, the JSON helper can be installed with:

```sh
sudo apt-get update
sudo apt-get install -y jq
```

For macOS with Homebrew:

```sh
brew install jq
```

Do not run these commands against production until the change has an approved
ticket, an operator and a rollback plan.

## Secret inventory

The table lists names, consumers and the config boundary. A name in the `dev`
column is local or test-only unless the consumer row says otherwise. The
`stg` and `prd` values are independent and must never be copied between
environments.

### API and auth settings

| Name | Consumer | Doppler location | Rotation notes |
| --- | --- | --- | --- |
| `DATABASE_URL` | API migration path | `dev`, `stg`, `prd` | Direct PostgreSQL URL for `apron_migrate` in deployed environments. |
| `DATABASE_URL_POOLED` | API and worker runtime | `dev`, `stg`, `prd` | Pooled URL for `apron_app`; update with `PGBOUNCER_APP_PASSWORD` together. |
| `DATABASE_URL_MIGRATE` | API Alembic override | `dev`, `stg`, `prd` | Optional direct migration URL. Update it when it is set and points at the rotated role. |
| `DATABASE_URL_TEST` | API local test harness | `dev` | Optional test database URL. It is not a production runtime credential. |
| `DATABASE_URL_TEST_POOLED` | API RLS test harness | `dev` | Optional test pooled URL. It is not a production runtime credential. |
| `DATABASE_URL_TEST_MIGRATE` | API test migration harness | `dev` | Optional direct test migration URL. It is not a production runtime credential. |
| `STORAGE_ACCESS_KEY` | API and worker R2 or MinIO client | `dev`, `stg`, `prd` | R2 access key. Create the replacement token before updating Doppler. |
| `STORAGE_SECRET_KEY` | API and worker R2 or MinIO client | `dev`, `stg`, `prd` | R2 secret key. Create the replacement token before updating Doppler. |
| `INBOUND_EMAIL_HMAC_SECRET` | API inbound-email check and Cloudflare Email Worker | `dev`, `stg`, `prd` | Coordinate the Cloudflare Email Worker signer and API cutover (see [`docs/integrations/email-routing.md`](../integrations/email-routing.md)). The current API has one accepted secret and no dual-secret grace period; worker secret is updated via `wrangler secret put`. |
| `NYLAS_API_KEY` | API Nylas client | `dev`, `stg`, `prd` | Create a replacement in Nylas, update Doppler, redeploy API and worker, then revoke the old key. |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | API Google credential material | `dev`, `stg`, `prd` | Rotates itself: it references Doppler's rotated secret `VERTEX_SA_KEY`, re-minted every 30 days by the GCP Service Account Keys integration. To rotate now, trigger the `VERTEX_SA` rotated secret in the Doppler dashboard, then redeploy API and worker. |
| `RESEND_API_KEY` | API digest mail and auth-service mail | `dev`, `stg`, `prd` | Create a replacement in Resend, update Doppler, redeploy API and auth, then revoke the old key. |
| `METRICS_TOKEN` | External `/metrics-lite` callers | `dev`, `stg`, `prd` | Update alert and smoke-test consumers in the same change, then redeploy the API. |
| `SENTRY_DSN` | API Sentry client | `dev`, `stg`, `prd` | Treat as sensitive routing data. Update Doppler and redeploy the API. No real paging is implied by configuring this value. |

`STORAGE_ENDPOINT`, `STORAGE_BUCKET`, `INBOUND_EMAIL_DOMAIN`,
`NYLAS_API_URI`, `NYLAS_CLIENT_ID`, `GOOGLE_CLOUD_PROJECT`,
`GOOGLE_CLOUD_LOCATION`, `AI_MODEL`, `AI_MODEL_FAST`, `AI_EMBED_MODEL`,
`AI_EMBED_DIMS`, `AI_PRICING_JSON`, `DIGEST_FROM`, `ENV`, `LOG_LEVEL`,
`LOG_FORMAT`, `APP_BASE_URL` and `WEB_BASE_URL` are configuration values, not
secret values. They still live in the matching Doppler config and may need a
coordinated redeploy when changed.

### Better Auth service and database roles

| Name | Consumer | Doppler location | Rotation notes |
| --- | --- | --- | --- |
| `BETTER_AUTH_SECRET` | Better Auth sessions and cookies | `dev`, `stg`, `prd` | Every session is invalidated. Better Auth encrypts its JWKS private key with this secret, so in the same window run `DELETE FROM auth.jwks;` or token minting fails; the next sign-in creates a new key pair. Redeploy auth; the API verifies JWTs through JWKS. |
| `AUTH_DATABASE_URL` | Better Auth direct PostgreSQL connection | `dev`, `stg`, `prd` | Direct URL to the auth schema. Update it when the auth database role password changes. |
| `POSTGRES_PASSWORD` | Postgres `apron` bootstrap superuser | `dev`, `stg`, `prd` | On an existing volume, update the role with SQL first. The compose variable is otherwise only used on a fresh volume. |
| `POSTGRES_MIGRATE_PASSWORD` | `init-prod.sh` bootstrap input for `apron_migrate` | `stg`, `prd` | On an existing volume, update `apron_migrate` with SQL and then update this value for future fresh-volume bootstrap. |
| `POSTGRES_APP_PASSWORD` | `init-prod.sh` bootstrap input for `apron_app` | `stg`, `prd` | On an existing volume, update `apron_app` with SQL and then update this value for future fresh-volume bootstrap. |
| `PGBOUNCER_APP_PASSWORD` | pgbouncer generated `userlist.txt` | `stg`, `prd` | Must match the password in `DATABASE_URL_POOLED`; redeploy pgbouncer, API and worker. |
| `AUTH_FROM` | Better Auth mail sender identity | `dev`, `stg`, `prd` | Not a secret, but update only with an approved sender identity. |

`MINIO_ROOT_PASSWORD` is a local compose credential, not a staging or
production R2 credential. It is defined by the local Docker stack and must not
be copied into `stg` or `prd`.

### Deployment and test credentials

| Name | Consumer | Location | Rotation notes |
| --- | --- | --- | --- |
| `DOPPLER_TOKEN` | GitHub Actions environment integration | GitHub `staging` and `production` environments, sourced from matching Doppler config | Create a replacement config token, update the matching integration, run a deploy, then revoke the old token. |
| `DOKPLOY_TOKEN` | GitHub Actions Dokploy API calls | GitHub `staging` and `production` environments, sourced from matching Doppler config | Create a replacement in the Dokploy control plane, update the matching consumer and redeploy nothing else. |
| `STAGING_SSH_PRIVATE_KEY` | Staging reset workflow | GitHub `staging` environment or approved SSH secret manager | Replace the key and its host-key entry together, then verify the staging workflow when it exists. |
| `E2E_ADMIN_PASSWORD` | Auth seed and e2e admin | `dev`, `stg` | Rotate through the approved password manager and update the matching seed environment. |
| `E2E_BUYER_PASSWORD` | Auth seed and e2e buyer | `dev`, `stg` | Rotate through the approved password manager and update the matching seed environment. |
| `E2E_OTHER_ADMIN_PASSWORD` | Auth seed and e2e isolation admin | `dev`, `stg` | Rotate through the approved password manager and update the matching seed environment. |
| `E2E_OPERATOR_PASSWORD` | Auth seed and e2e operator | `dev`, `stg` | Rotate through the approved password manager and update the matching seed environment. |
| `E2E_NOORG_PASSWORD` | Auth seed and e2e no-organization user | `dev`, `stg` | Rotate through the approved password manager and update the matching seed environment. |
| `E2E_INGEST_HMAC_SECRET` | e2e signed inbound-email requests | `dev`, `stg` | Rotate the test sender and test environment together. It is separate from `INBOUND_EMAIL_HMAC_SECRET`. |

`GITHUB_TOKEN` is the GitHub Actions-provided token used by the workflow and
is not a Doppler value. `DOKPLOY_STAGING_COMPOSE_ID`,
`DOKPLOY_PROD_COMPOSE_ID`, `DOKPLOY_STAGING_WEB_COMPOSE_ID` and
`DOKPLOY_PROD_WEB_COMPOSE_ID` identify compose records. They are not secret
values, but keep their environment boundaries.

## Important non-secrets and stale names

The current Nylas design stores only a Nylas `grant_id`; APRON never stores a
Google or Microsoft provider token. There is no `TOKEN_ENCRYPTION_KEY` in
`apps/api/app/config.py`, no token-encryption consumer in the merged Nylas
path, and no re-encryption procedure. Do not create or rotate that name. The
historical line mentioning it in `docs/integrations/doppler.md` is not an
application setting. The old direct-Google names `GOOGLE_OAUTH_CLIENT_ID` and
`GOOGLE_OAUTH_CLIENT_SECRET` are likewise not used by the current Nylas path.

## Rotate without downtime

For credentials with overlapping validity, keep the old credential active while
the new Doppler value is propagated and consumers are redeployed. Existing
connections continue to serve while replacement consumers start. The inbound
email HMAC is the exception: the current code accepts one value, so its
coordinated cutover must use the pause or retry guidance in step 4.

### 1. Record the change

Record the environment, secret name, reason, operator, provider change id and
consumer list in the restricted change system. Use only the name, never the
value. Confirm that a rollback value remains available in the provider or
approved secret manager.

### 2. Create the replacement at the provider

For R2, Nylas, Resend, Google or Dokploy, create a replacement credential with
the same least-privilege scope and environment boundary. Do not revoke the old
credential yet.

For an application-generated value, generate it locally without printing it:

```sh
NEW_SECRET="$(openssl rand -hex 32)"
printf '%s\n' "$NEW_SECRET" | doppler secrets set <secret-name> \
  --project apron --config <dev|stg|prd> --no-interactive
unset NEW_SECRET
```

For a value supplied by a provider or password manager, use Doppler's secure
interactive input. Do not put the value in the command line:

```sh
doppler secrets set <secret-name> --project apron --config <dev|stg|prd>
```

`GOOGLE_SERVICE_ACCOUNT_JSON` is not set by hand: it references the rotated
secret `VERTEX_SA_KEY` (see `docs/integrations/doppler.md`, Google Cloud), and
the API reads the key JSON straight from the environment. Never commit or
paste that JSON.

### 3. Handle database passwords in the right order

Use a direct connection for role changes. Do not use the pooled URL for
`ALTER ROLE`. Generate a hex password so the SQL literal remains safe, change
the role, then update every matching Doppler value before redeploying:

```sh
NEW_ROLE_PASSWORD="$(openssl rand -hex 32)"
printf "ALTER ROLE <apron_app|apron_migrate|apron> PASSWORD '%s';\n" "$NEW_ROLE_PASSWORD" | \
  doppler run --project apron --config <stg|prd> -- sh -c \
  'psql "$DATABASE_URL" -v ON_ERROR_STOP=1'
unset NEW_ROLE_PASSWORD
```

The placeholder in the SQL must be replaced with one role per invocation.
After the SQL succeeds:

- For `apron_app`, update `DATABASE_URL_POOLED` and
  `PGBOUNCER_APP_PASSWORD` together. Update `POSTGRES_APP_PASSWORD` too so a
  future fresh volume starts with the same password.
- For `apron_migrate`, update `DATABASE_URL` and `DATABASE_URL_MIGRATE` when
  the latter is set. Update `POSTGRES_MIGRATE_PASSWORD` for future bootstrap.
- For `apron`, update `AUTH_DATABASE_URL` if it uses that role and update
  `POSTGRES_PASSWORD`. On an existing volume, changing `POSTGRES_PASSWORD`
  alone does not change the database role.

Use the interactive Doppler command from step 2 for each URL. Encode reserved
characters in the password before putting a password into a URL. Then follow
the deploy order in [release.md](release.md): migration, API and worker,
web, and smoke checks as applicable. Redeploy pgbouncer whenever
`PGBOUNCER_APP_PASSWORD` changes so its generated `userlist.txt` is rebuilt.

### 4. Coordinate inbound HMAC rotation

The current API validates one `INBOUND_EMAIL_HMAC_SECRET`. There is no
dual-secret configuration, so an update cannot be advertised as seamless if
the sender and API are updated at different times. Coordinate the sender's
cutover and API redeploy in one maintenance window, pause or queue delivery at
the sender if that facility exists, then send a signed test message and verify
the document appears. If the sender cannot pause and retry, stop and request a
dual-secret implementation before rotating in a no-downtime requirement.

The production inbound sender is the Cloudflare Email Worker (`apron-email-worker`).
Cloudflare Workers do not read Doppler directly at runtime; their secrets are
injected via Wrangler. When rotating `INBOUND_EMAIL_HMAC_SECRET` in Doppler,
pipe the new secret to the worker's environment before or immediately upon API
redeployment:

```sh
doppler secrets get -p apron -c <stg|prd> INBOUND_EMAIL_HMAC_SECRET --plain | \
  wrangler secret put INBOUND_EMAIL_HMAC_SECRET --env <staging|production>
```

A secret mismatch causes the API to reject inbound emails with HTTP 401, which
the worker treats as a permanent error and bounces to the sender. See
[`docs/integrations/email-routing.md`](../integrations/email-routing.md) for full
DNS, worker configuration and local testing details.

### 5. Redeploy and verify consumers

Update the Doppler value first. Doppler's Dokploy sync and GitHub sync propagate
the new value to their destinations; they do not need a second manually copied
secret. Redeploy the consumers using [deploy.md](deploy.md) or the automated
sequence in [release.md](release.md).

```sh
curl --fail-with-body --silent --show-error "https://<api-host>/readyz"
curl --fail-with-body --silent --show-error \
  --header "X-Metrics-Token: <metrics-token>" \
  "https://<api-host>/metrics-lite" | jq .
ssh -o BatchMode=yes -p <ssh-port> <ssh-user>@<dokploy-host> \
  "docker compose -f <remote-api-compose-file> ps"
ssh -o BatchMode=yes -p <ssh-port> <ssh-user>@<dokploy-host> \
  "docker compose -f <remote-api-compose-file> logs --since 5m --timestamps --no-color api worker"
```

Expected results are HTTP 200 from `/readyz`, a metrics response containing
the four fields documented in [alerts.md](alerts.md), healthy API and worker
containers, and no authentication errors in recent logs. Verify provider
access with the smallest safe operation that does not expose data. For a
`BETTER_AUTH_SECRET` change, expect existing sessions to require sign-in
again. For `SENTRY_DSN`, configuring the value is not proof of a real Sentry
project or paging route.

### 6. Revoke the old credential

Revoke the old provider key only after the new consumers have passed
verification and the rollback window has closed. Record the revocation time
and the verification output without secret values.

## Rollback

If verification fails, restore the prior value in Doppler, redeploy the same
consumers, and rerun the probes. Restore the provider's old credential only if
it has not been revoked. A `BETTER_AUTH_SECRET` rollback invalidates any
sessions created after the replacement was deployed, so record that impact.
For a database role rollback, run `ALTER ROLE` through the direct URL and keep
the matching URL, pgbouncer and bootstrap values consistent.

## Verification record

```text
Secret name: <name only>
Environment: <dev|stg|prd>
Operator: <role or name>
Started UTC: <yyyy-mm-dd hh:mm>
Provider change: <ticket or provider id>
Consumers redeployed: <api, worker, auth, pgbouncer, web, workflow>
Verification: <HTTP status, container state and safe provider check>
Old value revoked UTC: <yyyy-mm-dd hh:mm or not yet>
Rollback needed: <yes or no>
```

This runbook was not executed or timed against a live staging environment in
this code-only slice.
