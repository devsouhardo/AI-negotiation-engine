# Doppler

Workplace `ledgercross-team`, project `apron`, configs `dev`, `stg`, `prd` (plus the personal branch `dev_personal` for local overrides). Doppler is the only place secret values live. The repo holds names; Dokploy receives each config through Doppler's Dokploy integration (`prd` to the production environment, `stg` to staging); GitHub Actions receives values the same way. The web image is static and takes only public `VITE_` build args.

## Layout

| Config | ENV | Who reads it | Token |
|---|---|---|---|
| `dev` | local | developers via `doppler run`, the e2e suite locally | personal CLI login (`doppler login`, then `doppler setup` in the repo root) |
| `stg` | staging | Dokploy staging stack, GitHub environment `staging`, Dokploy staging web build args | Doppler Dokploy integration (staging environment) and service token `github-stg` (repository secret `DOPPLER_TOKEN_STAGING`) |
| `prd` | production | Dokploy production stack, GitHub environment `production`, Dokploy production web build args | Doppler Dokploy integration (production environment, connected) and service token `github-prd` (repository secret `DOPPLER_TOKEN_PRODUCTION`) |

Every variable named in `docs/ENGINEERING.md` and `e2e/README.md` exists in every config. Values that are ours to generate (`INBOUND_EMAIL_HMAC_SECRET`, `TOKEN_ENCRYPTION_KEY`, `METRICS_TOKEN`, and the matching `E2E_INGEST_HMAC_SECRET`) were generated per config and never shared across environments. Third-party keys are blank until the owning issue fills them; the settings module fails startup on a blank required value, which is the intended signal.

## Filling values

| Variable group | Filled by | Issue |
|---|---|---|
| `AUTH_JWKS_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE` (api), `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, `AUTH_DATABASE_URL`, `AUTH_JWT_TTL`, `AUTH_FROM` (auth service), `E2E_*_PASSWORD` | Better Auth service and seeded test users | 148, 014, 021, 138 |
| `DATABASE_URL*` | the `postgres` service in `infra/dokploy/web.compose.yml` (stg, prd, already set); local compose values are already in dev. `POSTGRES_PASSWORD` lives in the same configs | 134 |
| `STORAGE_*` (stg, prd) | R2 buckets and tokens | 135 |
| `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `GOOGLE_SERVICE_ACCOUNT_JSON` | Google Cloud project `apron-508204` with Vertex AI enabled; the key is Doppler's rotated secret `VERTEX_SA_KEY` (see Google Cloud below) | 202 |
| `AI_MODEL`, `AI_MODEL_FAST`, `AI_EMBED_MODEL` | model ids chosen by the AI lane, set only in Doppler | 202, 205 |
| `NYLAS_CLIENT_ID`, `NYLAS_API_KEY` | Nylas application and API key, see `docs/integrations/nylas.md` | 342 |
| `RESEND_API_KEY`, `DIGEST_FROM` | Resend | 120 |
| `SENTRY_DSN` | Sentry projects | 139 |
| `INBOUND_EMAIL_DOMAIN`, `APP_BASE_URL`, `WEB_BASE_URL`, optional `WEB_STAGING_BASE_URL`, `VITE_API_BASE_URL`, `E2E_*_URL` (stg, prd) | domains once the Dokploy hosts exist (web: `apron.tuiber.com`) | 133, 136 |
| `DOKPLOY_URL`, `DOKPLOY_TOKEN`, `DOKPLOY_COMPOSE_ID`, `DOKPLOY_WEB_COMPOSE_ID` (stg, prd) | Dokploy project and the deploy pipeline; the deploy workflow reads them from Doppler | 133, 137 |
| `AI_PRICING_JSON` | price table per model id, updated when models change | 054 |

Set a value: `doppler secrets set -p apron -c stg BETTER_AUTH_SECRET --no-interactive` (prompts for the value, never on the command line in shell history). Never paste values into chat, tickets or the repo.

## Google Cloud

