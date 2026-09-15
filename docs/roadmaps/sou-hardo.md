# Sou-hardo roadmap

19 issues from #202 to #291. See [`README.md`](README.md) for how this split was made and the
full cross-person sync table. Work top to bottom within a layer in any order; move to the next
layer once its blockers close. A blocker marked "jabir02's" means stop and check GitHub — if it
isn't closed yet, pick up another ready issue instead of waiting idle.

**Before starting each issue**, run `/new-loop` (or continue the loop already scoped to this epic
if one exists) so the workstream, timeline and any docs/signals it produces get recorded properly
instead of living only in a PR description.

**Never close an issue unless every requirement in its body is met and every one of its tests
passes.** This is a hard guard, not a suggestion: a false saving or a silently-broken guarantee
downstream is worse than a late issue (`CLAUDE.md` golden rule 6). If `make check` or the issue's
Verify commands fail, the issue stays open, full stop, no partial credit.

**Run tests with Doppler-injected secrets, always** — `doppler run -- <test command>` (e.g.
`doppler run -- make test`), never with ad hoc or hardcoded env vars. Secrets live in Doppler per
`CLAUDE.md` golden rule 12; a test run against the wrong or missing keys is not a valid test run.

**Worker assignment.** Each issue below has a `Worker` line: `codex` for well-specified, routine
work, `sonnet high effort` for anything touching the evidence firewall, money/savings math, policy
guardrails, or a security/tenant boundary — where a subtle mistake is expensive rather than merely
annoying. Dispatch every issue through the `/orchestration` skill so the right worker picks it up
and the run is tracked; don't hand an issue to a worker outside that flow.

**After opening the PR, watch CI to completion and require every check green before merging.**
Don't merge on a red or still-running check, and don't merge on faith that it'll probably pass.
If anything fails, apply the necessary fix, push, and wait for CI again — repeat until the PR is
all green, then merge to `main` and move on to the next issue. A merged red build blocks whoever
is depending on this issue next, on either list.

## Layer 0

### #215 — feat(api): supplier score v1 (deterministic weighted inputs) and nightly recompute
- Epic: E08
- Worker: codex
- Waits on: #211 (closed, prerequisite), #200 (closed, prerequisite)
- Scope: rules/supplier_score.py: price competitiveness vs category median, quote responsiveness, invoice accuracy (invoice vs PO price mismatch rate), contract compliance; weights in tenant_settings with defaults; score 0-100; nightly job stores supplier.score and a score_history row. Unit tests with fixed inputs.

### #217 — feat(integrations): inbound email endpoint with HMAC, idempotency by Message-ID, raw .eml to storage
- Epic: E09
- Worker: sonnet high effort
- Waits on: #190 (closed, prerequisite), #185 (closed, prerequisite), #161 (closed, prerequisite)
- Scope: POST /ingest/email accepts raw MIME + recipient; verifies HMAC over body with INBOUND_EMAIL_HMAC_SECRET (constant time); resolves tenant from the ingest_key in the recipient local part only; idempotent on (tenant, Message-ID) returning 200 on duplicate; stores raw .eml to storage; creates document kind email status received and enqueues processing. 401 on bad HMAC, 404 unknown key. Tests with fixture .eml files.

### #235 — feat(api): evidence model, evidence links and builder API
- Epic: E11
- Worker: sonnet high effort
- Waits on: #180 (closed, prerequisite), #183 (closed, prerequisite), #184 (closed, prerequisite), #185 (closed, prerequisite)
- Scope: evidence (source_type, source_id, quoted_text, page, span, document_id) and evidence_link (subject_type opportunity|claim|savings_event|negotiation_message, subject_id, evidence_id, role baseline|quote|contract|assumption|calc). services/evidence.build_chain(opportunity) returns ordered chain. RLS. Tests.
- Unblocks jabir02's #238 and #242 once closed.

### #248 — feat(api): negotiation_policy model and settings API (limits the LLM cannot override)
- Epic: E12
- Worker: sonnet high effort
- Waits on: #171 (closed, prerequisite), #167 (closed, prerequisite)
- Scope: negotiation_policy per tenant: max_concession_pct, min_supplier_score, spend_high_threshold, payment_terms_max_days, allow_volume_commitments, allow_contract_changes (always false in MVP), auto_send_low_risk, medium_requires_approval. Admin PUT with validation. Tests.

## Layer 1

