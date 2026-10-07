---
kind: signal
category: friction
frequency: 4
sources: [run_681be5edf596, run_c8f2a442f079, "#215", "#217", "#235", "#248", "#231", "#594"]
domain: [issue-runner, supplier-intelligence, inbound-email, opportunity-evidence, negotiation-copilot]
status: closed
---

Multiple Orca workers in separate git worktrees on one machine all point at the
same physical local Postgres (`infra-postgres-1`, via the one running
`infra/docker-compose.yml` stack) and the same two pgbouncer database aliases
(`apron`, `apron_test`). Doppler's `dev` config's `DATABASE_URL`/`DATABASE_URL_MIGRATE`/
`DATABASE_URL_TEST`/`DATABASE_URL_TEST_POOLED`/`DATABASE_URL_TEST_MIGRATE` are
identical across every worktree, so any two workers running the same issue's
own literal Verify step (`alembic upgrade head`, then `pytest`) concurrently
stomp each other's `alembic_version` — a worker adding a new migration on a
worktree that hasn't rebased yet gets "can't locate revision" once a sibling's
migration has been applied to the shared database first. Two layers exist:
`pytest`'s `conftest.py` fixture *does* read `DATABASE_URL_TEST` and swap it in
for the session, but a bare `alembic upgrade head` CLI invocation (exactly what
every issue's own Verify block says to run) reads `DATABASE_URL_MIGRATE`
(falling back to plain `DATABASE_URL`) — neither of which conftest touches —
so a `DATABASE_URL_TEST` override alone is not enough; both layers need
overriding together, pointed at the same per-worktree database.

This run's fix (not yet made durable / repo-committed): create one extra
Postgres database per active worker (`apron_test_<issue>`) on the same shared
instance, add a matching alias to `infra/pgbouncer/pgbouncer.ini` (edited on
whichever worktree the shared containers actually started from — worth
checking `docker inspect <container> --format '{{.Mounts}}'` before assuming
which working copy is live), restart the `pgbouncer` container to reread it,
then override all five `DATABASE_URL*` variables (not just the `_TEST*` ones)
via `doppler run -- env VAR=... <command>` for every DB-touching command,
CLI alembic included. `check_rls.py` also reads plain `DATABASE_URL` directly
via `os.environ`, expects the un-prefixed `postgresql://` scheme (not
SQLAlchemy's `postgresql+asyncpg://`), and its own script path is
`scripts/check_rls.py` at the repo root, not `apps/api/scripts/check_rls.py`.
`pytest`'s `db` fixture also downgrades the schema back to `base` at session
teardown, so a manual `check_rls.py` run must happen between an `alembic
upgrade head` and any `pytest` invocation, not after one.

Separately (same run): `services/*.py` defining a Core `Table()` bound to
`Base.metadata` (rather than a proper module under `app/models/`, imported via
`app/models/__init__.py`) is invisible to `tests/api/test_migrations.py::
test_no_pending_autogenerate_diff`, which only imports through `app.models` —
the table's migration applies fine but the diff test falsely reports "detected
removed table". Any future table with no request-facing CRUD surface (history/
audit-only tables are the recurring case) still needs to live under
`app/models/` for this reason, with explicit FK/index `name=` kwargs matching
whatever the migration hand-picks, or autogenerate treats a same-object
different-generated-name FK/index as a spurious remove+add pair.

Durable fix not yet decided: either give every worktree its own compose
project (`docker compose -p apron-<worktree>`) so each gets fully separate
containers instead of sharing one, or lean on the `crabbox` skill (isolated
Daytona box per worker, its own Postgres/MinIO) whenever more than one loop
needs the local stack at once, which `loops/ARCHITECTURE.md`'s own rule already
says to do and this run did not.

## Timeline
2026-09-15 | 4-way parallel layer-0 dispatch (#215/#217/#235/#248, run run_681be5edf596): #215's worker hit "can't locate revision" against the shared apron_test database from #217's already-merged migration; per-worktree apron_test_<issue> databases plus full DATABASE_URL* override fixed the pytest path but a subsequent bare `alembic upgrade head` from the coordinator (following the issue's own literal Verify command) still hit the shared `apron` dev database via DATABASE_URL_MIGRATE, stamping it with #235's migration — required overriding all five DATABASE_URL* variables together, not just the three TEST ones, plus a pgbouncer.ini alias per worktree and a container restart.
2026-09-15 | #231 (run run_c8f2a442f079, single-worktree dispatch, not even parallel): worker's own `alembic upgrade head` failed with `UndefinedTableError: relation "price_observation" does not exist` mid-chain (upgrading 0183->0186), while `alembic current` on the same shared `apron` dev DB claimed revision 0183 already applied — i.e. this machine's one shared Postgres had accumulated corruption from an earlier session/worktree (a table dropped without `alembic_version` being reset) even with no other worker running concurrently at the time. Diagnosed by creating one throwaway isolated database (`CREATE DATABASE apron_verify_231`, dropped immediately after) and running the full migration chain against it instead of the shared one — confirmed clean through the new `0231_normalization` revision, proving the worker's migration itself was sound and the failure was pre-existing environment state, not new corruption. This throwaway-DB check is a faster verification path than the full per-worktree pgbouncer-alias fix above when the goal is only "does this one migration apply cleanly," not "let this worktree run its full Verify block including a bare CLI `alembic upgrade head` against its own isolated environment" — the durable fix (separate compose project or crabbox per worktree) still hasn't been made, so this class of false alarm will keep recurring until it is.
2026-10-06 | dogfood loop: `make dev` from a fresh worktree recreated `infra-postgres-1` and `infra-pgbouncer-1` (compose project is always `infra`) and migrated the shared dev database from 0267 to 0576. No harm this time (nothing else was running), but the durable fix is still undecided: filed #594 (needs-decision).
2026-10-07 | sou-hardo-fleet loop, 8 parallel T3 threads: probe-role teardown collisions across databases (roles are cluster-wide) and "can't locate revision 0610" in the security retry suite (it migrated the dev `apron` database). Test-side fixed: per-checkout `apron_test_<checkout>` database and probe roles in `tests/conftest.py`, security suite routed there too, pgbouncer `*` passthrough. Dev stack sharing (#594) stays open; parallel `/verify` goes to crabbox.
2026-10-07 | resolved: #594 took the per-checkout compose project. `scripts/dev-local.sh` gives each linked worktree project `apron-<worktree>` and infra ports 20000+10n from a slot kept in its git dir, and moves `DATABASE_URL*`, `AUTH_DATABASE_URL` and `STORAGE_ENDPOINT` to those ports through `scripts/dev-local.sh run`, which `make migrate`, `migration` and `seed` use (tests already isolate per checkout, #690, so `make test` and `make check` need no worktree stack); the main checkout keeps `infra` and the default ports. Verified with two worktrees on heads 0597 and 0576 migrating and testing at the same time, the shared `infra` containers untouched.
