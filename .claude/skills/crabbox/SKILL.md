---
name: crabbox
description: Lease an isolated Daytona cloud box with the full APRON stack (own postgres, minio, api, worker, web, in-box Chrome) for one agent, drive it with playwright-cli or the e2e suite, pull evidence, release it. Use when loops run in parallel, when the local stack is busy, or when asked to "verify on a box", "run e2e in the cloud", "spin up a sandbox".
user_invocable: true
---

# /crabbox

One box per agent so parallel loops never collide on ports, Docker or the database. Wrapper: `cbx.sh` at the repo root; box image: `devbox/Dockerfile`; stack boot: `setup.sh` (mirrors `scripts/dev-local.sh`); config: `.crabbox.yaml`.

## One-time (per Daytona account)
```sh
daytona login
daytona snapshot create apron-test --dockerfile devbox/Dockerfile --context devbox --cpu 4 --memory 8 --disk 20 --region us
```
Rebuild the snapshot when `devbox/Dockerfile` changes (tool versions), not when app code changes.

## Per run
```sh
bash cbx.sh up demo                 # mints a Doppler dev token for this box, leases, boots, waits for STACK READY
bash cbx.sh e2e demo specs/crud.spec.ts   # run e2e specs in the box against its own stack
bash cbx.sh pw demo -- open http://localhost:5173 --screenshot /tmp/home.png
bash cbx.sh get demo /tmp/home.png evidence/<issue>/home.png
bash cbx.sh tunnel demo &           # optional: see the box's app in your own browser at localhost:5173
bash cbx.sh down demo               # ALWAYS: releases the box and revokes its Doppler token
```
Two agents: `bash cbx.sh up a` and `bash cbx.sh up b` in separate shells; separate boxes, zero collisions.

## Secrets
The box never receives `.env` files (sync excludes them). It gets one config-scoped Doppler service token (`DOPPLER_TOKEN`) forwarded over encrypted SSH through `env.allow`, minted by `cbx.sh up` from the `apron/dev` config and revoked by `down`. Export your own `DOPPLER_TOKEN` to use a specific token instead.

## Gotchas
- Daytona caps each exec at 60s; `cbx.sh up` backgrounds `setup.sh` and polls. Never run `setup.sh` through `crabbox run` directly.
- Polls use `--no-sync`; a plain run re-syncs the tree and corrupts a running setup.
- Commit before `up`; crabbox skips re-upload only when the tree matches `HEAD`.
- Docker in the box is pinned to 27.0.3; 28+ breaks overlay on Daytona.
- Browser is Chrome (channel), headless, `--no-sandbox`, configured in `.playwright/cli.config.json`.
- No preview URLs on Daytona: reach the app through the tunnel or in-box playwright-cli; pull files with `get`.
- Forgotten boxes keep billing: `crabbox list --provider daytona` finds stragglers.

## With /verify
When the local stack is busy or several verifications run at once, the verifier brief says "run mode: crabbox <name>" and every driver command goes through `cbx.sh pw <name> --` and `cbx.sh e2e <name>`; evidence is pulled with `get` into `evidence/<issue>/`.
