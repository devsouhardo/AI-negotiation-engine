# IT allow-list and forwarding guide

This guide is for tenant IT administrators configuring supplier email ingestion for APRON.

## Overview

APRON supports supplier email ingestion across several tiers. When direct Google mailbox connection is not available (such as for organizations on Microsoft 365 or Exchange Online, where direct mailbox connection is not supported), email ingestion operates via the forwarding tier.

Your tenant's unique forwarding address is displayed on the [Email Ingestion Setup](/setup/email) screen:
`in+<tenant-key>@ingest.<domain>`

## Setup options

### Option 1: Microsoft 365 / Exchange transport rule

Since direct Microsoft 365 mailbox connection is not offered, configure automated mail flow in Exchange admin center:

1. Sign in to the **Exchange admin center** (admin.exchange.microsoft.com).
2. Navigate to **Mail flow** > **Rules**.
3. Create a new rule: **Add a rule** > **Create a new rule**.
4. Name the rule (e.g. `Forward supplier quotes to APRON`).
5. Under **Apply this rule if**, specify the criteria (e.g., recipient is the procurement shared mailbox, or subject contains quote keywords).
6. Under **Do the following**, select **Bcc the message to** or **Redirect the message to**, and enter your tenant's APRON ingest address (`in+<tenant-key>@<inbound-domain>`).
7. Save and enable the rule.

### Option 2: Google Workspace routing rule

If your organization uses Google Workspace and prefers centralized routing over direct OAuth connection:

1. Sign in to the **Google Admin console** (admin.google.com).
2. Go to **Apps** > **Google Workspace** > **Gmail** > **Routing**.
3. Under **Routing** or **Content compliance**, add a rule that matches incoming supplier emails.
4. Under **Also deliver to**, add your tenant's APRON ingest address.
5. Save the configuration.

### Option 3: User-level forwarding

Individual procurement buyers can configure an automatic forwarding or redirect rule in their desktop or web email client:

- Forward incoming supplier quotes directly to your tenant's APRON ingest address.
- Original sender information is extracted by APRON from the forwarded message body and headers.

## Verification

After creating the mail flow or forwarding rule:
1. Send a test email with a supplier quote attachment to the configured mailbox.
2. Visit the [Email Ingestion Setup](/setup/email) page in APRON to confirm that the manual forward count updates.
