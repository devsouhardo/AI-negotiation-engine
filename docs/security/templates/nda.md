## Fields

- `{{CUSTOMER_LEGAL_NAME}}`: customer's full legal name.
- `{{CUSTOMER_ADDRESS}}`: customer's legal notice address.
- `{{EFFECTIVE_DATE}}`: date on which the agreement becomes effective.
- `{{REGION}}`: APRON processing region for the customer tenant.
- `{{RETENTION_DAYS}}`: agreed raw email and file retention period in days.
- `{{SIGNATORY_NAME}}`: authorized signatory's name.
- `{{SIGNATORY_TITLE}}`: authorized signatory's title.

## Mutual non-disclosure agreement

This document is a template, not legal advice, review by counsel before first use.

This Mutual Non-Disclosure Agreement is effective on `{{EFFECTIVE_DATE}}` between Ledgercross AI Procurement Negotiator ("APRON") and `{{CUSTOMER_LEGAL_NAME}}`, whose address is `{{CUSTOMER_ADDRESS}}`. Each party may disclose Confidential Information to the other party for evaluating, onboarding, and operating the APRON procurement service.

### 1. Confidential information

Confidential Information means non-public information disclosed in any form that is marked confidential or that a reasonable person would understand to be confidential. It includes identity, supplier contact information, commercial documents, prices, email content, product plans, security materials, credentials, and business information. Information already lawfully known, independently developed without use of the other party's information, received lawfully without a duty of confidence, or publicly available without breach is not Confidential Information.

### 2. Use and protection

The receiving party will use Confidential Information only for the purpose described above, limit access to people who need it for that purpose, and protect it with reasonable administrative, technical, and physical safeguards. The receiving party will not disclose Confidential Information except to personnel and professional advisers who are bound by confidentiality duties at least as protective as this Agreement, or as required by law after giving notice where legally permitted.

### 3. APRON processing boundary

For customer information processed by APRON, the agreed processing region is `{{REGION}}`. Raw email and files are targeted for deletion after `{{RETENTION_DAYS}}` days, subject to the retention statement and any signed data processing terms. APRON will not use customer information for cross-customer benchmarking. Tenant isolation is a contractual and technical boundary.

### 4. Security incident

Each party will notify the other without undue delay after confirming unauthorized access to the other party's Confidential Information and will reasonably cooperate to contain and investigate the incident. The parties will provide any legally required notices separately.

### 5. Return and deletion

On written request or termination, the receiving party will return or delete Confidential Information that it controls, subject to legal retention, backups, and records needed to demonstrate compliance. APRON's deletion process, export-before-delete step, and records that remain are described in [retention.md](../retention.md).

### 6. Term and signatures

This Agreement begins on `{{EFFECTIVE_DATE}}` and remains in effect while the parties exchange Confidential Information. Confidentiality obligations continue for five years after the last disclosure, and trade-secret obligations continue for as long as the information remains a trade secret under applicable law.

For `{{CUSTOMER_LEGAL_NAME}}`:

- Name: `{{SIGNATORY_NAME}}`
- Title: `{{SIGNATORY_TITLE}}`
- Address: `{{CUSTOMER_ADDRESS}}`
- Date: `{{EFFECTIVE_DATE}}`

For APRON:

- Name: `{{SIGNATORY_NAME}}`
- Title: `{{SIGNATORY_TITLE}}`
- Date: `{{EFFECTIVE_DATE}}`
