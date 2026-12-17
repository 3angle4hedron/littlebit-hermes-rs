#!/usr/bin/env bash
# Open Mission Control from the app menu: start the console, then show it in the browser.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
mkdir -p "$ROOT/hub/logs"
HOST="${LITTLEBIT_HOST:-127.0.0.1}"
PORT="${LITTLEBIT_HUB_PORT:-11437}"

bash "$ROOT/start.sh" --ui-only > "$ROOT/hub/logs/desktop-launch.log" 2>&1 || true

for _ in $(seq 1 30); do
  if curl -fsS "http://$HOST:$PORT/api/status" >/dev/null 2>&1; then break; fi
  sleep 0.2
done

if command -v xdg-open >/dev/null 2>&1; then
  xdg-open "http://$HOST:$PORT" >/dev/null 2>&1 || true
fi
