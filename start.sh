#!/usr/bin/env bash
# Turnkey launcher for LittleBit x Hermes Mission Control.
#
# Portable by design: resolves its own directory, no hardcoded home paths, and
# degrades honestly when a piece is missing instead of failing silently.
#
#   ./start.sh              start everything
#   ./start.sh --ui-only    Mission Control only (no model server)
#   ./start.sh --check      preflight report, start nothing
#
# Environment overrides:
#   LITTLEBIT_ROOT    repo root                (default: this script's directory)
#   LITTLEBIT_PYTHON  interpreter              (default: .venv/bin/python, then python3)
#   LITTLEBIT_MODEL   chat model .gguf         (default: best models/**/*.gguf)
#   LITTLEBIT_BIN     llama-server binary      (default: dist/linux-x86_64/llama-server)
#   LITTLEBIT_HOST    bind address             (default: 127.0.0.1)
#   LITTLEBIT_HUB_PORT  control plane port     (default: 11437)
#   LITTLEBIT_API_PORT  OpenAI API port        (default: 11435)
set -euo pipefail

ROOT="${LITTLEBIT_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
HOST="${LITTLEBIT_HOST:-127.0.0.1}"
HUB_PORT="${LITTLEBIT_HUB_PORT:-11437}"
API_PORT="${LITTLEBIT_API_PORT:-11435}"
ANDROID_PORT="${LITTLEBIT_ANDROID_PORT:-11436}"
MODELS_DIR="${LITTLEBIT_MODELS_DIR:-$ROOT/models}"
if [ -n "${LITTLEBIT_MODELS_DIR:-}" ] && [ -d "${LITTLEBIT_MODELS_DIR}/models" ]; then
  MODELS_DIR="${LITTLEBIT_MODELS_DIR}/models"
fi
MODE="full"

for arg in "$@"; do
  case "$arg" in
    --ui-only) MODE="ui" ;;
    --check)   MODE="check" ;;
    -h|--help) sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "start.sh: unknown option '$arg' (try --help)" >&2; exit 2 ;;
  esac
done

# ---------------------------------------------------------------- interpreter
pick_python() {
  if [ -n "${LITTLEBIT_PYTHON:-}" ]; then echo "$LITTLEBIT_PYTHON"; return; fi
  for cand in "$ROOT/.venv/bin/python" "$ROOT/.venv/bin/python3"; do
    [ -x "$cand" ] && { echo "$cand"; return; }
  done
  command -v python3.12 || command -v python3.11 || command -v python3.10 || command -v python3
}
PY="$(pick_python)" || { echo "start.sh: no Python 3.10+ found on PATH" >&2; exit 1; }

PY_OK=$("$PY" - <<'EOF' 2>/dev/null || echo 0
import sys
print(1 if sys.version_info >= (3, 10) else 0)
EOF
)
if [ "$PY_OK" != "1" ]; then
  echo "start.sh: $PY is $("$PY" -V 2>&1); need Python 3.10 or newer." >&2
  exit 1
fi

# ------------------------------------------------------------------- preflight
BIN="${LITTLEBIT_BIN:-$ROOT/dist/linux-x86_64/llama-server}"
[ -x "$BIN" ] || BIN=""

pick_model() {
  if [ -n "${LITTLEBIT_MODEL:-}" ]; then echo "$LITTLEBIT_MODEL"; return; fi
  # Prefer a quantised chat model; ignore LoRA adapters and f16 reference dumps.
  local best
  best="$(find "$MODELS_DIR" -maxdepth 2 -name '*.gguf' ! -name '*lora*' ! -name '*f16*' 2>/dev/null | sort | head -n 1)"
  [ -n "$best" ] || best="$(find "$MODELS_DIR" -maxdepth 2 -name '*.gguf' 2>/dev/null | sort | head -n 1)"
  echo "$best"
}
MODEL="$(pick_model)"