### #219 — feat(integrations): forwarded .eml unwrap preserving original From, Date, Message-ID and attachments
- Epic: E09
- Worker: sonnet high effort
- Waits on: #217 (yours, layer 0)
- Scope: integrations/email_parse.py: detect forwarded message (message/rfc822 attachment or inline forward markers from Outlook/Gmail), extract original headers from the embedded part (never from the visible body), split attachments to storage as child documents with parent_document_id. Unit tests with 6 fixtures (Outlook fwd, Gmail fwd, inline, direct, nested, no attachment).
- Unblocks jabir02's #257 once closed.

### #249 — feat(api): policy engine evaluate(proposed_action) -> pass or violations
- Epic: E12
- Worker: sonnet high effort
- Waits on: #248 (yours, layer 0), #215 (yours, layer 0)
- Scope: rules/policy.evaluate(action: ProposedAsk|ProposedSend|ProposedAccept, policy, supplier, context) pure; violations with codes (concession_exceeds_limit, supplier_score_below_min, terms_exceed_max, volume_commitment_not_allowed, contract_change_not_allowed). Exhaustive unit tests.
- Feeds jabir02's #252 once closed.

## Layer 2

### #250 — feat(api): risk engine assigning low, medium, high, critical tiers
- Epic: E12
- Worker: codex
- Waits on: #249 (yours, layer 1)
- Scope: rules/risk.tier(action, policy, supplier, spend, contract_refs) per plan section 7: low = clarification or info request; medium = ordinary price or delivery ask within limits; high = concession above limit, volume commitment, strategic supplier (spend above threshold), contract clause cited; critical = contract change or financial commitment. Table tests.

## Layer 3

### #236 — feat(api): baseline price selection rules (latest paid invoice, same site, same pack, window)
- Epic: E11
- Worker: sonnet high effort
- Waits on: #180 (closed, prerequisite), #231 (jabir02's, layer 2), #188 (closed, prerequisite)
- Scope: rules/baseline.select(observations, site, as_of) -> Baseline(observation_id, price, source) preferring latest normalized invoice observation within 180 days at the same site, then PO, then catalog; none -> NoBaseline. Table tests.
- Unblocks jabir02's #240 and (via #255) #262 once closed.

### #255 — feat(api): approval engine: create per risk tier, approve and reject endpoints with role checks
- Epic: E12
- Worker: sonnet high effort
- Waits on: #250 (yours, layer 2), #251 (jabir02's, layer 0), #167 (closed, prerequisite)
- Scope: POST /negotiations/{id}/submit computes tier, policy result, creates approval (low: auto when policy allows, medium: buyer or admin, high and critical: admin) and transitions to WAITING_APPROVAL or directly to send-ready; POST /approvals/{id}/approve|reject with reason; requester cannot approve their own high-risk item. Tests for every tier and role.
- Unblocks jabir02's #262 once closed.

## Layer 4

### #234 — feat(web): quote comparison screen with normalized/raw toggle, blocked reasons and inputs table
- Epic: E15
- Worker: codex
- Waits on: #169 (closed, prerequisite), #233 (jabir02's, layer 3)
- Scope: /compare/:rfqId mirroring the mock: raw view shows the trap warning, normalized view shows landed cost and delta vs baseline, blocked rows with reasons, confirm-pack shortcut to review. Vitest for table formatting, Playwright toggling.

### #237 — feat(api): cheaper-quote opportunity detector
- Epic: E11
- Worker: codex
- Waits on: #236 (yours, layer 3), #229 (jabir02's, layer 0), #230 (jabir02's, layer 1), #235 (yours, layer 0)
- Scope: rules/detect_cheaper.py over comparable normalized quotes vs baseline: creates opportunity kind cheaper_quote when landed delta >= tenant threshold (default 2%) and confidence verified or probable; never when blocked or unverified; attaches evidence chain. Unit tests on the gloves case (3,840/yr) and the blocked pallet case (no opportunity).

## Layer 5

### #241 — feat(api): opportunity model, scan job and API (list, detail with evidence chain, dismiss)
- Epic: E11
- Worker: codex
- Waits on: #237 (yours, layer 4), #238 (jabir02's, layer 4), #240 (jabir02's, layer 4), #200 (closed, prerequisite)
- Scope: opportunity (kind, canonical_item_id, supplier_id, baseline_observation_id, alternative ref, confidence, identified_savings nullable when unverified, status open|dismissed|negotiating|won|lost, dedupe_key unique). Job scan_opportunities per tenant nightly and on new normalized observations; re-scan updates rather than duplicates. GET /opportunities, GET /opportunities/{id} with chain. Unverified rows carry no savings number in the API response schema. Tests.
- Unblocks jabir02's #246 and #252 once closed.

## Layer 6

