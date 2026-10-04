# Onboard a tenant

This runbook takes a new organization from signed paperwork to a verified first
tabular import. Start with the canonical [customer intake checklist](../onboarding/intake-checklist.md)
and [sample data request](../onboarding/sample-request.md). Do not put a
customer name, email address, password, token or file contents in this
repository or in the commands below.

The organization's owner provisions the API `tenant` row themselves right
after creating the Better Auth organization (`POST /tenant/provision`, step 3).
No operator SQL is needed. Do not treat a successful Better Auth organization
create as a provisioned tenant until `GET /settings` returns 200.

## Preconditions

- A signed NDA and DPA are recorded, the subprocessor list is sent, and the
  intake checklist has an owner for every blocking item.
- The target `dev`, `stg` or `prd` environment has the matching Doppler config,
  deployed API, auth service and database. Never use production for a trial.
- An initial admin has an authenticated Better Auth session. API calls below
  use a short-lived bearer token in the `<admin-jwt>` placeholder.
- The operator has `curl`, `jq`, `psql`, `openssl`, `uv` and access to the
  target Doppler config. Install missing tools using the operating system's
  package manager and the vendor instructions.

## 1. Complete intake and paperwork

1. Fill in the sign-off block in the intake system using the checklist IDs in
   [intake-checklist.md](../onboarding/intake-checklist.md). Blocking IDs are
   `nda_dpa_signed`, `sample_received`, `region_retention_decided`,
   `mailbox_connected`, `item_master_imported`, `contracts_uploaded`,
   `do_not_cite_reviewed`, `policy_limits_set` and
   `subprocessor_list_sent`. `netsuite_sandbox` is explicitly non-blocking.
2. Decide the mail tier. Use forwarding unless the Nylas environment is
   enabled and the organization has accepted the Google consent screen naming
   Nylas. Microsoft 365 and Outlook use forwarding. See
   [connect-mailbox.md](connect-mailbox.md).
3. Request the sample using [sample-request.md](../onboarding/sample-request.md).
   Use CSV UTF-8 or XLSX and confirm whether prices are tax-inclusive or
   tax-exclusive. Never infer tax convention from the file.

## 2. Create the Better Auth organization

Better Auth owns identity, organizations and memberships. Create the
organization through the web application's `/create-organization` screen as
the new owner. The screen calls the organization plugin's
`organization.create` operation, deriving a lowercase slug from the name, and
then continues to `/provision` (step 3).
The equivalent auth-service endpoint is shown for an operator using a valid
session cookie:

```sh
curl --fail-with-body --silent --show-error \
  --cookie "better-auth.session_token=<owner-session-cookie>" \
  --header 'content-type: application/json' \
  --data '{"name":"<organization-name>","slug":"<tenant-slug>"}' \
  "https://<web-host>/api/auth/organization/create" | jq .
```

Record the returned organization id as `<auth-organization-id>`. It is an
identifier, not a secret. The owner or an admin can later invite members from
the setup screen; roles map to API roles as follows: Better Auth `owner` and
`admin` are APRON `admin`, and `member` is APRON `buyer`.

## 3. Provision the API tenant row

The API resolves a verified JWT's `org_id` against `tenant.auth_org_id`. The
web application's `/provision` screen, shown right after `/create-organization`,
collects the week-one decisions (base currency, region `us` or `eu`, retention
in days, at least 30) and calls `POST /tenant/provision`. Only the
organization's `owner` may call it; an `admin` or `member` gets 403.

The route takes the tenant identity only from the verified JWT's `org_id`. The
body carries the display name and the three settings and nothing else; a body
naming a tenant id, organization id or slug is refused with 422. In one
transaction it creates the `tenant` row with a UUID v7 id, a slug derived from
the name (suffixed if another tenant holds it) and a generated ingest key that
is never returned or audited, the owner's `app_user` and `admin` membership,
and the settings row with the chosen values. It writes `tenant.provision` and
`tenant_settings.update` rows to `audit_log`.

The call is idempotent per organization: a repeat returns 200 with
`"created": false` and the existing tenant and settings, changes nothing, and
writes a `tenant.provision.replay` audit row. Change settings afterwards with
`PUT /settings` (step 4). The equivalent call for an operator holding the
owner's short-lived token:

