# Data flow

APRON keeps the database as the system of record. External documents and messages are untrusted data, are parsed into typed facts, and do not become instructions for the system.

## Browser upload

The authenticated browser requests a presigned PUT URL from the API, then uploads the file directly to object storage. The file bytes do not pass through the API. The API records the object reference after upload and applies tenant authorization before the object is used.

Storage location: the tenant-scoped Cloudflare R2 bucket. Subprocessors touched: Clerk, Hetzner VPS running Dokploy for the API, and Cloudflare R2.

## Inbound email

Cloudflare Email Routing passes the inbound message to the Cloudflare Email Worker. The worker posts the raw message to `POST /ingest/email` with the required HMAC, and the API stores the raw `.eml` before parsing headers, attachments, and typed facts. The visible sender is not used to resolve tenant identity.

Storage location: the tenant-scoped Cloudflare R2 bucket for the raw `.eml` and attachments, with metadata and extracted facts in Neon PostgreSQL. Subprocessors touched: Cloudflare Email Routing, Cloudflare Email Worker, Hetzner VPS running Dokploy, Cloudflare R2, and Neon.

## M365 sync

After a customer connects M365, the integration uses a Microsoft Graph delta query for the buyer's authorized mailbox. Message metadata and content are parsed into typed records, and attachments are uploaded to R2. The sync is tenant-scoped and uses an idempotency key for each inbound result.

Storage location: the tenant-scoped Cloudflare R2 bucket for attachments and Neon PostgreSQL for message metadata and extracted facts. Subprocessors touched: Microsoft Graph, Hetzner VPS running Dokploy, Cloudflare R2, and Neon.

## LLM extraction

The worker reads an approved document or message text and sends it to the model configured by `AI_MODEL` as a labelled data block. The response is validated into structured facts and evidence records before storage. The model is never the system of record, and no model output bypasses deterministic validation or policy checks.

Storage location: source documents remain in the tenant-scoped Cloudflare R2 bucket and structured facts and evidence remain in Neon PostgreSQL. Subprocessors touched: Cloudflare R2, Hetzner VPS running Dokploy, Google Cloud Vertex AI, and Neon.

## Outbound supplier email

After the applicable approval and policy checks, the typed communication tool uses Microsoft Graph `sendMail` from the buyer's connected mailbox. If M365 is not connected, APRON creates a `mailto:` draft for the buyer to review and send. APRON never sends supplier email from an APRON address.

Storage location: the tenant-scoped Neon PostgreSQL message and `audit_log` records, with any related source or evidence objects in Cloudflare R2. Subprocessors touched: Microsoft Graph when the buyer sends through M365, Hetzner VPS running Dokploy, Neon, and Cloudflare R2.
