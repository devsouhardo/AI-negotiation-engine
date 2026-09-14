#!/bin/bash
# Runs once when the production volume is created, sourced by the postgres image's
# entrypoint (docker-entrypoint-initdb.d supports both .sql and .sh; this one is .sh
# because role passwords must come from env, and psql -v substitution needs a wrapper).
#
# POSTGRES_MIGRATE_PASSWORD and POSTGRES_APP_PASSWORD must be set alongside the usual
# POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB env for this to succeed.
#
# On an EXISTING volume this script never runs again: apply the same statements by hand,
# exactly once, per docs/runbooks/database.md's "Bootstrap" section.
set -euo pipefail

psql -v ON_ERROR_STOP=1 \
    --username "$POSTGRES_USER" \
    --dbname "$POSTGRES_DB" \
    -v migrate_pw="$POSTGRES_MIGRATE_PASSWORD" \
    -v app_pw="$POSTGRES_APP_PASSWORD" <<-'EOSQL'
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS auth;

-- 1. Roles. Distinct high-entropy passwords per role and per environment, from Doppler-injected env.
--    psql does not interpolate :'migrate_pw' / :'app_pw' inside a DO $$ ... $$ block, so the
--    CREATE ROLE statements must stay top-level, guarded with WHERE NOT EXISTS + \gexec.
SELECT format('CREATE ROLE apron_migrate LOGIN PASSWORD %L', :'migrate_pw')
    WHERE NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_migrate')\gexec
SELECT format('CREATE ROLE apron_app LOGIN PASSWORD %L', :'app_pw')
    WHERE NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app')\gexec

-- 2. Attributes, asserted every time, not only at creation. These are the RLS-safety properties.
ALTER ROLE apron_migrate NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION;
ALTER ROLE apron_app     NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION;

-- 3. apron_app is not, and never becomes, a member of apron_migrate.
REVOKE apron_migrate FROM apron_app;

-- 4. Ownership moves to apron_migrate. A table's owner bypasses RLS unless the table is
--    FORCE ROW LEVEL SECURITY, so ownership must not sit with the runtime role, and must not
--    stay with the superuser that Alembic would otherwise connect as.
--    REASSIGN OWNED BY apron cannot be used: apron is the initdb bootstrap superuser (OID 10),
--    and its system-pinned objects in pg_shdepend make REASSIGN OWNED fail unconditionally.
--    Reassign only the actual application tables/sequences in public instead; auth stays owned
--    by apron per the design.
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

-- 5. Connect privilege: explicit, not via PUBLIC.
REVOKE CONNECT ON DATABASE apron FROM PUBLIC;
GRANT  CONNECT ON DATABASE apron TO apron_migrate, apron_app;

-- 6. apron_app can use the schema but never create in it.
GRANT  USAGE  ON SCHEMA public TO apron_app;
REVOKE CREATE ON SCHEMA public FROM apron_app, PUBLIC;
EOSQL
