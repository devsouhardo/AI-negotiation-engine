# Gmail OAuth: superseded by Nylas

APRON no longer plans to hold its own Google OAuth client for reading mail. Mailbox access goes through Nylas on its Shared Google App, where the Google project, the OAuth client, the verification and the annual CASA assessment all belong to Nylas. See `docs/integrations/nylas.md`.

This file stays because a real Google project and a real OAuth client already exist, and someone will find them. It records what exists, how that was verified, and what to do with it.

## What exists on Google today

Verified on 2026-09-10 against Google's live endpoints, without console access. The commands are in [How this was verified](#how-this-was-verified) so anyone can re-check.

| Field | Value | State |
| --- | --- | --- |
| GCP project | `apron-508204` (`GOOGLE_CLOUD_PROJECT` in Doppler `stg` and `prd`) | Exists |
| OAuth client | one Web application client, id `521471776383-...apps.googleusercontent.com` | Exists and is live |
| Client secret | Doppler `GOOGLE_OAUTH_CLIENT_SECRET` in `dev`, `stg` and `prd` | Set, and accepted by Google's token endpoint |
| Consent screen | External, requesting `https://www.googleapis.com/auth/gmail.readonly` | Exists |
| App name shown to users | `tuiber.com` | Wrong. The plan called for "APRON by Ledgercross" |
| Support and developer contact | `ledgercross.team@gmail.com` | A gmail.com address, not a mailbox on `tuiber.com` |
| Redirect URI, production | `https://api.apron.tuiber.com/integrations/gmail/callback` | Registered |
| Redirect URI, staging | none | Not registered, and `APP_BASE_URL` is unset in Doppler `stg` |
| Verification | never submitted | Not submitted |
| `GMAIL_ENABLED` | removed from `apps/api/app/config.py`; the Doppler key is now unused | Superseded by `NYLAS_ENABLED` |

The previous version of this file said none of this existed. It was written before the console work happened and was never updated.

## What to do with it

Nothing urgent, and specifically **do not submit verification**. The project stays because `GOOGLE_CLOUD_PROJECT` is also the Vertex AI project used by `app/ai/`, which is unrelated to mailbox access.

Two loose ends worth closing when someone next has console access:

- Delete the unused OAuth client, or fix its app name and support address if it is ever wanted again. A client whose consent screen says `tuiber.com` should not be shown to a buyer.
- Remove `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` from Doppler once the client is deleted. They are no longer read by any code.

## How this was verified

No Google account was used. These check the live client from outside:

```sh
# The client id and secret are a real, live pair: a bad pair returns
# invalid_client, a good pair with a junk code returns invalid_grant.
curl -s -X POST https://oauth2.googleapis.com/token \
  -d "client_id=$GOOGLE_OAUTH_CLIENT_ID" -d "client_secret=$GOOGLE_OAUTH_CLIENT_SECRET" \
  -d 'code=junk' -d 'grant_type=authorization_code' \
  -d 'redirect_uri=https://api.apron.tuiber.com/integrations/gmail/callback'
# expected: {"error":"invalid_grant"}

# Which redirect URIs are registered. prompt=none bounces back to a registered
# URI and errors to accounts.google.com for one that is not.
curl -s -D - -o /dev/null -G 'https://accounts.google.com/o/oauth2/v2/auth' \
  --data-urlencode "client_id=$GOOGLE_OAUTH_CLIENT_ID" \
  --data-urlencode 'redirect_uri=https://api.apron.tuiber.com/integrations/gmail/callback' \
  --data-urlencode 'response_type=code' --data-urlencode 'prompt=none' \
  --data-urlencode 'scope=https://www.googleapis.com/auth/gmail.readonly' | grep -i '^location:'
# expected: a redirect back to the callback with error=interaction_required.
# A base64 authError starting ChVyZWRpcmVjdF91cmlfbWlzbWF0Y2g decodes to
# redirect_uri_mismatch, which means the URI is not registered.
```

The consent screen's app name and support address come from the sign-in page's `data-app-name` and `data-third-party-email` attributes on the same authorize URL.

## Why Gmail direct was dropped

Not because it did not work. The direct path is cheap and keeps APRON's name on the consent screen. It was dropped by a product decision on 2026-09-10 in favour of one client for Gmail, Outlook and IMAP, accepting Nylas branding on the Google consent screen in exchange for never running a CASA assessment. The Outlook half of that rationale lapsed the same day: Microsoft was dropped, so Nylas serves Google only. `docs/integrations/nylas.md` records the trade-off and the facts that cut against it.

## Status log

| Date | Status | Action | By |
| --- | --- | --- | --- |
| 2026-09-10 | superseded | Verified the existing project, client, secret, consent screen and single registered redirect URI from outside. Recorded the wrong app name and gmail.com support address. Verification was never submitted and will not be | Siam |
