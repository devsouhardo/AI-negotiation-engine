# End-to-end flow catalog

Every user flow the product has, who performs it, the preconditions, the steps, the assertions, and the spec that proves it. The suite lives in `e2e/`; see `e2e/README.md` for accounts and how to run. A flow is done when its spec has no `fixme` and passes on the seeded stack.

| Flow | Actor | Spec | Steps and assertions | Issue |
|---|---|---|---|---|
| Sign in, org selection, sign out | any member | `specs/auth.spec.ts` | Real Better Auth sign-in; app shell and org name visible; sign-out returns to sign-in; wrong password rejected with no 5xx; signed-out redirect on every route; deep link survives sign-in (`?next=`, same-origin only); a signed-out visit makes no tenant API request | 021, 665 |
| Invite a buyer, accept, promote, remove | admin, invitee | `flows/onboarding-and-users.spec.ts` | Invite from the setup screen's People form (email and role); invitee signs up through the real sign-up, verification link read from the auth service's local outbox; lands in tenant as buyer; the accepted invitation no longer shows as invited; policy read-only; promotion in one click and removal after an in-place "Remove? They lose access now." from the same list; promotion unlocks policy, removal shows not-provisioned and ends access immediately for unexpired tokens (#660); a signed-out invitee follows the invitation link, creates an account from it and lands in the inviting organization after verification; not-provisioned lists pending invitations with Accept; each change has an audit row | 014, 021, 023, 024, 655, 660, 664 |
| Provision a new tenant | new owner | `flows/onboarding-and-users.spec.ts` | Sign up; create org; provision with currency, region, retention; empty and isolated tenant; settings match; /provision on a provisioned tenant opens setup | 023, 024 |
| Tenant settings | admin, buyer | `flows/setup.spec.ts`, `flows/roles-and-isolation.spec.ts` | Edit and save; region locked after ingestion; autonomy read only with Change in Policy; side index reaches Onboarding and Supplier email; inviting a member again says so under the field; buyer sees "Admin only" (settings are admin-read) | 023, 024 |
| Fresh tenant to first comparison | new owner | `flows/fresh-tenant.spec.ts` | Sign up and provision an empty tenant; import a two-supplier PO CSV; both lines listed under "Unmapped supplier items" on /items, each with an open item_match review item ("Map this item" on /review); map one by creating a canonical item kept in litres with a confirmed bottle pack, the other by picking it (its pack preselected); item_match and pack review items all closed; both suppliers' observations normalized on the one item | 672, 759 |
| Upload, map, import CSV | admin saves the mapping, buyer imports with it | `flows/documents-import.spec.ts`, `flows/journey.spec.ts` | Presigned upload; mapping with tax confirmation; 1,240 rows, 3 rejected; re-import is a no-op; rejected CSV download | 042 to 049 |
| Document pipeline and quarantine | buyer | `flows/documents-import.spec.ts`, `flows/email-ingestion.spec.ts` | Statuses per stage; quarantined row links to review | 062, 072 |
| Review queue resolutions | buyer, admin | `flows/review-queue.spec.ts` | Confirm pack unblocks comparison; dismiss with reason; admin-audience items hidden from buyers | 060, 061 |
| Supplier CRUD, do-not-cite | admin, buyer | `flows/suppliers-items.spec.ts` | Create, 409 duplicate, toggle (admin only), buyer disabled | 030, 068, 095 |
| Items, packs, price history | buyer | `flows/suppliers-items.spec.ts` | Sparkline, blocked observations show reasons not numbers, confirm pack | 031, 065, 068 |
| Contracts and constraints | buyer | `flows/contracts.spec.ts` | Cap 3%, confidentiality, missed notice; upload a contract PDF, run extraction, and verify structured constraints with clause evidence on its detail screen | 096, 097, 099, 508 |
| Email ingestion tiers | buyer, admin | `flows/email-ingestion.spec.ts` | Forwarded Outlook mail keeps original sender; duplicate no-op; lookalike quarantined; bad HMAC 401; Supplier email shows the address first, then each way mail arrives with its status, and sync off here after Connect | 069 to 075 |
| Quote comparison | buyer | `flows/compare.spec.ts` | Raw view trap (87x, 47,450); normalized 0.480 and 0.488; blocked reasons; API and screen agree on best | 085, 086 |
| Opportunities | buyer | `flows/opportunities.spec.ts` | Unverified shows no number; evidence chain calc string; dismiss with reason audited; no pallet opportunity | 093, 098 |
| Negotiation state machine | buyer, admin | `flows/negotiation.spec.ts`, `flows/journey.spec.ts` | Target outside policy rejected; fabricated claim blocked; do-not-cite effect; buyer cannot approve high; counter, accept, close won 6,240; close lost cancels | 100 to 113 |
| Approvals | admin, buyer | `flows/approvals.spec.ts` | Approve medium; reject requires note; requester cannot approve own high | 107, 114 |
| Policy and autonomy | admin, buyer | `flows/policy.spec.ts` | 5% concession shows draft impact and is named unsaved until Discard; a level waits for Save; level 3 disabled without gates; buyer read-only | 100, 112, 115 |
| Savings | buyer, admin | `flows/savings.spec.ts` | Four figures with counts, no total; SE-77 realized with invoice; an empty period counts savings elsewhere; presets and a backwards period; realized cannot be set by API | 116 to 118, 121 |
| Weekly digest | buyer | `flows/digest.spec.ts` | Preview reads like the email; the Monday digest switch persists with its next send; send test is admin only | 120, 123 |
| AI activity and audit | buyer | `flows/activity.spec.ts` | Quarantined run opens beside the list with its safety check in plain words; what the AI may do; audit deep link by record | 124, 125 |
| Tenant export and delete | admin, buyer | `flows/tenant-export-delete.spec.ts` | Export manifest; delete without export 409; buyer 403 | 029 |
| Roles and isolation | buyer, admin, otherAdmin, operator, noOrg, plus a throwaway two-org owner | `flows/roles-and-isolation.spec.ts` | Forbidden page per admin route; other tenant sees nothing and gets 404 on every id; no-org user not provisioned; operator cross-tenant jobs; owner of two orgs switches and sees only the active org's data, landing on Overview | 019, 021, 053, 128, 661 |
| API floor | buyer, admin, anonymous | `apps/api/tests/contract/` (schemathesis, job `contract`) | Every OpenAPI operation: allowed 2xx, typed 4xx problem details, malformed 422, never 5xx | 011, 144, 292 |
| Route catalog | buyer, admin | `specs/routes.spec.ts` | Every route in `routes.json` renders and every primary navigation link is listed; an unknown path renders the not-found page inside one shell | 145 |
| Route sweep | buyer, admin | `flows/routes.spec.ts` | Reads `apps/web/src/routeTree.gen.ts`; every static and dynamic route renders with seeded ids, with no console error, response status 400 or above, or empty `<main>`; a buyer's admin-only 403 must render its access message. | 293 |
| Polish sweep | buyer, admin | `specs/polish.spec.ts` | Accessibility (axe A and AA), overflow at phone width, labels, focus ring, title, true black, no em dashes, error and loading states, skip link first in tab order, sidebar navigation in place with the current page marked | 145, 618 |
| Edge cases | all | `flows/edge-cases.spec.ts` | Empty, not-found, filters, validation, formatting, double submit, refresh, back, expired token, role change, uploads (type, size, duplicate, scanned, encrypted, pages), email limits, concurrency, rate limit, offline, timezone and currency | per screen issue |
| Full journey | buyer, admin, supplier (via email) | `flows/journey.spec.ts` | Import to realized savings with the mock's numbers | 143 |

## Edge cases per flow

Every flow spec owns its own edge cases in addition to the shared `edge-cases` spec: each list screen has an empty state, a no-match state and pagination; each form validates inline and rejects whitespace, overlong and out-of-range input; each action is idempotent on double submit; each detail route handles a missing id; each screen renders at 390px wide without horizontal scroll. A screen issue is not done until its flow spec covers these for that screen.

## Supplier as an actor

Suppliers never log in. They act through email: quotes, counters, acceptances and rejections arrive as `.eml` fixtures posted to `/ingest/email` with the worker's HMAC, exactly as production receives them. The fixtures under `e2e/fixtures/files/` are shared with the API tests.

## Data

The Harbor Fresh Foods dataset (`make seed`) is the shared basis. Every spec file starts from exactly the seed: the fixtures call the local and staging `POST /testing/reseed` before its first test, which wipes the Harbor Fresh tenant, reloads the dataset and runs the derived jobs a fresh worker would (realized savings, opportunity scan, supplier score). Tests inside one file share state in order. Nordic Test Co is a second, empty tenant (`scripts/seed.py --tenant nordic-test --empty`). Flows still use `unique()` for what they create.
