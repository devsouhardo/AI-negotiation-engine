---
kind: domain
domain: dogfood
status: active
goal: Every flow in docs/e2e-flows.md has been driven by hand in a real browser on the seeded local stack, and every defect found is a GitHub issue.
cadence: manual
---

# dogfood: the whole app, by hand, in a real browser

Consumes: the seeded local stack (`make dev`, `make seed TENANT=harbor-fresh`), the flow catalog in `docs/e2e-flows.md`, the five seeded accounts (Doppler `dev`, `E2E_*`).
Produces: one GitHub issue per verified defect (labels `bug` plus area and priority), a coverage line per flow below.
Differs from `e2e-done`: that loop keeps the automated suite green; this one is exploratory, as a user would hit the app, and finds what the suite does not assert.

## How a run works
- Drive the app through the T3 Code browser (`preview_*` MCP tools) at `http://localhost:5173`. All preview tabs share one cookie jar and the auth service trusts only that origin, so one role is signed in at a time: run buyer flows together, then admin, then the auth, onboarding and cross-role flows.
- Start the stack on its own tmux server so the Doppler env reaches it without killing other sessions: `TMUX_TMPDIR=/tmp/apron-tmux doppler run --project apron --config dev -- scripts/dev-local.sh up` (run `up` twice if the first stops after compose), then `alembic upgrade head` and `make seed`.
- Never call `/testing/reseed` or delete the Harbor Fresh tenant mid-run; parallel drivers share its state. Tenant delete is tried only on a throwaway tenant.
- Findings are verified against the code, deduplicated against open and closed issues, then filed by the orchestrator, not by each driver.

