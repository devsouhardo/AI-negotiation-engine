# Doppler

Workplace `ledgercross-team`, project `apron`, two configs in use: `dev` and `prd` (plus the personal branch `dev_personal` for local overrides; `stg` exists but nothing reads it, there is no staging stack). Doppler is the only place secret values live. The repo holds names; Dokploy receives `prd` through Doppler's vault provider; GitHub Actions receives `dev` through a Doppler config sync into repository secrets and `prd` through a service token at deploy time. Every key in `prd` should also exist in `dev` with a local value (current exceptions are listed under Sandbox until delivery); `dev` additionally carries the e2e dummy accounts for every role and the test database URLs. The web image is static and takes only public `VITE_` build args.

## Layout

| Config | ENV | Who reads it | Token |
|---|---|---|---|
| `dev` | local | developers via `doppler run`, the e2e suite locally, CI test and e2e jobs through the synced repository secrets | personal CLI login (`doppler login`, then `doppler setup` in the repo root); config sync "Actions: ledgercross-team / APRON" (GitHub Actions, target repository) |
| `prd` | production | Dokploy production stack and web build args, the deploy workflow | Dokploy vault provider (service token `apron-dokploy`) and service token `github-prd` (repository secret `DOPPLER_TOKEN_PRODUCTION`) |
| `stg` | unused | nothing; kept only so the config history stays | none needed; `DOPPLER_TOKEN_STAGING` and the `github-stg` and `gha-deploy-staging` tokens are dead weight |

Every variable named in `docs/ENGINEERING.md` and `e2e/README.md` exists in `dev` and `prd`. Values that are ours to generate (`INBOUND_EMAIL_HMAC_SECRET`, `METRICS_TOKEN`, and the matching `E2E_INGEST_HMAC_SECRET`) were generated per config and never shared across environments. Third-party keys are blank until the owning issue fills them; the settings module fails startup on a blank required value, which is the intended signal.

## Sandbox until delivery

Until the project is handed over, every third-party key in `dev` and `prd` points at our own development or sandbox accounts: Vertex AI project `apron-508204`, our Resend account, the Nylas Sandbox application, our Cloudflare R2 and Email Routing, our Dokploy. At delivery the client replaces those values with their paid accounts in `prd` only; no code changes. Each key carries a Doppler note saying which kind it is:

| Note | Meaning |
|---|---|
| `[SWAP AT DELIVERY]` | a third-party account or a domain-bound value: the client sets their own |
| `[REGENERATE AT DELIVERY]` | a secret we generated: regenerate it so nothing we held stays valid |
| `[UNUSED, PENDING REMOVAL]` | no code reads it; delete once confirmed |

