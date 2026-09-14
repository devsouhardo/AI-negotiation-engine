# ADR 0002: Jobs in PostgreSQL

## Context

Document parsing, quote extraction, mailbox sync, digests, and other work must run outside the request process. The plan requires idempotent external calls, retry-safe jobs, audit records, and a worker that can be deployed with the API. The stack already depends on PostgreSQL for the ledger, and the engineering guide specifies a Postgres-backed `job` table with `FOR UPDATE SKIP LOCKED` rather than a broker.

## Decision

Store jobs in PostgreSQL. `enqueue(name, payload, idempotency_key)` does nothing when that key already exists. Workers claim available rows with `FOR UPDATE SKIP LOCKED`, run handlers from the same codebase, retry with exponential backoff up to five attempts, and move exhausted work to `dead`. A job carries the tenant and idempotency context needed by the handler, and state changes are auditable.

## Consequences

Enqueueing a job can share the transaction that records the triggering ledger change, so a committed document cannot silently lose its parse request. There is one operational data store, no broker to provision locally, and a searchable history of retries and failures. The worker still needs bounded polling, indexes, careful transaction scope, and dead-letter monitoring. Very high throughput or long-running workloads may eventually require a separate queue, but the initial product gains simpler deployment and stronger consistency.

## Alternatives considered

- Redis or a hosted message broker was rejected for the initial stack because it adds another stateful dependency before the ledger and idempotency model are proven.
- In-process background tasks were rejected because they disappear on API restarts and make retries, ownership, and auditability harder.
- A scheduler-only design was rejected because document and inbound-message work needs durable, per-event idempotency keys rather than time-based polling alone.
