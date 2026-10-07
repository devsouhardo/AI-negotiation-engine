---
name: dev-local
description: Start, inspect and stop the one-command local APRON stack (compose infra, api, worker, web in a tmux session). Use when asked to run the app locally, "start the stack", "is the app up", read its logs, restart one service, run migrations or seed.
user_invocable: true
---

# /dev-local

`scripts/dev-local.sh` runs every service in one tmux session named `apron`. Secrets come from Doppler: `doppler run -- make dev` (after `doppler setup` once in the repo root). Parts not built yet are skipped with the issue that creates them.

| Service | Command (inside its window) | Port | Depends on |
|---|---|---|---|
| postgres (pgvector) | `docker compose -f infra/docker-compose.yml up -d --wait postgres pgbouncer minio`, then `run --rm minio-init` for the buckets | 5432 | Docker |
| pgbouncer | same compose stack | 6432 | postgres |
| minio | same compose stack | 9000 | Docker |
| api | `uv run uvicorn app.main:app --reload --port 8000` | 8000 | postgres, minio, Doppler env |
| worker | `uv run python -m app.worker` | none | postgres, Doppler env |
| web | `pnpm dev --port 5173` | 5173 | api |

| Subcommand | Effect |
|---|---|
| `up` | preflight (tmux, docker daemon, uv, pnpm), infra first (reused if already listening), then one window per server; idempotent |
| `down` / `down --all` | kill the session / also stop the compose infra |
| `status` | windows, compose services, per-port listening check, api identity check, URLs |
| `logs <api\|worker\|web\|infra>` | last 200 lines of that window |
| `restart <name>` | Ctrl-C and rerun that window's command |
| `attach` | `tmux attach -t apron` |
| `migrate` | `alembic upgrade head` (one-shot, never part of `up`) |
| `seed` | Harbor Fresh Foods dataset, `TENANT=<slug>` optional (one-shot, idempotent) |

Prerequisites once per machine: Docker (OrbStack on this Mac), tmux, `uv`, `pnpm` via corepack, the Doppler CLI logged in.

Troubleshooting:
- `port :8000 listening` but no `api: APRON responding`: another process owns the port; `lsof -ti :8000` and stop it, or change `API_PORT` in the script.
- A window shows `[api exited]`: read `logs api`, fix, then `restart api`.
- `docker daemon not running`: start OrbStack, then `up` again; infra is reused if it was already running.
- Missing env values at startup: you ran the script outside `doppler run`, or the Doppler config has a blank required value (`docs/integrations/doppler.md`).

For parallel agent loops that each need their own stack, use `crabbox-setup`; the subcommands are the same inside the box.
