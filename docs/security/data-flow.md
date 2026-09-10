# Data flow

APRON keeps the database as the system of record. External documents and messages are untrusted data, are parsed into typed facts, and do not become instructions for the system.

## Browser upload

The authenticated browser requests a presigned PUT URL from the API, then uploads the file directly to object storage. The file bytes do not pass through the API. The API records the object reference after upload and applies tenant authorization before the object is used.

Storage location: the tenant-scoped Cloudflare R2 bucket. Subprocessors touched: Hetzner VPS running Dokploy for the API, and Cloudflare R2.

## Inbound email

Cloudflare Email Routing passes the inbound message to the Cloudflare Email Worker. The worker posts the raw message to `POST /ingest/email` with the required HMAC, and the API stores the raw `.eml` before parsing headers, attachments, and typed facts. The visible sender is not used to resolve tenant identity.

Storage location: the tenant-scoped Cloudflare R2 bucket for the raw `.eml` and attachments, with metadata and extracted facts in the APRON PostgreSQL database on the Hetzner VPS. Subprocessors touched: Cloudflare Email Routing, Cloudflare Email Worker, Hetzner VPS running Dokploy, and Cloudflare R2.

## Mailbox sync

After a customer connects a Google mailbox through Nylas, the `sync_mailbox` job pages the one folder the buyer chose and enqueues one idempotent `email.ingest` job per message, which then follows the inbound email path above. The Nylas grant is read only and APRON stores no provider token, only the Nylas `grant_id`. The sync is tenant-scoped and is off unless `NYLAS_ENABLED` is true. Microsoft 365 and Outlook mailboxes cannot be connected: those customers use the forwarding tier.

Storage location: the tenant-scoped Cloudflare R2 bucket for attachments and the APRON PostgreSQL database on the Hetzner VPS for message metadata and extracted facts. Subprocessors touched: Nylas, Hetzner VPS running Dokploy, and Cloudflare R2.

## LLM extraction

The worker reads an approved document or message text and sends it to the model configured by `AI_MODEL` as a labelled data block. The response is validated into structured facts and evidence records before storage. The model is never the system of record, and no model output bypasses deterministic validation or policy checks.

Storage location: source documents remain in the tenant-scoped Cloudflare R2 bucket and structured facts and evidence remain in the APRON PostgreSQL database on the Hetzner VPS. Subprocessors touched: Cloudflare R2, Hetzner VPS running Dokploy, and Google Cloud Vertex AI.

## Outbound supplier email

After the applicable approval and policy checks, the typed communication tool produces a `mailto:` draft that the buyer reviews and sends from their own mail client. APRON has no send transport of its own: the Nylas grant is read only and there is no Microsoft app, so no supplier message ever leaves through APRON. APRON never sends supplier email from an APRON address.

Storage location: the tenant-scoped message and `audit_log` records in the APRON PostgreSQL database on the Hetzner VPS, with any related source or evidence objects in Cloudflare R2. Subprocessors touched: Hetzner VPS running Dokploy and Cloudflare R2.
