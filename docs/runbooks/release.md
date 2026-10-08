# Release runbook

This runbook covers the code-defined release path for APRON. The `deploy` workflow is
triggered by a push to `main` for staging and by a `v*` tag for production. Production
jobs use the GitHub `production` Environment, so its required reviewers gate the release.

The workflow is intentionally safe to configure before infrastructure exists. This
repository does not have a live Dokploy server, GHCR push credentials, configured GitHub
Environment secrets, or a completed rollback rehearsal. Creating those resources and
performing the first deploy are manual operations described below, not claims made by this
code change.

## Before a release

An operator with repository, Doppler and Dokploy access must complete these prerequisites:

1. In Doppler project `apron`, populate the `stg` and `prd` configurations. The workflow
   reads environment values through `DOPPLER_TOKEN`, including `DATABASE_URL_MIGRATE`,
   `APP_BASE_URL`, and `METRICS_TOKEN`. `DATABASE_URL_MIGRATE` must be a direct,
   migration-capable PostgreSQL URL. It must be reachable through the approved migration
   path; the GitHub runner cannot reach a private Dokploy-only database without that path.
2. Sync the environment to GitHub Actions. The staging and production GitHub Environments
   need `DOPPLER_TOKEN`, `DOKPLOY_URL`, `DOKPLOY_TOKEN`, and respectively
   `DOKPLOY_STAGING_COMPOSE_ID` or `DOKPLOY_PROD_COMPOSE_ID`. Keep values in Doppler and
   let its integration populate GitHub. Never paste a value into this repository or a
   workflow log.
3. Configure the GitHub `production` Environment with the required reviewers. Merely
   naming an Environment in YAML does not configure its reviewers.
4. Create a read-only GHCR pull credential in Dokploy and grant the API/worker compose
   service access to `ghcr.io`. The image pushed by GitHub Actions is
   `ghcr.io/ledgercross-team/apron-api:<commit-sha>`.
5. The repository has separate API and web compose files. Configure
   `DOKPLOY_STAGING_WEB_COMPOSE_ID` and `DOKPLOY_PROD_WEB_COMPOSE_ID` when Dokploy stores
   them as separate compose records. The workflow falls back to the corresponding API
   compose ID only for a deliberately unified Dokploy compose setup.
6. Ensure the API's `APP_BASE_URL` resolves to the target API, its `/metrics-lite` probe
   accepts the supplied `METRICS_TOKEN` from outside the Dokploy network, and the worker is
   running. The smoke test treats `worker_last_seen_seconds >= 120` as a failure, matching
   the `Worker silent` rule in `docs/runbooks/alerts.md`.

These are ops-only setup steps. The workflow does not create a Dokploy project, DNS/TLS
records, GHCR credentials, Doppler values, Environment reviewers, or database connectivity.

## Cut a release

### Staging from `main`

Merge only after the required CI checks are green. A push to `main` starts the staging
workflow and queues behind any current staging deploy. The workflow builds and pushes the
immutable API image, runs Alembic against `DATABASE_URL_MIGRATE`, updates the API compose
`IMAGE_TAG`, deploys it, waits up to five minutes for `composeStatus=done`, updates the web
compose metadata, deploys it, and runs the four available smoke probes.

### Production from a tag

Rehearse the pending migrations first, as production runs them: as `apron_migrate`,
which owns the public tables but cannot see schema `auth`. Tests migrate as a superuser
and miss what that role may not do; v0.1.10's migrate step failed on 0660 this way and
the API stayed down until a rollback. With a local stack up (`scripts/dev-local.sh infra`):

```sh
ssh tuiber 'docker exec $(docker ps -q -f name=apron-postgres-f6ghfl) pg_dump -U apron -d apron --schema-only' > /tmp/prod-schema.sql
psql "$LOCAL_SUPERUSER_URL" -c 'CREATE DATABASE prod_rehearsal'  # roles apron, apron_migrate, apron_app must exist
psql "$LOCAL_SUPERUSER_URL/prod_rehearsal" -f /tmp/prod-schema.sql
psql "$LOCAL_SUPERUSER_URL/prod_rehearsal" -c "insert into alembic_version values ('<production revision>')"
cd apps/api && DATABASE_URL_MIGRATE=postgresql+asyncpg://apron_migrate:<local password>@localhost:<port>/prod_rehearsal uv run alembic upgrade head
```

The dump is schema only: no customer rows leave the server. Then create and push an
annotated tag at the commit that was qualified in staging:

```sh
git fetch origin main --tags
git checkout main
git pull --ff-only origin main
git tag -a v0.1.0 -m "release v0.1.0"
git push origin v0.1.0
```

