#!/usr/bin/env bash
# Brings the whole APRON stack up on a crabbox box, or locally: docker, compose infra, deps, migrate, seed, api, worker, web.
# Mirrors scripts/dev-local.sh (same services, ports and commands) but runs as plain background processes
# instead of tmux windows so `cbx.sh up` can background it and poll for STACK READY.
# Idempotent: every step checks before acting. Secrets come from Doppler: DOPPLER_TOKEN must be set
# (a dev service token; cbx.sh mints one) or you must be logged in locally.
set -euo pipefail
cd "$(dirname "$0")"

API_PORT=8000; WEB_PORT=5173; PG_PORT=5432; MINIO_PORT=9000
NEEDS_DOCKER=1
COMPOSE=infra/docker-compose.yml
_T0=$(date +%s); _TL=$_T0
phase() { local now; now=$(date +%s); echo "[t] +$((now-_TL))s (total $((now-_T0))s) $*"; _TL=$now; }
port_up() { lsof -ti :"$1" -sTCP:LISTEN >/dev/null 2>&1; }
DR="doppler run --"
if ! command -v doppler >/dev/null; then echo "[setup] doppler CLI missing"; exit 1; fi
if [ -z "${DOPPLER_TOKEN:-}" ] && ! doppler me >/dev/null 2>&1; then echo "[setup] no DOPPLER_TOKEN and not logged in to Doppler"; exit 1; fi

# docker (no-op where it is already running)
if [ "$NEEDS_DOCKER" = 1 ] && [ -f "$COMPOSE" ]; then
  if docker info >/dev/null 2>&1; then echo "[setup] docker already up"; else
    echo "[setup] starting docker daemon"
    sudo dockerd >/tmp/dockerd.log 2>&1 &
    for _ in $(seq 1 40); do docker info >/dev/null 2>&1 && break; sleep 1; done
    docker info >/dev/null 2>&1 || { echo "[setup] dockerd failed"; tail -30 /tmp/dockerd.log; exit 1; }
  fi
  sudo chmod 666 /var/run/docker.sock 2>/dev/null || true
  phase "docker up"
  if port_up "$PG_PORT" && port_up "$MINIO_PORT"; then echo "[setup] infra already up"; else
    # --wait counts the exited one-shot minio-init as failed: wait on the servers, run the bucket bootstrap on its own.
    { docker compose -f "$COMPOSE" up -d --wait postgres pgbouncer minio && docker compose -f "$COMPOSE" run --rm minio-init; } \
      || { echo "[setup] services failed"; exit 1; }
  fi
  phase "services up"
else
  echo "[setup] $COMPOSE not present yet (issue 003); skipping infra"
fi

# deps
if [ -f apps/api/pyproject.toml ]; then (cd apps/api && uv sync --frozen); phase "api deps"; else echo "[setup] apps/api not present yet (issue 001)"; fi
if [ -f pnpm-lock.yaml ]; then pnpm install --frozen-lockfile; phase "node deps"; fi

# migrate and seed (idempotent; never a destructive reset)
if [ -f apps/api/pyproject.toml ]; then
  (cd apps/api && $DR uv run alembic upgrade head); phase "migrate"
  [ -f apps/api/scripts/seed.py ] && { (cd apps/api && $DR uv run python scripts/seed.py --tenant harbor-fresh); phase "seed"; }
fi

# servers (skip each if already serving)
if [ -f apps/api/pyproject.toml ]; then
  if curl -sf "http://127.0.0.1:${API_PORT}/healthz" >/dev/null 2>&1; then echo "[setup] api already up"; else
    (cd apps/api && nohup $DR uv run uvicorn app.main:app --host 0.0.0.0 --port "$API_PORT" >/tmp/api.log 2>&1 &)
    for _ in $(seq 1 60); do curl -sf "http://127.0.0.1:${API_PORT}/healthz" >/dev/null 2>&1 && break; sleep 2; done
    curl -sf "http://127.0.0.1:${API_PORT}/healthz" >/dev/null 2>&1 || { echo "[setup] dev server not up (api)"; tail -20 /tmp/api.log; exit 1; }
  fi
  pgrep -f "app.worker" >/dev/null 2>&1 || (cd apps/api && nohup $DR uv run python -m app.worker >/tmp/worker.log 2>&1 &)
  phase "api and worker up"
fi
if [ -f apps/web/package.json ]; then
  if curl -sf "http://127.0.0.1:${WEB_PORT}" >/dev/null 2>&1; then echo "[setup] web already up"; else
    (cd apps/web && nohup $DR pnpm dev --host 0.0.0.0 --port "$WEB_PORT" >/tmp/web.log 2>&1 &)
    for _ in $(seq 1 60); do curl -sf "http://127.0.0.1:${WEB_PORT}" >/dev/null 2>&1 && break; sleep 2; done
    curl -sf "http://127.0.0.1:${WEB_PORT}" >/dev/null 2>&1 || { echo "[setup] dev server not up (web)"; tail -20 /tmp/web.log; exit 1; }
  fi
  phase "web up"
fi

echo "STACK READY"
