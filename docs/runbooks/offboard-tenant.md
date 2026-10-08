# Offboard a tenant

Offboarding is irreversible. This order preserves the export before the API
data is removed, revokes connected mailbox access, deletes the API tenant, then
removes the Better Auth organization last. The API implementation is in
[`tenant_admin.py`](../../apps/api/app/routers/tenant_admin.py),
[`tenant_export.py`](../../apps/api/app/jobs/tenant_export.py) and
[`tenant_delete.py`](../../apps/api/app/jobs/tenant_delete.py). Do not put
customer names, export contents, tokens or passwords in this repository.

## Preconditions and hold check

- Obtain a written termination request from an authorized customer admin and
  confirm the effective date, retention or legal hold, export recipient and
  deletion scope.
- Use an admin bearer token with the tenant export and delete permissions. The
  token belongs to the tenant in its `org_id` claim. Do not select a tenant
  from an email From header.
- Record `<tenant-id>`, `<tenant-slug>`, `<auth-organization-id>` and every
  connected mailbox id before deleting anything. The API tenant row contains
  the auth organization id, and it cannot be recovered after deletion.
- Confirm the target environment is `<stg>` or `<prd>` and use only its
  matching Doppler and storage config. Never use a production token for a
  staging drill.
- Install `curl`, `jq`, `aws` and `psql` using the vendor instructions for the
  operator's operating system. Use [storage.md](storage.md) for the R2
  endpoint and access-key configuration, without writing values here.

## 1. Stop new intake and disconnect mailboxes

Disable new intake in the customer's operational process and preserve any
records required by the hold. List mailbox connections with the authenticated
tenant admin token:

```sh
curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/mailboxes" | jq .
```

For each connected mailbox, call the real disconnect route. It revokes the
Nylas grant and marks the row `revoked`; a grant that Nylas already dropped is
treated as a successful disconnect. If the mailbox call fails with a provider
error, stop and resolve it before starting deletion.

```sh
curl --fail-with-body --silent --show-error --request DELETE \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/mailboxes/<mailbox-id>"
```

Do not manually delete the `mailbox_connection` row to hide a failed revoke.
The row and its audit event must remain available for the export.

## 2. Request and download the export

The API queues a `tenant_export` job and returns HTTP 202. It does not stream
the archive through the API. The worker writes one JSONL file per tenant table
and a `manifest.json` into a ZIP. Raw document objects are included when their
sizes are known and the total is below 2 GiB; otherwise their storage keys are
listed in the manifest.

```sh
curl --fail-with-body --silent --show-error --request POST \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/tenant/export" | tee <export-enqueue-response.json> | jq .
```

Poll the tenant export list (a JSON array, newest first) until one row has
`status: "completed"`. A completed row has `storage_key`, `manifest_sha256`,
`row_counts` and a temporary `download_url` valid for seven days. The archive
lives under `tenants/<tenant-id>/`, so the delete in step 3 removes it and the
URL stops working: download it first.

```sh
curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/tenant/exports" | tee <exports-response.json> | jq .
```

Download the completed archive from the returned presigned URL. Keep it in an
approved restricted location and verify the ZIP and manifest before deleting
the tenant:

```sh
curl --fail-with-body --silent --show-error --location \
  "<presigned-download-url>" --output '<tenant-export.zip>'
unzip -t '<tenant-export.zip>'
unzip -p '<tenant-export.zip>' manifest.json | jq .
```

Compare each manifest table `sha256` and `row_count` with the archive member,
and confirm that the archive's `tenant_id` is `<tenant-id>`. Do not proceed if
the export is `failed`, older than 24 hours at deletion time, or missing raw
object entries required by the retention decision. The delete endpoint checks
for a completed export created within the last 24 hours and with a storage key.

## 3. Confirm the exact tenant slug

The delete request requires the exact tenant slug in the JSON body. Read it
from the pre-deletion record, not from an email or a display name. A mismatch
returns 422 and no job is queued; a missing fresh export returns 409.

```sh
curl --fail-with-body --silent --show-error --request POST \
  --header 'Authorization: Bearer <admin-jwt>' \
  --header 'content-type: application/json' \
  --data '{"confirm":"<tenant-slug>"}' \
  "https://<api-host>/tenant/delete" | tee <delete-enqueue-response.json> | jq .
```

The expected response is HTTP 202 with a `job_id` and `status: "queued"`.

## 4. Wait for the API delete job

Poll the returned job through the admin jobs endpoint. The job deletes the
tenant-scoped rows in reverse foreign-key order (evidence first), erases the
tenant's `price_observation` rows through `erase_tenant_price_observations()`,
which refuses without a completed export from the last 24 hours, then removes
`membership` and the `tenant` row. Only then does it delete every object under
`tenants/<tenant-id>/` and `t/<tenant-id>/`, and it writes the global
`tenant_deletion_log` row last, in the same transaction. A failed database
step therefore leaves every object in place for the retry. It intentionally
leaves `job` and `audit_log` rows: the runtime role cannot delete the job queue
or the append-only audit trail. Those leftovers are not a failed delete; they
are the immutable audit boundary and must be handled by an authorized
out-of-band data-retention process when a legal erasure requires it.

