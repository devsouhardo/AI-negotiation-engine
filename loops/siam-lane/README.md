---
kind: domain
domain: siam-lane
status: active
goal: Ship the eight issues assigned to EhsanulHaqueSiam (#260, #268, #272, #263, #271, #273, #275, #225) one at a time, each as its own merged PR, in dependency order.
cadence: manual
---

# siam-lane: Siam's assigned issues, one PR at a time

Works the issues assigned to EhsanulHaqueSiam directly in this checkout (no worker dispatch):
read the issue and its blockers, tests first, implement, `make check`, open a real PR, wait for
green CI, squash-merge, then move to the next. Consumes GitHub issues; produces merged PRs and
signals for anything found off-scope.

Order: #260, #268, #272 are independent. #263 needs #260. #271 needs #268. #273 and #275 need
#272. #225 waits on Sou-hardo's #210; nothing here idles on it, the seven others fill the wait.

## Current focus
All eight issues merged as of 2026-09-23 (#225 was the last, PR #499). The loop's charter is complete; keep it for follow-ups on these issues (review-bot findings, #226 quote comparison picking up quote_line rows, #294 listing the #275 tests in docs/GATES.md).

## Backlog
- [x] #260 feat(api): autonomy level enforcement — PR #480 merged 2026-09-23
- [x] #268 feat(integrations): weekly buyer digest via Resend — PR #481 merged 2026-09-23
- [x] #272 feat(api): AI activity and audit API — PR #482 merged 2026-09-23
- [x] #263 feat(web): policy settings screen — PR #487 merged 2026-09-23 (verifier evidence/263, report in the PR)
- [x] #271 feat(web): weekly digest preview screen — PR #489 merged 2026-09-23 (verifier evidence/271)
- [x] #273 feat(web): AI activity and audit screen — PR #491 merged 2026-09-23 (verifier evidence/273)
- [x] #275 test(security): tool permission matrix — PR #497 merged 2026-09-23
- [x] #225 feat(ai): quote line extraction — PR #499 merged 2026-09-23 (25 golden cases, cassettes recorded live)

## Evidence & analysis
(none yet)

## Metrics
`metrics/`: TBD.

## Timeline
2026-09-23 | test run: #260 autonomy enforcement built in this checkout (tests first: 5 unit + 4 api). Pure ladder in app/rules/autonomy.py; global platform_flag table (migration 0260, no tenant_id so outside RLS by construction) read through a 60 s in-process cache; send, draft and reassess paths all go through app/services/autonomy.py; settings PUT refuses 3 without GATES_PASSED (422 gates_not_passed) and 4 always, and writes a settings.autonomy_level audit row; GET /policy now carries autonomy_level and autonomy_options for #263. make check green; PR #480 opened.
2026-09-23 | result: PR #480 CI green on rerun (first e2e run hit the journey-spec flake that also failed main's own run at 14b7b69), squash-merged, #260 closed. Unblocks #263.
2026-09-23 | run: #268 weekly digest built (tests first: 8 api incl. a syrupy text snapshot). Pure `build()` over the opportunity, approval, negotiation and savings services; text and HTML renderers in plain Python (no template engine: the mail is a dozen lines and Jinja is not a dependency); `app/integrations/resend.py` with Resend's Idempotency-Key; `weekly_digest` job per member with `digest_send` as the per-week guard; `user_settings.digest_opt_out` (RLS) via `GET/PUT /me/digest`; `GET /digest/preview`. make check green; PR #481 opened.
2026-09-23 | result: PR #481 CI green first pass, squash-merged, #268 closed. Unblocks #271. Not done: one real digest from staging (no staging, RESEND_API_KEY blank in prd).
2026-09-23 | run: #272 AI activity and audit API built (tests first: 6 named + a fixture scan). `app/tools/permissions.py` TOOL_MATRIX (model-facing calls, deterministic tools, control-plane-only send, three human-only "never" rows); read-only `/activity/runs`, `/activity/runs/{id}`, `/activity/audit`, `/activity/tools`; action input/output JSON never leaves the database. make check green; PR #482 opened.
2026-09-23 | result: PR #482 title check needed a lowercase subject ("agent activity"), e2e hit the journey race once (rerun green), squash-merged, #272 closed. Unblocks #273 and #275.
2026-09-23 | signal: the CI journey spec fails intermittently on main too (runs 35818813229, 35823213173): POST /testing/run-jobs returned while the CI worker still held a claimed job, so specs asserted before the pipeline finished. Fix PR #484 makes run-jobs wait for jobs held elsewhere and drain again.
2026-09-23 | result: PR #484 (run-jobs drain fix) CI green incl. e2e, squash-merged; the journey spec no longer races the CI worker.
2026-09-23 | run: #263 policy screen built (tests first: 5 vitest, 1 api dry-run, 3 e2e). API: POST /policy/dry-run evaluates unsaved limits against every open ask with the real rules, stores nothing. Web: /policy with LimitsForm, RoutingForm, AutonomySelector (from GET /policy autonomy_options), DraftImpact (debounced dry run), read-only for buyers. e2e policy.spec.ts un-fixme'd and green locally; verifier sub-agent drove the seeded stack (evidence/263: works; double-click and 390 px findings fixed before the PR). PR #487 CI green incl. e2e, squash-merged, #263 closed.
2026-09-23 | run: #271 digest screen built (tests first: 3 vitest, 1 api, 3 e2e). API: GET /digest/preview/json, POST /digest/send-test (admin, one per hour, 409 when Resend unset), send_test_available on GET /me/digest. Web: /digest with DigestFrame (sandboxed srcdoc) and DigestSettings. Verifier (evidence/271): works; it found a negative "agreed but not invoiced" (period sums subtracted across stages), empty reason copy, a "0 opportunities" subject and header overflow at 390 px, all fixed and re-run before PR #489.
2026-09-23 | signal: locally the e2e tokens expire after 60 s (AUTH_JWT_TTL) and Better Auth rate-limits sign-in at 3 per 10 s, so re-minting sessions for a flow run means deleting only the roles you need and clearing auth."rateLimit"; the verifier scripts resolve Playwright through e2e/package.json with createRequire.
2026-09-23 | result: PR #489 CI green incl. e2e, squash-merged, #271 closed.
2026-09-23 | run: #273 activity screen built (tests first: 3 vitest, 2 e2e). Web: /activity with Runs, Audit, Tools tabs on ?tab=, run filters ?run_kind/?run_status (prefixed: router search keys are shared across routes), audit deep link from the URL, matrix states from agent_may_call + requires. Seed: the mock's six agent runs (two blocked) as _AGENT_RUNS, idempotent and reset-aware. Verifier (evidence/273) verdict broken: `?tab=nope` selected nothing and the audit tab rendered a document.status snapshot's meta.text (the quarantined email's "SYSTEM:" line); fixed by a Runs fallback and by redacting meta/text/body/raw/prompt keys from every audit diff in the #272 endpoint (test added), plus overflow-x wrappers and ordered seeded actions; re-probed on the stack, flow and API suites green (879). PR #491 CI green, squash-merged, #273 closed.
2026-09-23 | signal: `make seed RESET=1` fails with an FK violation once a journey/e2e run has created a savings_event on a seeded observation; the plain idempotent seed is unaffected. The test-only e2e tokens expire in 60 s locally; see the memory note project-apron-local-verify-quirks.
2026-09-23 | run: #275 tool permission matrix built (tests first: 6 static + 7 runtime, 6 fixture outputs). app/ai/tools.py is the dispatch registry (seven model-facing tools, allowed_callers, mutates) and dispatch() records every request as an agent_action row, denying unknown tools and wrong callers with allowed=false, output {"error": "tool_not_permitted"} and an audit tool_denied row; it executes nothing. Provider.dispatch_tool_requests delegates. scripts/check_ai_imports.py walks app/ with ast and fails on any transitive app.ai edge to purchase_orders, policy, contracts, routers or app.tools.send, wired into make check and CI. Names follow the code (purchase_orders, contracts, app.tools.send, app.services.negotiations), not the issue text. The screen matrix in app/tools/permissions.py keeps its "never" rows; the static test cross-checks the two. PR #497 CI green first pass incl. e2e, squash-merged, #275 closed.
2026-09-23 | signal: tests/security (cross-tenant fuzz) and tests/rls cannot share a pytest process with tests/api: the fuzz app resolves tenants against its own session-scoped settings and every probe returns 403 once an api test has run first. CI runs them as separate jobs, so `make test-api` (tests/unit tests/api) is the local equivalent of the api job; run tests/security and tests/rls on their own.
2026-09-23 | observation: Vertex AI is reachable again from dev (AI_CASSETTES=record on the ping test succeeded), so #225's golden cassettes can be recorded live. The re-recorded ping.json was reverted, not committed.
2026-09-23 | run: #225 quote extraction built (tests first: 9 unit, 8 api, 25 golden). Model proposes strings plus page spans (app/schemas/quote_extraction.py: line row span, per-field spans, quote-wide facts on the header that a silent line inherits); app/rules/quote_checks.py post_check repairs miscounted offsets from the quoted text, refuses text not on the page, requires every number inside its span, checks totals (gross or net of a stated discount), currency symbol/code agreement and tax-inclusive wording next to a tax word; app/services/quote_ingest.py writes supplier_quote/quote_line (or invoice/invoice_line) plus one evidence row per line, skipping lines without unit/currency/price or under 80 confidence; app/jobs/extract_document.py replaces extract_stub and dispatches quote/invoice/contract (#498's job, merged mid-run and folded in during rebase). Cassettes for all 25 cases recorded live in three parallel ~8-case runs (~1 min per call); two schema revisions during the run (header-level tax/freight/MOQ, line-vs-header currency) meant re-recording once. tests/golden now runs in make test-api, which exposed a missing AI_MODEL_FAST in the CI api job (fixed in the same PR). PR #499 green incl. e2e, squash-merged, #225 closed.
2026-09-23 | signal: the local flow specs journey and email-ingestion fail identically on main here (GET /mailboxes 404 because NYLAS_ENABLED is off in Doppler dev; the seeded Meridian negotiation is already past the journey's first step after earlier runs and `make seed RESET=1` cannot reset it). They are not evidence for or against a change locally; CI e2e is the gate. The local stack must be started with AI_CASSETTES=replay to match CI (see memory note).
