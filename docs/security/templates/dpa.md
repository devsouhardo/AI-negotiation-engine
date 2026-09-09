## Fields

- `{{CUSTOMER_LEGAL_NAME}}`: customer's full legal name.
- `{{CUSTOMER_ADDRESS}}`: customer's legal notice address.
- `{{EFFECTIVE_DATE}}`: date on which the DPA becomes effective.
- `{{REGION}}`: APRON processing region for the customer tenant.
- `{{RETENTION_DAYS}}`: agreed raw email and file retention period in days.
- `{{SIGNATORY_NAME}}`: authorized signatory's name.
- `{{SIGNATORY_TITLE}}`: authorized signatory's title.

## Data processing addendum

This document is a template, not legal advice, review by counsel before first use.

### 1. Parties and effective date

This Data Processing Addendum (the "DPA") is effective on `{{EFFECTIVE_DATE}}` between Ledgercross AI Procurement Negotiator ("APRON") and `{{CUSTOMER_LEGAL_NAME}}`, whose address is `{{CUSTOMER_ADDRESS}}`. The customer is the controller or equivalent business determining the purposes of processing, and APRON is the processor or service provider processing personal data on the customer's documented instructions.

### 2. Subject matter and duration

The subject matter is APRON's provision of a procurement execution system, including ingestion, storage, extraction, evidence-backed analysis, mailbox integration, and approved supplier communication. The DPA lasts for the duration of the customer's service agreement and any period needed to return or delete personal data under this DPA.

### 3. Nature and purpose of processing

APRON receives customer-directed files and messages, stores source objects, parses untrusted content into typed facts, and supports procurement workflows. Processing includes collection, organization, storage, retrieval, extraction, review, and transmission through approved integrations. APRON will not process customer data for cross-customer benchmarking. The database remains the system of record, and model output is not treated as a record of truth.

### 4. Data categories and data subjects

Data categories are identity, supplier contact, commercial documents, prices, email content, and telemetry. Data subjects may include the customer's buyers, administrators, employees, supplier contacts, mailbox correspondents, and other people whose information appears in customer-directed procurement records.

### 5. Region and retention

The customer's processing region is `{{REGION}}`. APRON applies tenant isolation to all tenant-scoped records and targets deletion of raw email and files after `{{RETENTION_DAYS}}` days, subject to the customer's configured minimum and any agreed legal hold. The retention statement describes export before delete, termination confirmation, raw-object deletion, extracted facts that remain, and the append-only `audit_log`.

### 6. Subprocessors

The current subprocessor register is [subprocessors.md](../subprocessors.md). It is incorporated by reference as the DPA subprocessor annex. APRON will update the register and data-flow description when a managed service is added or replaced, and will notify existing pilots by email within 30 days when the change affects their processing.

### 7. Security measures

APRON uses tenant-scoped PostgreSQL row-level security (RLS), explicit tenant context, least-privilege access, audit logging, typed tools, and policy checks. Source files and raw messages are stored in the configured object storage with encryption at rest provided by the relevant providers. Database storage uses encryption at rest provided by the database provider. APRON treats supplier content as untrusted input and does not place it in system instructions.

### 8. Personal data breach

APRON will notify the customer without undue delay and, where practicable, within 72 hours after confirming a personal data breach affecting the customer's data. The notice will include available information about the nature of the incident, affected data, likely impact, containment, and steps for mitigation, with updates as the investigation develops.

### 9. Audit rights

APRON will make available information reasonably necessary to demonstrate compliance with this DPA. The customer may request a reasonable audit or review of relevant controls on notice, subject to confidentiality, security, and protection of other customers. Audits will not permit access to another customer's data or compromise the service.

### 10. Return and deletion

At termination or on the customer's documented request, APRON will provide an export before deleting raw objects where the customer requests the export and will run deletion after an authorized confirmation step. Raw email, files, and attachments are deleted under the configured retention process. Extracted facts and `audit_log` records may remain where required for the procurement ledger, legal obligations, or accountability, as described in [retention.md](../retention.md).

### 11. Signatures

For `{{CUSTOMER_LEGAL_NAME}}`:

- Name: `{{SIGNATORY_NAME}}`
- Title: `{{SIGNATORY_TITLE}}`
- Address: `{{CUSTOMER_ADDRESS}}`
- Effective date: `{{EFFECTIVE_DATE}}`

For APRON:

- Name: `{{SIGNATORY_NAME}}`
- Title: `{{SIGNATORY_TITLE}}`
- Processing region: `{{REGION}}`
- Effective date: `{{EFFECTIVE_DATE}}`
