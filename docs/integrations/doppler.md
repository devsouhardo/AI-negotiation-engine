# Doppler

Workplace `ledgercross-team`, project `apron`, configs `dev`, `stg`, `prd` (plus the personal branch `dev_personal` for local overrides). Doppler is the only place secret values live. The repo holds names; Dokploy holds one service token per environment; Vercel and GitHub Actions receive values from Doppler.

## Layout

| Config | ENV | Who reads it | Token |
|---|---|---|---|
| `dev` | local | developers via `doppler run`, the e2e suite locally | personal CLI login (`doppler login`, then `doppler setup` in the repo root) |
| `stg` | staging | Dokploy staging stack, GitHub environment `staging`, Vercel preview | service tokens `dokploy-stg` (issue 133) and `github-stg` (created) |
| `prd` | production | Dokploy production stack, GitHub environment `production`, Vercel production | service tokens `dokploy-prd` (issue 133) and `github-prd` (created) |

Every variable named in `docs/ENGINEERING.md` and `e2e/README.md` exists in every config. Values that are ours to generate (`INBOUND_EMAIL_HMAC_SECRET`, `TOKEN_ENCRYPTION_KEY`, `METRICS_TOKEN`, and the matching `E2E_INGEST_HMAC_SECRET`) were generated per config and never shared across environments. Third-party keys are blank until the owning issue fills them; the settings module fails startup on a blank required value, which is the intended signal.

## Filling values

| Variable group | Filled by | Issue |
|---|---|---|
| `CLERK_*`, `VITE_CLERK_PUBLISHABLE_KEY`, `E2E_CLERK_*`, `E2E_*_PASSWORD` | Clerk dev and staging instances, test users | 014, 021, 138 |
| `DATABASE_URL*` | Neon projects (stg, prd); local compose values are already in dev | 134 |
| `STORAGE_*` (stg, prd) | R2 buckets and tokens | 135 |
| `GOOGLE_CLOUD_PROJECT`, `GOOGLE_SERVICE_ACCOUNT_JSON`, `AI_MODEL`, `AI_MODEL_FAST`, `AI_EMBED_MODEL` | Google Cloud project with Vertex AI enabled; model ids chosen by the AI lane | 054, 057 |
| `MS_GRAPH_*`, `GOOGLE_OAUTH_*` | Entra app registration, Google OAuth client | 027, 026 |
| `RESEND_API_KEY`, `DIGEST_FROM` | Resend | 120 |
| `SENTRY_DSN` | Sentry projects | 139 |
| `INBOUND_EMAIL_DOMAIN`, `APP_BASE_URL`, `WEB_BASE_URL`, `VITE_API_BASE_URL`, `E2E_*_URL` (stg, prd) | domains once the Dokploy and Vercel hosts exist | 133, 136 |
| `DOKPLOY_URL`, `DOKPLOY_TOKEN`, `DOKPLOY_COMPOSE_ID`, `IMAGE_TAG` | Dokploy project and the deploy pipeline | 133, 137 |
| `AI_PRICING_JSON` | price table per model id, updated when models change | 054 |

Set a value: `doppler secrets set -p apron -c stg CLERK_SECRET_KEY --no-interactive` (prompts for the value, never on the command line in shell history). Never paste values into chat, tickets or the repo.

## Consumers

- Local: `doppler setup` once, then `doppler run -- make dev`, `doppler run -- make e2e`. Personal overrides go in `dev_personal`.
- Dokploy: the compose stack runs `doppler run --` inside the container with `DOPPLER_TOKEN` as the only Dokploy variable (issue 133).
- GitHub Actions: environments `staging` and `production` each hold a `DOPPLER_TOKEN` secret; workflows fetch with `dopplerhq/secrets-fetch-action` (see `.github/workflows/ci.yml`, job `doppler-wiring`, which skips itself until the secret exists). Production tokens are used only by tag deploys with the environment's required reviewers (issue 137).

  Writing environment secrets needs repository admin on `ledgercross-team/APRON`. From a machine logged in to Doppler and to `gh` as an org admin, run once per environment (the token value goes straight from Doppler into GitHub and is never printed):

  ```sh
  doppler configs tokens create -p apron -c stg github-stg --plain | gh secret set DOPPLER_TOKEN -R ledgercross-team/APRON --env staging
  doppler configs tokens create -p apron -c prd github-prd --plain | gh secret set DOPPLER_TOKEN -R ledgercross-team/APRON --env production
  ```

  Then in Settings, Environments, `production`: add the required reviewer. Referencing an environment in a workflow creates it; the secret and the reviewer are the two manual steps.
- Vercel: install Doppler's Vercel integration from the Doppler dashboard, map `stg` to Preview and `prd` to Production (issue 136). This is a dashboard step; there is no CLI for it.

## Rotation

Rotate in Doppler, then redeploy consumers: Dokploy restarts pick up new values at container start; GitHub and Vercel syncs propagate on their own. Service tokens are rotated with `doppler configs tokens revoke` and a new `create`; the runbook in issue 140 lists the order.
