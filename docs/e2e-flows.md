# End-to-end flow catalog

Every user flow the product has, who performs it, the preconditions, the steps, the assertions, and the spec that proves it. The suite lives in `e2e/`; see `e2e/README.md` for accounts and how to run. A flow is done when its spec has no `fixme` and passes on the seeded stack.

| Flow | Actor | Spec | Steps and assertions | Issue |
|---|---|---|---|---|
| Sign in, org selection, sign out | any member | `specs/auth.spec.ts` | Real Better Auth sign-in; app shell and org name visible; sign-out returns to sign-in; wrong password rejected with no 5xx; signed-out redirect on every route | 021 |
| Invite a buyer, accept, promote, remove | admin, invitee | `flows/onboarding-and-users.spec.ts` | Invite from setup; invitee signs up through the real sign-up, verification link read from the auth service's local outbox; lands in tenant as buyer; policy route forbidden; promotion unlocks it; removal shows not-provisioned | 014, 021, 023, 024 |
| Provision a new tenant | new owner | `flows/onboarding-and-users.spec.ts` | Sign up; create org; provision with currency, region, retention; empty and isolated tenant; settings match | 023, 024 |
| Tenant settings | admin, buyer | `flows/setup.spec.ts` | Edit and save; region locked after ingestion; buyer read-only | 023, 024 |
| Upload, map, import CSV | buyer | `flows/documents-import.spec.ts`, `specs/journey.spec.ts` | Presigned upload; mapping with tax confirmation; 1,240 rows, 3 rejected; re-import is a no-op; rejected CSV download | 042 to 049 |
| Document pipeline and quarantine | buyer | `flows/documents-import.spec.ts`, `flows/email-ingestion.spec.ts` | Statuses per stage; quarantined row links to review | 062, 072 |
| Review queue resolutions | buyer, admin | `flows/review-queue.spec.ts` | Confirm pack unblocks comparison; dismiss with reason; admin-audience items hidden from buyers | 060, 061 |
| Supplier CRUD, do-not-cite | admin, buyer | `flows/suppliers-items.spec.ts` | Create, 409 duplicate, toggle (admin only), buyer disabled | 030, 068, 095 |
| Items, packs, price history | buyer | `flows/suppliers-items.spec.ts` | Sparkline, blocked observations show reasons not numbers, confirm pack | 031, 065, 068 |
| Contracts and constraints | buyer, admin | `flows/contracts.spec.ts` | Cap 3%, confidentiality, missed notice; upload creates constraints with evidence | 096, 097, 099 |
| Email ingestion tiers | buyer, admin | `flows/email-ingestion.spec.ts` | Forwarded Outlook mail keeps original sender; duplicate no-op; lookalike quarantined; bad HMAC 401; setup screen shows address and mailbox status | 069 to 075 |
| Quote comparison | buyer | `flows/compare.spec.ts` | Raw view trap (87x, 47,450); normalized 0.480 and 0.488; blocked reasons; API and screen agree on best | 085, 086 |
| Opportunities | buyer | `flows/opportunities.spec.ts` | Unverified shows no number; evidence chain calc string; dismiss with reason audited; no pallet opportunity | 093, 098 |
| Negotiation state machine | buyer, admin | `flows/negotiation.spec.ts`, `specs/journey.spec.ts` | Target outside policy rejected; fabricated claim blocked; do-not-cite effect; buyer cannot approve high; counter, reassess, accept, close won 6,240; close lost cancels | 100 to 113 |
| Approvals | admin, buyer | `flows/approvals.spec.ts` | Approve medium; reject requires note; requester cannot approve own high | 107, 114 |
| Policy and autonomy | admin, buyer | `flows/policy.spec.ts` | 5% concession shows draft impact; level 3 disabled without gates; buyer read-only | 100, 112, 115 |
| Savings | buyer, admin | `flows/savings.spec.ts` | Four figures, no total; SE-77 realized with invoice; realized cannot be set by API | 116 to 118, 121 |
| Weekly digest | buyer | `flows/digest.spec.ts` | Preview lists five and the waiting block; opt-out persists | 120, 123 |
| AI activity and audit | buyer | `flows/activity.spec.ts` | Quarantined run blocked; tool matrix never for create_po; audit deep link | 124, 125 |
| Tenant export and delete | admin, buyer | `flows/tenant-export-delete.spec.ts` | Export manifest; delete without export 409; buyer 403 | 029 |
| Roles and isolation | buyer, admin, otherAdmin, operator, noOrg | `flows/roles-and-isolation.spec.ts` | Forbidden page per admin route; other tenant sees nothing and gets 404 on every id; no-org user not provisioned; operator cross-tenant jobs | 019, 021, 053, 128 |
| API floor | buyer, admin, anonymous | `specs/crud.spec.ts` | Every OpenAPI operation: allowed 2xx, typed 4xx problem details, malformed 422, never 5xx | 011, 144 |
| Route sweep | buyer, admin | `specs/routes.spec.ts` | Every route renders, no console error, no non-2xx | 145 |
| Polish sweep | buyer, admin | `specs/polish.spec.ts` | Accessibility (axe A and AA), overflow at phone width, labels, focus ring, title, true black, no em dashes, error and loading states | 145 |
| Edge cases | all | `flows/edge-cases.spec.ts` | Empty, not-found, filters, validation, formatting, double submit, refresh, back, expired token, role change, uploads (type, size, duplicate, scanned, encrypted, pages), email limits, concurrency, rate limit, offline, timezone and currency | per screen issue |
| Full journey | buyer, admin, supplier (via email) | `specs/journey.spec.ts` | Import to realized savings with the mock's numbers | 143 |

## Edge cases per flow

Every flow spec owns its own edge cases in addition to the shared `edge-cases` spec: each list screen has an empty state, a no-match state and pagination; each form validates inline and rejects whitespace, overlong and out-of-range input; each action is idempotent on double submit; each detail route handles a missing id; each screen renders at 390px wide without horizontal scroll. A screen issue is not done until its flow spec covers these for that screen.

## Supplier as an actor

Suppliers never log in. They act through email: quotes, counters, acceptances and rejections arrive as `.eml` fixtures posted to `/ingest/email` with the worker's HMAC, exactly as production receives them. The fixtures under `e2e/fixtures/files/` are shared with the API tests.

## Data

The Harbor Fresh Foods dataset (`make seed`) is the shared basis. Flows that create data use `unique()` names and clean up what they created; the weekly staging reset (issue 138) removes anything left behind.