The swap itself, in order and per service, is `docs/runbooks/handover.md`; `doppler run --project apron --config <dev|prd> -- make check-integrations` checks every service a config points at, before and after. State after the cleanup on 2026-10-08 (#659): `dev` holds the Nylas Sandbox keys with `NYLAS_ENABLED=false`, so the sync path can be switched on locally; the unused `GOOGLE_OAUTH_*`, `MS_GRAPH_*`, `GMAIL_ENABLED` and `TOKEN_ENCRYPTION_KEY` are deleted from `dev` and `prd`; `SENTRY_DSN` is blank everywhere by decision (alerts are the email worker's cron, #658). `DIGEST_FROM` stays blank in `dev` on purpose: with our shared Resend key it would send real digests from the production domain to the seed's `.test` addresses on every local stack and CI e2e run. Nothing outside Doppler names our accounts any more: the email worker names no domain and creates its own KV namespace, `infra/r2-cors.json` takes `WEB_BASE_URL`, and two optional names default in the compose files, `GHCR_OWNER` (image owner, default `ledgercross-team`) and `VITE_IT_GUIDE_URL` (the IT guide link on `/setup/email`, default this repository).

## Filling values

| Variable group | Filled by | Issue |
|---|---|---|
| `AUTH_JWKS_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE` (api), `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, `AUTH_DATABASE_URL`, `AUTH_JWT_TTL`, `AUTH_FROM` (auth service), `E2E_*_PASSWORD` | Better Auth service and seeded test users | 148, 014, 021, 138 |
| `DATABASE_URL*` | the `postgres` service in `infra/dokploy/web.compose.yml` (stg, prd, already set); local compose values are already in dev. `POSTGRES_PASSWORD` lives in the same configs | 134 |
| `STORAGE_*` (stg, prd) | R2 buckets and tokens | 135 |
| `BACKUP_BUCKET`, `BACKUP_ACCESS_KEY`, `BACKUP_SECRET_KEY` (prd; blank in dev) | `apron-db-backups` bucket and its token `apron-db-backups-rw`, read by `apron-backup` (`docs/runbooks/restore.md`) | 280 |
| `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `GOOGLE_SERVICE_ACCOUNT_JSON` | Google Cloud project `apron-508204` with Vertex AI enabled; the key is Doppler's rotated secret `VERTEX_SA_KEY` (see Google Cloud below) | 202 |
| `AI_MODEL`, `AI_MODEL_FAST`, `AI_EMBED_MODEL` | model ids chosen by the AI lane, set only in Doppler | 202, 205 |
| `NYLAS_CLIENT_ID`, `NYLAS_API_KEY` | Nylas application and API key, see `docs/integrations/nylas.md` | 342 |
| `RESEND_API_KEY`, `DIGEST_FROM` | Resend | 120 |
| `ALERT_EMAIL_TO`, `ALERT_EMAIL_FROM` (prd) | who the production alerts page, and the verified Resend sender they come from; copied into the email worker's secrets (`docs/runbooks/alerts.md`). `SENTRY_DSN` stays blank: no Sentry, by decision (2026-10-08) | 658 |
| `INBOUND_EMAIL_DOMAIN`, `APP_BASE_URL`, `WEB_BASE_URL`, optional `WEB_STAGING_BASE_URL`, `VITE_API_BASE_URL`, `E2E_*_URL` (stg, prd) | domains once the Dokploy hosts exist (web: `apron.tuiber.com`) | 133, 136 |
| `DOKPLOY_URL`, `DOKPLOY_TOKEN`, `DOKPLOY_COMPOSE_ID`, `DOKPLOY_WEB_COMPOSE_ID` (stg, prd) | Dokploy project and the deploy pipeline; the deploy workflow reads them from Doppler | 133, 137 |
| `AI_PRICING_JSON` | price table per model id, updated when models change | 054 |

Set a value: `doppler secrets set -p apron -c prd BETTER_AUTH_SECRET --no-interactive` (prompts for the value, never on the command line in shell history). Never paste values into chat, tickets or the repo.

## Google Cloud

Vertex AI calls run as the service account `apron-ai@apron-508204.iam.gserviceaccount.com` (`roles/aiplatform.user` on project `apron-508204`, region `GOOGLE_CLOUD_LOCATION`). Its key is never created by hand: each config carries a rotated secret `VERTEX_SA` on the workplace integration "Org-wide GCP Service Account Keys" (type `gcp_service_account_keys`, impersonating `doppler-impersonation@ledger-secrets.iam.gserviceaccount.com`, which holds `roles/iam.serviceAccountKeyAdmin` at the organization). Doppler mints a fresh key every 30 days and exposes it as `VERTEX_SA_KEY` (the key JSON) and `VERTEX_SA_KEY_NAME`; `GOOGLE_SERVICE_ACCOUNT_JSON` is the reference `${VERTEX_SA_KEY}` in every config, and `app/ai/provider.py` builds its credentials from that JSON directly, with no file on disk.

Two project-level settings make the rotation possible and must be kept if the project is ever recreated: the organization policy `iam.disableServiceAccountKeyCreation` is overridden to `enforce: false` on `apron-508204` only, and `doppler-impersonation@ledger-secrets` holds `roles/iam.serviceAccountViewer` on the project. Add another config or project with a rotated secret through the Doppler dashboard (Add Rotated Secret) or `POST /v3/configs/config/rotated_secrets` with `parameters.serviceAccount`.

## Consumers

- Local: `doppler setup` once, then `doppler run -- make dev`, `doppler run -- make e2e`. Personal overrides go in `dev_personal`.
- Dokploy: Dokploy's built-in Doppler vault provider (Settings, Vault Providers: project `apron`, config `prd`, read-only service token) is assigned to the APRON project; the compose environment is imported from that config, and every name the environment references must exist in the config or the deploy fails with `Doppler: secret "NAME" not found in this config`. Compose-only values live in the same config so one import covers the stack: `API_DOMAIN`, `WEB_DOMAIN`, `VITE_API_BASE_URL`, `IMAGE_TAG`, `GIT_SHA`, `WORKER_CONCURRENCY`, `WORKER_POLL_INTERVAL`, `POSTGRES_PASSWORD`, `POSTGRES_MIGRATE_PASSWORD`, `POSTGRES_APP_PASSWORD` and `PGBOUNCER_APP_PASSWORD` (a reference to `POSTGRES_APP_PASSWORD`). The three database URLs are references too: `DATABASE_URL_MIGRATE` is `apron_migrate` at `postgres:5432`, `DATABASE_URL` is `apron_app` at `postgres:5432`, `DATABASE_URL_POOLED` is `apron_app` at `apron-pgbouncer:6432`, each embedding its role's password secret, so rotating a password is one edit. No Doppler CLI in images.
- GitHub Actions, CI: the Doppler config sync "Actions: ledgercross-team / APRON" (project `apron`, config `dev`, GitHub feature Actions, target repository) mirrors every `dev` key into the repository secrets and keeps them current on its own. Test and e2e jobs read the dummy accounts and auth secrets as `${{ secrets.NAME }}`, so local runs and CI use the same values; the localhost database, MinIO and URL wiring stays inline in `ci.yml` because it describes the job's service containers, not configuration. Pull requests from forks get no secrets, so every branch lives in the repository. Syncs are managed in the dashboard (config, Config Syncs tab) or the Doppler API; the CLI has no sync commands.
- GitHub Actions, deploy: one repository secret, `DOPPLER_TOKEN_PRODUCTION` (service token `github-prd`, config `prd`); `.github/workflows/deploy.yml` fetches `prd` with `dopplerhq/secrets-fetch-action` on `v*` tags. `prd` is not synced: the repository secrets namespace already holds `dev` under the same names, and a second sync into a GitHub environment would not reach jobs on this plan (below). `DOKPLOY_URL`, `DOKPLOY_TOKEN`, `DOKPLOY_COMPOSE_ID` and the optional `DOKPLOY_WEB_COMPOSE_ID` live in the Doppler config, and `.github/workflows/deploy.yml` starts with a `preflight` job that skips the deploy with a warning naming whatever is still blank. `ci.yml` job `doppler-wiring` proves the staging token on every push.

  Repository secrets, not environment secrets: the repo is private under a personal GitHub account on the Free plan, which creates environments and deployment records but never delivers environment secrets to a job and refuses required reviewers. The `environment:` bindings stay for the deployment history; a paid plan can move the tokens back into the environments and add the production reviewer (issue 137).

  Writing repository secrets needs repository admin on `ledgercross-team/APRON` (the `ledgercross-team` account in `gh`). From a machine logged in to Doppler and to that account, run once per config (the token value goes straight from Doppler into GitHub and is never printed):

  ```sh
  doppler configs tokens create -p apron -c prd github-prd --plain | gh secret set DOPPLER_TOKEN_PRODUCTION -R ledgercross-team/APRON
  ```

## Rotation

Rotate in Doppler, then redeploy consumers: Dokploy reads the vault at deploy time, so a redeploy picks new `prd` values up; the `dev` sync pushes new values into the repository secrets on its own; the deploy workflow fetches `prd` live on every run; the web image is rebuilt on deploy. Service tokens are rotated with `doppler configs tokens revoke` and a new `create`; the runbook in issue 140 lists the order.
