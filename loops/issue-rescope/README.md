---
kind: domain
domain: issue-rescope
status: active
goal: Keep plan/issues honest when an issue's premise breaks (cost, feasibility, human-only steps, a stack decision that changed), so issue-runner only ever picks up specs that can actually be finished.
cadence: manual
---

# issue-rescope: fixes the spec before anyone builds the wrong thing

Consumes: a user question or a stalled run that shows an issue's premise is wrong ("won't two GCP projects be costly", "we need five Gmail accounts", "web is on Dokploy now, not Vercel").
Produces: the answer written into the spec (`plan/issues.yaml` scope, `plan/issues/<id>.md`) and into every sibling issue and doc that shares the premise, a follow-up issue for any human-only remainder, a GitHub sync via `plan/build_issues.py`, then the rescoped issue handed to issue-runner (or done in the same run when small).
Rule: change the spec source, never the GitHub body by hand. Cheapest true shape wins: one project over two, one test user over five, a route over a marketing site.

## Current focus
Auth moved from Clerk to self-hosted Better Auth (spec, docs, e2e, api settings, Doppler names). issue-runner picks up the new auth service issue (spec id 148) before #014 and #021.

## Backlog
- [ ] Point the Dokploy compose service `apron` at `infra/dokploy/web.compose.yml` (it currently sees only the local `infra/docker-compose.yml`); add the `auth` service there in issue 148
- [ ] Decide auth database: Neon (plan) or a Postgres container on the Dokploy box (box has 24 GB free RAM); `AUTH_DATABASE_URL` in Doppler stg and prd stays empty until then
- [ ] #147 ops: Gmail console steps (human): project, consent screen, one client, one test user, submit, screenshots, status log row
- [ ] #136 is now the Dokploy web service (rewritten this run); ready once #155 web scaffold lands build args

## Evidence & analysis
docs/integrations/gmail.md (console checklist, cost and test-user answers)

## Metrics
`metrics/`: TBD. Candidate: issues rescoped per run, sibling issues touched per rescope.

## Timeline
2026-09-09 | test run: #174 (Gmail OAuth verification). Premise fixes: GCP projects, Gmail API, consent screen and OAuth clients are free, but verification and CASA are per project, so one project (the Vertex one) and one client with both redirect URIs replace apron-prod/apron-staging; one test user replaces three to five (plus addresses are the same Google account, so they cannot be test users; e2e uses recorded responses). Built what the spec needed in-repo: /privacy route rendering docs/legal/privacy-policy.md with a Vitest test, infra/web.Dockerfile (22 MB nginx image) and infra/dokploy/web.compose.yml for apron.tuiber.com. Ripple: web hosting moved from Vercel to Dokploy in ENGINEERING.md, doppler.md, subprocessors, architecture, issues 025, 131, 135, 136 (rewritten), 137, 139, 140, 142, E18. New issue 147 for the console steps. Synced with build_issues.py.
2026-09-09 | run: Clerk to Better Auth. Feasible for a Python backend through the jwt plugin (EdDSA JWKS at /api/auth/jwks, verified by PyJWT; the API never calls the auth service). Design in ENGINEERING.md Auth row: apps/auth (Node 22, Hono, pg) on the same Neon database in schema auth, same origin under /api/auth, organization plugin = tenant, roles owner/admin to admin and member to buyer, is_operator user field, local-only /testing outbox for e2e instead of Clerk test codes. Rewrote 014 and 021, added 148 (the service, seed script, image, compose), patched 002, 005, 007, 008, 009, 013, 015, 023, 024, 025, 029, 043, 069, 131, 136, 137, 138, 140, 142, 143, E02, E14, WRITING_GUIDE; docs (ENGINEERING, glossary, e2e-flows, testing, index, doppler, subprocessors, data-flow); e2e helpers/auth.ts replaces clerk.ts, session/env/guard/specs updated, typecheck green; api settings AUTH_JWKS_URL, AUTH_ISSUER, AUTH_AUDIENCE with tests; Doppler: six empty CLERK names deleted in dev, stg, prd; AUTH_* and BETTER_AUTH_* set (dev with local values and a generated secret, prd with apron.tuiber.com URLs and a generated secret). Dokploy host checked over ssh: Traefik docker provider on dokploy-network with websecure and letsencrypt, 16 vCPU, 24 GB RAM free; auth service hostable as a compose service with a PathPrefix router.
