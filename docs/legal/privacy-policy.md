# APRON Privacy Policy

Effective 2026-09-09. Published at https://apron.tuiber.com/privacy.

APRON is a procurement negotiation service operated by Ledgercross. This privacy policy explains what information APRON processes, why it processes that information, how long it is retained, and the choices available to customers and users.

## Information we collect

APRON may process the following information when a customer uses the service:

- Buyer-provided documents, including procurement requests, supplier quotes, attachments, line items, and related notes.
- Supplier email content processed on the buyer's behalf, including message headers, message bodies, attachments, and the structured facts extracted from them. APRON only processes email sources that the buyer selects and authorizes for the configured workflow.
- Account and identity information, such as name, work email address, organization or tenant membership, role, authentication identifiers, and records of approvals and other actions taken in the service.
- Technical and audit information needed to operate and protect the service, such as security events, access records, configuration choices, and error details.

Customers decide what procurement documents and supplier communications to provide to APRON. Customers should not provide information that they are not authorized to share.

## How we use information

APRON processes information to provide the procurement negotiation service, including to:

- Ingest and organize buyer-provided procurement documents and supplier communications.
- Extract structured pricing facts and support comparisons, recommendations, approvals, and other procurement workflows.
- Maintain tenant-specific records, evidence, audit trails, and retention settings.
- Authenticate users, enforce access controls, prevent misuse, investigate security events, and maintain the service.
- Communicate with customers about the service, account operations, security, and material changes to this policy.

APRON does not send mail through a customer's Gmail account as part of the Gmail integration. Supplier-facing messages use the channels and approval controls configured for the customer's workflow.

## Google user data

This section applies when a customer connects a Google account to APRON.

APRON requests one Google scope, `https://www.googleapis.com/auth/gmail.readonly`. It grants read-only access to Gmail messages and their metadata. APRON never requests permission to send, modify or delete mail, and never requests access to Google Drive, Contacts or Calendar.

APRON reads only the mailbox folder or label the connecting user selects. It uses what it reads to identify supplier quote messages, extract structured pricing facts from them, and store those facts and the original message as evidence in that customer's own tenant records. Google user data is not used for advertising, is not sold, and is not used to train generalized artificial intelligence or machine learning models.

Google user data is stored encrypted in APRON's production database and object storage, is isolated per tenant, and is deleted according to the customer's configured retention period described below. A customer may disconnect a Google account at any time, which revokes APRON's access token and stops further reading.

Google user data is disclosed only to the subprocessors listed in the [subprocessors documentation](../security/subprocessors.md), which process it solely to operate APRON on the customer's behalf, and to the customer's own authorized users. It is not transferred to any other party except where required by law or where necessary to investigate a security incident.

APRON's use and transfer to any other app of information received from Google APIs will adhere to the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including the Limited Use requirements.

## Retention

Retention is tenant-configurable. The planned default retention period is 365 days, with a minimum of 30 days. The retention behavior and configuration are described in the [retention documentation](../security/retention.md).

When a retention period expires, APRON will delete or de-identify the applicable data in accordance with the tenant's configuration and operational requirements, subject to backups, legal obligations, security investigations, and records that must be retained to establish or defend legal rights. Customers may request deletion or an earlier retention change where the service and applicable obligations permit it.

## Sharing and subprocessors

APRON does not sell personal information or procurement data. APRON may disclose information when needed to provide the service, protect users and the service, comply with law, or complete a corporate transaction, and only with appropriate safeguards.

Service providers that process information for APRON are subprocessors. The current subprocessor list is maintained in the [subprocessors documentation](../security/subprocessors.md). Subprocessors may process information only for the contracted service and according to APRON's instructions and applicable safeguards.

## Security

APRON uses administrative, technical, and organizational measures intended to protect information against unauthorized access, alteration, disclosure, and destruction. No service can guarantee absolute security. Customers are responsible for using appropriate accounts, permissions, and approved data sources.

## Customer and user choices

Customers may manage tenant membership, access permissions, connected sources, and retention settings through the service where those controls are available. Users may ask their organization to correct account information, remove their access, or request assistance with data rights. APRON may need to verify the requester and coordinate with the customer's administrators because the customer controls the procurement data it submits.

## Changes to this policy

APRON may update this policy as the service, legal requirements, or processing practices change. The published page will identify the latest version and its effective date. Material changes will be communicated through appropriate service or account channels where required.

## Contact

For privacy questions or requests, including questions about Google user data, contact the APRON privacy support team at ledgercross.team@gmail.com.
