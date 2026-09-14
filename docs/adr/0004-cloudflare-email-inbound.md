# ADR 0004: Cloudflare Email Routing for inbound supplier mail

## Context

Inbound supplier email is untrusted input and must work even when a buyer cannot connect a mailbox. The plan makes forwarding a first-class fallback, requires preservation of the original supplier `From` header, and explicitly forbids resolving tenant identity from that header. The engineering stack has a public inbound domain and a separate Email Worker that can authenticate posts to the API.

## Decision

Use Cloudflare Email Routing to receive mail and an Email Worker to post the raw MIME message to the API with an HMAC. The address local part carries the tenant key, such as `in+<tenantkey>@ingest.<domain>`. The API verifies the signature, records an idempotency key, stores or queues the message for parsing, and treats all headers, body text, and attachments as untrusted data. Tenant resolution comes from the signed route, never from the visible supplier address.

## Consequences

The product has a simple forwarding path that does not require a mailbox OAuth grant. The worker keeps the mail edge separate from the API and lets the API apply normal idempotency, parsing, evidence, and audit rules. The public endpoint needs strict size, signature, replay, and rate controls, and the tenant address key needs lifecycle management. Forwarded messages must be unwrapped without losing the original supplier headers, and parser failures must go to review rather than becoming instructions.

## Alternatives considered

- Direct mailbox APIs were rejected as the only inbound path because customers may be unable to authorize a mailbox; they remain a separate read integration where available.
- A custom SMTP receiver was rejected for the initial deployment because it adds a mail server to operate and secure when routing plus a worker covers the required forwarding path.
- Resolving the tenant from the supplier's `From` header was rejected because it is spoofable and violates the tenant identity boundary.
- A buyer-only manual upload was rejected as the default because forwarding must be a usable fallback for supplier messages and attachments.
