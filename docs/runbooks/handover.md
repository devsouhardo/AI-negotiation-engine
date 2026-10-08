# Handover: move every service to the client's accounts

Until delivery every environment runs on our development and sandbox accounts (`docs/integrations/doppler.md`, "Sandbox until delivery"). At delivery the client's accounts replace ours in Doppler `prd` only; `dev` stays on ours. No code changes: Doppler is the swap point, and each key's Doppler note says what to do with it (`[SWAP AT DELIVERY]`, `[REGENERATE AT DELIVERY]`, `[UNUSED, PENDING REMOVAL]`). Issue #659.

Order: hosting and domains first, because every URL-bound value follows them; then each third-party service; generated secrets last, because regenerating signs everyone out and cuts the email worker over; revoke ours only after the after-check is green.

## The check

```sh
doppler run --project apron --config prd -- make check-integrations
```

One line per service, `PASS`, `FAIL` or `SKIP` (`SKIP` when the keys it needs are blank), exit 1 on any `FAIL`. Secret values and URL query strings are redacted. Run it from a machine with outbound port 25, before the swap (keep the output) and after.

| Line | Proves | Needs |
|---|---|---|
| `database` | the deployed API reaches Postgres (`/readyz`; Postgres is only reachable inside `dokploy-network`) | `APP_BASE_URL` |
| `jwks` | the auth service serves signing keys | `AUTH_JWKS_URL` |
| `storage` | browser CORS preflight from `WEB_BASE_URL`, presigned PUT, HEAD, presigned GET, DELETE of one object under `_check-integrations/` | `STORAGE_*` |
| `vertex` | one structured call per model tier through `app/ai/provider.py` | `GOOGLE_CLOUD_*`, `AI_MODEL` |
| `embedding` | one embedding with `AI_EMBED_DIMS` dimensions | `GOOGLE_CLOUD_*`, `AI_EMBED_MODEL` |
| `resend` | the domains of `AUTH_FROM` and `DIGEST_FROM` are verified in the key's Resend account | `RESEND_API_KEY` |
| `nylas` | the key reads its application; FAIL when `NYLAS_ENABLED` is true in production on a sandbox app | `NYLAS_API_KEY` |
| `mx` | the MX of `INBOUND_EMAIL_DOMAIN` takes STARTTLS and the worker rejects an unknown key with `Unknown ingest key` (SKIP under `ENV=local`) | `INBOUND_EMAIL_DOMAIN` |
| `metrics` | `/metrics-lite` accepts `METRICS_TOKEN`; FAIL when the worker is silent over 120 s | `APP_BASE_URL` |

There is no Sentry: alerts are the email worker's cron (step 8, `alerts.md`).

## Before

- [ ] The client has: a GitHub owner for the repository, a host (their Dokploy, or a decision to stay on ours), a Cloudflare account with the zones, a GCP billing account, Resend, Nylas (annual Pro with the Shared Google App add-on), and an address that receives alerts.
- [ ] Baseline check output saved (above).
- [ ] A window agreed with every tenant admin: sign-out (step 9), forwarding address change if the ingest domain moves (step 6).

## 1. Domains (only if leaving `apron.tuiber.com`)

Keys: `WEB_DOMAIN`, `API_DOMAIN`, `WEB_BASE_URL`, `APP_BASE_URL`, `VITE_API_BASE_URL`, `BETTER_AUTH_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE`, `AUTH_JWKS_URL`.

- [ ] DNS for the web and API hosts points at the host.
- [ ] Both Dokploy domain records name the prefixed services (`apron-web:80`, `apron-auth:3001` under `/api/auth`, `apron-api:8000`), `docs/runbooks/deploy.md`.
- [ ] Storage CORS (step 3) and the Nylas redirect URI (step 7) follow `WEB_BASE_URL`.
- Check: `database`, `jwks`, `metrics`.

## 2. Repository, images and host

Keys: `DOKPLOY_URL`, `DOKPLOY_TOKEN`, `DOKPLOY_COMPOSE_ID`, `DOKPLOY_WEB_COMPOSE_ID`; optional `GHCR_OWNER`, `VITE_IT_GUIDE_URL` (both absent from Doppler today; the compose files default them).