```sh
curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <owner-jwt>' \
  --header 'content-type: application/json' \
  --data '{"name":"<organization-name>","base_currency":"<ISO-4217-code>","region":"<us|eu>","retention_days":<30-or-more>}' \
  "https://<api-host>/tenant/provision" | jq .
```

The observable result is 201 with `tenant_id`, `slug`, `created: true` and the
chosen settings. Review the row without printing the ingest key:

```sh
doppler run --project apron --config <dev|stg|prd> -- sh -c \
  "psql \"\$DATABASE_URL\" -v ON_ERROR_STOP=1 -c \"SELECT id, name, slug, auth_org_id FROM tenant WHERE auth_org_id = '<auth-organization-id>';\""
```

Never attach an existing tenant to a new organization without an approved
migration decision. The e2e stack's second tenant still comes from
`scripts/seed.py --tenant nordic-test --empty`; a real customer goes through
the route above.

## 4. Provision settings and policy controls

Provisioning created the settings row and the default site. Use an admin
bearer token from the new organization to read them:

```sh
curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/settings" | jq .
```

Set the remaining approved values with the typed settings API. `region` is `us` or `eu`,
`retention_days` is at least 30, `autonomy_level` is 0, 1 or 2, and
`tax_default` is `exclusive`, `inclusive` or `unknown`. The region becomes
locked after the first successful ingestion.

```sh
curl --fail-with-body --silent --show-error --request PUT \
  --header 'Authorization: Bearer <admin-jwt>' \
  --header 'content-type: application/json' \
  --data '{
    "base_currency":"<ISO-4217-code>",
    "region":"<us|eu>",
    "retention_days":<30-or-more>,
    "tax_default":"<exclusive|inclusive|unknown>",
    "digest_enabled":<true-or-false>,
    "autonomy_level":<0|1|2>,
    "won_definition":"<approved-won-definition>",
    "single_site":<true-or-false>,
    "compare_across_sites":<true-or-false>,
    "checklist":{
      "nda_dpa_signed":"done",
      "region_retention_decided":"done",
      "subprocessor_list_sent":"done"
    }
  }' \
  "https://<api-host>/settings" | jq .
```

There is no dedicated policy API or `/policy` route in the current API tree.
The merged policy controls available during onboarding are the settings above,
the `policy_limits_set` checklist item, and the per-supplier `do_not_cite`
field. Admins should confirm `do_not_cite` remains true for each supplier and
may update it through the real supplier endpoint after suppliers exist:

```sh
curl --fail-with-body --silent --show-error --request PATCH \
  --header 'Authorization: Bearer <admin-jwt>' \
  --header 'content-type: application/json' \
  --data '{"do_not_cite":true}' \
  "https://<api-host>/suppliers/<supplier-id>" | jq .
```

Do not mark `policy_limits_set` complete as proof that an unavailable policy
screen exists. Record the approved limits in the restricted intake system and
use the checklist only to track the decision until the policy API is shipped.

## 5. Invite the initial team

From the setup screen, use Better Auth's organization invitation flow for each
approved address. Assign `admin` only to people who need to edit settings,
approve high-risk actions or change supplier citation controls. Assign
`member` to buyers. Verify the membership list shows the expected role before
sharing the web URL. Invitation email delivery requires the auth service's
`RESEND_API_KEY`; if mail is not configured, follow the auth-service outbox
procedure only in local or staging and never expose its links in a ticket.

## 6. Complete the first import

The merged upload and CSV mapping path is direct-to-storage. It does not send
file bytes through the API.

### 6.1 Upload and finalize the file

Use the exact byte count and MIME type for the approved sample. The API has a
50 MiB upload limit and accepts CSV MIME `text/csv` or the XLSX MIME from
`apps/api/app/routers/uploads.py`.

```sh
curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  --header 'content-type: application/json' \
  --data '{"filename":"<sample.csv>","mime":"text/csv","size":<byte-count>}' \
  "https://<api-host>/uploads" > <upload-response.json>

UPLOAD_URL="$(jq -r '.upload_url' <upload-response.json)"
STORAGE_KEY="$(jq -r '.storage_key' <upload-response.json)"
curl --fail-with-body --silent --show-error --request PUT \
  --header 'Content-Type: text/csv' \
  --upload-file '<sample.csv>' \
  "$UPLOAD_URL"

curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  --header 'content-type: application/json' \
  --data '{"storage_key":"'"$STORAGE_KEY"'","filename":"<sample.csv>","source":"upload"}' \
  "https://<api-host>/documents" > <document-response.json>
DOCUMENT_ID="$(jq -r '.id' <document-response.json)"
```

