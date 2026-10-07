# Cloudflare Email Routing and Email Worker

Cloudflare Email Routing receives inbound supplier emails on dedicated subdomains (`ingest.<domain>` for production, `ingest-staging.<domain>` for staging) and routes them to a Cloudflare Email Worker (`apron-email-worker`). The worker validates message size and recipient local-part format, signs the raw MIME body with a shared HMAC secret, and posts it to the APRON API endpoint `POST /ingest/email`.

## Architecture

```
Supplier -> Inbound Email (in+<tenantkey>@ingest.<domain>)
                 |
                 v
      Cloudflare Email Routing (MX on ingest subdomain)
                 |
                 v (Catch-all rule)
      Cloudflare Email Worker (apron-email-worker)
                 |
                 +--> [Size > 25 MB] -> Reject / Bounce (no network fetch)
                 +--> [Invalid Recipient Format] -> Reject (no network fetch)
                 +--> [Valid] -> Compute HMAC-SHA256 over raw MIME bytes
                               -> POST multipart/form-data to /ingest/email
                                  (headers: X-Ingest-Signature: sha256=<hex>)
                                  (retry on 5xx up to 4 attempts: 1s, 4s, 16s)
                                  (reject immediately on 4xx)
```

## Status

| Date | Environment | State |
| --- | --- | --- |
| 2026-10-04 | production | Email Routing on `ingest.apron.tuiber.com` (MX and SPF on that subdomain only; the `tuiber.com` apex has no MX), catch-all to `apron-email-worker-production`, `workers.dev` disabled. An SMTP probe to an unknown key reached the API through the worker and was rejected `555 Unknown ingest key`, so routing, the worker and the HMAC secret match. |
| | staging | Not deployed: no staging environment exists. |

## DNS Setup

Only the ingest subdomain carries Email Routing MX and SPF records. The apex / parent domain MX records are completely untouched, preserving existing organizational and marketing email delivery.

### Required DNS Records

For each ingest zone (`ingest.<domain>` in production, `ingest-staging.<domain>` in staging):

| Type | Name | Content / Target | Priority | Purpose |
| --- | --- | --- | --- | --- |
| `MX` | `@` | `route1.mx.cloudflare.net` | `81` | Cloudflare Email Routing primary MX |
| `MX` | `@` | `route2.mx.cloudflare.net` | `27` | Cloudflare Email Routing secondary MX |
| `MX` | `@` | `route3.mx.cloudflare.net` | `66` | Cloudflare Email Routing tertiary MX |
| `TXT` | `@` | `v=spf1 include:_spf.mx.cloudflare.net ~all` | — | SPF authorization for Email Routing |

Cloudflare automatically provisions or validates these records when Email Routing is activated on the subdomain zone.

## Catch-All Routing Rules

Cloudflare Email Routing provides domain-level catch-all routing to Workers:

1. Under the subdomain's **Email Routing** -> **Routing Rules**:
   - Enable **Catch-all rule**.
   - Action: **Send to Worker**.
   - Destination:
     - Staging: `apron-email-worker (staging)`
     - Production: `apron-email-worker (production)`
2. The catch-all forwards all messages under `*@ingest[-staging].<domain>` to the worker.
3. The worker's recipient guard enforces the local-part shape `^in\+[A-Za-z0-9_-]{8,64}$`. Catch-all noise and unformatted addresses are dropped with `message.setReject("Unknown recipient")` before making any API request.

## Worker Configuration and Environments

The worker is implemented in `infra/email-worker/` with two deployment environments, `staging` (`apron-email-worker-staging`) and `production` (`apron-email-worker-production`). Neither names a domain: the zone whose Email Routing catch-all points at the worker decides which mail arrives, and the API checks the recipient domain against `INBOUND_EMAIL_DOMAIN` in Doppler. Moving to another domain is Email Routing on the new zone plus that one Doppler value (`docs/runbooks/handover.md`).

Secrets (`INBOUND_EMAIL_HMAC_SECRET` and `API_BASE_URL`) are never committed to git or declared in `wrangler.toml` vars (CLAUDE.md Rule 12).

### Secret Provisioning

Operator credentials and secrets are mirrored from Doppler directly to Cloudflare via the Wrangler CLI:

