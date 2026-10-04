# Customer intake checklist

## Decisions

| Decision | Default | Options | Lands in | Owner | Status |
| --- | --- | --- | --- | --- | --- |
| Pilot mail platform | Forwarding for every pilot. Google mailbox sync only once `NYLAS_ENABLED` is true for the environment. | Manual forward, IT allow-list of the inbound domain, shared mailbox, Google mailbox sync | not stored (mailbox connection) | Account owner | Confirm at intake |
| First ERP | NetSuite; CSV remains universal fallback. | NetSuite, CSV, XLSX | not stored (import mapping) | Account owner | Pending, not blocking |
| Tax convention | Assume exclusive only after customer mapping confirms it. | Exclusive after mapping confirmation, inclusive after mapping confirmation | tax_default | Customer admin | Confirm during mapping |
| Tenant currency | One base currency per tenant; manual FX fallback outside supported source. | ISO 4217 base currency, manual FX fallback | base_currency | Customer admin | Confirm at intake |
| Buyer count | 1 to 5 buyers and one admin for initial pilots. | 1 to 5 buyers, one admin | not stored (tenant membership) | Customer admin | Confirm at intake |
| Site structure | One entity initially; optional site field. | One entity, optional site field | single_site | Customer admin | Confirm at intake |
| Won definition | Supplier-written confirmation; manual agreed price allowed with buyer evidence. | Supplier-written confirmation, manual agreed price with buyer evidence | won_definition | Procurement lead | Confirm at intake |
| Retention | 365 days default; minimum 30 days where policy permits. | 30 days minimum where policy permits, 365 days default | retention_days | Customer admin | Confirm before import |
| Data residency | Default US; region-pinned tenant configuration where required. | US default, required pinned region | region | Customer admin | Confirm before import |
| Autonomy | Human sends supplier messages in MVP. | Human sends, bounded autonomy after approval | autonomy_level | Procurement lead | Confirm at intake |
| Supplier pricing confidentiality | Do not cite unless explicitly permitted. | Do not cite, cite when explicitly permitted | not stored (per supplier do_not_cite) | Procurement lead | Confirm per supplier |
| Weekly digest | Enabled by default. | Enabled, disabled | digest_enabled | Customer admin | Confirm at intake |
| Cross-customer benchmark | Not in MVP or roadmap until legal review. | Not available pending legal review | not stored (refused pending legal review) | Ledgercross | Not available |

## Paperwork

1. Send the NDA using the template owned by #173.
2. Send the DPA with the subprocessor register attached. The templates and register remain owned by #173; do not duplicate them here.
3. Have the customer return signed copies of the NDA and DPA.
4. Record the signed-copy date in the sign-off block, then mark `nda_dpa_signed` and `subprocessor_list_sent`.
5. Confirm that export and deletion on termination are available through #177. Retention is enforced by the daily job from #176.

## Mail ingestion tier

- **Google mailbox sync:** Connect the customer's Google mailbox through Nylas, read only, one folder. Choose this only when `NYLAS_ENABLED` is true for the environment and the customer accepts that the Google consent screen names Nylas. Microsoft 365 and Outlook mailboxes cannot be connected: those customers use forwarding.
- **IT allow-list of inbound domain:** Ask IT to allow-list the inbound domain. Choose this when direct mailbox access is restricted but inbound routing is approved.
- **Manual forward:** Have a buyer forward supplier messages. Choose this when the customer needs the fastest fallback with no integration approval.
- **Shared mailbox:** Route supplier messages to a shared mailbox. Choose this when the procurement team already manages supplier mail centrally.

Proof artifact: forward one supplier email to `in+<ingest_key>@ingest.<domain>` and confirm it appears in the documents list.

Google mailbox connection is live via Nylas behind `NYLAS_ENABLED`; the NetSuite sandbox remains pending, not blocking, and no pilot waits for it.

## ERP path

Request the NetSuite sandbox, but no pilot waits for it. NetSuite is pending, not blocking. Use a CSV or XLSX export as the path for the first import.

## Sample data

Use the [sample request](sample-request.md) to ask for the initial export. Import the sample through the mapping screen, where the tax convention is confirmed. The tax convention is never assumed.

## Checklist ids

| ID | Human label | Blocks import |
| --- | --- | --- |
| `nda_dpa_signed` | NDA / DPA signed | Yes |
| `sample_received` | 100-line PO sample received | Yes |
| `region_retention_decided` | Region and retention decided | Yes |
| `mailbox_connected` | Mailbox connected or forwarding confirmed | Yes |
| `netsuite_sandbox` | NetSuite sandbox | No |
| `item_master_imported` | Item master imported (CSV) | Yes |
| `contracts_uploaded` | Contracts uploaded | Yes |
| `do_not_cite_reviewed` | Do-not-cite reviewed per supplier | Yes |
| `policy_limits_set` | Policy limits set | Yes |
| `subprocessor_list_sent` | Subprocessor list sent | Yes |

## Sign-off

- Tenant slug: ______________________________
- Region: ___________________________________
- Retention days: ____________________________
- Base currency: _____________________________
- Mail tier: _________________________________
- Admin name: ________________________________
- Date: ______________________________________

## Timed run

Target: under one hour of our time per tenant, excluding customer waits.

| Date | Environment | Run | Our time | Result |
| --- | --- | --- | --- | --- |
| 2026-10-04 | production v0.1.7, test tenant offboarded after | [onboard-tenant.md](../runbooks/onboard-tenant.md) steps 2 to 8 through the API, 100-line PO sample | 9.5 min (import itself 2.9 s) | Not clean. Owner email verified by SQL because `RESEND_API_KEY` is blank (#574); forwarding checked by a signed POST to `/ingest/email` because the ingest domain has no MX (#575); invitation and test digest not delivered (#574). Import matched the sample: 100 rows, 0 rejected, one known price checked. |
| 2026-10-04 | same tenant | [offboard-tenant.md](../runbooks/offboard-tenant.md) | 12.5 min | Delete job failed on `price_observation` foreign keys until an operator removed those rows (#576). |

Rerun onboarding once #574 and #575 are closed; a run with no workaround is the one that counts.
