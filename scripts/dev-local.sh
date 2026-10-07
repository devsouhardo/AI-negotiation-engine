#!/usr/bin/env bash
# One-command local stack in a tmux session: compose infra (postgres, pgbouncer, minio), api, worker, auth, web.
#   scripts/dev-local.sh up            # infra first, then one tmux window per server; idempotent
#   scripts/dev-local.sh infra         # only this checkout's compose infra (enough for migrations and tests)
#   scripts/dev-local.sh down [--all]  # kill the session; --all also stops the compose infra
#   scripts/dev-local.sh status        # windows, compose services, port checks
#   scripts/dev-local.sh logs <name>   # api | worker | auth | web
#   scripts/dev-local.sh restart <name>
#   scripts/dev-local.sh attach
#   scripts/dev-local.sh migrate       # alembic upgrade head (one-shot, not part of up)
#   scripts/dev-local.sh seed          # Harbor Fresh Foods dataset (one-shot)
#   scripts/dev-local.sh run <cmd...>  # cmd against this checkout's infra (make wraps migrate, migration and seed in it)
#   scripts/dev-local.sh compose <args...>  # docker compose on this checkout's project, e.g. `compose logs -f`
# Secrets come from Doppler: run as `doppler run -- make dev` (same as `doppler run -- scripts/dev-local.sh up`).
# Per checkout (#594): the main checkout keeps compose project `infra`, tmux session `apron` and ports
# 5432/6432/9000/9001. A linked git worktree gets project and session apron-<worktree> and ports 20000+10n
# (postgres), +1 (pgbouncer), +2 (minio), +3 (minio console). api, auth and web keep fixed ports.
# Parts that do not exist yet are skipped with the issue that creates them. No secrets live in this file.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE="$ROOT/infra/docker-compose.yml"
API="$ROOT/apps/api"
WEB="$ROOT/apps/web"
AUTH="$ROOT/apps/auth"
API_PORT=8000; WEB_PORT=5173; AUTH_PORT=3001

# A linked worktree's git dir is <repo>/.git/worktrees/<name>, and git keeps <name> unique per repo.
# Its slot n is the lowest no other worktree holds, kept in that git dir so `git worktree remove` frees it.
GIT_DIR_WT="$(git -C "$ROOT" rev-parse --absolute-git-dir 2>/dev/null || true)"
case "$GIT_DIR_WT" in
  */.git/worktrees/*)
    if [ ! -s "$GIT_DIR_WT/apron-dev-slot" ]; then
      taken="$(cat "${GIT_DIR_WT%/*}"/*/apron-dev-slot 2>/dev/null || true)"
      slot=1; while grep -qx "$slot" <<<"$taken"; do slot=$((slot + 1)); done
      echo "$slot" >"$GIT_DIR_WT/apron-dev-slot"
    fi
    PROJECT="apron-$(printf %s "${GIT_DIR_WT##*/}" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9_-' '-')"
    SESSION="$PROJECT"
    PG_PORT=$((20000 + 10 * $(cat "$GIT_DIR_WT/apron-dev-slot")))
    PGB_PORT=$((PG_PORT + 1)); MINIO_PORT=$((PG_PORT + 2)); MINIO_CONSOLE_PORT=$((PG_PORT + 3))
    ;;
  *) PROJECT=infra; SESSION=apron; PG_PORT=5432; PGB_PORT=6432; MINIO_PORT=9000; MINIO_CONSOLE_PORT=9001 ;;
esac
# infra/docker-compose.yml publishes these host ports (defaults equal the main checkout's).
export APRON_PG_PORT="$PG_PORT" APRON_PGB_PORT="$PGB_PORT" APRON_MINIO_PORT="$MINIO_PORT" APRON_MINIO_CONSOLE_PORT="$MINIO_CONSOLE_PORT"

