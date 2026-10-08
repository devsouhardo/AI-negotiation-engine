---
name: dev-local
description: Start, inspect and stop the one-command local APRON stack (compose infra, api, worker, web in a tmux session). Use when asked to run the app locally, "start the stack", "is the app up", read its logs, restart one service, run migrations or seed.
user_invocable: true
---

# /dev-local

`scripts/dev-local.sh` runs every service in one tmux session (`apron` in the main checkout). Secrets come from Doppler: `doppler run -- make dev` (after `doppler setup` once in the repo root). Parts not built yet are skipped with the issue that creates them.

| Service | Command (inside its window) | Port | Depends on |
|---|---|---|---|
| postgres (pgvector) | `docker compose -p <project> -f infra/docker-compose.yml up -d --wait postgres pgbouncer minio`, then `run --rm minio-init` for the buckets | 5432 | Docker |
| pgbouncer | same compose stack | 6432 | postgres |
| minio | same compose stack | 9000 | Docker |
| api | `uv run uvicorn app.main:app --reload --port 8000` | 8000 | postgres, minio, Doppler env |
| worker | `uv run python -m app.worker` | none | postgres, Doppler env |
| web | `pnpm dev --port 5173` | 5173 | api |

| Subcommand | Effect |
|---|---|
| `up` | preflight (tmux, docker daemon, uv, pnpm), infra first (reused if already listening), then one window per server; idempotent |
| `infra` | only this checkout's compose infra; enough for `make migrate` and `make test` |
| `down` / `down --all` | kill the session / also stop the compose infra |
| `status` | windows, compose services, per-port listening check, api identity check, URLs |
| `logs <api\|worker\|auth\|web>` | last 200 lines of that window |
| `restart <name>` | Ctrl-C and rerun that window's command |
| `attach` | `tmux attach` to this checkout's session |
| `migrate` | `alembic upgrade head` (one-shot, never part of `up`) |
| `seed` | Harbor Fresh Foods dataset, `TENANT=<slug>` optional (one-shot, idempotent) |
| `run <cmd...>` | `cmd` with `DATABASE_URL*`, `AUTH_DATABASE_URL` and `STORAGE_ENDPOINT` moved to this checkout's ports |
| `compose <args...>` | `docker compose` on this checkout's project (`compose logs -f`, `compose down -v`) |

## One stack per checkout

The main checkout keeps compose project `infra`, session `apron` and ports 5432/6432/9000/9001, so Doppler `dev` works unchanged. Each linked git worktree gets project and session `apron-<worktree>` and infra ports from its slot n: postgres `20000+10n`, pgbouncer `+1`, minio `+2`, minio console `+3`. The slot is the lowest one free, claimed on first use and kept in the worktree's git dir (`.git/worktrees/<name>/apron-dev-slot`), so `git worktree remove` frees it. Its databases, migration head and buckets are its own; bind mounts come from its own `infra/`.

The make targets that write the dev database (`migrate`, `migration`, `seed`) run through `run`, so in a worktree they use that worktree's stack. `make test` and `make check` need no stack of their own: tests get a per-checkout database on whichever postgres is configured (`docs/testing.md`, "Parallel checkouts"), and `check_rls` reads Doppler's `DATABASE_URL` as is. A bare command needs the wrapper too, e.g. from `apps/api`: `doppler run -- ../../scripts/dev-local.sh run uv run alembic upgrade head`. In a worktree, `run` refuses without Doppler or with its postgres down rather than fall back to the main checkout's ports: start it with `scripts/dev-local.sh infra`, then `make migrate`.

api, auth and web keep fixed ports (8000, 3001, 5173), so one checkout serves the app at a time: `up` with port 8000 already served brings up infra only. Before removing a worktree, `scripts/dev-local.sh compose down -v` drops its containers and volumes.

Prerequisites once per machine: Docker (OrbStack on this Mac), tmux, `uv`, `pnpm` via corepack, the Doppler CLI logged in.

Troubleshooting:
- `port :8000 listening` but no `api: APRON responding`: another process owns the port; `lsof -ti :8000` and stop it, or change `API_PORT` in the script. If it is another checkout's api, stop that session first (`scripts/dev-local.sh down` there).
- A window shows `[api exited]`: read `logs api`, fix, then `restart api`.
- `docker daemon not running`: start OrbStack, then `up` again; infra is reused if it was already running.
- Missing env values at startup: you ran the script outside `doppler run`, or the Doppler config has a blank required value (`docs/integrations/doppler.md`).

Parallel worktrees already get their own infra. For parallel agent loops that each need the running app (api, web, e2e), use `crabbox-setup`; the subcommands are the same inside the box.
