# Architecture

Four layers, from the plan's target architecture. The control plane is deterministic; the model sits in one box and can only emit proposals.

```mermaid
flowchart TB
  UI[Web app: setup, documents, review, compare, opportunities, negotiations, approvals, savings]
  CP[Control plane: policy engine, risk engine, negotiation state machine, approval engine, evidence firewall]
  L[(Procurement Ledger: PostgreSQL with RLS, every row tenant scoped)]
  INT[Integrations: CSV and XLSX import, Cloudflare email inbound, Nylas mailbox sync, R2 storage, Resend, ECB FX]
  AI[AI services: extraction, classification, item matching, retrieval, drafting, reply parsing, all through app/ai/provider.py]
  UI --> CP --> L
  L --> INT
  L --> AI
```

## Request path: a quote becomes an opportunity

```mermaid
sequenceDiagram
  participant B as Browser
  participant API as FastAPI
  participant S as R2
  participant W as Worker
  participant M as Vertex AI
  B->>API: POST /uploads (presigned PUT)
  B->>S: PUT file bytes
  B->>API: POST /documents (finalize)
  API->>W: enqueue parse_document
  W->>W: parse (pdfplumber), sender check, classify, embed
  W->>M: extract_quote (structured output, untrusted blocks)
  W->>W: post-checks recompute every number from page text
  W->>W: normalize (Decimal, pure), can_compare, assess confidence
  W->>W: detectors create opportunity only when Comparable and not unverified
```

## Request path: a negotiation message

```mermaid
sequenceDiagram
  participant Buyer
  participant API
  participant M as Vertex AI
  participant FW as Firewall
  participant P as Policy and risk
  participant T as tools.send_supplier_message
  Buyer->>API: POST /negotiations/{id}/draft
  API->>M: draft_ask with allowed evidence only (do-not-cite excluded)
  M-->>API: prose plus claims referencing evidence ids
  API->>FW: verify every claim against evidence rows, recalculate
  FW-->>API: ok or blocked (review item)
  Buyer->>API: POST /submit
  API->>P: evaluate limits, assign tier, create approval
  Buyer->>API: POST /send (after approval)
  API->>T: the only send path, idempotency key per round
```

## Where the model is not allowed

- Never computes a number that is stored or shown: `app/rules/` and SQL do.
- Never reads the walk-away price, the policy or excluded evidence.
- Never calls a tool that mutates policy, contracts or purchase orders: those tools are not exposed.
- Never receives document text in a system instruction.

## Tenant isolation

Every tenant table has `tenant_id`, `ENABLE` and `FORCE ROW LEVEL SECURITY`, and a policy reading `current_setting('app.tenant_id', true)`. Context is set only by `with_tenant()` using `SET LOCAL` inside an explicit transaction, which is what survives transaction-mode connection pooling: pgbouncer locally, and any pooler placed in front of production Postgres. `scripts/check_rls.py` fails CI on any unprotected table.

Issue 142 expands this file with ADRs and the deployment topology (Dokploy compose stack with its `postgres` service, R2, Doppler).
