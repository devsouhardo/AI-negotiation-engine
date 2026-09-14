DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron') THEN
        CREATE ROLE apron LOGIN PASSWORD 'apron';
    END IF;
END
$$;

-- A real NOSUPERUSER NOBYPASSRLS runtime role, mirroring production's apron_app
-- (docs/runbooks/database.md). Local/CI keeps apron as the migration-running,
-- table-owning superuser rather than also standing up a local apron_migrate:
-- production's ownership-transfer bootstrap has no local equivalent to
-- protect, and the actual RLS-proof gap that matters here is specifically
-- apron_app not bypassing RLS, since that is the role real request traffic
-- maps to (see docs/audits/closed-issue-audit-fix-roadmap-2026-09.md Phase 3).
-- LOGIN is added here, before migration 0189_roles_and_grants ever runs, so
-- that migration's guarded "CREATE ROLE IF NOT EXISTS" leaves this LOGIN
-- capability alone, the same bootstrap-then-migrate order production uses.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
        CREATE ROLE apron_app LOGIN PASSWORD 'apron_app' NOSUPERUSER NOBYPASSRLS;
    END IF;
END
$$;

SELECT format('CREATE DATABASE %I OWNER %I', 'apron_test', 'apron')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'apron_test')\gexec

GRANT CONNECT ON DATABASE apron TO apron_app;
GRANT CONNECT ON DATABASE apron_test TO apron_app;

CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS auth AUTHORIZATION apron;

\connect apron_test

CREATE EXTENSION IF NOT EXISTS vector;
