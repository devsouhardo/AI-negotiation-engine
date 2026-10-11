# Nylas mailbox integration

APRON reads buyer mailboxes through Nylas v3 instead of talking to Gmail and Microsoft Graph directly. This file is the record of that decision, the configuration it needs, and the handover steps that the customer's Nylas account owner does.

## Decision

Use Nylas with the **Shared Google App** for Google mailboxes. Nylas sells it as the **Accelerator add-on**, which only the annual Pro plan (or an Enterprise contract) can buy.

On the Shared Google App, Nylas owns the Google Cloud project, the OAuth client, the Google verification and the annual CASA security assessment. APRON holds no Google OAuth credentials for reading mail, and there is no CASA assessment on APRON's side. The price is that the buyer's consent screen says **Nylas**, not APRON, and the flow cannot be whitelabelled onto an APRON hostname.

The decision was made on 2026-09-10 with the trade-off stated. Three facts are worth carrying because they are easy to misremember:

- **Microsoft is not offered.** There is no shared Azure app, so a Nylas Microsoft connector would need APRON's own Entra app registration plus Microsoft publisher verification, which itself needs a verified Microsoft AI Cloud Partner Program account. That work was dropped by product decision on 2026-09-10, which makes Nylas Google only for APRON. IMAP is not a way round it either: Microsoft disabled basic authentication in Exchange Online, so an app password cannot reach an M365 or Outlook.com mailbox. M365 and Outlook customers use the forwarding tier.
- **CASA is cheaper than the old docs implied.** Lab-verified AL1 runs roughly 675 to 3,000 USD per app per year (TAC Security, Leviathan published rates), not the 15k to 75k figure Google published in 2019 and vendors still quote. The self-scan tier is deprecated. This is what the Shared Google App is being bought instead of.
- **Nylas is a subprocessor, not plumbing.** It holds the provider OAuth tokens for every connected mailbox, and its own subprocessor list carries about 45 entries including several model vendors. Its EU region is physically in London. See `docs/security/subprocessors.md`.

## Configuration

| Field | Value | State |
| --- | --- | --- |
| Nylas application | one application for APRON, US region (`https://api.us.nylas.com`) | Customer's: not yet created. Until delivery, `dev` and `prd` use our Nylas Sandbox app, whose Google connector runs on Nylas's own sandbox OAuth client |
| Plan | annual Pro, which the Accelerator add-on requires | Not yet bought |
| Accelerator add-on (Shared Google App) | enabled on the Google connector | Not yet bought |
| Google connector | scope `https://www.googleapis.com/auth/gmail.readonly` only, selected in the Nylas dashboard | Not yet created |
| Microsoft connector | Not offered. Needs APRON's own Entra app, dropped 2026-09-10 | Will not be created |
| Hosted auth redirect URI | `${WEB_BASE_URL}/integrations/mailbox/callback` for each environment | Production's is registered on the Sandbox app |
| `NYLAS_CLIENT_ID` | Doppler `dev` and `prd` | Sandbox app's value, `[SWAP AT DELIVERY]` |
| `NYLAS_API_KEY` | Doppler `dev` and `prd` | Sandbox app's value, `[SWAP AT DELIVERY]` |
| `NYLAS_API_URI` | `https://api.us.nylas.com`, the code default | Set in code |
| `NYLAS_ENABLED` | `false` everywhere until a connector exists; set `true` per environment in Handover step 4. The mailbox routes and the 5-minute sync are off while it is false | Default in code |

## Handover

The Nylas account belongs to the customer, not to development. Nylas holds the Google OAuth tokens for every connected mailbox, which makes it the customer's subprocessor, so the account, the contract and the annual bill are in the customer's name. Development does not buy Nylas: the code ships tested against a faked Nylas API and switched off behind `NYLAS_ENABLED=false`, and nothing else in APRON depends on it. Mail comes in through forwarding until these steps are done. Issue #342 tracks them.

The customer's Nylas account owner does this once, with the developer on hand:

