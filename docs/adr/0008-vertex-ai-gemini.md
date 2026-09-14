# ADR 0008: Vertex AI for model services

## Context

The plan uses model assistance for extraction, classification, retrieval, matching, drafting, and response parsing, but it does not delegate ledger authority or policy decisions to a model. The provider decision moved to Google Cloud Vertex AI, with one provider boundary enforced by the repository's boundary lint. The provider must support structured output, embeddings, region pinning, and audit records without allowing model calls to leak into arbitrary application code.

## Decision

Use Google Cloud Vertex AI through the `google-genai` SDK, and call it only from `apps/api/app/ai/provider.py`. The client is configured from environment values for project, region, model identifiers, and embedding dimensions. Structured responses use Pydantic schemas and JSON response settings. Every call records an agent run, prompt version, token metadata, and related tool actions. The production region is pinned through configuration, and the SDK's API-key mode is allowed for local work when configured safely.

## Consequences

The application has one auditable adapter and one credential boundary. Provider changes are localized, while all callers receive typed results and cannot silently add another model SDK. Region, IAM credentials, quota, model configuration, and recorded-response tests become deployment concerns. AI output still requires deterministic post-checks, evidence validation, policy evaluation, and human approval for high-impact actions. The provider boundary makes it possible to replace an implementation later without making the ledger depend on a model API.

## Alternatives considered

- Multiple model providers were rejected for the initial product because they multiply credential, privacy, evaluation, and boundary-lint surfaces before the control plane is proven.
- Direct SDK calls from routers, workers, or UI-facing services were rejected because they bypass the single audit and configuration boundary.
- A self-hosted model was rejected for the initial deployment because the plan prioritizes a managed regional service while the deterministic control plane remains the safety boundary.
- Letting the model write ledger values or invoke communication tools was rejected because the database, rules, policy engine, evidence firewall, and typed tools must remain authoritative.
