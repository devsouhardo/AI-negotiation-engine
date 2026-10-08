# Database Runbook (self-hosted Postgres on Dokploy)

Database operations for the self-hosted stack: service layout, roles, bootstrap, the migration
path, pooling, password rotation, and backups. Postgres is a Dokploy database service; pgbouncer
lives in `infra/dokploy/web.compose.yml`; `infra/postgres/init-prod.sh` holds the bootstrap SQL. Supersedes any managed-Postgres draft written against a different
provider.

Context: issue #282 (this runbook, roles, pooling), #281 (api/worker Dockerfile and compose stack,
still open at the time this was written), #285 (deploy pipeline that triggers migrations), #280
(backups and the restore drill, `restore.md`).

## 1. Service layout

| Service | Image | Network | Ports | Volume |
|---|---|---|---|---|
| Postgres: Dokploy database service `apron-postgres-f6ghfl` (project APRON, environment production), reached as `POSTGRES_HOST` | `pgvector/pgvector:pg18` (set in the service's Docker image field; the stock `postgres:18` lacks `vector`) | `dokploy-network` | none published | Dokploy-managed volume |
| `pgbouncer` (in `web.compose.yml`) | `edoburu/pgbouncer:latest` | `dokploy-network` | none published, no Traefik labels | none (ini rendered from `POSTGRES_HOST` at start) |

Database `apron`, schema `public` for the API and worker, schema `auth` for Better Auth. One
database, one region (US, Ashburn). A future EU deployment is a separate stack with its own
`postgres`/`pgbouncer` pair, not a second database in this one (plan section 15).

Who connects where:

| Consumer | Endpoint | Role |
|---|---|---|
| API, worker | `apron-pgbouncer:6432` (`DATABASE_URL_POOLED`) | `apron_app` |
| Alembic (`apron-migrate` one-shot service in `infra/dokploy/compose.yml`) | `postgres:5432` (`DATABASE_URL_MIGRATE`) | `apron_migrate` |
| API, worker, direct (non-pooled) | `postgres:5432` (`DATABASE_URL`) | `apron_app` |
| Better Auth (`apron-auth` service) | `postgres:5432` directly, **never** pgbouncer | `apron` |
| Humans | `docker compose exec postgres psql`, over SSH to the Dokploy host | `apron` (break-glass only) |

The auth service bypasses pgbouncer because `apps/auth/src/auth.ts` sets `options: "-c
search_path=auth"`, a Postgres **startup parameter**. Under transaction pooling a server connection
is shared across clients between transactions, so a startup parameter set by one client does not
reliably survive for another, and pgbouncer's `ignore_startup_parameters` would silently drop it
rather than error, leaving the auth service pointed at `public` instead of `auth`. This looks like
an oversight; it is not. `AUTH_DATABASE_URL` must keep pointing at `postgres:5432`.

Alembic bypasses pgbouncer for the same class of reason: `app/migrations/env.py` builds its own
`NullPool` engine directly against `DATABASE_URL`. DDL, `ALTER DEFAULT PRIVILEGES`, and the Alembic
version-table lock all want a real session, not a pooled one that can be swapped mid-transaction.

## 2. Roles

Two roles, because they have different trust levels and different lifecycles:

- **`apron_migrate`**: owns the database and the `public` schema after bootstrap, runs DDL and
  Alembic migrations. `NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION`.
- **`apron_app`**: the runtime role for the API and worker. No ownership. `USAGE` on `public` plus
  CRUD via `ALTER DEFAULT PRIVILEGES` and the one-time `GRANT ... ON ALL TABLES/SEQUENCES`.
  `NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION`.
  `apron_app` also has `USAGE` on schema `auth` and `SELECT` on `auth.member` only (read-only, for the
  per-request membership check, #660), granted by the auth service's migrate step as the schema owner;
  Alembic's `0660` grants it only where it can (local/CI), and skips as `apron_migrate`.

Both a superuser and a table's owner bypass row level security regardless of any policy on that
table (this is PostgreSQL's own rule, not APRON's). That is why the runtime role must be neither. It
must satisfy all four conditions checked in section 11's Verify block:

1. `rolsuper = f`.
2. `rolbypassrls = f`.
3. Owns no table in `public` (ownership sits with `apron_migrate`).
4. Is not a member of `apron_migrate`, so it cannot inherit the owner's exemption.

Without all four, golden rule 7 (tenant RLS enforced in the database, not just in application code)
is decorative in a deployed environment, because every query would still run with an implicit
bypass.

The auth service continues to connect as the superuser `apron` for now. A dedicated `apron_auth`
role owning nothing in `public` is correct but is separate scope: open it as a sub-issue of #147,
do not fold it into this database's bootstrap.

## 3. Bootstrap

Run once per environment, **as the superuser `apron`**, in a maintenance window, **after taking a
dump** (the ownership loop below moves ownership of every table and sequence currently in `public`;
the `auth` schema is untouched and stays owned by `apron`):

```sql
-- connected to database apron, as apron

-- psql does not interpolate :'migrate_pw' / :'app_pw' inside a DO $$ ... $$ block, so the
-- CREATE ROLE statements stay top-level, guarded with WHERE NOT EXISTS + \gexec.
SELECT format('CREATE ROLE apron_migrate LOGIN PASSWORD %L', :'migrate_pw')
    WHERE NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_migrate')\gexec
SELECT format('CREATE ROLE apron_app LOGIN PASSWORD %L', :'app_pw')
    WHERE NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app')\gexec

ALTER ROLE apron_migrate NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION;
ALTER ROLE apron_app     NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION;

REVOKE apron_migrate FROM apron_app;

-- REASSIGN OWNED BY apron cannot be used: apron is the initdb bootstrap superuser (OID 10), and
-- its system-pinned objects in pg_shdepend make REASSIGN OWNED fail unconditionally. Reassign only
-- the actual application tables/sequences in public instead; auth stays owned by apron.
ALTER DATABASE apron OWNER TO apron_migrate;
ALTER SCHEMA public OWNER TO apron_migrate;
DO $do$
DECLARE r record;
BEGIN
    FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public'
    LOOP
        EXECUTE format('ALTER TABLE public.%I OWNER TO apron_migrate', r.tablename);
    END LOOP;
    FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname = 'public'
    LOOP
        EXECUTE format('ALTER SEQUENCE public.%I OWNER TO apron_migrate', r.sequencename);
    END LOOP;
END
$do$;

REVOKE CONNECT ON DATABASE apron FROM PUBLIC;
GRANT  CONNECT ON DATABASE apron TO apron_migrate, apron_app;

GRANT  USAGE  ON SCHEMA public TO apron_app;
REVOKE CREATE ON SCHEMA public FROM apron_app, PUBLIC;

CREATE EXTENSION IF NOT EXISTS vector;

-- Read-only grant for the API to verify membership in auth.member (#660).
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app')
       AND to_regclass('auth.member') IS NOT NULL THEN
        GRANT USAGE ON SCHEMA auth TO apron_app;
        GRANT SELECT ON auth.member TO apron_app;
    END IF;
END
$$;
```

**A Dokploy database service never runs `init-prod.sh`** (only the local compose stack mounts it),
so apply it by hand once per environment, over SSH on the Dokploy host, with the passwords from
Doppler in the environment and never on the command line:

```sh
docker exec -i -e POSTGRES_MIGRATE_PASSWORD -e POSTGRES_APP_PASSWORD \
  "$(docker ps -q -f name=apron-postgres | head -1)" bash /dev/stdin < infra/postgres/init-prod.sh
```

(`POSTGRES_USER` and `POSTGRES_DB` are already set in the container.) Check which case you are in with:

```sh
psql "$DATABASE_URL_ADMIN" -c "select rolname from pg_roles where rolname in ('apron_app','apron_migrate')"
```

If both rows are already present, bootstrap has run (either via `init-prod.sh` on a fresh volume, or
by hand) and re-running the block above is a safe no-op: the role and ownership statements are all
guarded or idempotent once ownership has moved.

### Production pre-deploy grant for #660 (R1)

In production, `deploy.yml` deploys the API compose before the web/auth compose. Alembic runs as
`apron_migrate`, which does not own `auth` and cannot grant permissions on it. Run once as `apron`
on the Dokploy host before deploying the API release that contains #660:

```sh
docker exec -i "$(docker ps -q -f name=apron-postgres | head -1)" psql -U apron -d apron -c "GRANT USAGE ON SCHEMA auth TO apron_app; GRANT SELECT ON auth.member TO apron_app;"
```

### Production token TTL for #660

The per-request `auth.member` check (#660) ends a removed or demoted member's access on the next
request, but a cached token still carries its old `org_role` until it expires. Shorten the auth
service's token lifetime so a stale token's window is small: set `AUTH_JWT_TTL=120` (seconds) in the
Doppler `prd` config (the only source of configuration; it is read by `apps/auth/src/env.ts` and
defaults to 900 when unset). This is an ops change in Doppler, not in the repo; it is not applied by
any migration or deploy step here.

## 4. Migration path

Migrations run **inside the Dokploy stack**, as a one-off `apron-migrate` service in the api/worker
compose file, gated by `depends_on: condition: service_completed_successfully`:

```yaml
  apron-migrate:
    image: ghcr.io/${GHCR_OWNER:-ledgercross-team}/apron-api:${IMAGE_TAG}
    command: ["uv", "run", "alembic", "upgrade", "head"]
    restart: "no"
    environment:
      ENV: ${ENV}
      DATABASE_URL_MIGRATE: ${DATABASE_URL_MIGRATE}   # apron_migrate @ postgres:5432, direct
    depends_on:
      postgres:
        condition: service_healthy
    networks: [default]

  apron-api:
    depends_on:
      apron-migrate:
        condition: service_completed_successfully
      apron-pgbouncer:
        condition: service_healthy
  apron-worker:
    depends_on:
      apron-migrate:
        condition: service_completed_successfully
```

**This service does not exist in this repository yet.** It lands with #281 (the api/worker
Dockerfile and compose stack), not with #282. This runbook documents the shape #281 must implement;
until then there is no automated migration path and `alembic upgrade head` must be run by hand
(break-glass, below) after any schema change is deployed.

Why in-stack rather than an SSH tunnel from the CI runner: it avoids putting a VPS SSH private key
in Doppler (a strictly larger blast radius than the Dokploy project token the deploy pipeline
already carries), avoids a second path to production that only works from CI, and means a human
redeploying from the Dokploy UI also migrates, keeping schema and image in lockstep. A failed
migration means `migrate` exits non-zero, `api`/`worker` never start, and the stack never reports
healthy. New code never runs against an un-migrated schema.

**Additive-first, drop-later.** Because a human redeploy or a rollback can re-run an older image's
`alembic upgrade head` against a newer schema, every migration that removes or renames a column or
table must ship in two steps across separate deploys: add the new shape and stop writing the old one
first, drop the old shape only after the previous image is no longer in rotation. This is what makes
rollback (`IMAGE_TAG` back to the previous tag, redeploy) safe.

**Break-glass (documented, never automated):** a human with a change ticket may run
`ssh <vps> docker compose -p apron-<env> exec -T postgres psql -U apron apron` for an
`alembic downgrade`, an emergency index, or an incident query. This never belongs in a workflow
file.

## 5. Pooling

`pgbouncer` sits in front of `postgres`, `pool_mode = transaction`, config at
`infra/pgbouncer/pgbouncer-prod.ini`. `apps/api/app/db/engine.py` is unchanged by this: `NullPool`
stays for `ENV=staging`/`production` because the pooler, not SQLAlchemy, owns connection pooling
there (see the module's own docstring). `postgres:18`'s default `max_connections = 100` cannot
absorb a SQLAlchemy pool per API/worker replica; pgbouncer turns that into one bounded
`default_pool_size` regardless of how many app containers exist.

Transaction pooling means a server connection can be handed to a different client between
transactions. The application code already assumes this (`with_tenant()` uses `SET LOCAL` inside a
transaction, never bare `SET`), and `tests/rls` is the enforcement: it runs its isolation proof
through pgbouncer with one client slot specifically so a `SET LOCAL` leak across a reused backend
would show up. Rules for anything running against the pooled DSN (`DATABASE_URL_POOLED`):

- `SET LOCAL` only, never bare `SET`.
- No session-scoped advisory locks.
- No `LISTEN`/`NOTIFY`.
- No server-side cursors held across a transaction boundary.

Two things intentionally bypass pgbouncer and must keep doing so: the auth service (startup
parameter, section 1) and Alembic (direct session for DDL, section 1).

`userlist.txt` is never committed. The `apron-pgbouncer` container's entrypoint renders it from
`PGBOUNCER_APP_PASSWORD` at start, so rotating the password is a Doppler-only change (section 6).

## 6. Rotating the `apron_app` password

1. Generate a new high-entropy password.
2. `ALTER ROLE apron_app PASSWORD '<new>'` over a **direct** connection (`DATABASE_URL`, as
   `apron_migrate` or `apron`).
3. Update **both** `DATABASE_URL_POOLED` and `PGBOUNCER_APP_PASSWORD` in the environment's Doppler
   config (`stg` or `prd`).
4. Redeploy the stack. `pgbouncer` regenerates `userlist.txt` at container start from the new
   `PGBOUNCER_APP_PASSWORD`; the API and worker pick up the new `DATABASE_URL_POOLED`.
5. Verify with `/readyz` and the section 11 Verify block.

**Updating only one of the two Doppler keys breaks every runtime connection while leaving
migrations working**, creating a confusing failure mode where the deploy looks healthy (`migrate` succeeds
against `DATABASE_URL`, which was untouched) but the API cannot authenticate through pgbouncer.
Always change `DATABASE_URL_POOLED` and `PGBOUNCER_APP_PASSWORD` together.

## 7. Rotating the `apron_migrate` password

Same as section 6 minus pgbouncer: `ALTER ROLE apron_migrate PASSWORD '<new>'` over a direct
connection, then update `DATABASE_URL` in Doppler, then redeploy so the next `migrate` run picks it
up.

## 8. Rotating the `apron` superuser password

`POSTGRES_PASSWORD` is consumed by the `pgvector/pgvector:pg18` image's entrypoint **only when it
initializes an empty `pgdata` volume**. Changing it in Doppler and redeploying does **not** change
the password inside an already-initialized volume; the running container keeps accepting the old
password and the new Doppler value is inert until (and unless) the volume is ever recreated.

The real procedure: connect to the running database and run
`ALTER ROLE apron LOGIN PASSWORD '<new>'`, **then** update `POSTGRES_PASSWORD` in Doppler so the two
agree (this matters only for a future fresh-volume re-init; it does nothing to the live database).

Getting this backwards looks like: the container's healthcheck stays green (it never re-reads
`POSTGRES_PASSWORD` after init), but `psql` using the new Doppler value is rejected because the
database is still on the old password.

## 9. Backups

The `apron-backup` service in `infra/dokploy/web.compose.yml` takes a nightly `pg_dump -Fc` (plus
one on every web deploy) into the R2 bucket `apron-db-backups` and copies new document objects
beside it. RPO is 24 hours: there is no WAL archiving and no point-in-time recovery.
`docs/runbooks/restore.md` covers the mechanism, the retention, the restore steps, the verifier
and the measured drill.

**A complete dump requires a role that bypasses RLS entirely: use the superuser `apron` in dev/CI,
or a future dedicated role explicitly granted `BYPASSRLS`. Neither `apron_migrate` nor `apron_app`
is safe for this purpose.** Both roles are `NOBYPASSRLS`, and `FORCE ROW LEVEL SECURITY` means table
ownership does not exempt `apron_migrate`; without a tenant context, either role can produce an
incomplete dump with rows filtered by RLS. The dump command can still complete successfully without
an error.

## 10. Doppler

By name only; no values in the repo, in Dokploy's UI, or in build args. Distinct passwords per
environment.

| Secret | Configs | Meaning |
|---|---|---|
| `DATABASE_URL` | `stg`, `prd` | `apron_migrate` @ `postgres:5432`, direct |
| `DATABASE_URL_POOLED` | `stg`, `prd` | `apron_app` @ `apron-pgbouncer:6432`, pooled |
| `POSTGRES_PASSWORD` | `stg`, `prd` | `apron` superuser; see section 8's caveat |
| `POSTGRES_MIGRATE_PASSWORD` | `stg`, `prd` | consumed by `init-prod.sh` on a fresh volume only |
| `POSTGRES_APP_PASSWORD` | `stg`, `prd` | consumed by `init-prod.sh` on a fresh volume only |
| `PGBOUNCER_APP_PASSWORD` | `stg`, `prd` | rendered into `pgbouncer`'s `userlist.txt` at start; must match the password in `DATABASE_URL_POOLED` |

## 11. Verification

```sh
psql "$DATABASE_URL" -c "select extname from pg_extension where extname='vector'"
# expected: vector

psql "$DATABASE_URL" -c "select rolname, rolsuper, rolbypassrls from pg_roles
                         where rolname in ('apron_app','apron_migrate')"
# expected: apron_app f f, apron_migrate f f

psql "$DATABASE_URL" -c "select count(*) from pg_tables
                         where schemaname='public' and tableowner='apron_app'"
# expected: 0

psql "$DATABASE_URL" -c "select pg_has_role('apron_app','apron_migrate','member')"
# expected: f

psql "$DATABASE_URL_POOLED" -c "select count(*) from membership"
# expected: 0   (no tenant context, on a seeded database)
```

### Running `tests/rls` against a deployed environment

The suite cannot run against a live `stg`/`prd` database as written: `tests/rls/conftest.py` reads
`DATABASE_URL_TEST`/`DATABASE_URL_TEST_POOLED`, runs `alembic upgrade` against its target, and
creates/drops a `rls_probe` **LOGIN** role, which needs `CREATEROLE` or superuser.
`apron_migrate` deliberately has neither. `pgbouncer` also authenticates from a static
`userlist.txt`, so a freshly created probe role cannot log in through the pooler without
regenerating it. Do not point the suite at the live `apron` database.

Instead, run the proof against a throwaway database inside the stack (`createdb apron_rlscheck`,
add it to `pgbouncer-prod.ini`'s `[databases]`, run the suite there with the superuser DSN for the
admin/probe connection, drop it after). The section 11 Verify block above, run against the real
`apron` database, is the actual end-to-end proof that RLS holds in the deployed environment;
`tests/rls` proves the *mechanism* locally and in CI.
