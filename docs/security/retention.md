# Retention statement

APRON retains raw email and files for a default of 365 days. Each tenant can configure a shorter or longer period through its retention setting, subject to a minimum of 30 days. The retention job runs daily and applies the configured period to tenant-scoped raw objects.

## What is deleted

At the end of the configured period, the daily job deletes raw objects such as uploaded files, raw `.eml` messages, and stored attachments from object storage. Deletion is scoped to the tenant and records the result for operational review. Database backups are operated by APRON, not by a managed database provider: PostgreSQL runs as a container on the Hetzner VPS, so backup schedule, storage and recovery objectives are APRON's own. The database is dumped nightly (and on every deploy) to a separate Cloudflare R2 bucket, and document objects are copied there too. Backups are immutable for 30 days and deleted after 31. Recovery point objective: 24 hours (no point-in-time recovery). Recovery time objective: one business day; a restore of the current database measured under 2 minutes of restore work in the 2026-09-27 drill. A document deleted by the retention job remains in backups for up to 31 days. Details: `docs/runbooks/restore.md`. Object storage and provider logs remain subject to the provider terms recorded in the subprocessor register and must be confirmed for a customer-specific commitment.

## What remains

Extracted facts, including quote lines, price observations, contract constraints, and document chunks, remain in the database so the procurement ledger and evidence history remain usable. The append-only `audit_log` remains for accountability after raw-object deletion and after tenant termination, subject to applicable legal requirements and the signed agreement.

## Export and termination

APRON provides an export before a scheduled raw-object delete when the customer requests one or when a tenant is being terminated. Termination deletion requires a confirmation step from an authorized customer administrator. After confirmation, the raw objects are deleted under the same tenant-scoped job, while the extracted facts and `audit_log` remain as described above.

Application logs and Sentry events carry request, tenant, job, and object identifiers, not document text. This minimizes copies of customer content outside the configured storage paths.
