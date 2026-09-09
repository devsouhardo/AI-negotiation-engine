---
kind: domain
domain: issue-rescope
status: active
goal: Keep plan/issues honest when an issue's premise breaks (cost, feasibility, human-only steps, a stack decision that changed), so issue-runner only ever picks up specs that can actually be finished.
cadence: manual
---

# issue-rescope: fixes the spec before anyone builds the wrong thing

Consumes: a user question or a stalled run that shows an issue's premise is wrong ("won't two GCP projects be costly", "we need five Gmail accounts", "web is on Dokploy now, not Vercel").
Produces: the answer written into the spec (`plan/issues.yaml` scope, `plan/issues/<id>.md`) and into every sibling issue and doc that shares the premise, a follow-up issue for any human-only remainder, a GitHub sync via `plan/build_issues.py`, then the rescoped issue handed to issue-runner (or done in the same run when small).
Rule: change the spec source, never the GitHub body by hand. Cheapest true shape wins: one project over two, one test user over five, a route over a marketing site.

## Current focus
#174 rescoped and shipped; #147 holds the human console steps. Next candidates: any issue whose Verify needs a service that does not exist yet.

## Backlog
- [ ] #147 ops: Gmail console steps (human): project, consent screen, one client, one test user, submit, screenshots, status log row
- [ ] #136 is now the Dokploy web service (rewritten this run); ready once #155 web scaffold lands build args

## Evidence & analysis
docs/integrations/gmail.md (console checklist, cost and test-user answers)

## Metrics
`metrics/`: TBD. Candidate: issues rescoped per run, sibling issues touched per rescope.

## Timeline
2026-09-09 | test run: #174 (Gmail OAuth verification). Premise fixes: GCP projects, Gmail API, consent screen and OAuth clients are free, but verification and CASA are per project, so one project (the Vertex one) and one client with both redirect URIs replace apron-prod/apron-staging; one test user replaces three to five (plus addresses are the same Google account, so they cannot be test users; e2e uses recorded responses). Built what the spec needed in-repo: /privacy route rendering docs/legal/privacy-policy.md with a Vitest test, infra/web.Dockerfile (22 MB nginx image) and infra/dokploy/web.compose.yml for apron.tuiber.com. Ripple: web hosting moved from Vercel to Dokploy in ENGINEERING.md, doppler.md, subprocessors, architecture, issues 025, 131, 135, 136 (rewritten), 137, 139, 140, 142, E18. New issue 147 for the console steps. Synced with build_issues.py.
