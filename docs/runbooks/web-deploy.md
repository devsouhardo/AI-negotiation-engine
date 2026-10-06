# Web deploy (Dokploy)

The web app is a static nginx image built from `infra/web.Dockerfile` and deployed by Dokploy
from `infra/dokploy/web.compose.yml`. There are two Dokploy environments, `staging` and
`production`, both under the `apron` project, and both point at the exact same compose file.
Dokploy substitutes each environment's own env var values into that one file; there is no
second `apron-web` service definition anywhere.

## Environments

| Environment | Domain | Set by |
|---|---|---|
| staging | `staging.apron.tuiber.com` (as decided in issue 284) | manual Dokploy setup, not yet created |
| production | `apron.tuiber.com` | live today |

Each environment sets these variables in its Dokploy service configuration:

- `WEB_DOMAIN`: the Traefik `Host()` rule value for both the `apron-web` service and the `apron-auth`
  service, which serves `/api/auth` on the same origin, so each environment's auth endpoint
  follows its own domain. Production is `apron.tuiber.com`, staging is
  `staging.apron.tuiber.com`.
- `VITE_API_BASE_URL`: the API origin the built web bundle calls. Public by design, not a
  secret: Vite bakes `VITE_`-prefixed vars into the static bundle at build time, so this value
  is visible to anyone who loads the page regardless of how it is stored.
- `STORAGE_ENDPOINT`: the same object-storage endpoint the API presigns against. Its origin
  goes into the CSP `connect-src`, since the browser PUTs uploads straight to the presigned
  URL; the image build fails without it (#671). It is the R2 account endpoint, already public in
  every presigned URL.
- `GIT_SHA`: the commit sha being deployed. Dokploy (or the pipeline in issue 285) sets this
  per deploy from the checked-out commit. It is written into `dist/version.json` at build time
  so the running image can be identified after the fact.

## Image builds are always per-commit, never `latest`

Every deploy builds a fresh image from `infra/web.Dockerfile` with `GIT_SHA` set to the commit
being deployed. No step in this pipeline tags or runs a `latest` image; a stale image never
gets served accidentally because there is no floating tag to fall back to.

## Deploy ordering: web never ships ahead of the API

Production deploys are triggered by the pipeline in issue 285 after the API deploy finishes,
not by Dokploy's own git auto-deploy watching `main` on its own. This ordering exists because
the deployed web bundle's `VITE_API_BASE_URL` and expectations of API behavior must match an
API that is already live; if Dokploy auto-deployed web independently of the API, a web release
could ship referencing API behavior that has not landed yet. Dokploy's git auto-deploy trigger
for the `apron-web` service in the `production` environment should stay off; issue 285's pipeline
calls Dokploy's deploy API for the `apron-web` service explicitly, after the API deploy succeeds.

Staging is not part of that ordering constraint yet; it deploys independently once it exists.

## Verifying a deploy

```sh
curl -s https://<domain>/version.json
# expected: {"sha":"<the commit sha that was deployed>"}

curl -s -o /dev/null -w '%{http_code}\n' https://<domain>/privacy
# expected: 200
```

Run both against `apron.tuiber.com` for production and against the staging domain once it
exists.

## What this repo change does not do

This runbook and the compose/Dockerfile parameterization that ships with it are code-only.
Creating the actual `staging` Dokploy environment and its `apron-web` service, and pointing real DNS
for `staging.apron.tuiber.com` at Dokploy, is a manual step that requires a human with Dokploy
console access. Nothing in this change creates that environment or that DNS record; until a
human does that setup, only production (`apron.tuiber.com`) is live.
