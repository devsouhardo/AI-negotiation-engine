# ADR 0003: Nylas for mailbox reads, not direct provider APIs

## Context

APRON needs a mailbox ingestion path while keeping provider credentials out of the application. The current integration record chose Nylas v3 with its Shared Google App for Google mailbox reads. That arrangement owns the provider OAuth client and verification work outside APRON. The decision was narrowed on 10 September 2026: Microsoft was dropped because there is no shared Azure app, an APRON Entra registration would require publisher verification, and basic authentication is not a viable Exchange Online fallback. See the [Nylas integration record](../integrations/nylas.md) for operational status.

## Decision

Use Nylas v3 behind `NYLAS_ENABLED` for Google mailbox reads, with the read-only mailbox scope selected in the Nylas connector. APRON stores the Nylas `grant_id` and mailbox metadata, never a provider access or refresh token. Do not register a direct Microsoft Graph or Entra application. Microsoft 365 and Outlook customers use the forwarding tier. Supplier outbound mail remains a buyer-created `mailto:` draft because APRON has no send transport.

## Consequences

The application has one mailbox integration boundary and does not carry provider OAuth secrets. The Google consent screen names Nylas, Nylas is a subprocessor, and the integration must remain disabled until its account and connector are verified end to end. Microsoft and Outlook customers do not receive mailbox sync, so forwarding is a first-class product path. Read-only access also means mailbox sync cannot be treated as a supplier send capability. Polling remains the safe baseline while provider push support is confirmed.

## Alternatives considered

- Direct Microsoft Graph was rejected after the Entra application and publisher-verification route was dropped; no shared Azure application is available to APRON.
- Direct Google OAuth was rejected for the initial path because APRON would own the OAuth client, verification, and assessment work that the Shared Google App already provides.
- IMAP or app passwords were rejected because basic authentication does not provide a supported route for the targeted Microsoft mailboxes.
- Forwarding only remains the fallback for customers that cannot use mailbox sync, but it does not replace the Google mailbox integration for pilots that need folder reads.
