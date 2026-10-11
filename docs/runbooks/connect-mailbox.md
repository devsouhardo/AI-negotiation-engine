# Connect a Google mailbox

APRON's current mailbox path is Nylas v3 with the Shared Google App. Read
[`docs/integrations/nylas.md`](../integrations/nylas.md) before starting. It is
the authoritative record for the Nylas account, connector, redirect URI,
scope, consent wording and status. This runbook does not make mailbox sync
available by itself: until delivery `dev` and `prd` hold our Nylas Sandbox
app's keys, and `NYLAS_ENABLED` remains `false` in production until the
customer-owned account from the `## Handover` section of nylas.md exists.

## Customer conversation

Before opening a consent screen, tell the customer exactly what is supported:

- APRON can read a Google mailbox through Nylas only when the target
  environment has a configured Nylas Google connector and `NYLAS_ENABLED=true`.
- The Google consent screen names Nylas because Nylas owns the Shared Google
  App OAuth client, Google verification and CASA assessment. This is expected,
  not a redirect to an unrelated application.
- Access is read only. APRON stores the Nylas `grant_id`, mailbox address,
  selected folder, cursor and sync status. It does not store a Google access or
  refresh token.
- The customer chooses one folder or Gmail label, and APRON reads only that
  folder. Google's `gmail.readonly` permission itself covers the whole
  mailbox; the one-folder limit is APRON's behaviour, so say so plainly.
- Microsoft 365 and Outlook.com are not offered. APRON has no shared Entra app
  and Microsoft basic authentication is disabled. Those customers use the
  forwarding tier.

If the customer does not accept the Nylas name, one-folder scope or Google-only
limitation, stop and use forwarding. Do not promise a whitelabel consent page,
Microsoft connector or IMAP workaround.

## Preconditions

- The Nylas application is created in the US region, the annual Pro plan and
  Accelerator add-on (Shared Google App) are active, and the Google connector uses only
  `gmail.readonly`, as specified in [nylas.md](../integrations/nylas.md).
- The redirect URI for this environment is registered as
  `https://<web-host>/integrations/mailbox/callback` in Nylas.
- `NYLAS_CLIENT_ID` and `NYLAS_API_KEY` are in the matching `apron` Doppler
  `prd` config, and `NYLAS_ENABLED=true` has not been set before the
  connector and redirect checks pass. Keep the API key out of all commands.
- An admin has a valid APRON session and can open `/setup/mailboxes`.
- `curl` and `jq` are installed for API verification. Install `jq` with
  `brew install jq` on macOS or `sudo apt-get install -y jq` on Debian or
  Ubuntu if needed.

## 1. Complete the Nylas handover

The customer's Nylas account owner performs these steps once per environment
(`docs/integrations/nylas.md`, `## Handover`; development does not buy Nylas):

1. Create the Nylas application in the US region and record its client id in
   the approved secret manager.
2. Buy the annual Pro plan and the Accelerator add-on (Shared Google App).
3. Create the Google connector, enable **Use Nylas Google OAuth Credentials**,
   and select only the `gmail.readonly` scope.
4. Register the environment's hosted-auth redirect URI:
   `https://<web-host>/integrations/mailbox/callback`.
5. Store `NYLAS_CLIENT_ID` and `NYLAS_API_KEY` in Doppler `prd` using
   the procedure in [rotate-secrets.md](rotate-secrets.md). Never paste the
   API key into a shell argument, issue, log or screenshot.
6. Set `NYLAS_ENABLED=true` only for the environment being verified, once
   steps 1 to 5 are done: the mailbox routes and the 5-minute sync stay off
   without it. If the verification below fails, set it back to `false`.

The repository currently has no Nylas account or end-to-end mailbox status to
claim. Do not skip this console boundary because the API code already exists.

## 2. Start the connection

Sign in as the tenant admin and open the web route `/setup/mailboxes`. Click
**Connect a Google mailbox**. The UI calls `POST /mailboxes/connect` with
`{"provider":"google"}`. The API builds the Nylas hosted-auth URL using the
configured `WEB_BASE_URL`, redirect path and a random state value. The browser
then leaves APRON for the Nylas hosted-auth page.

For an API-level smoke check with an APRON bearer token, the same route is:

```sh
curl --fail-with-body --silent --show-error --request POST \
  --header 'Authorization: Bearer <admin-jwt>' \
  --header 'content-type: application/json' \
  --data '{"provider":"google"}' \
  "https://<api-host>/mailboxes/connect" | jq .
```

The response contains `auth_url`, `state` and `redirect_uri`. Open only the
returned `auth_url` in the same browser session. Do not copy the URL into a
ticket because it contains a one-time state value and provider parameters.

## 3. Complete consent and choose one folder

1. On the Nylas hosted-auth screen, confirm that the consent page names Nylas
   and that the requested permission is read only for Gmail.
2. Sign in with the customer's Google account and approve the requested access.
3. After Nylas redirects to `/integrations/mailbox/callback`, the APRON web app
   checks the round-tripped state in the same browser session and forwards the
   authorization `code` to `POST /mailboxes/callback` with the admin's own
   bearer token. The API takes the tenant from the verified JWT, never from the
   callback body.