### #243 — feat(api): do-not-cite enforcement inside the evidence builder and retrieval for supplier-facing context
- Epic: E11
- Worker: sonnet high effort
- Waits on: #235 (yours, layer 0), #242 (jabir02's, layer 5), #178 (closed, prerequisite)
- Scope: evidence.build_for_message(negotiation) excludes evidence whose source supplier has do_not_cite, returns exclusions list; firewall marks any claim citing excluded evidence as excluded and the draft must be regenerated without it. Tests: Apex price excluded when flag on, allowed when off.

## Layer 7

### #253 — feat(ai): draft ask generation with evidence retrieval and structured claims
- Epic: E12
- Worker: sonnet high effort
- Waits on: #203 (jabir02's, layer 1), #243 (yours, layer 6), #252 (jabir02's, layer 6)
- Scope: POST /negotiations/{id}/draft: builds context from evidence.build_for_message, calls the model for prose plus a structured claims list where each claim references an evidence id and a number; model output never introduces numbers outside referenced evidence (post-check strips or blocks); stores negotiation_message draft; transition ASK_DRAFTED. Golden tests on cassettes.

## Layer 8

### #254 — feat(api): firewall integration on drafts: block, review routing, edit and recheck endpoints
- Epic: E12
- Worker: sonnet high effort
- Waits on: #253 (yours, layer 7), #242 (jabir02's, layer 5)
- Scope: every draft and every buyer edit runs firewall.check; PUT /negotiations/{id}/draft re-runs it; blocked drafts cannot be submitted (409 with claim details); review_item created and resolved when the claim is removed. Tests reproduce the mock's fabricated-number flow.

## Layer 9

### #256 — feat(integrations): typed send tool (mailto handoff) with idempotency and SENT transition
- Epic: E12
- Worker: sonnet high effort
- Waits on: #255 (yours, layer 3), #221 (closed, prerequisite), #254 (yours, layer 8)
- Scope: tools/send_supplier_message(negotiation_message_id) is the only code path that sends; preconditions: firewall ok, approval decided, state allows; idempotency key negotiation:round; returns a mailto payload and the buyer marks sent. There is no send transport: the Nylas grant is read only and there is no Microsoft app, so mailto is the only path and autonomy level 1 is the ceiling. Tests including retry after a simulated timeout not double-sending.

## Layer 10

### #261 — feat(web): negotiations list and workspace (state stepper, draft with claim highlighting, firewall panel, actions)
- Epic: E16
- Worker: sonnet high effort
- Waits on: #169 (closed, prerequisite), #252 (jabir02's, layer 6), #253 (yours, layer 7), #254 (yours, layer 8), #255 (yours, layer 3), #256 (yours, layer 9), #258 (jabir02's, layer 7), #259 (jabir02's, layer 8)
- Scope: /negotiations and /negotiations/:id mirroring the mock: stepper, draft with green/grey/red claim marks from firewall result, evidence table, policy summary, submit/approve/send/mailto/reassess/close actions by state. Vitest for state-to-actions mapping, Playwright full walk on seed.
- This is the biggest merge point in the whole chain — check that jabir02 has closed #252, #258 and #259 before starting.

## Layer 11

### #266 — feat(api): savings analytics API (four stages, by supplier, by item, by month)
- Epic: E13
- Worker: codex
- Waits on: #264 (jabir02's, layer 9), #265 (jabir02's, layer 10)
- Scope: GET /savings/summary and /savings/events; SQL aggregates per stage in tenant base currency; response schema has four separate fields, no total field. Tests on seed.
- Unblocks jabir02's #269 once closed.

## Layer 13

### #291 — test(e2e): Playwright journey: import CSV, upload quote, resolve pack, compare, opportunity, negotiate, approve, reply, close, realize
- Epic: E19
- Worker: sonnet high effort
- Waits on: #261 (yours, layer 10), #262 (jabir02's, layer 4), #269 (jabir02's, layer 12), #234 (yours, layer 4), #246 (jabir02's, layer 6), #197 (closed, prerequisite), #209 (closed, prerequisite), #286 (closed, prerequisite)
- Scope: one spec walking the whole flow on the seeded staging or local stack with cassette-backed AI, asserting the numbers from the mock (0.488, 3,840, SE agreed then realized). Video and trace on failure. Required check.
- The final issue in the chain. Everything above — both lists — must be closed first; this is the only issue where `apps/api/app/routers/testing.py` gets built and e2e can run for the first time.

You have no issue in layer 12 — that one is jabir02's (#269). Layer 10's #261 and this final #291
are the two places where you're waiting on the most upstream work from both lists at once; plan
those two for whenever the rest of the board looks clear.
