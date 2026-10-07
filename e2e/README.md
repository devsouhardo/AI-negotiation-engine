# APRON end-to-end suite

System tests through the real app: real accounts in the self-hosted auth service for every user type, real data seeded from the product mock, real endpoints, no bypass. This suite is the per-PR gate and the definition of "the project works".

## What "e2e pass" means

All of the following green on the seeded stack:

1. `specs/auth.spec.ts`: real sign-in, org selection and sign-out; wrong password rejected without a 5xx; signed-out redirects; deep link return after sign-in; no tenant request while signed out.
2. The API floor lives outside this suite: `apps/api/tests/contract/` (CI job `contract`) fuzzes every OpenAPI operation as admin, buyer and anonymous with schemathesis: never a 5xx, every 4xx an RFC 9457 problem details body, responses match their schema.
3. `specs/routes.spec.ts`: the route catalog in `routes.json` renders for buyer and admin, and every primary navigation link is listed; an unknown path renders the not-found page inside one shell.
4. `flows/journey.spec.ts`: the whole product from CSV import to realized savings, asserting verified deterministic outputs and documenting known gaps from the product mock.
5. `flows/routes.spec.ts`: after the journey suite, discovers every static and dynamic web path from `apps/web/src/routeTree.gen.ts`, resolves seeded ids through `route-params.ts`, and renders every route for buyer and admin. Any browser console error, response status of 400 or above, or empty `<main>` fails; a buyer's admin-only 403 passes only when the RFC 9457 message is rendered.
6. `flows/*.spec.ts`: one spec per user flow (setup, documents and import, review, suppliers and items, contracts, email ingestion, comparison, opportunities, negotiation, approvals, policy, savings, digest, activity, tenant export and delete, roles and isolation, onboarding and users). Every user type is exercised: buyer, admin, a second tenant's admin, a platform operator, a user with no organization, a freshly invited user and a freshly signed-up tenant owner.
7. `specs/polish.spec.ts`: every route for both roles at desktop and phone width: no serious or critical accessibility violation (axe, WCAG 2 A and AA), no horizontal overflow, every form control labelled, visible focus ring, a real page title, true-black theme, no em dashes in rendered copy, loading and error states per data block, skip link first in tab order, sidebar navigation in place with the current page marked.
8. `flows/edge-cases.spec.ts`: empty and not-found states, filters with no matches, unicode and long and whitespace inputs, inline validation, number formatting, double submits, refresh mid-flow, browser back, expired session token, role change mid-session, wrong-type and oversize uploads, duplicate uploads, scanned and encrypted and oversized PDFs, emails without Message-ID or over the size limit or malformed, concurrent approval decisions, rate limits, offline recovery, timezones and currencies.
9. Every page in every spec is watched: a console error or a response status of 400 or above fails unless it is the buyer's explicit admin-only 403 case and the access message is visible.

While a screen is not built yet its flow spec is `test.fixme` and reports as such; the suite is green when no fixme remains and every spec passes. CI enforces both: `e2e (journey)` runs `flows/journey.spec.ts` alone so a journey regression fails fast, and `e2e (full-1)` to `e2e (full-3)` run every other spec in three Playwright shards (`--shard=n/3`, each on its own seeded stack) and fail on any `test.fixme` left in the tree. `docs/GATES.md` (issue 146) links the suite from the production gates.

## Accounts

All accounts are real users in the self-hosted Better Auth service (`apps/auth`), created by `apps/auth/scripts/seed.ts` as part of `make seed` locally and of the CI seed. Passwords live in Doppler's `dev` config, never in the repo; CI reads the same accounts through the Doppler sync into the repository secrets (`docs/integrations/doppler.md`), so every role runs there too. Pull requests from forks get no secrets, which is why every branch lives in the repository.

| Role | Email | Org | Used for |
|---|---|---|---|
| buyer | buyer@harborfresh.test | Harbor Fresh Foods Ltd | every buyer flow |
| admin | admin@harborfresh.test | Harbor Fresh Foods Ltd | approvals, policy, settings, do-not-cite |
| otherAdmin | admin@nordictest.test | Nordic Test Co | isolation through UI and API |
| operator | operator@harborfresh.test | Harbor Fresh Foods Ltd, `is_operator` | cross-tenant job list |
| noOrg | noorg@harborfresh.test | none | not-provisioned page, 403 everywhere |
| invitee, owner | created per run with `+e2e` addresses, deleted afterwards through the local-only testing route | | invitation and tenant provisioning |

Sessions are minted once per role in `helpers/global-setup.ts` by signing in through the UI and saving storage state under `.auth/` (gitignored, refreshed every 6 hours). Sign-ins are paced to the auth service's limit (3 per IP, then 10 s quiet). API fixtures mint the role's JWT from that saved session on demand and reuse it until shortly before it expires, so a short `AUTH_JWT_TTL` never stales a long spec. Only `specs/auth.spec.ts` and the onboarding flow sign in during a test.

The auth service mounts `/api/auth/testing/*` (outbox of the links it would have emailed, throwaway user deletion) only when `ENV` is local or staging, so the real sign-up and invitation flows run without an inbox. Its absence is one of the reasons the suite refuses production.

## Environment

```
E2E_WEB_URL, E2E_API_URL
E2E_BUYER_EMAIL, E2E_BUYER_PASSWORD, E2E_ADMIN_EMAIL, E2E_ADMIN_PASSWORD, E2E_ORG_NAME
E2E_OTHER_ADMIN_EMAIL, E2E_OTHER_ADMIN_PASSWORD, E2E_OTHER_ORG_NAME      (optional; isolation flows skip without them)
E2E_OPERATOR_EMAIL, E2E_OPERATOR_PASSWORD                                (optional)
E2E_NOORG_EMAIL, E2E_NOORG_PASSWORD                                      (optional)
E2E_INGEST_HMAC_SECRET, E2E_INGEST_ADDRESS                               (for email flows)
```

## Running

```
make dev && make seed TENANT=harbor-fresh  # or point E2E_WEB_URL and E2E_API_URL at staging
make seed TENANT=harbor-fresh RESET=1       # back to a clean seed after a run (removes run rows built on seeded ones)
make e2e                                    # whole suite, wrapped in doppler run --config dev
make e2e ARGS=flows/negotiation.spec.ts     # one spec
pnpm --filter @apron/e2e report             # open the HTML report with traces and videos
```

The suite never boots the app. It refuses to run when the API has no `/testing` router (production), or when the stack is not seeded. Each spec file starts from a fresh reseed of the Harbor Fresh tenant (`POST /testing/reseed`, see `fixtures/index.ts`), so specs never depend on each other's leftovers; tests inside one file run in order and share state.

## Adding a spec with a feature PR

Every screen or endpoint PR adds or un-fixmes its flow spec, adds its routes to `routes.json`, and adds `data-testid` handles only where roles, labels and text are not enough. The suite compounds; it is never trimmed to go green.

## When a test fails

Classify first: a real bug (fix the code), a stale test (the contract changed, confirmed from the diff, update the test), or environment (stack down, not seeded, rate limit). Never loosen or delete an assertion to pass.

## External services

Auth: the local or staging auth service only, never production. Email inbound: signed posts to `/ingest/email`, never a real mailbox. Nylas: a test mailbox on staging only and only while `NYLAS_ENABLED` is true there, driven by its own flow in issue 073. Model calls: recorded cassettes; a live call in e2e is a failure.
