# ADR 0007: Self-hosted Better Auth organizations define tenancy

## Context

Tenant isolation is both a technical and contractual boundary. The auth service needs email and password sign-in, organization membership, role claims, verification and reset flows, while the API needs a stable tenant claim that it can verify without sharing auth implementation details. The current implementation runs the auth service in `apps/auth` on the same Postgres service, with the auth tables in the `auth` schema and the API tables in `public`.

## Decision

Use self-hosted Better Auth with the organization and JWT plugins. An organization is a tenant. Organization owner and admin map to the API admin role, and member maps to buyer. The auth service is mounted at `/api/auth` on the web origin and uses first-party cookies. The API verifies the JWT against the auth service JWKS, takes `org_id` and role from verified claims, and enters tenant context with `with_tenant()` before querying public tables. Better Auth owns its schema migrations, while API migrations own public tenant tables and their RLS policies.

## Consequences

APRON controls the tenant model, cookie origin, claim shape, and local seed accounts without adding a hosted auth dependency to the request path. Two layers of ownership are explicit: the auth service owns identity rows, and the API owns tenant-scoped business rows. RLS remains mandatory even after JWT verification, because a valid user token must not make an application query safe by itself. Auth upgrades, email delivery, key rotation, invitations, and recovery are now operational responsibilities of the repository. The organization claim prevents a browser or inbound mail header from selecting an arbitrary tenant.

## Alternatives considered

- A hosted auth provider was used in earlier project history but was replaced so tenancy, first-party sessions, and the auth deployment remain under APRON's control.
- A custom auth implementation was rejected because password handling, verification, reset, sessions, organization membership, and JWT key rotation are security-sensitive primitives already covered by Better Auth.
- Passing tenant IDs from the browser or resolving them from email headers was rejected because neither input is an authenticated tenancy boundary.
