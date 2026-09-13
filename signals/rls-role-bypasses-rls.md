---
kind: signal
category: observation
frequency: 1
sources: ["https://github.com/ledgercross-team/APRON/pull/352", "https://github.com/ledgercross-team/APRON/issues/189"]
domain: [issue-runner]
status: open
---

The Postgres role the API actually connects as, in both local dev and CI (`POSTGRES_USER: apron`, `.env.example`'s `DATABASE_URL`), is the database's own bootstrap superuser — `apron | Superuser, Create role, Create DB, Replication, Bypass RLS`. Postgres superusers unconditionally bypass row-level security, `FORCE ROW LEVEL SECURITY` included. That means every ordinary endpoint test in `apps/api/tests/api/` (not just the seed suite) has only ever "passed" because each test's own tenant is the sole tenant with rows present at query time — RLS itself has never actually been exercised for ordinary application traffic, only for the dedicated `tests/rls/probe.py` NOSUPERUSER role built for RLS-specific proof tests.

This was invisible until #189's seed test (`test_seed.py`) committed a second, real, permanent tenant's rows into the same shared `apron_test` database (by design — `seed_tenant()` really commits) without cleaning up afterward. Once two tenants' rows coexisted in one CI run, `GET /sites` and `GET /suppliers?q=` returned rows across both tenants in a single response — proving the superuser role, not RLS, is what has kept cross-tenant reads from surfacing. The pollution bug itself was fixed in #189 (fixture now deletes everything it committed); this signal is about the underlying role gap, which is unrelated to that fix and still stands.

Doppler's own `dev` config shows a *different*, non-superuser-looking role (`app`/`app`) for `DATABASE_URL` than the repo's own `.env.example`/CI convention (`apron`/`apron`, the bootstrap superuser) — unconfirmed whether that `app` role is actually `NOSUPERUSER NOBYPASSRLS`, or whether production uses the same superuser shortcut. Needs verifying before this can be marked triaged.

## Timeline
2026-09-13 | found while investigating a real CI failure on #189 (Harbor Fresh Foods seed): `test_default_site_created_once_per_tenant` and `test_list_search_by_name_and_contact_email` returned rows from an unrelated seeded tenant. Root-caused to the seed test's own missing cleanup, but the fact rows crossed tenants in an ordinary endpoint response at all only happens because the connecting role bypasses RLS. Fixed the immediate pollution; this deeper gap is unaddressed.
