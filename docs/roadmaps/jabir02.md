# jabir02 roadmap

19 issues from #202 to #291. See [`README.md`](README.md) for how this split was made and the
full cross-person sync table. Work top to bottom within a layer in any order; move to the next
layer once its blockers close. A blocker marked "Sou-hardo's" means stop and check GitHub — if it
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

### #202 — feat(ai): provider abstraction with structured outputs, retries, cost and agent_run logging
- Epic: E07
- Worker: codex
- Waits on: #187 (closed, prerequisite), #150 (closed, prerequisite)
- Scope: ai/provider.py: complete_structured(prompt_name, version, system, user_blocks, schema: type[BaseModel]) using the google-genai SDK against Vertex AI with a JSON response schema and thinking enabled; model from AI_MODEL; typed exception chain (rate limit and 5xx retried with backoff, 4xx not); every call writes agent_run with tokens and cost from a price table; external text passed as a labelled user block. Recorded-response cassette mechanism for tests. Unit tests with cassettes.

### #229 — feat(api): comparison blocking rules engine
- Epic: E10
- Worker: codex
- Waits on: #227 (closed, prerequisite)
- Scope: rules/compare.can_compare(a, b, site_policy) -> Comparable | Blocked(reasons): unresolved pack, unresolved tax, missing FX, incompatible quantity tier, material incoterm difference (table of incoterm groups), different site when compare-within-site, unexplained ratio >= 10x. Pure, exhaustive unit tests, one test per rule plus combined.

### #251 — feat(api): negotiation state machine with guarded transitions and audit
- Epic: E12
- Worker: sonnet high effort
- Waits on: #186 (closed, prerequisite), #168 (closed, prerequisite)
- Scope: services/negotiation_fsm.transition(negotiation, event, actor) with the plan states INITIATED, TARGET_SET, ASK_DRAFTED, WAITING_APPROVAL, SENT, SUPPLIER_RESPONSE, ACCEPT, COUNTER, REJECT, CLOSED; transition table in code; guards (firewall pass before WAITING_APPROVAL/SENT, approval decided before SENT, COUNTER -> TARGET_SET increments round); every transition writes audit_log. Exhaustive tests including illegal transitions -> 409.

## Layer 1

### #203 — feat(ai): prompt files with versions and a prompt registry test
- Epic: E07
- Worker: codex
- Waits on: #202 (yours, layer 0)
- Scope: ai/prompts/<name>.v<N>.md loaded by name; registry test asserting every prompt used in code exists, has a version and contains the untrusted-data preamble; snapshot test so prompt changes are explicit.

### #230 — feat(api): confidence level assignment (verified, probable, unverified) from normalization assumptions
- Epic: E10
- Worker: codex
- Waits on: #229 (yours, layer 0)
- Scope: rules/confidence.py: verified when every material input has evidence and no assumptions; probable when only listed soft assumptions (e.g., incoterm inferred from supplier history); unverified otherwise. Table-driven unit tests.

## Layer 2

### #231 — feat(api): normalization job updating price_observation.normalized_unit_price and status
- Epic: E10
- Worker: codex
- Waits on: #227 (closed, prerequisite), #230 (yours, layer 1), #199 (closed, prerequisite), #180 (closed, prerequisite)
- Scope: job normalize_observations for pending or affected observations (on pack confirm, fx override, mapping change) storing normalized price, assumptions, confidence, or unresolved reasons; enqueued by the relevant mutations. Tests.
- Unblocks Sou-hardo's #236 once closed.

### #257 — feat(ai): supplier response linking and classification (accept, counter, reject, other) with extracted terms
- Epic: E12
- Worker: sonnet high effort
- Waits on: #219 (Sou-hardo's, layer 1), #251 (yours, layer 0), #203 (yours, layer 1)
- Scope: inbound emails linked to a negotiation by In-Reply-To/References or by supplier + subject token; classifier with structured output (kind, counter_price, currency, terms, confidence) plus deterministic checks (price parses, currency matches); low confidence -> review; transitions SUPPLIER_RESPONSE then ACCEPT|COUNTER|REJECT. Golden set 20 replies. Tests.

## Layer 3

### #233 — feat(api): quote comparison API per RFQ and per canonical item
- Epic: E10
- Worker: sonnet high effort
- Waits on: #229 (yours, layer 0), #230 (yours, layer 1), #231 (yours, layer 2), #183 (closed, prerequisite)
- Scope: GET /compare?rfq_id | canonical_item_id returns baseline (from E11 rules stub: latest invoice observation), each quote with raw fields, normalized fields or blocked reasons, confidence, inputs table, best comparable. Numbers from rules only. Tests on seed reproduce the mock numbers.
- Unblocks Sou-hardo's #234 once closed.

## Layer 4

### #238 — feat(api): price anomaly detector vs history and vs contract price cap
- Epic: E11
- Worker: codex
- Waits on: #236 (Sou-hardo's, layer 3), #184 (closed, prerequisite), #235 (Sou-hardo's, layer 0)
- Scope: rules/detect_anomaly.py: increase over trailing median beyond threshold, and increase beyond contract_constraint price_adjustment cap (opportunity kind contract_breach with clause evidence). Unit tests on the corrugated box case (0.84 -> 0.91 vs 3% cap).