The observable result is a 200 response from the storage PUT and a 201
response from `/documents` containing a document id and `status: "received"`.
Keep `<upload-response.json>` and `<document-response.json>` outside the repo,
or remove them after the IDs are recorded without file contents.

### 6.2 Inspect columns and create a mapping

Fetch the detected columns and three sample rows. The target names and required
fields come from the real template validator in
`apps/api/app/services/import_mapping.py`:

- PO required targets: `po_number`, `ordered_at`, `supplier_name`,
  `description`, `quantity`, `unit_price`.
- Invoice required targets: `invoice_number`, `issued_at`, `supplier_name`,
  `description`, `quantity`, `unit_price`.
- Item master required targets: `supplier_name`, `description`.

Optional targets include supplier SKU, currency, tax fields, site and pack
fields according to the template. Do not silently map a column with a similar
name. Confirm the tax convention explicitly. `per_row` requires the
`tax_included` column; `inclusive` without `tax_rate` is accepted but rows
remain tax-unresolved.

```sh
curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/documents/$DOCUMENT_ID/columns" | jq .

curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  --header 'content-type: application/json' \
  --data '{
    "name":"<mapping-name>",
    "template":"po",
    "column_map":{
      "po_number":"<po-number-column>",
      "ordered_at":"<order-date-column>",
      "supplier_name":"<supplier-column>",
      "description":"<description-column>",
      "quantity":"<quantity-column>",
      "unit_price":"<unit-price-column>",
      "currency":"<currency-column>",
      "tax_included":"<tax-included-column>",
      "tax_rate":"<tax-rate-column>",
      "site":"<site-column>"
    },
    "tax_convention":"<exclusive|inclusive|per_row>",
    "currency_default":null,
    "site_default":null
  }' \
  "https://<api-host>/import-mappings" > <mapping-response.json>
MAPPING_ID="$(jq -r '.id' <mapping-response.json)"
```

If the uploaded file's headers do not match the mapped source names, the API
returns a typed 422 listing `missing_required` or `unknown_columns`. Correct
the mapping and do not bypass that validation.

### 6.3 Start and verify the import

```sh
curl --fail-with-body --silent --show-error \
  --request POST \
  --header 'Authorization: Bearer <admin-jwt>' \
  --header 'content-type: application/json' \
  --data '{"document_id":"'"$DOCUMENT_ID"'","mapping_id":"'"$MAPPING_ID"'"}' \
  "https://<api-host>/imports" > <import-response.json>
IMPORT_ID="$(jq -r '.id' <import-response.json)"

curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/imports/$IMPORT_ID" | jq .
```

Poll the last command until `status` is `completed` or `failed`. The report's
observable fields are `counts.rows`, `counts.inserted`, `counts.updated`,
`counts.skipped`, `counts.rejected`, `by_reason`, `started_at`, `finished_at`
and `duration_ms`. If `counts.rejected` is nonzero, download the generated
rejected CSV and review the deterministic reasons:

```sh
curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/imports/$IMPORT_ID/rejected.csv" \
  --output <rejected.csv>
```

The first import also locks the tenant region. Confirm the final settings and
checklist state:

```sh
curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/settings" | jq .
```

## 7. Digest boundary

The settings API persists `digest_enabled`, but the current API tree has no
digest route or digest job to execute a first digest. Do not claim that a first
digest was sent. Leave the setting at the approved value, record this
code-defined boundary in the onboarding record, and hand off to the issue that
implements the digest sender. A verified first import is the final executable
step in this runbook today.

## Verification

On completion, retain the HTTP outputs or restricted links showing:

- `/settings` returned 200 with the approved settings and checklist states.
- `/documents/<document-id>/columns` returned the detected columns and sample.
- `/imports/<import-id>` reached `completed` with counts and no unexplained
  rejections.
- A second `GET /settings` still returns 200 and shows the region lock after
  ingestion.

This runbook was not executed or timed against a live staging environment in
this code-only slice.
