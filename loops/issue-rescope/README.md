---
kind: domain
domain: issue-rescope
status: paused
goal: Keep plan/issues honest when an issue's premise breaks (cost, feasibility, human-only steps, a stack decision that changed), so issue-runner only ever picks up specs that can actually be finished.
cadence: manual
---

# issue-rescope: fixes the spec before anyone builds the wrong thing

Consumes: a user question or a stalled run that shows an issue's premise is wrong ("won't two GCP projects be costly", "we need five Gmail accounts", "web is on Dokploy now, not Vercel").
Produces: the answer written into the spec (`plan/issues.yaml` scope, `plan/issues/<id>.md`) and into every sibling issue and doc that shares the premise, a follow-up issue for any human-only remainder, a GitHub sync via `plan/build_issues.py`, then the rescoped issue handed to issue-runner (or done in the same run when small).
Rule: change the spec source, never the GitHub body by hand. Cheapest true shape wins: one project over two, one test user over five, a route over a marketing site.

## Current focus
Paused: auth, the API side (#014) and the web screens (#021) all shipped long ago (numbers here are plan ids, not GitHub numbers). Only open item: Doppler `stg` auth values, which wait for a staging domain.

## Backlog
- [x] Dokploy compose service `apron` deployed from `infra/dokploy/web.compose.yml`: web, auth and postgres healthy on `apron.tuiber.com`
- [x] Set `RESEND_API_KEY` and verify a real verification mail: done under GitHub #574 (closed); the key is set in Doppler `prd`
- [ ] Doppler `stg` still has empty auth values; fill them when a staging domain exists
- [x] superseded: #147 ops: Gmail console steps (human): project, consent screen, one client, one test user, submit, screenshots, status log row
- [x] #136 is now the Dokploy web service (rewritten this run); ready once #155 web scaffold lands build args

## Evidence & analysis
docs/integrations/gmail.md (console checklist, cost and test-user answers)

## Metrics
`metrics/`: TBD. Candidate: issues rescoped per run, sibling issues touched per rescope.

## Timeline
2026-09-09 | test run: #174 (Gmail OAuth verification). Premise fixes: GCP projects, Gmail API, consent screen and OAuth clients are free, but verification and CASA are per project, so one project (the Vertex one) and one client with both redirect URIs replace apron-prod/apron-staging; one test user replaces three to five (plus addresses are the same Google account, so they cannot be test users; e2e uses recorded responses). Built what the spec needed in-repo: /privacy route rendering docs/legal/privacy-policy.md with a Vitest test, infra/web.Dockerfile (22 MB nginx image) and infra/dokploy/web.compose.yml for apron.tuiber.com. Ripple: web hosting moved from Vercel to Dokploy in ENGINEERING.md, doppler.md, subprocessors, architecture, issues 025, 131, 135, 136 (rewritten), 137, 139, 140, 142, E18. New issue 147 for the console steps. Synced with build_issues.py.
2026-09-09 | run: Clerk to Better Auth. Feasible for a Python backend through the jwt plugin (EdDSA JWKS at /api/auth/jwks, verified by PyJWT; the API never calls the auth service). Design in ENGINEERING.md Auth row: apps/auth (Node 22, Hono, pg) on the same Neon database in schema auth, same origin under /api/auth, organization plugin = tenant, roles owner/admin to admin and member to buyer, is_operator user field, local-only /testing outbox for e2e instead of Clerk test codes. Rewrote 014 and 021, added 148 (the service, seed script, image, compose), patched 002, 005, 007, 008, 009, 013, 015, 023, 024, 025, 029, 043, 069, 131, 136, 137, 138, 140, 142, 143, E02, E14, WRITING_GUIDE; docs (ENGINEERING, glossary, e2e-flows, testing, index, doppler, subprocessors, data-flow); e2e helpers/auth.ts replaces clerk.ts, session/env/guard/specs updated, typecheck green; api settings AUTH_JWKS_URL, AUTH_ISSUER, AUTH_AUDIENCE with tests; Doppler: six empty CLERK names deleted in dev, stg, prd; AUTH_* and BETTER_AUTH_* set (dev with local values and a generated secret, prd with apron.tuiber.com URLs and a generated secret). Dokploy host checked over ssh: Traefik docker provider on dokploy-network with websecure and letsencrypt, 16 vCPU, 24 GB RAM free; auth service hostable as a compose service with a PathPrefix router.
2026-09-09 | run: built the auth service the previous run specified (issue 148). apps/auth is Better Auth on Hono with the organization and jwt plugins, EdDSA tokens, is_operator field, Resend mail with a local outbox for e2e, an idempotent migration script and a seed script for the five e2e accounts. Proved the cross-language contract locally: signed in as the seeded buyer, operator and no-organization users, and verified each EdDSA token from Python with PyJWT against the JWKS, including a forged token being rejected. Decisions taken while building: Postgres runs as a compose service on the Dokploy box instead of Neon (user's call), search_path is set per connection because pgbouncer refuses the URL option, migrations run through getMigrations rather than the CLI so the image carries no dev dependency, and x-forwarded-for is trusted so per-IP rate limiting works behind Traefik.
2026-09-09 | run: deployed the auth service to production. Dokploy's compose service for APRON pointed at the wrong file (`infra/dokploy/compose.yml`, which belongs to the unbuilt api stack) and had been failing; repointed it at `infra/dokploy/web.compose.yml`. Two real blockers found and fixed: the service env still carried `${{doppler.CLERK_*}}` references for secrets deleted from Doppler, which aborts a deploy at secret resolution, and the domain the user added pointed at port 3000 while the web container is nginx on 80. After that, web, auth and postgres came up healthy. Verified from outside: apron.tuiber.com and /privacy return 200 over HTTP/2, /api/auth/jwks serves an Ed25519 key, sign-in rejects bad credentials with INVALID_EMAIL_OR_PASSWORD, the local-only testing routes are absent, and the production database has the nine auth tables and zero users. Open gap: RESEND_API_KEY is empty in prd, so verification, reset and invitation mails fail until it is set.
2026-10-06 | sync (dogfood loop): backlog checked against GitHub; Resend key set (#574), Dokploy web service live, Gmail console steps superseded by Nylas (#342); paused until a staging domain exists.
