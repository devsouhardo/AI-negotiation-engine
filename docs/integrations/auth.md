# Auth service (Better Auth)

`apps/auth` is the only identity provider: sign-up, sign-in, email verification, password reset, organizations, memberships, invitations and short-lived JWTs. Node 22, Hono, Better Auth, `pg`. It owns schema `auth` in the shared Postgres; the API never writes there. Passwords are 8 to 128 characters (Better Auth defaults, set explicitly in `apps/auth/src/auth.ts`, stated on the sign-up and reset screens by `apps/web/src/lib/auth.ts`); the web maps Better Auth error codes to sentences and never shows raw validator text.

## Layout

| Piece | Where |
| --- | --- |
| Better Auth config (plugins `organization`, `jwt`) | `apps/auth/src/auth.ts` |
| JWT claim shape shared with the API | `apps/auth/src/claims.ts` |
| HTTP surface: `/healthz`, `/api/auth/*`, local-only `/api/auth/testing/*` | `apps/auth/src/app.ts`, `ids.ts`, `server.ts` |
| Mail through Resend, plus the local outbox | `apps/auth/src/email.ts` |
| Migrations (idempotent, run before the server starts and by `pnpm migrate`) | `apps/auth/src/migrate.ts` |
| e2e accounts and organizations | `apps/auth/scripts/seed.ts`, run by `make seed` |
| Image and compose | `infra/auth.Dockerfile`, `infra/dokploy/web.compose.yml` (service `auth` behind Traefik `PathPrefix(/api/auth)`) |

Same origin: production serves it at `https://apron.tuiber.com/api/auth`; locally Vite proxies `/api/auth` to port 3001. First-party cookies, no CORS.

Organization routes (`/api/auth/organization/*`) reject a non-UUID `organizationId`, `memberId`, `invitationId`, `teamId`, `userId`, a non-email `memberIdOrEmail` (and `id` on `get-invitation`) with 400 `INVALID_ID` before Better Auth sees them: ids are Postgres `uuid` and Better Auth forwards them unvalidated (#656).

## Claims the API relies on

EdDSA (Ed25519) JWT from `GET /api/auth/token`, public keys at `GET /api/auth/jwks`, lifetime `AUTH_JWT_TTL` seconds (900 in production, 60 locally so the refresh path is exercised).

| Claim | Value |
| --- | --- |
| `iss` | `BETTER_AUTH_URL` (= `WEB_BASE_URL`) |
| `aud` | `APP_BASE_URL` |
| `sub` | auth user id |
| `email`, `name` | from the user row |
| `is_operator` | user field set by operators, never by the user |
| `org_id` | the session's active organization; absent when the user has none |
| `org_role` | `owner`, `admin` or `member` in that organization; absent with `org_id` |

Role mapping in the API: `owner` and `admin` are `admin`, `member` is `buyer`. A new session starts in the user's first organization, so the first token already carries `org_id`.

## Name rules

The auth service rejects any sign-up or `update-user` whose trimmed name is empty or longer than 100 characters (`400 INVALID_NAME`, via `hooks.before` in `apps/auth/src/auth.ts`) and stores the trimmed name, so the `name` claim is never blank for accounts created after this change (#657). Pre-existing blank-name accounts keep `""` until updated; the web shell falls back to the email.

## Environment

`ENV`, `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, `WEB_BASE_URL`, `APP_BASE_URL`, `AUTH_DATABASE_URL` (plain Postgres URL; the service sets `search_path` to `auth` on every connection), `AUTH_JWT_TTL`, `RESEND_API_KEY`, `AUTH_FROM`, `AUTH_SEND_MAIL` (optional, outside production only), `PORT` (3001). All from Doppler; on Dokploy through the Doppler integration.

Outside production, links go to the outbox and the log, and Resend is called only when `AUTH_SEND_MAIL=true` (needs an `AUTH_FROM` on a verified Resend domain). Production always sends and fails without `RESEND_API_KEY` ("email delivery is not configured"); seeded accounts are pre-verified and unaffected.

## Local and staging only

`GET /api/auth/testing/outbox?email=&kind=verification|reset|invitation` returns `{ url }` of the last link that address would have received. `DELETE /api/auth/testing/users/:email` removes a throwaway user. Both routes are not registered when `ENV=production`.

## Rotation

`BETTER_AUTH_SECRET`: set the new value in Doppler and redeploy; every session is invalidated. JWKS keys rotate on their own (30 day interval, 30 day grace) and old keys stay served during the grace period, so API caches keep verifying.
