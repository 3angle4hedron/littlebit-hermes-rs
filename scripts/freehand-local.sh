#!/usr/bin/env bash
# Drive microsoft/FreeHand (https://github.com/microsoft/FreeHand) with a local
# llama.cpp model already in this repo. FreeHand is one bash tool + a ~200-word
# prompt; it is a second harness for testing/working on the repo with no API key.
#
#   scripts/freehand-local.sh -m models/<model>/<file>.gguf -p "fix the failing test"
#   scripts/freehand-local.sh -m ~/.cache/lb-models/qwen3-4b-instruct-2507-q4_k_m.gguf -c
#
# Starts its own llama-server on $LITTLEBIT_FREEHAND_PORT (default 11439), waits
# for /health, runs freehand with --provider openai-chat against it, and stops
# the server on exit. FreeHand's session lands in ~/.freehand/sessions.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MODEL="${LITTLEBIT_MODEL:-}"
PORT="${LITTLEBIT_FREEHAND_PORT:-11439}"
CTX="${LITTLEBIT_FREEHAND_CTX:-8192}"
BIN="${LITTLEBIT_BIN:-$ROOT/dist/linux-x86_64/llama-server}"

while [ $# -gt 0 ]; do
  case "$1" in
    -m) MODEL="$2"; shift 2 ;;
    -p) PROMPT="$2"; shift 2 ;;
    --) shift; break ;;
    *) break ;;
  esac
done

if ! command -v freehand >/dev/null 2>&1; then
  echo "freehand not on PATH: curl -LsSf https://raw.githubusercontent.com/microsoft/FreeHand/main/install.sh | sh" >&2
  exit 1
fi
if [ -z "$MODEL" ]; then
  echo "need a model: -m path/to/model.gguf (an untuned 4B is the smallest local model that finishes a tool loop)" >&2
  exit 1
fi
[ -f "$MODEL" ] || { echo "no such model: $MODEL" >&2; exit 1; }
[ -x "$BIN" ] || { echo "no llama-server at $BIN (run make runtime)" >&2; exit 1; }

ALIAS="$(basename "$MODEL" .gguf)"
"$BIN" -m "$MODEL" --alias "$ALIAS" --host 127.0.0.1 --port "$PORT" --ctx-size "$CTX" \
  >"$ROOT/hub/logs/freehand-server.log" 2>&1 &
SERVER=$!
trap 'kill "$SERVER" 2>/dev/null || true' EXIT

for _ in $(seq 1 120); do
  if curl -fsS -m 2 "http://127.0.0.1:$PORT/v1/models" 2>/dev/null | grep -q "\"$ALIAS\""; then break; fi
  if ! kill -0 "$SERVER" 2>/dev/null; then
    echo "llama-server exited; see hub/logs/freehand-server.log" >&2
    tail -5 "$ROOT/hub/logs/freehand-server.log" >&2 || true
    exit 1
  fi
  sleep 1
done

ARGS=(--provider openai-chat --api-base "http://127.0.0.1:$PORT/v1" --model "$ALIAS")
# no exec: the EXIT trap must outlive freehand so the server is stopped again
if [ -n "${PROMPT:-}" ]; then
  freehand -p "$PROMPT" "${ARGS[@]}" "$@"
else
  freehand "${ARGS[@]}" "$@"
fi
