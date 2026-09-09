DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron') THEN
        CREATE ROLE apron LOGIN PASSWORD 'apron';
    END IF;
END
$$;

SELECT format('CREATE DATABASE %I OWNER %I', 'apron_test', 'apron')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'apron_test')\gexec

CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS auth AUTHORIZATION apron;

\connect apron_test

CREATE EXTENSION IF NOT EXISTS vector;