Replace `v0.1.0` with the next release tag. The `v*` push targets production, pauses at
the configured Environment reviewer gate, then runs the same image, migration, API, web and
smoke sequence. A tag deploy has its own production concurrency queue.

## What to watch

The workflow job summary records the target environment, commit SHA, actor and the API
Sentry release identifier (`0.1.0+<sha>`) when `SENTRY_DSN` is configured. Monitor:

- `image`: the immutable GHCR tag equals the commit SHA. There is no `latest` tag.
- `migrate`: Alembic completed before the API compose deploy. A migration failure stops the
  release before application traffic changes.
- `deploy-api` and `deploy-web`: both Dokploy calls returned successfully and each compose
  status reached `done` within five minutes.
- `smoke`: `/healthz`, `/readyz`, `/version`, and `/metrics-lite` each returned HTTP 200;
  `/version` matched the commit SHA; `worker_last_seen_seconds` was below 120 seconds.

On a failure, preserve the workflow URL, target environment, commit SHA and Dokploy
deployment status in the incident record. The workflow never prints Dokploy responses or
secret values. The smoke script does not call `/me` or `/opportunities`: those endpoints do
not exist in this repository yet. Its source contains a TODO for adding authenticated
checks after the endpoints land.

## Roll back

Rollback is an operator action unless the staging smoke step can identify a previous API
`IMAGE_TAG`; in that case the workflow requests an API rollback automatically after a
staging smoke failure. Verify the result with `/readyz`, `/version`, and `/metrics-lite`.
The first rollback rehearsal remains outstanding until a human runs it on staging.

1. Identify the last known-good API commit SHA and web commit SHA from the successful
   workflow summary or Dokploy's compose configuration. Do not use `latest`.
2. Set the API compose's `IMAGE_TAG` to the previous API SHA with `compose.update`, then
   call `compose.deploy` for the environment's API compose ID. Watch `compose.one` until
   `composeStatus` is `done`:

   ```sh
   set -eu
   # DOKPLOY_URL, DOKPLOY_TOKEN and the compose id come from the target Doppler config.
   printf '::add-mask::%s\n' "$DOKPLOY_TOKEN"
   curl --fail --silent --show-error \
     -H "x-api-key: $DOKPLOY_TOKEN" -H 'content-type: application/json' \
     --data '{"composeId":"<api-compose-id>","env":"IMAGE_TAG=<previous-api-sha>"}' \
     "$DOKPLOY_URL/api/compose.update" >/dev/null
   curl --fail --silent --show-error \
     -H "x-api-key: $DOKPLOY_TOKEN" -H 'content-type: application/json' \
     --data '{"composeId":"<api-compose-id>"}' \
     "$DOKPLOY_URL/api/compose.deploy" >/dev/null
   curl --fail --silent --show-error \
     -H "x-api-key: $DOKPLOY_TOKEN" \
     --get --data-urlencode 'composeId=<api-compose-id>' \
     "$DOKPLOY_URL/api/compose.one" | jq -e '.composeStatus == "done"'
   ```

3. Roll back the web compose the same way, using its compose ID and setting `GIT_SHA` to
   the previous web commit SHA. If the API and web were intentionally unified in Dokploy,
   use the shared compose ID and update the variables that compose file consumes.
4. Confirm the API `/version` and the web `/version.json` both identify the intended
   previous commit. Check `/metrics-lite` and logs for a fresh worker heartbeat.
5. Record who performed the rollback, both restored SHAs, the reason, and the verification
   output. Open a forward-fix issue if the release exposed a migration or compatibility
   problem.

### Migration policy

Migrations are additive-first and drop-later. A release must remain compatible with the
previous API for one release: add new columns/tables or indexes first, deploy code that can
read both shapes, stop writing the old shape, and only then remove the old shape in a later
release. This is what makes restoring a previous `IMAGE_TAG` safe.

Do not run an automatic `alembic downgrade` during a rollback. If a migration is destructive,
stop and choose a forward-compatible migration or a database restore with the database
runbook and change ticket. A downgrade is a break-glass operation requiring an operator,
backup and explicit review of data-loss implications.

## Break-glass only

If the workflow or Dokploy API is unavailable, an authorized operator may use the existing
Dokploy host procedure in `docs/runbooks/deploy.md` and `docs/runbooks/database.md`. A
break-glass action must preserve the same immutable SHA, migration policy, audit record and
verification checks. Do not use ad hoc host commands as the normal release path.

## Current code-only boundary

The YAML parser, smoke script lint/type checks and local smoke run are verifiable in this
repository. A real GHCR push, Dokploy HTTP call, GitHub Environment approval, staging
deploy, production deploy, and rollback rehearsal require infrastructure and credentials
that are not present here; none is represented as completed by this change.