4. On the Mailboxes screen, click the connected mailbox's **Choose a folder**
   control. Choose the one folder or Gmail label containing supplier messages.
   The UI calls `GET /mailboxes/<mailbox-id>/folders`, then
   `PATCH /mailboxes/<mailbox-id>` with the selected `folder_id` and name.
5. Confirm that the displayed folder is the intended one. Changing folders
   clears the Nylas cursor and starts paging that folder from the beginning.

The callback endpoint shape, if a controlled API client is needed, is:

```sh
curl --fail-with-body --silent --show-error --request POST \
  --header 'Authorization: Bearer <admin-jwt>' \
  --header 'content-type: application/json' \
  --data '{"code":"<one-time-nylas-code>","state":"<browser-state>"}' \
  "https://<api-host>/mailboxes/callback" | jq .
```

Use the browser flow for a real connection. Never reuse a code or treat the
callback's optional `state` field as a tenant selector.

## 4. Verify the connection and first message

The API returns mailbox metadata but never returns `grant_id`. Check that the
row is connected, has a folder and has no error:

```sh
curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/mailboxes" | jq .
```

The observable mailbox result is `provider: "google"`, `status: "connected"`,
non-null `folder_id` and `folder_name`, and `last_error: null`. Every 5
minutes the worker queues a `mailbox.sync` job for each connected mailbox with
a folder. It pages the selected folder and queues one idempotent `email.ingest`
job per new message, which fetches that message's raw MIME and files it as a
`gmail` source document. Wait at least 5 minutes, then verify the mailbox and
documents list:

```sh
curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/mailboxes" | jq .

curl --fail-with-body --silent --show-error \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/documents?source=gmail&limit=50&offset=0" | jq .
```

A successful first-message check has a mailbox `last_synced_at` timestamp and
a `gmail` source document or a documented empty-folder result. Inspect
`last_error` if the mailbox status changes to `error`. There is no public
manual-sync route in the current API, so do not invent one or enqueue a job by
editing the database.

## Common errors

| Symptom | Meaning and action |
| --- | --- |
| `feature_disabled` or “Mailbox sync is off” | `NYLAS_ENABLED` is false or the environment is not configured. Check Doppler and the Nylas handover steps; do not enable it before the connector is ready. |
| Connect response is 502 | The API could not reach Nylas or Nylas rejected the request. Check `NYLAS_API_URI`, connector state and the API logs without exposing the key. Retry only after the cause is understood. |
| Consent screen names an unexpected app | Stop. Do not approve. Confirm the browser opened the Nylas hosted-auth URL and the Shared Google App is the selected connector. |
| Callback reports a state mismatch | Keep the same browser session, restart from `/setup/mailboxes` and use a fresh connect response. Never paste a callback code into another session. |
| Folder list is empty | Confirm the Google grant succeeded and the selected account has labels or folders. If Nylas returns an error, inspect the restricted provider request record. |
| Mailbox status is `error` | The sync job recorded a provider failure. `last_error` names the Nylas operation, HTTP status, Nylas error type and request id; quote the request id to Nylas support. If the grant is expired or revoked, disconnect and reconnect through this runbook. |
| A Microsoft 365 or Outlook customer asks to connect | Explain that Microsoft is not offered. Set up forwarding instead. |

## Microsoft 365 and Outlook forwarding

Do not offer Nylas Microsoft, direct Microsoft Graph, IMAP basic auth or an app
password. Use the forwarding tier from the intake checklist. Give the customer
the tenant-specific address `in+<ingest-key>@ingest.<domain>` through the
approved secure channel, ask them to forward one supplier message, and verify
that it appears as an email-source document. Never put the ingest key in this
repository or in a public ticket.

If a forwarded message does not appear, check the inbound-email HMAC and
delivery records with the incident runbook. Do not infer tenant identity from
the message's From header.

## Disconnect or rollback

If the customer withdraws consent or the connection is incorrect, use the
**Disconnect** control on `/setup/mailboxes`. The API calls Nylas to revoke the
grant, marks the row `revoked` and clears its cursor. The same operation is:

```sh
curl --fail-with-body --silent --show-error --request DELETE \
  --header 'Authorization: Bearer <admin-jwt>' \
  "https://<api-host>/mailboxes/<mailbox-id>"
```

If Nylas already removed the grant, a 404 from Nylas is treated as a successful
disconnect by APRON. Other provider failures return an error and must be
resolved before claiming the grant was revoked.

## Verification record

```text
Environment: <stg or prd>
Tenant id: <tenant-id>
Operator: <role or name>
Nylas application and connector change: <restricted provider record>
Redirect URI verified: <yes or no>
Consent screen named Nylas: <yes or no>
Folder selected: <folder name, no message contents>
Mailbox status: <connected|error|revoked>
First sync observed UTC: <yyyy-mm-dd hh:mm>
Email-source document observed: <yes or no>
```

This runbook was not executed or timed against a live staging environment in
this code-only slice.
