---
name: dev-local
description: Start, inspect and stop the one-command local APRON stack (compose infra, api, worker, web in a tmux session). Use when asked to run the app locally, check whether it is up, read its logs, or restart one service.
user_invocable: true
---

# /dev-local

`scripts/dev-local.sh` runs every service in one tmux session named `apron`. Secrets come from Doppler; run it as `doppler run -- make dev` (after `doppler setup` once in the repo root).

| Command | Effect |
|---|---|
| `doppler run -- make dev` (or `scripts/dev-local.sh up`) | compose infra (postgres with pgvector on 5432, pgbouncer on 6432, minio on 9000), api on 8000 with reload, worker, web on 5173; each in its own tmux window; parts not built yet are skipped with the issue that creates them |
| `scripts/dev-local.sh status` | windows running, compose services, api health |
| `scripts/dev-local.sh logs api` | last 200 lines of a window (`api`, `worker`, `web`, `infra`) |
| `scripts/dev-local.sh restart worker` | Ctrl-C and rerun that window's command |
| `scripts/dev-local.sh down` | stop compose and kill the session |
| `doppler run -- make seed` | load the Harbor Fresh Foods dataset into the default tenant (idempotent) |

Attach interactively with `tmux attach -t apron`. Prerequisites installed once: Docker (OrbStack on this Mac), tmux, `uv`, `pnpm` via corepack, the Doppler CLI logged in.

For parallel agent loops that need their own stack each, use `crabbox-setup` for an isolated cloud box; the commands are the same inside the box.