say()  { printf '\033[1m%s\033[0m\n' "$*"; }
warn() { printf '\033[33m%s\033[0m\n' "$*" >&2; }
die()  { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }
port_up() { lsof -ti :"$1" -sTCP:LISTEN >/dev/null 2>&1; }
have_session() { tmux has-session -t "$SESSION" 2>/dev/null; }
dc() { docker compose -p "$PROJECT" -f "$COMPOSE" "$@"; }

# Prints VAR=value for every exported variable that points at a default infra port (Doppler dev's
# DATABASE_URL*, AUTH_DATABASE_URL, STORAGE_ENDPOINT), moved to this checkout's ports. Empty in the main checkout.
checkout_env() {
  [ "$PROJECT" = infra ] && return
  local v val
  for v in $(compgen -e); do
    val="${!v}"
    case "$val" in *localhost:5432*|*localhost:6432*|*localhost:9000*) ;; *) continue ;; esac
    val="${val//localhost:5432/localhost:$PG_PORT}"
    val="${val//localhost:6432/localhost:$PGB_PORT}"
    printf '%s=%s\n' "$v" "${val//localhost:9000/localhost:$MINIO_PORT}"
  done
}

preflight() {
  command -v tmux >/dev/null || die "tmux missing: brew install tmux"
  if [ -f "$COMPOSE" ]; then
    command -v docker >/dev/null || die "docker missing: install OrbStack or Docker Desktop"
    docker info >/dev/null 2>&1 || die "docker daemon not running: start OrbStack or Docker Desktop"
  fi
  [ -f "$API/pyproject.toml" ] && { command -v uv >/dev/null || die "uv missing: brew install uv"; }
  [ -f "$WEB/package.json" ] && { command -v pnpm >/dev/null || die "pnpm missing: corepack enable && corepack prepare pnpm@latest --activate"; }
  if [ -z "${DOPPLER_PROJECT:-}" ] && command -v doppler >/dev/null; then
    warn "not running under doppler; secrets from Doppler will be absent. Use: doppler run -- $0 up"
  fi
}

# Runs cmd in a named window, or replaces the command in the existing window (idempotent).
window() {
  local name="$1" dir="$2" cmd="$3"
  if tmux list-windows -t "$SESSION" -F '#W' 2>/dev/null | grep -qx "$name"; then
    tmux send-keys -t "$SESSION:$name" C-c "clear; $cmd" Enter
  else
    tmux new-window -t "$SESSION" -n "$name" -c "$dir" "$cmd; echo; echo '[$name exited] press enter to close'; read"
  fi
}

infra_up() {
  [ -f "$COMPOSE" ] || { warn "infra/docker-compose.yml not present yet (issue 003); skipping infra"; return; }
  # The main checkout reuses an `infra` stack already listening, even one another checkout started before
  # #594, instead of recreating it under its own bind mounts. A worktree's project is only ever its own.
  if [ "$PROJECT" = infra ] && port_up "$PG_PORT" && port_up "$MINIO_PORT"; then say "infra already listening on $PG_PORT and $MINIO_PORT; reusing"; return; fi
  say "starting compose infra: project $PROJECT, postgres :$PG_PORT, pgbouncer :$PGB_PORT, minio :$MINIO_PORT"
  # --wait counts an exited container as failed, so wait on the long-running services only
  # and run the one-shot bucket bootstrap (idempotent) on its own.
  dc up -d --wait postgres pgbouncer minio
  dc run --rm minio-init
}

# Runs a command with checkout_env exported. A linked worktree refuses rather than fall back to the
# main checkout's ports: without Doppler the code's defaults point there, and so does a stopped stack.
cmd_run() {
  if [ "$PROJECT" != infra ]; then
    [ -n "${DATABASE_URL:-}" ] || die "DATABASE_URL is unset: run under doppler run --"
    port_up "$PG_PORT" || die "$PROJECT postgres (:$PG_PORT) is not up: scripts/dev-local.sh infra, then make migrate"
    local kv
    while IFS= read -r kv; do export "${kv?}"; done < <(checkout_env)
  fi
  exec "$@"
}