- [ ] Transfer the repository or push it to the client's owner. `deploy.yml` pushes to `ghcr.io/<lowercase owner>/apron-api` on its own.
- [ ] New owner: set `GHCR_OWNER` in `prd` to that lowercase owner and reference it in the API compose env (the script merges; `compose.update` alone replaces the env). Without it Dokploy pulls `ghcr.io/ledgercross-team` and the deploy fails:
  ```sh
  doppler run -p apron -c prd -- python3 scripts/dokploy_env.py <api compose id> 'GHCR_OWNER=${{vault.apron.GHCR_OWNER}}'
  ```
- [ ] Dokploy GHCR pull credential: a `read:packages` token from the client's owner (ours is `ghcr`, user `ledgercross-team`).
- [ ] New host: one-time setup in `deploy.md`, Postgres bootstrap in `database.md`, data moved with `restore.md`, then the compose ids above.
- [ ] `VITE_IT_GUIDE_URL`: the IT allow-list links on `/setup/email` default to `docs/integrations/it-guide.md` in this private repository, which a tenant's IT cannot open. Set it to a copy they can read and add it to the web compose env the same way as `GHCR_OWNER`.
- Check: a `v*` tag deploys and its smoke job passes.

## 3. Object storage (Cloudflare R2 or any S3 API)

Keys: `STORAGE_ENDPOINT`, `STORAGE_BUCKET`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`, `BACKUP_BUCKET`, `BACKUP_ACCESS_KEY`, `BACKUP_SECRET_KEY`.

- [ ] Document bucket: private, no lifecycle rules (`storage.md`). Backup bucket for `apron-backup` (`restore.md`).
- [ ] One Object Read and Write token per bucket, scoped to that bucket.
- [ ] CORS from the template: `storage.md` step 5 (`infra/r2-cors.json` takes `WEB_BASE_URL`).
- [ ] Copy existing objects with keys unchanged (rows store the key), for example `rclone sync ours:apron-production theirs:<bucket>`, then switch Doppler and redeploy API, worker and web (the web CSP is built from `STORAGE_ENDPOINT`).
- Check: `storage`; one upload in the browser.

## 4. Vertex AI (Gemini)

Keys: `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `GOOGLE_SERVICE_ACCOUNT_JSON`, `VERTEX_SA_KEY`, `VERTEX_SA_KEY_NAME`, `AI_MODEL`, `AI_MODEL_FAST`, `AI_EMBED_MODEL`, `AI_EMBED_DIMS`, `AI_PRICING_JSON`.

- [ ] GCP project with billing; `gcloud services enable aiplatform.googleapis.com`; quota for the chosen models in `GOOGLE_CLOUD_LOCATION`.
- [ ] Service account with `roles/aiplatform.user`. Key: a Doppler rotated secret against the client's project (`doppler.md`, Google Cloud: the org policy override and the impersonation viewer role), or a key the client rotates. `GOOGLE_SERVICE_ACCOUNT_JSON` stays `${VERTEX_SA_KEY}`.
- [ ] Keep `AI_EMBED_MODEL` and `AI_EMBED_DIMS=1024`, or re-embed every document chunk: vectors from two models do not compare.
- [ ] `AI_PRICING_JSON` has an entry for each model id.
- Check: `vertex`, `embedding`.

## 5. Outbound mail (Resend)

Keys: `RESEND_API_KEY`, `AUTH_FROM`, `DIGEST_FROM`.

- [ ] Resend account; add the sending domain; publish its SPF and DKIM records; wait for Verified.
- [ ] DMARC (none today on `apron.tuiber.com` or `tuiber.com`): TXT `_dmarc.<domain>` = `v=DMARC1; p=none; rua=mailto:<client address>`, raise to `quarantine` once reports are clean. `dig +short TXT _dmarc.<domain>`.
- [ ] Key with full access, so the `resend` line can read domain status (a sending-only key FAILs it with `restricted_api_key`; then confirm Verified in the dashboard).
- [ ] `AUTH_FROM` and `DIGEST_FROM` on that domain; redeploy API and the web compose (auth).
- Check: `resend`; one real sign-up verification mail arrives.

## 6. Inbound mail (Cloudflare Email Routing and worker)

Keys: `INBOUND_EMAIL_DOMAIN`, `INBOUND_EMAIL_HMAC_SECRET` (regenerated in step 9); worker secrets `INBOUND_EMAIL_HMAC_SECRET`, `API_BASE_URL`.

