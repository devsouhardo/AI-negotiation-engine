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
#248 (negotiation_policy model and settings API) is the epic's first landed piece, merged as PR #400: one `negotiation_policy` row per tenant holding the limits the LLM must not override (max concession %, min supplier score, spend threshold, payment terms, volume commitments, contract changes, auto-send/approval flags). `allow_contract_changes` is hard-locked to `false` by both a Pydantic validator and a database CHECK constraint per the MVP rule. Everything downstream in the epic reads this table through `get_or_create_policy`/`update_policy`, never as prompt text. Next: #249 (rules/policy.py policy engine), #250 (rules/risk.py), #255 (approval routing) — all now unblocked.

## Backlog
- [ ] #249 feat(api): policy engine evaluate(proposed_action) (layer 1, blocked on #248 done + #215)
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
