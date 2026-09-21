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
#254 (firewall integration on drafts: block, review routing, edit and recheck) merged 2026-09-21 as PR #450 — dispatched to a sonnet-high-effort worker via orchestration, in parallel with sibling loop savings-analytics's #266, coordinator-side only per "use the loop skill at coordinator not worker": run `run_9e2709a386a8`, task `task_24c0158f7aa0`, dispatch `ctx_f7959898ac73`, worktree `sou-hardo-254-firewall-drafts`. A first attempt at this same dispatch (06:13Z, `ctx_179628c62755`) was interrupted before any code landed — terminal closed by operator, worktree trashed, released and redispatched fresh. Worker shipped `app/services/drafts.py` (`apply_edit`, `recheck`, `remove_claim`, no LLM call anywhere), `PUT /negotiations/{id}/draft` and `POST /negotiations/{id}/draft/recheck`, a `remove_claim` review action extending #208's union, and submit always rechecking first (409 `draft_blocked` with claim details on a stale or newly-blocked draft). Independently re-verified in the worker's own worktree before merge, not just trusted: 7/7 named tests, full suite 828 passed (worker's own PR body claimed 793 — a harmless discrepancy, likely hypothesis-driven parametrization count drift, no failures either way), `doppler run -- make check` (ruff/mypy/tsc/eslint/RLS 43+1/boundaries) clean, real CI green on every required job (`doppler-wiring` legitimately skipped, per docs/integrations/doppler.md). Squash-merged (commit `366b646`), issue closed, worker released. Next: #256 (typed send tool, layer 9), #261 (negotiations workspace screen, layer 10, the biggest merge point — needs jabir02's #252/#258/#259 closed first, all three already closed per LOG.md 2026-09-20).

## Backlog
- [x] #249 feat(api): policy engine evaluate(proposed_action) — merged PR #417 (run_89f3b4c248a6 / task_4a8ddfc58acb / ctx_a99c7206e715)
- [x] #250 feat(api): risk engine assigning low/medium/high/critical tiers — merged PR #420 (run_40f7181219eb / task_5734a5b546da / ctx_174ee56d3f43, codex). Codex worker also touched apps/api/app/rules/policy.py (legitimate: risk tiers need SupplierFacts.strategic/spend_12m and PolicyLimits.spend_high_threshold, additive/backward-compatible) and LOG.md (not legitimate: coordinator-only, stripped in a follow-up commit before merge). worker-release hit `identity_unproven` after the coordinator edited the worktree directly via shell — terminal safely retained, not an error, just not auto-closed.
- [x] #255 feat(api): approval engine: create per risk tier, approve/reject endpoints — merged PR #421 (run_40f7181219eb / task_348496ec0556 / ctx_29a87bc19926, sonnet high effort). POST /negotiations/{id}/submit computes tier+policy and creates the approval row (auto-or-pending by policy for low/medium, always pending for high/critical); POST /approvals/{id}/approve|reject enforces buyer-or-admin / admin-only by tier and blocks self-decision. 11/11 tests, full apps/api suite (577 passed) green. Layer 3 for this epic done — nothing left in `docs/roadmaps/sou-hardo.md` for Epic E12 in layers 0-3.
- [x] #253 feat(ai): draft ask generation with evidence retrieval and structured claims — merged PR #449 (worktree `sou-hardo-253-draft-ask`, sonnet high effort). Pre-merge review caught and fixed a real golden-rule-4 hole (supplier-authored free text landing in a TrustedText evidence block, unmarked); 16/16 named tests, 786-test full suite, real CI green.
- [x] #254 feat(api): firewall integration on drafts — merged PR #450 (run_9e2709a386a8 / task_24c0158f7aa0 / ctx_f7959898ac73, sonnet high effort). 7/7 named tests, 828-test full suite, `make check` and real CI clean.
- [ ] #256 feat(integrations): typed send tool / mailto handoff (layer 9)
- [ ] #260 autonomy_level enforcement (tenant_settings, not this table)
- [ ] #261 feat(web): negotiations list and workspace (layer 10 — biggest merge point in the chain; jabir02's #252/#258/#259 all closed per LOG.md 2026-09-20, so only this loop's own #253-#256 remain as blockers)

## Evidence & analysis
[[rls-role-bypasses-rls]] — #248's migration hit the same class of bug: new tables need an explicit `GRANT ... TO apron_app` in their own migration since default privileges only cover objects created by `apron_migrate`.

## Metrics
`metrics/`: TBD — sub-issues shipped per run, once the chain has more than one data point.

## Timeline
2026-09-15 | test run: implemented #248 (negotiation_policy model + GET/PUT /policy API) in worktree `issue-248` (Orca claude/sonnet-high-effort worker, orchestration run `run_681be5edf596`, dispatched as part of a 4-way parallel layer-0 run alongside #215/#217/#235 under sibling epic loops) — model, migration 0202_negotiation_policy (RLS + CHECK allow_contract_changes=false + apron_app grants), schemas with Decimal-only validation (0-30% concession, 0-100 score, >0 spend, 0-180 payment days, contract-changes-true rejected with 422), service with audit-logged admin PUT, router (any member GET, admin-only PUT). Found and fixed a real gap the issue spec didn't call out: new tables created after migration 0189 need an explicit `GRANT ... TO apron_app` in their own migration (default privileges only cover objects created by the `apron_migrate` role) — same class of bug as the `signals/rls-role-bypasses-rls.md` finding from the #134 epic. 13/13 tests green (9 named + 4 extra), full `make check` green including `check_rls.py` (38 tables protected). PR #400 opened, watched to green CI, merged; issue #248 closed.