- [ ] Email Routing on the client's ingest subdomain only: three MX and the SPF TXT (`docs/integrations/email-routing.md`, DNS Setup).
- [ ] `wrangler login` as the client, `make email-worker-deploy ENV=production`, then both worker secrets (email-routing.md, Secret Provisioning). `wrangler.toml` names no domain.
- [ ] Catch-all rule: Send to Worker `apron-email-worker-production`.
- [ ] A new domain changes every tenant's forwarding address `in+<key>@<domain>`: each tenant's IT updates its rules (`it-guide.md`) before our routing is switched off.
- Check: `mx`.

## 7. Mailbox sync (Nylas, #342)

Keys: `NYLAS_CLIENT_ID`, `NYLAS_API_KEY`, `NYLAS_API_URI`, `NYLAS_ENABLED`.

- [ ] `docs/integrations/nylas.md`, Handover 1 to 3: production application, Pro plus Shared Google App, Google connector with `gmail.readonly` only, redirect URI `${WEB_BASE_URL}/integrations/mailbox/callback`, API key.
- [ ] `NYLAS_ENABLED=true` last, after one test mailbox connects (Handover 4).
- Check: `nylas` shows `application production`.

## 8. Alerts (#658)

Keys: `ALERT_EMAIL_TO`, `ALERT_EMAIL_FROM` in `prd`; worker secrets `WEB_BASE_URL`, `METRICS_TOKEN`, `RESEND_API_KEY`, `ALERT_EMAIL_TO`, `ALERT_EMAIL_FROM` on `apron-email-worker-production`. There is no Sentry (`SENTRY_DSN` stays blank by decision, 2026-10-08).

- [ ] After step 6's deploy (it creates the worker's `MONITOR_STATE` KV namespace in the client's account) and step 5's Resend, set the five worker secrets from `prd` (`alerts.md`, "Wiring").
- Check: the test-fire in `alerts.md` reaches `ALERT_EMAIL_TO`; the worker's log shows a `monitor` line every five minutes.

## 9. Regenerate what we generated (`[REGENERATE AT DELIVERY]`)

Names: `BETTER_AUTH_SECRET`, `INBOUND_EMAIL_HMAC_SECRET`, `METRICS_TOKEN`, `POSTGRES_PASSWORD`, `POSTGRES_APP_PASSWORD` (`PGBOUNCER_APP_PASSWORD` references it), `POSTGRES_MIGRATE_PASSWORD`.

- [ ] Follow `rotate-secrets.md`: `openssl rand -hex 32` piped into `doppler secrets set`, never on a command line; database roles with `ALTER ROLE` first (step 3); the HMAC with the worker secret in one window (step 4).
- [ ] `BETTER_AUTH_SECRET` signs everyone out, and Better Auth encrypts its JWKS private key with it: in the same window run `DELETE FROM auth.jwks;` so the next sign-in mints a new key pair, then sign in once.
- [ ] `METRICS_TOKEN`: update the worker secret (`alerts.md`, "Wiring") in the same window.
- [ ] Doppler: new service tokens for the Dokploy vault provider and `DOPPLER_TOKEN_PRODUCTION` (`doppler.md`); our people leave the workplace if the client owns it.
- Check: every line of the check.

## 10. Revoke ours, after the check is green

- [ ] Doppler service tokens `apron-dokploy` and `github-prd`: `doppler configs tokens revoke`.
- [ ] Our Dokploy API key (`DOKPLOY_TOKEN`) and GHCR pull credential, if the client left our host.
- [ ] R2: the `prd` token; empty `apron-production` and `apron-db-backups` once the client's restore drill passes.
- [ ] Nylas Sandbox: delete its grants; the app stays for `dev`.
- [ ] Cloudflare: our catch-all on `ingest.apron.tuiber.com` and `apron-email-worker-production`, once tenants forward to the new domain.
- [ ] Resend and GCP stay for `dev`; `prd` no longer references them. Remove `apron.tuiber.com` from our Resend only if the domain moves.

## After

- [ ] `doppler run --project apron --config prd -- make check-integrations`: every line PASS.
- [ ] Record the date, operator and both outputs on #659.