1. Create the Nylas application in the US region. Buy the annual Pro plan and the Accelerator add-on, which is what gives the Google connector Nylas's shared OAuth credentials. Both are required; the add-on is not sold on Free or on monthly Pro. Nylas is moving plans to Essentials, Pro and Enterprise, so confirm the add-on's name and price with Nylas sales.
2. Create the Google connector, turn on **Use Nylas Google OAuth Credentials**, and select only `gmail.readonly`. Register the hosted-auth redirect URI `${WEB_BASE_URL}/integrations/mailbox/callback` for each environment (production today: `https://apron.tuiber.com/integrations/mailbox/callback`).
3. Create the API key. `doppler secrets set NYLAS_CLIENT_ID NYLAS_API_KEY --project apron --config prd`. Never paste the key anywhere else.
4. Set `NYLAS_ENABLED=true` for that environment, then connect one real mailbox end to end and confirm the folder list and one synced message (the sync runs every 5 minutes; `docs/runbooks/connect-mailbox.md`). If it fails, set the flag back to `false`. Add a row to the Status log.

No code change is part of this. One known risk: the Google-only calls have never run live. The read calls have (Status log, 2026-10-11), but the hosted-auth code exchange and the folder list under `gmail.readonly` alone are still our reading of the docs, so the first Google connection can surface a small bug, as the live Gemini API did with a schema that passed every test (#529). If the folder list fails on `gmail.readonly`, add `https://www.googleapis.com/auth/gmail.labels` to the connector and to `_GOOGLE_SCOPE`. Plan a short fix window after the customer's account exists.

## Redirect and tenant safety

Nylas redirects the buyer's browser to `${WEB_BASE_URL}/integrations/mailbox/callback`. The web app forwards the code to `POST /mailboxes/callback` with the caller's own bearer token, and the API takes the tenant from that token. The tenant is never read from the callback payload, so a code obtained elsewhere cannot attach a mailbox to another tenant. The `state` value round-trips for the web app's own CSRF check.

## What APRON stores

Only the Nylas `grant_id`, the buyer's mailbox address, the chosen folder, a page cursor and the sync status. No provider access or refresh tokens: on this design they live with Nylas. `grant_id` is a capability handle for the whole mailbox, so it is never returned by the API.

## Open questions

- Gmail real-time push through Pub/Sub is documented as requiring a topic in the Google auth app you own. The Shared Google App docs do not mention Pub/Sub, and a topic cannot be created inside Nylas's project. Confirm with Nylas before relying on push; the sync polls each connected folder every 5 minutes, so nothing depends on it yet.
- The Shared Google App is Google only, and Microsoft is not offered at all, so every Outlook or M365 pilot uses the forwarding tier. This is settled, not open.
- The Nylas EU region is hosted in London, which does not satisfy a contract that names EU or EEA storage literally. Relevant only if a pilot asks for it.

## Status log

| Date | Status | Action | By |
| --- | --- | --- | --- |
| 2026-09-10 | decided | Chose Nylas with the Shared Google App over direct Gmail OAuth. Code, model, migration and sync job merged behind `NYLAS_ENABLED=false` | Siam |
| 2026-09-10 | narrowed | Microsoft dropped: no Entra app, so Nylas is Google only and Outlook customers use forwarding. Outbound supplier mail is a `mailto:` draft with no send transport | Siam |
| 2026-09-27 | handover | Nylas account moves to the customer: the customer buys and owns it at handover, development does not buy it. #342 rewritten as the handover task | Siam |
| 2026-10-08 | sandbox | Doppler `dev` and `prd` hold our Nylas Sandbox app's keys with `NYLAS_ENABLED=false` until delivery (#659). Production's redirect URI is registered on it. No mailbox connected through APRON yet | Siam |
| 2026-10-11 | probed | Live Sandbox app through `NylasClient`: folders, an `in`-filtered message list across two pages and raw MIME all parse, against an existing Nylas-provider inbox. Locally, Connect on `/setup/mailboxes` reached Google's sign-in asking only for `openid`, email, profile and `gmail.readonly`, although the Sandbox connector's defaults are broader. Not yet live: the Google code exchange and folders under `gmail.readonly` | Siam |

Filled in as real status changes happen. No customer Nylas account exists yet.

## Pilot guidance

Tell a customer today:

- Use the forwarding tier now. Mailbox sync is off in every environment until the Handover steps above are done.
- When mailbox sync arrives, the Google consent screen will name Nylas, the service APRON uses to read the folder you choose. Access is read only. Google's `gmail.readonly` permission covers the whole mailbox; reading only the chosen folder is APRON's own behaviour, not a Google limit.
- Outlook and Microsoft 365 mailboxes are not supported. Those customers use the forwarding tier.

Do not describe mailbox sync as available until the status log says a mailbox has been connected end to end.
