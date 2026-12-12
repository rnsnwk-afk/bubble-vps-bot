#!/usr/bin/env bash
# Supervisor: Cloudflare quick tunnel + bot.
# Quick tunnels don't survive network drops ("Tunnel not found"), so this script checks the public URL
# every minute and, if it's dead, starts a new tunnel and restarts the bot with the new URL
# (the bot sets the chat menu button on start, so the "VPS" button always points to a live address).
# For production use your own domain + HTTPS and set WEBAPP_URL in .env: then the bot just runs.
set -uo pipefail
cd "$(dirname "$0")"
PORT="${WEBAPP_PORT:-8090}"
CF=./.tools/cloudflared
LOG=.tools/tunnel.log

if [ -n "${WEBAPP_URL:-}" ] || grep -qE '^WEBAPP_URL=.+' .env 2>/dev/null; then
  exec python3 -m bot.main
fi

BOT=""; TUN=""; URL=""
stop() {   # cloudflared's graceful shutdown can hang for minutes: give 15 s, then force
  local p
  for p in $BOT $TUN; do kill "$p" 2>/dev/null; done
  for _ in $(seq 1 15); do
    { [ -n "$BOT" ] && kill -0 "$BOT" 2>/dev/null; } || { [ -n "$TUN" ] && kill -0 "$TUN" 2>/dev/null; } || break
    sleep 1
  done
  for p in $BOT $TUN; do kill -9 "$p" 2>/dev/null; done
  wait 2>/dev/null
}
trap 'stop; exit 0' INT TERM
log() { echo "$(date '+%F %T') supervisor: $*"; }
healthy() { [ "$(curl -s -m 15 -o /dev/null -w '%{http_code}' "$URL/app/")" = 200 ]; }

while true; do
  "$CF" tunnel --no-autoupdate --protocol http2 --url "http://127.0.0.1:$PORT" > "$LOG" 2>&1 &
  TUN=$!
  URL=""
  for _ in $(seq 1 40); do
    URL=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$LOG" | head -1 || true)
    [ -n "$URL" ] && break
    sleep 1
  done
  if [ -z "$URL" ]; then
    log "tunnel did not start, retrying in 30s"; kill "$TUN" 2>/dev/null; sleep 30; continue
  fi
  log "Mini App: $URL/app/"
  WEBAPP_URL="$URL" python3 -m bot.main &
  BOT=$!
  for _ in $(seq 1 12); do healthy && break; sleep 5; done      # a new hostname needs a few seconds

  fails=0
  while kill -0 "$BOT" 2>/dev/null; do
    sleep 60
    if ! kill -0 "$TUN" 2>/dev/null || grep -q "Tunnel not found" "$LOG"; then fails=3
    elif healthy; then fails=0
    else fails=$((fails + 1)); fi
    if [ "$fails" -ge 3 ]; then log "tunnel is down, starting a new one"; break; fi
  done
  kill -0 "$BOT" 2>/dev/null || log "bot exited, restarting"
  stop
  BOT=""; TUN=""
  sleep 3
done