Vertex AI calls run as the service account `apron-ai@apron-508204.iam.gserviceaccount.com` (`roles/aiplatform.user` on project `apron-508204`, region `GOOGLE_CLOUD_LOCATION`). Its key is never created by hand: each config carries a rotated secret `VERTEX_SA` on the workplace integration "Org-wide GCP Service Account Keys" (type `gcp_service_account_keys`, impersonating `doppler-impersonation@ledger-secrets.iam.gserviceaccount.com`, which holds `roles/iam.serviceAccountKeyAdmin` at the organization). Doppler mints a fresh key every 30 days and exposes it as `VERTEX_SA_KEY` (the key JSON) and `VERTEX_SA_KEY_NAME`; `GOOGLE_SERVICE_ACCOUNT_JSON` is the reference `${VERTEX_SA_KEY}` in every config, and `app/ai/provider.py` builds its credentials from that JSON directly, with no file on disk.

Two project-level settings make the rotation possible and must be kept if the project is ever recreated: the organization policy `iam.disableServiceAccountKeyCreation` is overridden to `enforce: false` on `apron-508204` only, and `doppler-impersonation@ledger-secrets` holds `roles/iam.serviceAccountViewer` on the project. Add another config or project with a rotated secret through the Doppler dashboard (Add Rotated Secret) or `POST /v3/configs/config/rotated_secrets` with `parameters.serviceAccount`.

## Consumers

- Local: `doppler setup` once, then `doppler run -- make dev`, `doppler run -- make e2e`. Personal overrides go in `dev_personal`.
- Dokploy: Dokploy's built-in Doppler vault provider (Settings, Vault Providers: project `apron`, config `prd`, read-only service token) is assigned to the APRON project; the compose environment is imported from that config, and every name the environment references must exist in the config or the deploy fails with `Doppler: secret "NAME" not found in this config`. Compose-only values live in the same config so one import covers the stack: `API_DOMAIN`, `WEB_DOMAIN`, `VITE_API_BASE_URL`, `IMAGE_TAG`, `GIT_SHA`, `WORKER_CONCURRENCY`, `WORKER_POLL_INTERVAL`, `POSTGRES_PASSWORD`, `POSTGRES_MIGRATE_PASSWORD`, `POSTGRES_APP_PASSWORD` and `PGBOUNCER_APP_PASSWORD` (a reference to `POSTGRES_APP_PASSWORD`). The three database URLs are references too: `DATABASE_URL_MIGRATE` is `apron_migrate` at `postgres:5432`, `DATABASE_URL` is `apron_app` at `postgres:5432`, `DATABASE_URL_POOLED` is `apron_app` at `apron-pgbouncer:6432`, each embedding its role's password secret, so rotating a password is one edit. No Doppler CLI in images.
- GitHub Actions: two repository secrets, `DOPPLER_TOKEN_STAGING` (service token `github-stg`, config `stg`) and `DOPPLER_TOKEN_PRODUCTION` (service token `github-prd`, config `prd`). Workflows pick one by ref (main pushes are staging, `v*` tags are production) and fetch the config with `dopplerhq/secrets-fetch-action`; nothing else is stored in GitHub. `DOKPLOY_URL`, `DOKPLOY_TOKEN`, `DOKPLOY_COMPOSE_ID` and the optional `DOKPLOY_WEB_COMPOSE_ID` live in the Doppler config, and `.github/workflows/deploy.yml` starts with a `preflight` job that skips the deploy with a warning naming whatever is still blank. `ci.yml` job `doppler-wiring` proves the staging token on every push.

  Repository secrets, not environment secrets: the repo is private under a personal GitHub account on the Free plan, which creates environments and deployment records but never delivers environment secrets to a job and refuses required reviewers. The `environment:` bindings stay for the deployment history; a paid plan can move the tokens back into the environments and add the production reviewer (issue 137).

  Writing repository secrets needs repository admin on `ledgercross-team/APRON` (the `ledgercross-team` account in `gh`). From a machine logged in to Doppler and to that account, run once per config (the token value goes straight from Doppler into GitHub and is never printed):

  ```sh
  doppler configs tokens create -p apron -c stg github-stg --plain | gh secret set DOPPLER_TOKEN_STAGING -R ledgercross-team/APRON
  doppler configs tokens create -p apron -c prd github-prd --plain | gh secret set DOPPLER_TOKEN_PRODUCTION -R ledgercross-team/APRON
  ```

## Rotation

Rotate in Doppler, then redeploy consumers: the Dokploy integration pushes new values and a redeploy picks them up; the GitHub sync propagates on its own; the web image is rebuilt on deploy. Service tokens are rotated with `doppler configs tokens revoke` and a new `create`; the runbook in issue 140 lists the order.
