# Doppler

Workplace `ledgercross-team`, project `apron`, configs `dev`, `stg`, `prd` (plus the personal branch `dev_personal` for local overrides). Doppler is the only place secret values live. The repo holds names; Dokploy receives each config through Doppler's Dokploy integration (`prd` to the production environment, `stg` to staging); GitHub Actions receives values the same way. The web image is static and takes only public `VITE_` build args.

## Layout

| Config | ENV | Who reads it | Token |
|---|---|---|---|
| `dev` | local | developers via `doppler run`, the e2e suite locally | personal CLI login (`doppler login`, then `doppler setup` in the repo root) |
| `stg` | staging | Dokploy staging stack, GitHub environment `staging`, Dokploy staging web build args | Doppler Dokploy integration (staging environment) and service token `github-stg` (created) |
| `prd` | production | Dokploy production stack, GitHub environment `production`, Dokploy production web build args | Doppler Dokploy integration (production environment, connected) and service token `github-prd` (created) |

Every variable named in `docs/ENGINEERING.md` and `e2e/README.md` exists in every config. Values that are ours to generate (`INBOUND_EMAIL_HMAC_SECRET`, `TOKEN_ENCRYPTION_KEY`, `METRICS_TOKEN`, and the matching `E2E_INGEST_HMAC_SECRET`) were generated per config and never shared across environments. Third-party keys are blank until the owning issue fills them; the settings module fails startup on a blank required value, which is the intended signal.

## Filling values

| Variable group | Filled by | Issue |
|---|---|---|
| `AUTH_JWKS_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE` (api), `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, `AUTH_DATABASE_URL`, `AUTH_JWT_TTL`, `AUTH_FROM` (auth service), `E2E_*_PASSWORD` | Better Auth service and seeded test users | 148, 014, 021, 138 |
| `DATABASE_URL*` | the `postgres` service in `infra/dokploy/web.compose.yml` (stg, prd, already set); local compose values are already in dev. `POSTGRES_PASSWORD` lives in the same configs | 134 |
| `STORAGE_*` (stg, prd) | R2 buckets and tokens | 135 |
| `GOOGLE_CLOUD_PROJECT`, `GOOGLE_SERVICE_ACCOUNT_JSON`, `AI_MODEL`, `AI_MODEL_FAST`, `AI_EMBED_MODEL` | Google Cloud project with Vertex AI enabled; model ids chosen by the AI lane | 054, 057 |
| `NYLAS_CLIENT_ID`, `NYLAS_API_KEY` | Nylas application and API key, see `docs/integrations/nylas.md` | 342 |
| `RESEND_API_KEY`, `DIGEST_FROM` | Resend | 120 |
| `SENTRY_DSN` | Sentry projects | 139 |
| `INBOUND_EMAIL_DOMAIN`, `APP_BASE_URL`, `WEB_BASE_URL`, `VITE_API_BASE_URL`, `E2E_*_URL` (stg, prd) | domains once the Dokploy hosts exist (web: `apron.tuiber.com`) | 133, 136 |
| `DOKPLOY_URL`, `DOKPLOY_TOKEN`, `DOKPLOY_COMPOSE_ID`, `IMAGE_TAG` | Dokploy project and the deploy pipeline | 133, 137 |
| `AI_PRICING_JSON` | price table per model id, updated when models change | 054 |

Set a value: `doppler secrets set -p apron -c stg BETTER_AUTH_SECRET --no-interactive` (prompts for the value, never on the command line in shell history). Never paste values into chat, tickets or the repo.

## Consumers

- Local: `doppler setup` once, then `doppler run -- make dev`, `doppler run -- make e2e`. Personal overrides go in `dev_personal`.
- Dokploy: Doppler's Dokploy integration writes the config into the environment's variables; compose files reference them as `${NAME}` or the containers read them directly. No Doppler CLI in images.
- GitHub Actions: environments `staging` and `production` each hold a `DOPPLER_TOKEN` secret; workflows fetch with `dopplerhq/secrets-fetch-action` (see `.github/workflows/ci.yml`, job `doppler-wiring`, which skips itself until the secret exists, and `.github/workflows/deploy.yml`, whose `preflight` job skips the whole deploy until both `DOPPLER_TOKEN` and `DOKPLOY_TOKEN` exist in the environment). Production tokens are used only by tag deploys with the environment's required reviewers (issue 137).

  Writing environment secrets needs repository admin on `ledgercross-team/APRON`. From a machine logged in to Doppler and to `gh` as an org admin, run once per environment (the token value goes straight from Doppler into GitHub and is never printed):

  ```sh
  doppler configs tokens create -p apron -c stg github-stg --plain | gh secret set DOPPLER_TOKEN -R ledgercross-team/APRON --env staging
  doppler configs tokens create -p apron -c prd github-prd --plain | gh secret set DOPPLER_TOKEN -R ledgercross-team/APRON --env production
  ```

  Then in Settings, Environments, `production`: add the required reviewer. Referencing an environment in a workflow creates it; the secret and the reviewer are the two manual steps.

## Rotation

Rotate in Doppler, then redeploy consumers: the Dokploy integration pushes new values and a redeploy picks them up; the GitHub sync propagates on its own; the web image is rebuilt on deploy. Service tokens are rotated with `doppler configs tokens revoke` and a new `create`; the runbook in issue 140 lists the order.
