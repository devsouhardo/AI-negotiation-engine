#!/usr/bin/env bash
# One-command local stack in a tmux session: compose infra (postgres, pgbouncer, minio), api, worker, web.
# Usage: scripts/dev-local.sh up|down|status|logs|restart [service]
# Parts that do not exist yet are skipped with a notice. Secrets come from Doppler (doppler run) when the CLI is present.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SESSION="apron"
COMPOSE="$ROOT/infra/docker-compose.yml"
API="$ROOT/apps/api"
WEB="$ROOT/apps/web"

with_doppler() {
  if command -v doppler >/dev/null 2>&1 && [ -n "${DOPPLER_PROJECT:-}${DOPPLER_CONFIG:-}" -o -f "$ROOT/doppler.yaml" ]; then
    echo "doppler run --"
  fi
}

have() { tmux has-session -t "$SESSION" 2>/dev/null; }

window() { # name, dir, command
  local name="$1" dir="$2" cmd="$3"
  if tmux list-windows -t "$SESSION" -F '#W' 2>/dev/null | grep -qx "$name"; then
    tmux send-keys -t "$SESSION:$name" C-c "clear; $cmd" Enter
  else
    tmux new-window -t "$SESSION" -n "$name" -c "$dir" "$cmd; echo; echo '[$name exited] press enter'; read"
  fi
}

up() {
  local dop; dop="$(with_doppler)"
  have || tmux new-session -d -s "$SESSION" -n infra -c "$ROOT"
  if [ -f "$COMPOSE" ]; then
    window infra "$ROOT" "docker compose -f infra/docker-compose.yml up"
  else
    echo "infra/docker-compose.yml not present yet (issue 003); skipping infra"
  fi
  if [ -f "$API/pyproject.toml" ]; then
    window api "$API" "$dop uv run uvicorn app.main:app --reload --port 8000"
    window worker "$API" "$dop uv run python -m app.worker"
  else
    echo "apps/api not present yet (issue 001); skipping api and worker"
  fi
  if [ -f "$WEB/package.json" ]; then
    window web "$WEB" "$dop pnpm dev"
  else
    echo "apps/web not present yet (issue 007); skipping web"
  fi
  tmux kill-window -t "$SESSION:0" 2>/dev/null || true
  echo "session '$SESSION' running. attach: tmux attach -t $SESSION   logs: scripts/dev-local.sh logs [api|worker|web|infra]"
}

down() {
  [ -f "$COMPOSE" ] && docker compose -f "$COMPOSE" down >/dev/null 2>&1 || true
  have && tmux kill-session -t "$SESSION" && echo "stopped" || echo "not running"
}

status() {
  if have; then tmux list-windows -t "$SESSION" -F '#W'; else echo "not running"; fi
  [ -f "$COMPOSE" ] && docker compose -f "$COMPOSE" ps 2>/dev/null || true
  curl -sf localhost:8000/healthz >/dev/null 2>&1 && echo "api: healthy" || echo "api: not responding"
}

logs() {
  local w="${1:-api}"
  have || { echo "not running"; exit 1; }
  tmux capture-pane -p -t "$SESSION:$w" -S -200
}

restart() {
  local w="${1:-api}"
  have || { echo "not running"; exit 1; }
  tmux send-keys -t "$SESSION:$w" C-c Up Enter
}

case "${1:-}" in
  up) up ;;
  down) down ;;
  status) status ;;
  logs) logs "${2:-}" ;;
  restart) restart "${2:-}" ;;
  *) echo "usage: $0 up|down|status|logs [window]|restart [window]"; exit 1 ;;
esac