cmd_up() {
  preflight
  infra_up
  if port_up "$API_PORT" && ! have_session; then
    warn "port $API_PORT is already served (another checkout's stack?); infra is up, servers not started"; return
  fi
  have_session || tmux new-session -d -s "$SESSION" -n boot -c "$ROOT"
  # New windows take these over whatever env the tmux server started with.
  local kv
  while IFS= read -r kv; do tmux set-environment -t "$SESSION" "${kv%%=*}" "${kv#*=}"; done < <(checkout_env)
  if [ -f "$API/pyproject.toml" ]; then
    window api "$API" "uv run uvicorn app.main:app --reload --port $API_PORT"
    window worker "$API" "uv run python -m app.worker"
  else
    warn "apps/api not present yet (issue 001); skipping api and worker"
  fi
  if [ -f "$AUTH/package.json" ]; then
    window auth "$AUTH" "pnpm dev"
  fi
  if [ -f "$WEB/package.json" ]; then
    window web "$WEB" "pnpm dev --port $WEB_PORT"
  else
    warn "apps/web not present yet (issue 007); skipping web"
  fi
  tmux kill-window -t "$SESSION:boot" 2>/dev/null || true
  say "session '$SESSION' up. attach: $0 attach   logs: $0 logs api"
  cmd_status
}

cmd_down() {
  if have_session; then tmux kill-session -t "$SESSION" && say "session stopped"; else say "session not running"; fi
  if [ "${1:-}" = "--all" ] && [ -f "$COMPOSE" ]; then dc down && say "infra stopped"; fi
}

cmd_status() {
  if have_session; then say "windows: $(tmux list-windows -t "$SESSION" -F '#W' | tr '\n' ' ')"; else say "session not running"; fi
  say "compose project: $PROJECT"
  [ -f "$COMPOSE" ] && dc ps --format 'table {{.Service}}\t{{.Status}}' 2>/dev/null || true
  local p
  for p in "postgres:$PG_PORT" "pgbouncer:$PGB_PORT" "minio:$MINIO_PORT" "api:$API_PORT" "auth:$AUTH_PORT" "web:$WEB_PORT"; do
    if port_up "${p##*:}"; then printf '  %-10s :%s listening\n' "${p%%:*}" "${p##*:}"; else printf '  %-10s :%s not listening\n' "${p%%:*}" "${p##*:}"; fi
  done
  if curl -sf "http://localhost:$API_PORT/openapi.json" 2>/dev/null | grep -q '"APRON'; then say "api: APRON responding at http://localhost:$API_PORT"; fi
  echo "urls: web http://localhost:$WEB_PORT  api http://localhost:$API_PORT  auth http://localhost:$AUTH_PORT/api/auth  minio http://localhost:$MINIO_PORT"
}

cmd_logs()    { have_session || die "session not running"; tmux capture-pane -p -t "$SESSION:${1:-api}" -S -200; }
cmd_restart() { have_session || die "session not running"; tmux send-keys -t "$SESSION:${1:-api}" C-c Up Enter; say "restarted ${1:-api}"; }
cmd_attach()  { have_session || die "session not running"; tmux attach -t "$SESSION"; }
cmd_migrate() { [ -f "$API/pyproject.toml" ] || die "apps/api not present yet (issue 001)"; (cd "$API" && cmd_run uv run alembic upgrade head); }
cmd_seed()    { [ -f "$API/scripts/seed.py" ] || die "seed.py not present yet (issue 041)"; (cd "$API" && cmd_run uv run python scripts/seed.py --tenant "${TENANT:-harbor-fresh}"); }

case "${1:-}" in
  up) cmd_up ;;
  infra) preflight; infra_up ;;
  down) cmd_down "${2:-}" ;;
  status) cmd_status ;;
  logs) cmd_logs "${2:-}" ;;
  restart) cmd_restart "${2:-}" ;;
  attach) cmd_attach ;;
  migrate) cmd_migrate ;;
  seed) cmd_seed ;;
  run) shift; cmd_run "$@" ;;
  compose) shift; dc "$@" ;;
  *) sed -n '2,14p' "$0"; exit 1 ;;
esac