### #240 — feat(api): deterministic savings calculation with volume basis and rounding rules
- Epic: E11
- Worker: sonnet high effort
- Waits on: #236 (Sou-hardo's, layer 3)
- Scope: rules/savings.identified(baseline, alternative, annual_volume) Decimal, volume from trailing 12 months PO/invoice quantities else declared volume; rounding half-even to currency minor unit; hypothesis property tests (monotonic, zero when equal, never negative displayed as saving).
- #238 and #240 both unblock Sou-hardo's #241 once closed.

### #262 — feat(web): approvals screen
- Epic: E16
- Worker: codex
- Waits on: #169 (closed, prerequisite), #255 (Sou-hardo's, layer 3)
- Scope: /approvals list with tier, reason, requester, approve/reject with note, role-aware buttons. Vitest, Playwright approving the seeded medium item.

## Layer 5

### #242 — feat(api): evidence firewall core: claim extraction, source verification, recalculation, block to review
- Epic: E11
- Worker: sonnet high effort
- Waits on: #235 (Sou-hardo's, layer 0), #240 (yours, layer 4), #203 (yours, layer 1), #208 (closed, prerequisite)
- Scope: services/firewall.check(message_text, context) -> FirewallResult(claims[{text, evidence_id|None, recalculated, status ok|excluded|blocked, reason}]). Claims are proposed by the model as structured spans with a referenced evidence id; the firewall re-fetches the evidence row, checks the number appears in the source (tolerant to formatting), recalculates derived numbers with rules, and blocks any claim without evidence. Blocked -> review_item. Unit tests with the fabricated 0.61 case.
- Unblocks Sou-hardo's #243 and #254 once closed.

## Layer 6

### #246 — feat(web): opportunities list and detail with evidence chain
- Epic: E15
- Worker: codex
- Waits on: #169 (closed, prerequisite), #241 (Sou-hardo's, layer 5)
- Scope: /opportunities table with confidence badges, unverified rows show no number, detail panel with chain and actions (start negotiation when verified, open review otherwise). Vitest, Playwright.

### #252 — feat(api): create negotiation from a verified opportunity and set target and walk-away
- Epic: E12
- Worker: codex
- Waits on: #251 (yours, layer 0), #241 (Sou-hardo's, layer 5), #249 (Sou-hardo's, layer 1)
- Scope: POST /opportunities/{id}/negotiate (verified only, else 409), POST /negotiations/{id}/target validating against policy floor (max concession) and baseline; opportunity status negotiating; savings_event created at stage identified->asked later. Tests.
- Unblocks Sou-hardo's #253 and your own #258 once closed.

## Layer 7

### #258 — feat(api): counter reassessment, round increment and recommendation (accept, ask again, escalate)
- Epic: E12
- Worker: codex
- Waits on: #257 (yours, layer 2), #252 (yours, layer 6)
- Scope: rules/reassess(counter, target, walk_away, policy) -> Recommendation; POST /negotiations/{id}/reassess transitions COUNTER -> TARGET_SET with round+1 and proposed target; buyer can accept a counter in writing (stores evidence message id). Tests.

## Layer 8

### #259 — feat(api): close negotiation and record savings_event at agreed stage
- Epic: E12
- Worker: sonnet high effort
- Waits on: #258 (yours, layer 7), #240 (yours, layer 4), #186 (closed, prerequisite)
- Scope: POST /negotiations/{id}/close with outcome won|lost: won requires supplier written confirmation message id or manual agreed price with buyer evidence (per plan decision); creates or updates savings_event (agreed_price, agreed_savings computed by rules, approval ref, evidence refs); opportunity status won|lost. Tests.
- #258 and #259 both feed Sou-hardo's #261 once closed.

## Layer 9

### #264 — feat(api): savings_event stage transitions (identified, asked, agreed, realized) never collapsed
- Epic: E13
- Worker: sonnet high effort
- Waits on: #186 (closed, prerequisite), #240 (yours, layer 4), #259 (yours, layer 8)
- Scope: services/savings.py: identified on opportunity creation (verified/probable only), asked on SENT, agreed on close won, realized only by the matcher; each stage stores its own amount and timestamp; API forbids setting realized manually. Tests: stage order enforced, amounts independent.

## Layer 10

### #265 — feat(api): realization matcher job (later invoice or PO at agreed price marks realized)
- Epic: E13
- Worker: sonnet high effort
- Waits on: #264 (yours, layer 9), #182 (closed, prerequisite), #200 (closed, prerequisite)
- Scope: job on invoice/PO ingestion: for open agreed savings_events matching supplier + canonical item, if new normalized price <= agreed price within tolerance, set realized_price, realized_savings = (baseline - realized) x quantity invoiced, evidence invoice refs; partial realization accumulates. Tests.
- #264 and #265 both unblock Sou-hardo's #266 once closed.

## Layer 12

### #269 — feat(web): savings screen (four-stage bars and events table)
- Epic: E16
- Worker: codex
- Waits on: #169 (closed, prerequisite), #266 (Sou-hardo's, layer 11)
- Scope: /savings mirroring the mock; never renders a combined total. Vitest asserting no total, Playwright.
- Closing this, together with Sou-hardo's #234 and #246, is one of the last unlocks for the final e2e issue #291 (Sou-hardo's).

You have no issue in layer 11 or 13 — those two are Sou-hardo's (#266 and the final #291). Once
#269 is closed your side of this chain is done; check the [`README.md`](README.md) sync table if
you're free early and want to help unblock anything on Sou-hardo's list.