## Production pass (on request only)
- The seed scripts refuse production by design, so production is seeded through the product: real sign-ups on apron.tuiber.com with disposable mail.tm inboxes (real Resend verification and invitation mail), one test organization per tenant provisioned through `/create-organization` and `/provision`, members invited through the organization API (no invite UI yet, #655), data loaded through the import, upload and ingest-address paths. The platform-operator flag is the only SQL write.
- Helpers and credentials live outside the repo in `~/.config/apron-dogfood/` (`accounts.json` 0600, `mailtm.py`, `setup_prod.py`, `send_eml.py` for real MX delivery from the Mac mini, port 25 is open here).
- Test tenants are named "Dogfood <name> <MMDD>"; nothing else on production is touched. Offboard them with `docs/runbooks/offboard-tenant.md` when the pass is done, and clear the operator flag.

## Current focus
First full pass over all 27 flows.

## Backlog
- [ ] Work the filed issues one at a time: a T3 Code thread per issue in its own worktree off `main`, PR, merge when CI is green on the exact head, issue closed; P0 first, then P1, then P2; needs-decision issues wait for the owner.
- [ ] Re-run after each batch of fixes lands; tick a flow only when its pass finds nothing new.

## Coverage
| Flow | Last pass | Result |
|---|---|---|
| Upload, map, import CSV | 2026-10-06 | fail: buyer cannot import (#598), every tabular file in review (#597); counts and re-import untested as buyer |
| Document pipeline and quarantine | 2026-10-06 | partial: edge files refused cleanly; #601, #602, #604, #607 |
| Email ingestion tiers | 2026-10-06 | partial: tiers, HMAC and dedupe pass; double classify #595, names #605, setup screens #603 |
| Supplier CRUD, do-not-cite | 2026-10-06 | fail: buyer bypasses do-not-cite on create #596; #606 |
| Contracts and constraints | 2026-10-06 | partial: upload and clause extraction pass; expiry state #600, dead clause link #589, double shell #599 |
| Savings | 2026-10-06 | partial: four figures, realized not settable; 500 on period #608, no evidence #610, period picker #611 |
| Weekly digest | 2026-10-06 | partial: preview and opt-out pass; dead opportunity link #609; "lists five" untestable (seed has one) |
| AI activity and audit | 2026-10-06 | partial: quarantine blocked, create_po never; filters and paging #615 |
| Route sweep (buyer, 1280 and 390) | 2026-10-06 | partial: true black, no dashes, labels pass; overflow #612 #613, not-found #599 #601 #614, nav #618, dates #616, numbers #620, ids #621, policy copy #619, search #617 |
| Quote comparison | 2026-10-06 | fail: negative price is best #622 (P0), best above baseline #625, hardcoded gloves pack #629, #632, #639, #640 |
| Review queue resolutions (buyer) | 2026-10-06 | partial: confirm pack unblocks compare; tax rate missing #637, no dismiss reason #642, reply classify missing #628 |
| Items, packs, price history | 2026-10-06 | partial: sparkline and blocked reasons pass; pack confirm 500 #630, blank columns #641 |
| Opportunities | 2026-10-06 | fail: seeded headline saving is false #624, stale verified saving while negotiating #623, dismiss rules #631 |
| Negotiation state machine (buyer) | 2026-10-06 | partial: policy, digit claims, mailto-only send pass; spelled numbers bypass firewall #626, model-driven tier #627, stranded reply #628, #634 #635 #636 #643 #644; close won untested (needs admin) |
| Approvals (buyer) | 2026-10-06 | partial: own and high blocked; history shows wrong price #633, ids #621 |
| Tenant settings (admin) | 2026-10-06 | partial: saves, region lock, gates pass; timezone picker #650, setup form #651, currency false zero #646 |
| Upload, map, import CSV (admin) | 2026-10-06 | pass: 1,243 rows, 1,240 in, 3 rejected, rejected CSV, re-import no-op; same-column mapping #645, optional targets #652 |
| Approvals (admin) | 2026-10-06 | pass: approve medium, reject needs note, own high blocked; closed negotiation keeps approval #647 |
| Negotiation to close won (admin) | 2026-10-06 | pass with wrong number: agreed 12,000 vs 6,240 (#588), realized 50 on a 500-unit invoice; reassess silent #648, no model timeout #654 |
| Policy and autonomy (admin) | 2026-10-06 | pass: draft impact at 5%, level 3 gated, typed 422s, restored |
| Review queue admin audience | 2026-10-06 | fail: contract alerts visible but no acknowledge or notice-sent #649 |
| Email setup, digest send-test, export (admin) | 2026-10-06 | pass: address shown, send-test 409 typed, export manifest and row counts match; silent connect error noted on #603 |
| Sign in, org selection, sign out | 2026-10-06 | partial: sign-in, wrong password, 429 and signed-out redirects pass; org switch shows old data #661, no return-to #665, retry header #669 |
| Forgot and reset password | 2026-10-06 | partial: reset works; old sessions survive #662; link error states #666 |
| Provision a new tenant | 2026-10-06 | partial: sign-up, verify, create, provision and empty states pass; gates #663, form text #667, local 502 #670 |
| Invite, accept, promote, remove | 2026-10-06 | partial: works through the auth API; no invite UI #655, revocation lag #660, signed-out invitee #664 |
| Tenant export and delete | 2026-10-06 | pass: 409 without export, buyer 403, export then delete, repeat 409 (throwaway tenant) |
| Roles and isolation | 2026-10-06 | pass: 65 id-bearing routes from another tenant, none 2xx; operator jobs API; no-org 403 everywhere; policy currency #668 |
| PRODUCTION: sign-up, verify, create org, provision, invite (real mail) | 2026-10-06 | pass with gaps: Resend mail in ~7 s, invitations work through the API; no invite UI #655, auth 500 on bad id #656, blank name #657 |
| PRODUCTION: upload documents | 2026-10-06 | FAIL P0: CSP blocks every presigned PUT to R2 #671 |
| PRODUCTION: CSV import to comparison | 2026-10-06 | FAIL P0: import counts right (1,243/1,240/3) but no item is ever mapped, nothing becomes comparable #672; /price-observations 500 #673 |
| PRODUCTION: services and keys | 2026-10-06 | all live services answer (DB, JWKS, R2, Vertex, Resend, MX, ECB, worker, crons); no Sentry or alerting #658; handover list #659; pgbouncer logs #674 |

## Timeline
2026-10-06 | knowledge-base sweep: re-checked every open signal and loop backlog against `main` and GitHub. Filed #588 (DAP counter false saving), #589 (dead subject links), #590 (denials not audited), #591 (flaky retention test), #592 (make dev cold start), #593 (no branch protection, needs decision), #594 (shared dev postgres, needs decision); closed two fixed signals. Synced 15 stale loop READMEs with GitHub (6 archived: their epics are closed; issue-rescope paused), restored issue-runner's missing `## Timeline` heading, normalized two `resolved` signal statuses to `closed`, fixed the stale "Loops (now)" line in CLAUDE.md.
2026-10-06 | production setup: 7 role accounts (owner, admin, two buyers, operator, second-tenant owner, no-org) through real sign-up and emailed verification on apron.tuiber.com, tenants Dogfood Harbor 1006 and Dogfood Nordic 1006; filed #655 (no invite UI), #656 (auth 500 on malformed id), #657 (blank sign-up name).
2026-10-07 | 4xx/5xx sweep: Traefik and container logs on production (491 requests over ~20 h) and the local API log. Only real 5xx: /price-observations (#673, root cause schema vs nullable column) and accept-invitation (#656); everything else is bots (404) or intended (403/404/422 isolation probes). Filed #671 (CSP blocks uploads, P0), #672 (items never mapped on a new tenant, P0), #673, #674.
