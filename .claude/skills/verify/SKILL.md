---
name: verify
description: Prove a just-built APRON change works in the real app before opening the PR. Use after implementing any issue with a screen, an endpoint a screen uses, or a pipeline stage; also on request ("verify this", "/verify").
---

# /verify

Verification is done by a fresh verifier sub-agent that drives the real app, not by the implementer re-reading the diff. The implementer fixes until the verifier is satisfied, then runs the regression sweep and opens the PR with the proof.

## Preconditions

- The issue's Tests first cases pass locally and `make check` is green.
- `make dev` is running (or the change targets staging, then use the staging URL). `make seed` has been run so the Harbor Fresh Foods dataset exists.
- Browser driving uses the `playwright-cli` skill. Sign in with the local Clerk dev instance test users (`buyer@harborfresh.test`, `admin@harborfresh.test`; passwords in Doppler `dev` config as `TEST_BUYER_PASSWORD`, `TEST_ADMIN_PASSWORD`).

## Steps

1. Write a short verification brief from the issue: the route or endpoint, the seeded record to use, the exact observable outcome (a number, a badge, a state, a row), and the negative case (what must not appear, for example a savings figure on an unverified row).
2. Spawn a verifier sub-agent (general-purpose) with the brief, the app URL, the test user, and these rules: drive only through the UI or documented endpoints; do not read the implementation; capture a screenshot at every assertion into `verification/<issue-number>/`; capture the browser console and fail on any error or any 4xx or 5xx network response; report pass or fail per assertion with the screenshot path.
3. On any failure, fix, re-run the issue's tests, and re-spawn the verifier with the same brief. Repeat until every assertion passes.
4. Regression sweep: `make test`, then the Playwright specs for every screen the change touches (`cd apps/web && pnpm exec playwright test e2e/<screen>.spec.ts`), then `make e2e` if the journey spec exists.
5. Open the PR with the `file-pr` skill: title equals the issue title; body has the problem, the fix, the pasted Verify output from the issue, the verifier's assertion table with screenshot links (upload with the `file-upload` skill), and `Closes #n`. Real PR, rebased on `main`, no attribution lines, no model names.

## What counts as proof

- The seeded numbers from the product mock appear where the issue says (for example 0.480, 0.488, 3,840).
- Blocked and unverified states render as such, with no number.
- Role differences hold: a buyer cannot see admin controls; a 403 renders as a problem-details page.
- Zero console errors and zero non-2xx responses during the walk, except the deliberate ones the issue names.

## When the app cannot be driven yet

Before `apps/web` exists, verify API issues with `httpx` calls in the verifier brief instead of a browser: the verifier hits the endpoints with the test JWT helper and reports status codes and bodies. The same rules apply: capture the raw responses into `verification/<issue-number>/`, fail on any 5xx.
