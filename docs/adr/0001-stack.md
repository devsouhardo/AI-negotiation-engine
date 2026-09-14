# ADR 0001: FastAPI, PostgreSQL, and React

## Context

The plan assigns API and ledger ownership to the backend/platform workstream while the product needs a dense browser application for procurement workflows. The durable product asset is an evidence-backed Procurement Ledger, so storage and comparison correctness must not depend on model output or an external workflow service. The exact stack, layout, and conventions are recorded in the [engineering guide](../ENGINEERING.md).

## Decision

Use FastAPI with Python for the API, PostgreSQL for the Procurement Ledger, and React with Vite and TypeScript for the web app. Use SQLAlchemy's async interface and Alembic for API persistence, and run the worker from the same API codebase as a separate process. PostgreSQL remains the system of record and enforces tenant isolation with row-level security. The web app consumes generated API types rather than maintaining a second domain model.

## Consequences

The backend can keep money and workflow rules close to the database and test them as deterministic functions. A single relational ledger supports evidence links, approvals, audit records, and transactional job enqueueing. The web app can evolve independently while its API boundary stays explicit. Every tenant table needs an RLS policy in the same migration, and schema changes require coordination with generated web types. This gives the team a coherent local stack, while database operations and async boundaries remain responsibilities that need tests and runbooks.

## Alternatives considered

- A document database was rejected because quote lines, evidence, approvals, tenant policy, and savings events need relational constraints and transactions.
- A separate backend language or framework was rejected because the plan assigns deterministic rules and API ownership to the Python backend workstream.
- A server-rendered UI was rejected because the product needs a dense interactive review and negotiation workspace; React is the planned web boundary.
