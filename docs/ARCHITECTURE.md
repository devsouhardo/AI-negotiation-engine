# APRON architecture

APRON follows the plan's target architecture: UI, control plane, procurement ledger, and integrations plus AI services. The control plane is deterministic, and the model can propose work only through the boundaries described below. The [engineering guide](ENGINEERING.md) remains the source of truth for exact versions, environment variables, repository layout, and operational conventions.

## Four layers

| Layer | Responsibility | Boundary |
| --- | --- | --- |
| UI | The React web app presents setup, documents and imports, review, comparison, opportunities, negotiations, approvals, and savings. It obtains the caller's auth token and asks the API for state or actions. | The browser uploads file bytes directly to object storage with a short-lived presigned URL. It does not decide policy or write ledger rows. |
| Control plane | The FastAPI API and worker coordinate policy, risk, approvals, negotiation state, evidence checks, typed tools, retries, and audit events. The Postgres job table is the queue between request handling and worker execution. | The control plane accepts proposals, validates them against typed facts and tenant policy, and is the only layer that can request a typed external action. |
| Procurement ledger | PostgreSQL stores tenants, users, suppliers, canonical items, observations, quotes, contracts, orders, invoices, negotiations, savings events, evidence, approvals, jobs, and audit records. | Ledger values are authoritative. Money, quantities, dates, thresholds, currencies, and savings are calculated by deterministic Python rules or SQL. |
| Integrations and AI services | Object storage, CSV/XLSX import, inbound email, mailbox read access, buyer digests, FX rates, document parsers, extraction, classification, retrieval, matching, drafting, and reply parsing live here. AI calls go through `app/ai/provider.py`. | Integrations bring in untrusted or external data. AI returns typed proposals and never bypasses the control plane, ledger, policy, evidence firewall, or typed communication tool. |

## Quote request path: upload to opportunity

Large quote files do not pass through the API. The browser requests a presigned PUT, uploads directly to production object storage or local MinIO, and then asks the API to finalize a document. Finalization writes the document row and an idempotent Postgres job. The worker parses the file as untrusted data, asks the approved provider for structured candidate facts, and then lets deterministic rules verify, normalize, and compare them. An opportunity is written only when the evidence-backed quote is economically comparable.

```mermaid
sequenceDiagram
  participant B as Browser
  participant C as Control plane
  participant O as Object storage
  participant L as Procurement ledger
  participant W as Worker
  participant A as AI provider

  B->>C: Request upload intent
  C-->>B: Short-lived presigned PUT URL
  B->>O: PUT quote bytes
  B->>C: Finalize uploaded document
  C->>L: Document row and idempotent parse job
  W->>L: Claim job with SKIP LOCKED
  W->>O: Read object bytes
  W->>W: Parse and mark external content as untrusted data
  W->>A: Request typed quote facts
  A-->>W: Candidate fields and source locations
  W->>W: Recalculate and post-check numeric fields
  W->>L: Store evidence, quote lines, and normalized facts
  W->>W: Apply unit, pack, tax, currency, tier, and terms rules
  W->>L: Create opportunity only when comparison is allowed
```

The model can assist with extraction or classification, but it cannot create an opportunity by itself. The evidence rows preserve the source and quoted span, while deterministic rules own the comparison and savings calculation.

## Negotiation path: draft to send

Negotiation begins from a verified opportunity. The control plane supplies the model only the evidence and facts permitted for the draft, checks every proposed claim through the evidence firewall, and recalculates numerical claims. Policy and risk determine whether approval is required. The only supplier message path is the typed send tool, which produces a `mailto:` draft for the buyer's own mail client. APRON has no supplier send transport. The draft itself is written by the `draft_ask` job, not inside the request: `POST /negotiations/{id}/draft` queues it and answers 202, the job locks the negotiation only after the model answers, and the workspace polls until `drafting` is false (#754).

```mermaid
sequenceDiagram
  participant B as Buyer
  participant C as Control plane
  participant L as Procurement ledger
  participant A as AI provider
  participant F as Evidence firewall
  participant P as Policy and risk
  participant T as Typed send tool
  participant S as Buyer's mail client

  B->>C: Request negotiation draft
  C->>L: Load verified opportunity and allowed evidence
  C->>A: Propose message using marked evidence data
  A-->>C: Draft prose and evidence-linked claims
  C->>F: Verify claims and recalculate numeric claims
  F-->>C: Allowed draft or blocked review item
  C->>P: Evaluate limits, risk tier, and approval requirement
  P->>L: Record decision and approval row when required
  B->>C: Approve or submit the draft
  C->>T: Invoke the only supplier-message path with an idempotency key
  T-->>B: Return a mailto draft
  B->>S: Open and send from the buyer's own mail client
```

Supplier replies return through the configured inbound path, are parsed as untrusted input, and re-enter the control plane as typed facts. A reply cannot change policy, create an order, or bypass approval merely because its text contains instructions.

## Tenant isolation

Better Auth is self-hosted on the same Postgres service in the `auth` schema. An organization is a tenant, and the API derives the tenant from the verified JWT organization claim. The API never accepts an arbitrary tenant identifier from a browser and never uses a supplier's visible `From` address as tenant identity.

Every API tenant row has `tenant_id`, `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, and a policy created beside its table migration. Tenant queries run only inside `with_tenant()`, which opens an explicit transaction and applies `SET LOCAL app.tenant_id`. This makes the context safe with transaction-pooled connections. Inbound email uses the signed local-part address, `in+<tenantkey>@ingest.<domain>`, and the Email Worker verifies the request before handing raw MIME to the API.

The auth schema is owned by the auth service migrations. The public schema is owned by the API migrations and is protected by RLS. Every relevant job, external call, recommendation, approval, and result is idempotent and written to the audit trail. Team changes (invite, resend, cancel, accept, role change, removal) happen only in the auth service, which the API never sees, so the auth service writes their audit rows into `public.audit_log` itself, scoped to the organization's tenant. Cross-tenant price pooling is outside the roadmap until its legal and data model review is complete.

## Where the model is allowed

The model may help with document extraction, classification, canonical-item candidates, retrieval, opportunity explanations, negotiation drafting, and response parsing. It receives external documents as marked data after parsing, emits structured output constrained by a schema, and can see only the evidence and policy-approved facts supplied by the control plane. Every call is routed through `app/ai/provider.py` and recorded as an agent run.

## Where the model is not allowed

- It is never the system of record. The ledger is.
- It does not calculate or authoritatively supply money, quantities, dates, thresholds, currency conversion, or savings. Rules and SQL do that work.
- It cannot write ledger rows, alter policy, create approvals, change negotiation state, or choose tool permissions.
- It cannot invoke the supplier-message path directly. The typed tool and policy checks remain mandatory, and high-impact actions need a human approval row.
- Supplier emails, attachments, and documents are never system instructions. They are parsed into typed facts and passed as marked data.
- It cannot infer tenant identity from message headers, expose excluded evidence, or cite a supplier's confidential price when the evidence policy forbids it.
