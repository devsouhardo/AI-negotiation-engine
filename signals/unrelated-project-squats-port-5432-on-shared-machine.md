---
kind: signal
category: friction
frequency: 1
sources: ["#204", run_42d55da5d0f8]
domain: [document-pipeline]
status: triaged
---

On this machine, an unrelated non-APRON project's Postgres container (`acroa-postgres`, database `acroa_db`, user `postgres`) already binds host port 5432 — the exact port Doppler's `dev` config hardcodes for every `DATABASE_URL*` variable and the exact port `infra/docker-compose.yml` maps. A worker (or coordinator) verifying locally with the standard `doppler run -- ...` env will get `password authentication failed for user "apron"` or `role "apron" does not exist`, which looks like a real APRON environment bug but is actually a different container answering on the same port. The #204 worker's own `--setup run` self-remediated by starting its own isolated `apron-204-postgres`/`apron-204-minio` pair on host port 55432 instead (unclear exact mechanism — not `scripts/dev-local.sh`, which has no port-fallback logic and hardcodes 5432); the coordinator had to override all `DATABASE_URL*` variables to `localhost:55432` to independently re-verify.

Distinct from [[parallel-worktrees-share-dev-postgres]] (that signal is about multiple APRON worktrees stomping the *same* shared APRON Postgres instance; this one is about a completely different, non-APRON project occupying the port APRON's tooling assumes is free).

Not fixed: durable fix would be either freeing port 5432 on this machine, or making `scripts/dev-local.sh` / Doppler dev config port-aware per checkout. Until then, if a `password authentication failed for user "apron"` or `role "apron" does not exist` shows up during local verification, check `docker ps --format '{{.Names}}\t{{.Ports}}'` for what's actually bound to 5432 before assuming an APRON bug.

## Timeline
2026-09-16 | #204 (document-pipeline loop): coordinator verifying the worker's rebased PR branch locally hit this; root-caused via `docker inspect acroa-postgres`, worked around by overriding `DATABASE_URL*` to the worktree's actual isolated port (55432).
