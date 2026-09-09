#!/usr/bin/env bash
# cbx.sh: front door to crabbox + Daytona for APRON. One isolated box per agent, own infra, own dev servers,
# in-box browser. Daytona caps each `crabbox run` at 60s, so setup.sh is backgrounded and polled.
#
#   bash cbx.sh up   <name>            # mint a Doppler dev token, lease a box, run setup.sh, wait for STACK READY
#   bash cbx.sh logs <name>            # tail the setup log
#   bash cbx.sh tunnel <name> &        # SSH tunnel: localhost:5173 and :8000 -> the box
#   bash cbx.sh pw   <name> -- <args>  # run playwright-cli IN the box
#   bash cbx.sh e2e  <name> [args]     # run the e2e suite IN the box against its own stack
#   bash cbx.sh get  <name> <remote> <local>   # pull a file (screenshot, video) off the box
#   bash cbx.sh down <name>            # release the box and revoke its Doppler token (Daytona has NO auto-stop)
set -euo pipefail

PROVIDER=daytona
APP_PORT=5173
TUNNEL_PORTS="5173:localhost:5173 8000:localhost:8000"
READY_MARKER="STACK READY"
DOPPLER_PROJECT_NAME=apron
DOPPLER_CONFIG_NAME=dev

CMD="${1:-}"; NAME="${2:-demo}"
IDFILE=".cbx-${NAME}.id"; TOKFILE=".cbx-${NAME}.doppler"
resolve_id() { [ -s "$IDFILE" ] && cat "$IDFILE" || { echo "no box for '$NAME' (run: bash cbx.sh up $NAME)" >&2; exit 1; }; }
R()  { crabbox run --provider "$PROVIDER" --id "$1" "${@:2}"; }
RN() { crabbox run --provider "$PROVIDER" --id "$1" --no-sync "${@:2}"; }

# Secrets never travel through sync. The box gets one config-scoped Doppler service token, forwarded over SSH
# via env.allow, minted here per box and revoked on down. An exported DOPPLER_TOKEN is used as-is.
ensure_token() {
  if [ -n "${DOPPLER_TOKEN:-}" ]; then return; fi
  command -v doppler >/dev/null || { echo "doppler CLI missing and DOPPLER_TOKEN unset" >&2; exit 1; }
  local tname="cbx-${NAME}-$(date +%s)"
  DOPPLER_TOKEN="$(doppler configs tokens create -p "$DOPPLER_PROJECT_NAME" -c "$DOPPLER_CONFIG_NAME" "$tname" --plain)"
  export DOPPLER_TOKEN
  echo "$tname" > "$TOKFILE"
  echo "  (doppler token $tname minted for this box)"
}
revoke_token() {
  [ -s "$TOKFILE" ] || return 0
  local tname slug; tname="$(cat "$TOKFILE")"
  slug="$(doppler configs tokens -p "$DOPPLER_PROJECT_NAME" -c "$DOPPLER_CONFIG_NAME" --json 2>/dev/null | python3 -c "import json,sys;print(next((t['slug'] for t in (json.load(sys.stdin) or []) if t['name']=='$tname'),''))")"
  [ -n "$slug" ] && doppler configs tokens revoke -p "$DOPPLER_PROJECT_NAME" -c "$DOPPLER_CONFIG_NAME" --slug "$slug" >/dev/null 2>&1 && echo "  (doppler token $tname revoked)"
  rm -f "$TOKFILE"
}

case "$CMD" in
up)
  ensure_token
  echo "leasing box"
  out="$(crabbox warmup --provider "$PROVIDER" --slug "$NAME" 2>&1)"; echo "$out"
  ID="$(echo "$out" | grep -oE 'lease[d=] *cbx_[0-9a-f]{6,}' | head -1 | grep -oE 'cbx_[0-9a-f]{6,}')"
  [ -n "$ID" ] || { echo "could not parse lease id"; exit 1; }
  echo "$ID" > "$IDFILE"; echo "  (lease $ID)"
  echo "waiting for the box"
  for _ in $(seq 1 30); do RN "$ID" -- true >/dev/null 2>&1 && break; sleep 3; done
  echo "starting setup.sh on the box (backgrounded)"
  R "$ID" -- bash -lc 'unset NODE_OPTIONS; setsid bash setup.sh >/tmp/setup.log 2>&1 </dev/null & echo started' >/dev/null
  echo "waiting for ${READY_MARKER} (first run pulls images; a few minutes)"
  for _ in $(seq 1 90); do
    RN "$ID" -- bash -lc "grep -q '${READY_MARKER}' /tmp/setup.log" >/dev/null 2>&1 && { echo "${READY_MARKER}: web on the box at localhost:${APP_PORT}, api at :8000"; exit 0; }
    RN "$ID" -- bash -lc 'grep -qiE "\] dockerd failed|services failed|dev server not up|doppler CLI missing|no DOPPLER_TOKEN" /tmp/setup.log' >/dev/null 2>&1 && { echo "setup failed:"; RN "$ID" -- bash -lc 'tail -15 /tmp/setup.log'; exit 1; }
    sleep 10
  done
  echo "timed out:"; RN "$ID" -- bash -lc 'tail -15 /tmp/setup.log'; exit 1
  ;;
logs)   RN "$(resolve_id)" -- bash -lc 'tail -40 /tmp/setup.log' ;;
tunnel)
  ID="$(resolve_id)"
  SSH="$(crabbox ssh --provider "$PROVIDER" --id "$ID" --show-secret 2>/dev/null | tail -1)"
  [ -n "$SSH" ] || { echo "no ssh command for $ID"; exit 1; }
  L=""; for p in $TUNNEL_PORTS; do L="$L -L $p"; done
  echo "tunneling$L (Ctrl-C to stop); open http://localhost:${APP_PORT}"
  eval "$SSH -N$L"
  ;;
pw)     ID="$(resolve_id)"; shift 2 || true; [ "${1:-}" = "--" ] && shift || true
        RN "$ID" -- playwright-cli "$@" ;;
e2e)    ID="$(resolve_id)"; shift 2 || true
        RN "$ID" -- bash -lc "cd e2e && DOPPLER_TOKEN=\$DOPPLER_TOKEN doppler run -- pnpm exec playwright test $* 2>&1 | tail -60" ;;
get)    ID="$(resolve_id)"; REMOTE="${3:?usage: get <name> <remote> <local>}"; LOCAL="${4:?usage: get <name> <remote> <local>}"
        RN "$ID" -- bash -lc "base64 -w0 '$REMOTE'" 2>/dev/null | sed -n '/^[A-Za-z0-9+/=]\{16,\}$/p' | base64 -d > "$LOCAL"
        echo "pulled $REMOTE to $LOCAL ($(wc -c < "$LOCAL") bytes)" ;;
down)   ID="$(resolve_id)"; crabbox stop --provider "$PROVIDER" "$ID" 2>&1 | tail -1; rm -f "$IDFILE" ".cbx-${NAME}.sandbox"; revoke_token ;;
*)      echo "usage: bash cbx.sh {up|logs|tunnel|pw|e2e|get|down} <name>"; exit 1 ;;
esac
