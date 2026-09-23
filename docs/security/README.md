# APRON security package

This directory is the customer security package skeleton for APRON. It describes the managed services used to provide the product, the paths customer data follows, the retention controls, and the paperwork templates to review with counsel.

## Package contents

- [Subprocessor register](subprocessors.md): current managed services, regions, data categories, and retention status.
- [Data flow](data-flow.md): the five supported paths for files, email, mailbox sync, extraction, and supplier communication.
- [Retention statement](retention.md): raw-object retention, export, deletion, and records that remain.
- [NDA template](templates/nda.md): mutual confidentiality template with fill-in fields.
- [DPA template](templates/dpa.md): processing terms and security controls with fill-in fields.
- [Managed service change checklist](change-checklist.md): required documentation and notification steps.

## How to send the package

1. Confirm the customer's legal name and address, effective date, tenant region, and raw-data retention setting.
2. Review the subprocessor register against the services enabled for the customer's tenant. The Cloudflare row combines R2, Email Routing, and Email Worker.
3. Complete the NDA and DPA fields, then have customer counsel review both templates before signature.
4. Send the signed paperwork together with the register, data-flow description, retention statement, and any requested vendor terms.
5. Record customer-specific region, retention, and enabled integrations in the tenant onboarding record. Do not describe an integration as enabled until its connection and consent are complete.

The package is a starting point for pilot qualification. It does not claim certification for APRON. Vendor retention, regional availability, and contractual terms must be confirmed for the customer's plan before committing to them.

## Pull request follow-up

- [ ] Adds or replaces a managed service: `docs/security/change-checklist.md` completed

Issue #160, which owns the pull request template, is still open. Move this checkbox to `.github/PULL_REQUEST_TEMPLATE.md` after #160 merges, and keep this README note as the package reference until then.

## CI dependency audits (issue 279)

`.github/workflows/ci.yml`'s `dependency-audit` job runs `pip-audit` on `apps/api` and `pnpm audit --audit-level=high --prod` on the pnpm workspace on every PR and push to `main`. The full workspace audit currently reports high advisories in the email worker's test-only Miniflare chain; that dependency update is tracked in #488.

## GitHub secret scanning and push protection

Enabling these is a repository setting (GitHub Settings > Code security and analysis, or the Advanced Security add-on depending on plan), not something a workflow file or an API token with `push` scope can turn on -- it needs `admin` on the repository. A repo admin should enable both:

- [ ] Secret scanning: on
- [ ] Push protection: on

until then, this line documents the requirement rather than claiming it is done.
