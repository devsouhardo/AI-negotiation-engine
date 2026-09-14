# Staging runbook

This runbook describes the code-defined reset path for a future APRON staging
environment. No staging Dokploy project, staging auth service, staging URLs or
scheduled-workflow execution are provisioned by this repository change.

## URLs and credentials

Fill these placeholders only after the staging environment exists. Do not put
real URLs, passwords, tokens or private keys in this repository.

| Service | URL |
|---|---|
| Web and Better Auth origin | `<staging web URL>` |
| API | `<staging API URL>` |
| Better Auth endpoint | `<staging auth URL>/api/auth` |

The seeded users are `admin@harborfresh.test` and `buyer@harborfresh.test`.
Their passwords belong in the team's password manager, never in the repo,
workflow YAML, shell history or a Docker image. The staging SSH private key,
known-hosts entry and connection details belong in the staging GitHub
Environment or the team's approved secret manager, not in this repository.

## Ops prerequisites

The steps below are not real until all of these prerequisites exist and have
been verified by an operator:

- a staging Dokploy environment for the APRON API and worker compose project;
- a staging auth service reachable at the configured Better Auth endpoint;
- the Harbor Fresh tenant and both seeded users provisioned in staging;
- an `apron` Doppler `stg` config with staging-only values, including the
  database and auth settings, synced into the Dokploy staging environment;
- an SSH account with permission to run Docker Compose on the Dokploy host,
  an approved private key, a pinned host-key entry, and a remote compose-file
  path;
- a deployed API image that contains `scripts/seed.py`, with the compose
  service named `api` and its environment connected to the staging database;
- the staging GitHub Environment values `STAGING_SSH_HOST`,
  `STAGING_SSH_USER`, `STAGING_SSH_PORT`, `STAGING_SSH_PRIVATE_KEY` and
  `STAGING_SSH_KNOWN_HOSTS`, plus the non-secret `STAGING_COMPOSE_FILE`
  environment variable;
- the weekly workflow's scheduled trigger actually firing at least once.

The staging environment must contain no production secrets and no real
customer data. The reset command is intended only for the shared Harbor Fresh
test tenant.

## Reset the seed

After the prerequisites are complete, an authorized operator can run the same
command manually from a checkout with SSH agent access:

```sh
make seed-staging STAGING_TENANT=harbor-fresh RESET=1 \
  STAGING_SSH_HOST=<staging-host> \
  STAGING_SSH_USER=<staging-user> \
  STAGING_COMPOSE_FILE=<remote-compose-file>
```

The target validates the required connection variables, connects to the
Dokploy host, and runs this one-off container command there:

```sh
docker compose -f <remote-compose-file> run --rm api \
  python scripts/seed.py --tenant harbor-fresh --reset
```

The API seed removes and recreates only seed-owned rows. It refuses an
`ENV=production` container. Review the command output and then verify the
staging web sign-in and seeded overview as the buyer and admin accounts. Mint a
short-lived JWT for API checks with the auth service URL and the password
manager-provided environment variables:

```sh
AUTH_BASE_URL=<staging auth origin> \
WEB_BASE_URL=<staging web URL> \
E2E_BUYER_PASSWORD=<password from the team password manager> \
uv run python apps/api/scripts/mint_test_token.py buyer
```

Do not paste the token or password into an issue, workflow log or committed
file. The scheduled workflow in `.github/workflows/staging-reset.yml` runs the
same target with `RESET=1` every Monday at 03:00 UTC once its staging
Environment and SSH prerequisites are configured.

## Code-only boundary

The local API and auth services can be used to exercise the token flow, and the
workflow YAML and Python checks can be validated in this repository. A real
staging sign-in, reset, scheduled execution, seeded overview, and staging API
probe remain ops-only until the prerequisites above are complete.
