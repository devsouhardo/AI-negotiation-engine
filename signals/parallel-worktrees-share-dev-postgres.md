---
kind: signal
category: friction
frequency: 1
sources: [run_681be5edf596, "#215", "#217", "#235", "#248"]
domain: [issue-runner, supplier-intelligence, inbound-email, opportunity-evidence, negotiation-copilot]
status: triaged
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