```sh
# Staging
doppler secrets get -p apron -c stg INBOUND_EMAIL_HMAC_SECRET --plain | \
  pnpm --dir=infra/email-worker wrangler secret put INBOUND_EMAIL_HMAC_SECRET --env staging

printf '%s\n' "https://api-staging.apron.dev" | \
  pnpm --dir=infra/email-worker wrangler secret put API_BASE_URL --env staging

# Production
doppler secrets get -p apron -c prd INBOUND_EMAIL_HMAC_SECRET --plain | \
  pnpm --dir=infra/email-worker wrangler secret put INBOUND_EMAIL_HMAC_SECRET --env production

printf '%s\n' "https://api.apron.tuiber.com" | \
  pnpm --dir=infra/email-worker wrangler secret put API_BASE_URL --env production
```

## Secret Rotation

The HMAC signing key `INBOUND_EMAIL_HMAC_SECRET` is shared between the Email Worker and the API. When rotating:

1. Update `INBOUND_EMAIL_HMAC_SECRET` in Doppler (`stg` or `prd`).
2. Pipe the new secret to the worker using the Wrangler command above.
3. Redeploy the API to pick up the rotated secret from Doppler.
4. Note that the current API accepts a single secret (no dual-key grace window). During rotation, ensure worker and API cutover are closely synchronized to avoid temporary `401 Invalid signature` rejections.
5. See [`docs/runbooks/rotate-secrets.md`](../runbooks/rotate-secrets.md) for full rotation coordination steps.

## Size Ceilings and Error Policies

- **Worker Ceiling**: 25 MB (`25 * 1024 * 1024` bytes). Evaluated via `message.rawSize` before reading the body or making any network request. If exceeded, `message.setReject("Message exceeds 25 MB limit")` triggers an immediate Cloudflare bounce.
- **API Ceiling**: 26 MiB (`MAX_EMAIL_BYTES = 26 * 1024 * 1024` bytes) in `apps/api/app/integrations/email_inbound.py`. The worker's stricter 25 MB ceiling ensures oversized messages bounce without consuming API compute or bandwidth.
- **4xx Responses (Permanent)**: 401 (Bad signature), 404 (Unknown ingest key / tenant), 413 (Oversized). The worker parses the JSON error `title` (e.g. `"Unknown ingest key"`) and calls `message.setReject(title)`. No retry is attempted.
- **5xx Responses & Network Errors**: Retry up to 3 times (4 attempts total) with delays of 1 s, 4 s, and 16 s. If still failing after 4 attempts, the worker rethrows the error, signaling Cloudflare to requeue delivery.
- **200 / 201 Responses**: 201 (new message created) and 200 (duplicate message detected by Message-ID) are treated as successes.

## Structured Logging

The worker logs exactly one JSON line per delivery attempt:

```json
{"to":"in+test***@ingest-staging.apron.dev","rawSize":39,"status":201,"attempt":1}
```

Never logged: sender `from` address, email subject, or email body. Supplier input is treated as untrusted data (CLAUDE.md Rule 4).

## Local Testing and Verification

### 1. Automated Tests

Run the test suite via the Makefile:

```sh
make email-worker-test
```

This runs Vitest in an isolated Workers environment via `@cloudflare/vitest-pool-workers`:
- `test/hmac.test.ts`: verifies WebCrypto HMAC matches Node HMAC digest vector byte-for-byte.
- `test/handler.test.ts`: verifies size guard, recipient filter, retry-on-5xx, no-retry-on-4xx, and multipart payload.

### 2. Type Checking

```sh
make check-email-worker
```

### 3. Local Ingestion with Wrangler Dev

Simulate an inbound email delivery against a running worker:

```sh
# Start local worker
cd infra/email-worker && pnpm wrangler dev --env staging --local &

# Post test .eml fixture to local email handler endpoint
curl -s -X POST http://localhost:8787/cdn-cgi/handler/email \
  --data-binary @../../apps/api/tests/fixtures/eml/direct.eml \
  -H 'X-Email-To: in+testkey12@ingest-staging.example' \
  -H 'X-Email-From: sales@example.com'
```

### 4. Deployment

```sh
make email-worker-deploy ENV=staging
# or
make email-worker-deploy ENV=production
```
