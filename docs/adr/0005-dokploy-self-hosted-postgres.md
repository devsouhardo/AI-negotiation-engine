# ADR 0005: Dokploy with self-hosted PostgreSQL

## Context

The hosting decision moved the API and worker to a Docker Compose stack managed by Dokploy on a US VPS. The web app is a static image served on the same Dokploy installation, and the database must support both the API's `public` schema and the auth service's `auth` schema. Secrets are injected from Doppler, images are built by CI, and TLS is handled by the deployment edge. The plan values control of the deployment topology, while the database remains the system of record.

## Decision

Run the production PostgreSQL service in the Dokploy Compose stack with a persistent `pgdata` volume. Run the API and worker from the shared application image, run the web app as a static image on the same Dokploy project, and keep staging and production as separate environments. Postgres credentials come from Doppler, migrations run through the deployment pipeline, and the stack uses pooled and direct database connections as appropriate. Managed PostgreSQL such as Neon remains a supported alternative when managed backups and point-in-time recovery are required.

## Consequences

The API, worker, web image, auth service, and ledger can be operated as one documented deployment boundary with predictable locality. Self-hosting makes backups, restore drills, upgrades, storage growth, and host failure the team's responsibility. The runbooks must cover the persistent volume, roles, migration ordering, pooler behavior, and disaster recovery. Keeping the managed alternative documented avoids making the data model depend on one hosting mode, but any move must preserve RLS, connection settings, auth schema ownership, and migration discipline.

## Alternatives considered

- Managed PostgreSQL such as Neon was considered and remains available for customers or environments that need managed backups and point-in-time recovery, but it is not the default production topology.
- A hosted application platform plus managed database was rejected as the default because the project needs one Compose deployment boundary for API, worker, web, auth, and database operations.
- A separately hosted web app was rejected because the static web image is small enough to run beside the API and keeps the same-origin auth path simple.