report() {
  echo "================================================================"
  echo "  LittleBit x Hermes — preflight"
  echo "================================================================"
  printf '  root        %s\n' "$ROOT"
  printf '  python      %s (%s)\n' "$PY" "$("$PY" -V 2>&1)"
  printf '  llama-server %s\n' "${BIN:-MISSING}"
  printf '  model       %s\n' "${MODEL:-MISSING}"
  echo "----------------------------------------------------------------"
  [ -n "$BIN" ]   || echo "  ! no llama-server. Build it:   make runtime   (needs cmake + a C++17 compiler)"
  [ -n "$MODEL" ] || echo "  ! no model weights. Fetch one: make model     (Qwen3-0.6B Q4_K_M, ~378 MiB)"
  [ -n "$BIN" ] && [ -n "$MODEL" ] && echo "  everything needed for a live chat server is present."
  echo "================================================================"
}

if [ "$MODE" = "check" ]; then
  report
  [ -n "$BIN" ] && [ -n "$MODEL" ] || exit 1
  exit 0
fi

mkdir -p "$ROOT/hub/logs"

echo "================================================================"
echo "  LittleBit x Hermes Local Runtime — starting"
echo "================================================================"

# ------------------------------------------------- 1. Mission Control console
pkill -f "$ROOT/hub/web_server.py" 2>/dev/null || true
pkill -f "hub/web_server.py --host $HOST --port $HUB_PORT" 2>/dev/null || true
sleep 0.3
nohup "$PY" "$ROOT/hub/web_server.py" --host "$HOST" --port "$HUB_PORT" \
  > "$ROOT/hub/logs/hub-ui-$HUB_PORT.log" 2>&1 &
HUB_PID=$!

# ------------------------------------------ 2. Local OpenAI-compatible server
SERVER_STATE="not requested"
if [ "$MODE" = "full" ]; then
  if curl -sf "http://$HOST:$API_PORT/health" >/dev/null 2>&1; then
    SERVER_STATE="something already answers on :$API_PORT — left alone (not started by this checkout)"
  elif [ -z "$BIN" ]; then
    SERVER_STATE="skipped — no llama-server binary (run: make runtime)"
  elif [ -z "$MODEL" ]; then
    SERVER_STATE="skipped — no model weights (run: make model)"
  else
    "$PY" "$ROOT/hub/runtime_mgr.py" start "$MODEL" --port "$API_PORT" >/dev/null 2>&1 \
      && SERVER_STATE="starting with $(basename "$MODEL") on :$API_PORT" \
      || SERVER_STATE="failed to start — see hub/logs/llama-server-$API_PORT.log"
  fi
fi

# ------------------------------------------------------------- 3. Verification
sleep 0.8
HUB_OK="OFFLINE"
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if curl -sf "http://$HOST:$HUB_PORT/api/status" >/dev/null 2>&1; then HUB_OK="ONLINE (pid $HUB_PID)"; break; fi
  sleep 0.4
done
[ "$HUB_OK" = "OFFLINE" ] && echo "  ! Mission Control did not answer — tail hub/logs/hub-ui-$HUB_PORT.log" >&2

SRV_OK="stopped"
curl -sf "http://$HOST:$API_PORT/health" >/dev/null 2>&1 && SRV_OK="online"

echo ""
echo "  Mission Control : http://$HOST:$HUB_PORT   [$HUB_OK]"
echo "  Local OpenAI API: http://$HOST:$API_PORT/v1 [$SRV_OK] — $SERVER_STATE"
echo "  S25 Ultra bridge: http://$HOST:$ANDROID_PORT/v1 (plug USB/ADB, then Push S25 in the UI)"
echo ""
echo "  Hermes commands once running:"
echo "    /littlebit status      /littlebit models      /littlebit train status"
echo "    /model --provider littlebit"
echo ""
echo "  Preflight any time: ./start.sh --check"
echo "================================================================"
