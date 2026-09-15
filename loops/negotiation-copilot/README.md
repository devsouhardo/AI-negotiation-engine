---
kind: domain
domain: negotiation-copilot
status: active
goal: Ship every Epic E12 (#141 Negotiation Copilot) sub-issue tests-first through make check to an open, merged PR.
cadence: manual
---

# negotiation-copilot: policy, rules and approval engine for AI-proposed negotiation actions

Consumes: open E12 sub-issues (#248, #249, #250, #252, #255, #260, and the rest of the chain), each already scoped with its own tests-first spec and Verify steps, worked in a dedicated worktree per issue.
Produces: one PR per issue (title = issue title, body ends `Closes #n`), or a signal when a run gets blocked.

## Current focus
#248 (negotiation_policy model and settings API) is the epic's first landed piece: one `negotiation_policy` row per tenant holding the limits the LLM must not override (max concession %, min supplier score, spend threshold, payment terms, volume commitments, contract changes, auto-send/approval flags). `allow_contract_changes` is hard-locked to `false` by both a Pydantic validator and a database CHECK constraint per the MVP rule. Everything downstream in the epic reads this table through `get_or_create_policy`/`update_policy`, never as prompt text. Next: #249 (rules/policy.py policy engine), #250 (rules/risk.py), #252 (target validation), #255 (approval routing) — all blocked-by #248, now unblocked.

## Backlog
- [ ] #249 rules/policy.py policy engine (reads negotiation_policy)
- [ ] #250 rules/risk.py risk tiering (reads negotiation_policy)
- [ ] #252 target validation
- [ ] #255 approval routing
- [ ] #260 autonomy_level enforcement (tenant_settings, not this table)

## Evidence & analysis
None yet.

## Metrics
`metrics/`: TBD — sub-issues shipped per run, once the chain has more than one data point.

## Timeline
2026-09-15 | test run: implemented #248 (negotiation_policy model + GET/PUT /policy API) in this worktree — model, migration 0202_negotiation_policy (RLS + CHECK allow_contract_changes=false + apron_app grants), schemas with Decimal-only validation (0-30% concession, 0-100 score, >0 spend, 0-180 payment days, contract-changes-true rejected with 422), service with audit-logged admin PUT, router (any member GET, admin-only PUT). 13/13 tests green (9 named + 4 extra), full `make check` green (ruff, mypy, tsc, eslint, check_rls: 38 tables protected, boundaries lint). PR opened next.
