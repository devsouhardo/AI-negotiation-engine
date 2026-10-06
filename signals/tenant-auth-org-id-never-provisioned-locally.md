---
kind: signal
category: friction
frequency: 2
sources: [issue-234, "PR #423", issue-262, "PR #429"]
domain: [quote-comparison, issue-runner]
status: closed
---

The local dev seed's `tenant.auth_org_id` (Harbor Fresh Foods, slug `harbor-fresh`) was left as the literal placeholder string `"seed-harbor-fresh"` instead of a real Better Auth organization id, so any authenticated browser session against the local stack 403s with `tenant_not_provisioned` before this fix. `docs/runbooks/onboard-tenant.md` already documents this as an expected manual step ("The current code has no public API route that provisions the API `tenant` row after Better Auth creates an organization") but nothing in `make seed` or the dev-local flow performs it, and nobody had needed a real authenticated local browser session until #234 (the first web-screen issue whose worker actually tried to drive the seeded app end to end).

Fixed for now with a direct `UPDATE tenant SET auth_org_id = '<real Better Auth org id>' WHERE slug = 'harbor-fresh'` against the shared local Postgres. That fix is fragile: it only holds as long as the auth service's database isn't reset (Better Auth would mint a new org id on a fresh org creation), and any other worktree/agent sharing this same local Postgres benefits from it too but could just as easily break it again by recreating the org.

Candidate fix: automate this linking step, either in `make seed` (seed both sides then read back the real org id and write it into the tenant row in one script) or in `apps/auth/scripts/seed.ts` calling back into the API, so a fresh `make dev && make seed` always produces a fully authenticated local stack without a manual runbook step.

## Timeline
2026-09-16 | #234's worker (quote comparison screen) escalated: real-browser verification blocked by 403 tenant_not_provisioned. Root-caused to the placeholder auth_org_id, fixed with a one-off UPDATE per the onboard-tenant runbook, reported to and approved by the user first since the runbook warns against reattaching an existing tenant to a new org without an approved decision (this was dev seed data, not a real customer tenant, so approved).
2026-09-16 | Hit again independently while verifying #262 (approvals screen) in a separate isolated worktree/database, confirming this is not a one-off but a real, reproducible gap in `make seed` itself, not specific to any one issue's environment. Same one-off `UPDATE tenant SET auth_org_id = ...` fix applied against that throwaway verification database only (never committed, never touched shared infra). The candidate fix below is now confirmed worth doing rather than a hypothesis — two independent screen-verification runs have hit it the same way.
2026-10-06 | dogfood loop: `make seed TENANT=harbor-fresh` on a fresh stack links the tenant to the real Better Auth org (seed output "5 users, 2 organizations"); the buyer signed in and reached the Overview with no manual UPDATE. Closed.
