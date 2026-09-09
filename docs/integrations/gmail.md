# Gmail OAuth verification tracking

This page is a planning record for the Gmail OAuth verification work. No Google Cloud project, OAuth consent screen, OAuth client, credential, or verification submission has been created yet.

## Configuration

The following configuration is planned for the production and staging environments. Every value that depends on a live Google Cloud or APRON deployment remains TBD and not yet created.

| Field | Planned value | Current state |
| --- | --- | --- |
| Production GCP project name | `apron-prod` | TBD, not yet created |
| Production GCP project ID | TBD | Not yet created |
| Staging GCP project name | `apron-staging` | TBD, not yet created |
| Staging GCP project ID | TBD | Not yet created |
| Gmail API | Enabled in both projects | TBD, not yet created |
| OAuth consent screen user type | External | TBD, not yet created |
| OAuth consent screen app name | APRON by Ledgercross | TBD, not yet created |
| Support email | A shared mailbox, not a personal address | TBD, not yet created |
| Developer contact email | A shared mailbox, not a personal address | TBD, not yet created |
| Authorized domain | The APRON web domain | TBD, not yet created |
| Homepage URL | The APRON homepage on the authorized domain | TBD, not yet created |
| Privacy policy URL | The APRON privacy policy page on the authorized domain | TBD, not yet created |
| Production redirect URI | `${APP_BASE_URL}/integrations/gmail/callback` for the production environment | TBD, not yet created |
| Staging redirect URI | `${APP_BASE_URL}/integrations/gmail/callback` for the staging environment | TBD, not yet created |
| OAuth client type | Web application | TBD, not yet created |
| OAuth client ID | TBD | Not yet created |
| Requested scope | `https://www.googleapis.com/auth/gmail.readonly` only | TBD, not yet created |

No project ID, client ID, client secret, homepage URL, privacy policy URL, authorized domain, or real redirect URL is recorded here. Any live values will be added only after the corresponding human-controlled setup is complete and secrets will remain outside the repository.

## Justification

APRON reads supplier quote emails from a folder the buyer chooses, extracts structured pricing facts, stores the raw message for the tenant's retention period, and never sends mail through Gmail.

## Test users

Three team addresses will be added after the external consent screen exists and testing mode is enabled. The addresses are intentionally left as placeholders until the team confirms them:

- Team address 1: TBD
- Team address 2: TBD
- Team address 3: TBD

## Status log

| Date | Status | Action | By |
| --- | --- | --- | --- |

No submission has been made yet; this table is filled in as real status changes happen.

## Pilot guidance

Tell a Gmail customer today:

- Use the forwarding tier now. It is the available path while Gmail OAuth verification is pending.
- Gmail sync will be available after the required approval and the live integration work are complete.
- During testing mode, a customer who joins as a test user may see Google's unverified-app warning. This is expected before verification.
- Google's testing mode permits up to 100 test users before verification, so a pilot can use the Gmail path with the warning while approval is pending.

Gmail verification is non-blocking for the pilot. Do not describe the app as configured, verified, or submitted until a human completes those actions and records them in the status log.
