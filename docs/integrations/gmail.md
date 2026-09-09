# Gmail OAuth verification tracking

Record of the Google OAuth app used for the Gmail read scope. Nothing on the Google side exists yet; the console steps are listed under Configuration and take about half an hour once. Everything in the repo (privacy page, docs, env names) is done.

Cost: GCP projects, the Gmail API, the consent screen and OAuth clients are free. The only cost is the verification work itself and, for a restricted scope, the CASA security assessment. Both are per project, so APRON uses one Google project for everything (Vertex AI and OAuth) and one OAuth client that carries both redirect URIs. There is no staging project.

## Configuration

| Field | Value | State |
| --- | --- | --- |
| GCP project | the project in `GOOGLE_CLOUD_PROJECT` (Doppler `stg` and `prd`, same value); create it as `apron` if it does not exist yet | Not yet created |
| Gmail API | enabled in that project | Not yet enabled |
| Consent screen user type | External, publishing status Testing until Google approves | Not yet created |
| App name | APRON by Ledgercross | |
| Support email and developer contact | a shared Ledgercross mailbox, not a personal address | |
| Authorized domain | `tuiber.com` | |
| Homepage URL | `https://apron.tuiber.com` | Live, returns 200 (`apps/web` on Dokploy, `infra/dokploy/web.compose.yml`) |
| Privacy policy URL | `https://apron.tuiber.com/privacy` | Live, returns 200. Static route `apps/web/src/routes/privacy.tsx`, text from `docs/legal/privacy-policy.md` |
| OAuth client | one client, type Web application | Not yet created |
| Redirect URIs | `${APP_BASE_URL}/integrations/gmail/callback` for staging and for production, both on the same client | |
| Client id and secret | Doppler `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` in `stg` and `prd` (same values) | Names exist, values empty |
| `GMAIL_ENABLED` | `false` everywhere until Google approves and the Gmail path ships | Set |
| Scope | `https://www.googleapis.com/auth/gmail.readonly` only | |

### Console checklist (human, once)

1. `gcloud auth login`, then `gcloud projects create apron` (skip if `GOOGLE_CLOUD_PROJECT` already names a project) and `gcloud services enable gmail.googleapis.com --project apron`. Put the project id into Doppler `GOOGLE_CLOUD_PROJECT` for `stg` and `prd`.
2. Console, APIs and Services, OAuth consent screen: External, the fields above, scope `gmail.readonly`, one test user (see Test users). Screenshot to `docs/integrations/screenshots/gmail-consent-screen.png`.
3. Credentials, Create OAuth client, Web application, both redirect URIs. `doppler secrets set GOOGLE_OAUTH_CLIENT_ID GOOGLE_OAUTH_CLIENT_SECRET --project apron --config stg`, then the same for `prd`. Never paste the values anywhere else.
4. Record an unlisted demo video: sign in, consent, folder choice, a supplier email in the documents list. Until the Gmail path exists, show the consent flow and the mock documents screen and say so in the submission.
5. Submit for verification with the Justification below verbatim. Add a `submitted` row to the Status log with Google's case id (the id only, not the email). Screenshot to `docs/integrations/screenshots/gmail-verification-submitted.png`.

## Justification

APRON reads supplier quote emails from a folder the buyer chooses, extracts structured pricing facts, stores the raw message for the tenant's retention period, and never sends mail through Gmail.

## Test users

One test user is enough to exercise the consent flow in testing mode: the shared Ledgercross mailbox that is also the support email. Add a teammate's existing Google account by address when a second tester is needed. Do not create new Gmail accounts for this.

Plus addresses do not help here. `name+tag@gmail.com` is the same Google account as `name@gmail.com`, so it cannot be listed as a separate test user and cannot sign in as one. Plus addressing is useful for the forwarding tier (one inbox, many forwarding addresses), not for OAuth.

Automated tests never touch a real Google account: the Gmail scaffold in issue 222 runs against recorded responses.

- Test user 1: the shared mailbox, address TBD

## Status log

| Date | Status | Action | By |
| --- | --- | --- | --- |

Filled in as real status changes happen. No submission has been made yet.

## Pilot guidance

Tell a Gmail customer today:

- Use the forwarding tier now. It is the available path while Gmail OAuth verification is pending.
- Gmail sync arrives after Google approves the app and the Gmail path ships.
- A customer added as a test user before approval sees Google's unverified-app warning. This is expected. Google allows up to 100 test users in testing mode.

Gmail verification never blocks a pilot. Do not describe the app as configured, verified or submitted until the status log says so.