```sh
curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/jobs/<delete-job-id>" | jq .
```

Poll until the job reports `status: "done"`. A failed attempt goes back to
`queued` with `last_error` set and retries with backoff; after five attempts
it is `dead`. If `last_error` is set, do not rerun the delete blindly. Preserve
the job error, inspect storage and database state, and escalate to the
incident commander and data owner.

## 5. Verify both storage prefixes

Exports live under `tenants/<tenant-id>/` and uploads under
`t/<tenant-id>/doc/<uuid>/...` (`apps/api/app/integrations/storage.py`). The
delete job clears both; confirm it with the matching R2 or MinIO endpoint. The
AWS CLI paginates `list-objects-v2` results.

```sh
aws s3api list-objects-v2 \
  --bucket '<storage-bucket>' \
  --prefix 'tenants/<tenant-id>/' \
  --endpoint-url 'https://<storage-endpoint>' \
  --output json | jq '{key_count: .KeyCount, keys: [(.Contents // [])[] | .Key]}'

aws s3api list-objects-v2 \
  --bucket '<storage-bucket>' \
  --prefix 't/<tenant-id>/' \
  --endpoint-url 'https://<storage-endpoint>' \
  --output json | jq '{key_count: .KeyCount, keys: [(.Contents // [])[] | .Key]}'
```

Both `key_count` values must be `0`. A non-empty prefix means the delete job
did not finish its storage pass or something wrote after it. Stop, confirm
there is no legal hold or concurrent intake, and use the approved storage
deletion process. Only after that approval, delete the validated tenant prefix
and verify it again:

```sh
aws s3 rm 's3://<storage-bucket>/t/<tenant-id>/' \
  --recursive \
  --endpoint-url 'https://<storage-endpoint>'

aws s3api list-objects-v2 \
  --bucket '<storage-bucket>' \
  --prefix 't/<tenant-id>/' \
  --endpoint-url 'https://<storage-endpoint>' \
  --output json | jq -e '(.KeyCount // 0) == 0'
```

Do not use a broad bucket-wide delete or an unexpanded shell variable as the
prefix. Record the command output and operator in the restricted deletion
record.

## 6. Remove the Better Auth organization last

Only after the export, API delete job and both storage checks pass, remove the
organization through Better Auth's organization plugin. The API does not own
the `auth` schema and must not be used for direct SQL deletion there. Use an
owner session cookie and the organization id recorded before step 4:

```sh
curl --fail-with-body --silent --show-error --request POST \
  --cookie 'better-auth.session_token=<owner-session-cookie>' \
  --header 'content-type: application/json' \
  --data '{"organizationId":"<auth-organization-id>"}' \
  "https://<web-host>/api/auth/organization/delete" | jq .
```

The expected result is an HTTP 200 success response from the auth service. If
the owner session has expired, sign in through the approved auth flow and
repeat with a fresh session. Do not run direct SQL against `auth` tables.

The people go with it (#581). The API delete job in step 4 erased each
`app_user` whose only membership was this tenant, through
`erase_orphaned_app_users()`; `row_counts.app_user` in the deletion log says how
many. This delete removes the Better Auth `user`, `session` and `account` rows of
every member with no other organization (`apps/auth/src/offboard.ts`). A person
who still belongs to another tenant or organization keeps their account there.
If the owner session used here has no other organization, it is signed out by
this call; that is expected.

## 7. Notify subprocessors and close access

Record each notification and response in the restricted termination record.
The exact contractual recipient and retention period come from the DPA and
subprocessor register, not from this runbook.

| System | Required evidence |
| --- | --- |
| Nylas | Each mailbox grant was revoked before export or no active mailbox remained. |
| R2 or MinIO | Both `tenants/<tenant-id>/` and `t/<tenant-id>/` list checks returned zero keys. |
| Resend | Customer-specific digest or auth delivery configuration was disabled or removed according to contract. |
| Database | Export archive location, API delete job id, deletion log reference and any retained append-only rows are recorded. |

Revoke any temporary operator access, remove local export copies after the
approved retention period, and preserve only the archive and evidence required
by the DPA, legal hold or retention policy.

## Verification

Offboarding is complete only when all of these have an observable record:

- The export ZIP passes `unzip -t`, its manifest is readable, and its tenant id
  and hashes match the pre-delete record.
- `/tenant/delete` returned 202, the delete job reached `done`, and the
  deletion log reference is recorded.
- Both R2 prefixes returned `key_count: 0` after the final check.
- Better Auth organization deletion returned HTTP 200 after the API tenant was
  removed, and the members with no other organization no longer sign in.
- Subprocessor notifications, retained append-only rows and archive disposal
  are recorded without customer names or secret values.

Dry run on production, 2026-10-04, offboarding the onboarding dry run's test
tenant: export verified (47 tables, hashes and counts matched, raw files
included), the wrong-slug guard returned 422, the delete job failed on
`price_observation` (#576, fixed since v0.1.8), and both prefixes and the auth
organization were cleared after the operator step. The record is in the
[intake checklist](../onboarding/intake-checklist.md#timed-run).
