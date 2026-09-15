---
kind: domain
domain: negotiation-copilot
status: active
goal: Ship every issue under Epic #141 (Negotiation Copilot) from docs/roadmaps/sou-hardo.md and plan/issues.yaml, one PR per issue.
cadence: manual
---

# negotiation-copilot: Epic #141 issue runner

Consumes: open GitHub issues under Epic #141 that are unblocked per `docs/roadmaps/sou-hardo.md` layer ordering, each worked in its own worktree.
Produces: one merged PR per issue, title equal to the issue title, body ending `Closes #n`.

## Current focus
#248 (negotiation_policy model and settings API) merged as PR #400: one `negotiation_policy` row per tenant holding the limits the LLM must not override. `allow_contract_changes` is hard-locked to `false` by both a Pydantic validator and a database CHECK constraint per the MVP rule. #249 (rules/policy.py policy engine) dispatched 2026-09-15 to a sonnet-high-effort worker via orchestration — coordinator-side only, per "use the loop skill at coordinator not worker": run `run_89f3b4c248a6`, task `task_4a8ddfc58acb`, dispatch `ctx_a99c7206e715`. Worker shipped a pure `evaluate(action, policy, supplier, context) -> PolicyResult` over `ProposedAsk|ProposedSend|ProposedAccept` using `Decimal` throughout, no DB/model imports (enforced by `boundaries.py`), 8 coded violation types, 8 named tests all passing, `doppler run -- make check` and `doppler run -- make test-api` (547 passed) clean. PR #417 opened, CI verified all-green by the coordinator, squash-merged 2026-09-15T20:29:38Z, issue #249 auto-closed. Next: #250 (rules/risk.py, layer 2, now unblocked), #255 (approval routing, layer 3).

## Backlog
- [x] #249 feat(api): policy engine evaluate(proposed_action) — merged PR #417 (run_89f3b4c248a6 / task_4a8ddfc58acb / ctx_a99c7206e715)
- [x] #250 feat(api): risk engine assigning low/medium/high/critical tiers — merged PR #420 (run_40f7181219eb / task_5734a5b546da / ctx_174ee56d3f43, codex). Codex worker also touched apps/api/app/rules/policy.py (legitimate: risk tiers need SupplierFacts.strategic/spend_12m and PolicyLimits.spend_high_threshold, additive/backward-compatible) and LOG.md (not legitimate: coordinator-only, stripped in a follow-up commit before merge). worker-release hit `identity_unproven` after the coordinator edited the worktree directly via shell — terminal safely retained, not an error, just not auto-closed.
- [x] #255 feat(api): approval engine: create per risk tier, approve/reject endpoints — merged PR #421 (run_40f7181219eb / task_348496ec0556 / ctx_29a87bc19926, sonnet high effort). POST /negotiations/{id}/submit computes tier+policy and creates the approval row (auto-or-pending by policy for low/medium, always pending for high/critical); POST /approvals/{id}/approve|reject enforces buyer-or-admin / admin-only by tier and blocks self-decision. 11/11 tests, full apps/api suite (577 passed) green. Layer 3 for this epic done — nothing left in `docs/roadmaps/sou-hardo.md` for Epic E12 in layers 0-3.
- [ ] #250 feat(api): risk engine (layer 2, blocked on #249)
- [ ] #255 feat(api): approval engine (layer 3, blocked on #250 + jabir02's #251)
- [ ] #253 feat(ai): draft ask generation (layer 7)
- [ ] #254 feat(api): firewall integration on drafts (layer 8)
- [ ] #256 feat(integrations): typed send tool / mailto handoff (layer 9)
- [ ] #260 autonomy_level enforcement (tenant_settings, not this table)
- [ ] #261 feat(web): negotiations list and workspace (layer 10 — biggest merge point in the chain, needs jabir02's #252/#258/#259 closed first)

## Evidence & analysis
[[rls-role-bypasses-rls]] — #248's migration hit the same class of bug: new tables need an explicit `GRANT ... TO apron_app` in their own migration since default privileges only cover objects created by `apron_migrate`.

## Metrics
`metrics/`: TBD — sub-issues shipped per run, once the chain has more than one data point.

## Timeline
2026-09-15 | test run: implemented #248 (negotiation_policy model + GET/PUT /policy API) in worktree `issue-248` (Orca claude/sonnet-high-effort worker, orchestration run `run_681be5edf596`, dispatched as part of a 4-way parallel layer-0 run alongside #215/#217/#235 under sibling epic loops) — model, migration 0202_negotiation_policy (RLS + CHECK allow_contract_changes=false + apron_app grants), schemas with Decimal-only validation (0-30% concession, 0-100 score, >0 spend, 0-180 payment days, contract-changes-true rejected with 422), service with audit-logged admin PUT, router (any member GET, admin-only PUT). Found and fixed a real gap the issue spec didn't call out: new tables created after migration 0189 need an explicit `GRANT ... TO apron_app` in their own migration (default privileges only cover objects created by the `apron_migrate` role) — same class of bug as the `signals/rls-role-bypasses-rls.md` finding from the #134 epic. 13/13 tests green (9 named + 4 extra), full `make check` green including `check_rls.py` (38 tables protected). PR #400 opened, watched to green CI, merged; issue #248 closed.
