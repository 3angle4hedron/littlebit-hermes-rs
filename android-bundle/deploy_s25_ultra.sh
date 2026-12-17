#!/usr/bin/env bash
# Deploy LittleBit-3 runtime + model to Samsung Galaxy S25 Ultra (Snapdragon 8 Elite, 12GB RAM) over ADB.
# Usage:
#   ./deploy_s25_ultra.sh <model.gguf> [bench|serve|run] [prompt]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODEL="${1:-$ROOT/models/littlebit-qwen3-0.6b/littlebit-qwen3-0.6b-q4_k.gguf}"
ACTION="${2:-bench}"
PROMPT="${3:-Explain why low-rank binary factorization makes 70B models fit on a phone.}"
PORT="${S25_PORT:-11436}"
USE_VULKAN="${S25_VULKAN:-0}"

if [ "$USE_VULKAN" = "1" ] && [ -x "$ROOT/dist/android-s25-ultra-vulkan/littlebit" ]; then
  BIN_DIR="$ROOT/dist/android-s25-ultra-vulkan"
else
  BIN_DIR="$ROOT/dist/android-s25-ultra"
fi

[ -f "$MODEL" ] || { echo "Model not found: $MODEL" >&2; exit 1; }
[ -x "$BIN_DIR/littlebit" ] || { echo "Android binary missing in $BIN_DIR" >&2; exit 1; }

SERIAL="${ANDROID_SERIAL:-$(adb devices | awk 'NR>1 && $2=="device"{print $1; exit}')}"
[ -n "$SERIAL" ] || { echo "No ADB device connected. Enable USB/Wireless Debugging on your S25 Ultra." >&2; exit 1; }

DEV_DIR="/data/local/tmp/littlebit"
NAME="$(basename "$MODEL")"
echo "[s25-ultra] Target: $SERIAL ($(adb -s "$SERIAL" shell getprop ro.product.model | tr -d '\r'))"
echo "[s25-ultra] Binaries: $BIN_DIR"
adb -s "$SERIAL" shell "mkdir -p $DEV_DIR"
for f in littlebit llama-server liblittlebit.so; do
  if [ -f "$BIN_DIR/$f" ]; then
    adb -s "$SERIAL" push "$BIN_DIR/$f" "$DEV_DIR/$f" >/dev/null
  fi
done
adb -s "$SERIAL" shell "chmod 755 $DEV_DIR/littlebit $DEV_DIR/llama-server"

LOCAL_SZ="$(stat -c %s "$MODEL")"
REMOTE_SZ="$(adb -s "$SERIAL" shell "stat -c %s '$DEV_DIR/$NAME' 2>/dev/null || echo 0" | tr -d '\r ')"
if [ "$LOCAL_SZ" != "$REMOTE_SZ" ]; then
  echo "[s25-ultra] Pushing $NAME ($((LOCAL_SZ / 1048576)) MiB)..."
  adb -s "$SERIAL" push "$MODEL" "$DEV_DIR/$NAME"
else
  echo "[s25-ultra] Model already present on device ($NAME)."
fi

MEM_AVAIL_KB="$(adb -s "$SERIAL" shell "grep MemAvailable /proc/meminfo | tr -s ' ' | cut -d ' ' -f 2" | tr -d '\r ')"
[ -n "$MEM_AVAIL_KB" ] || MEM_AVAIL_KB=4000000
MODEL_KB="$((LOCAL_SZ / 1024))"
REPACK_FLAG=""
KV_TYPE="q8_0"
CTX="4096"
if [ "$MODEL_KB" -gt "$((MEM_AVAIL_KB * 65 / 100))" ]; then
  REPACK_FLAG="--no-repack"
  KV_TYPE="q4_0"
  CTX="2048"
  echo "[s25-ultra] Large model relative to free RAM ($((MEM_AVAIL_KB/1024)) MiB) -> enabling UFS 4.0 mmap stream (--no-repack, Q4_0 KV)"
fi

case "$ACTION" in
  bench)
    adb -s "$SERIAL" shell "cd $DEV_DIR && LD_LIBRARY_PATH=. ./littlebit bench '$NAME' -t 6 $REPACK_FLAG"
    ;;
  run)
    adb -s "$SERIAL" shell "cd $DEV_DIR && LD_LIBRARY_PATH=. ./littlebit run '$NAME' -t 6 $REPACK_FLAG -p $(printf '%q' "$PROMPT") -n 96"
    ;;
  serve)
    adb -s "$SERIAL" shell "pkill -f llama-server || true" >/dev/null 2>&1 || true
    NGL_ARG="-ngl 0"
    if [ "$USE_VULKAN" = "1" ]; then
      NGL_ARG="-ngl 99"
    fi
    nohup adb -s "$SERIAL" shell -T "cd $DEV_DIR && LD_LIBRARY_PATH=. ./llama-server -m '$NAME' --host 127.0.0.1 --port $PORT -t 6 -c $CTX -ctk $KV_TYPE -ctv $KV_TYPE -fa on $NGL_ARG $REPACK_FLAG --jinja > $DEV_DIR/server.log 2>&1 </dev/null" >/dev/null 2>&1 </dev/null &
    sleep 2
    adb -s "$SERIAL" forward "tcp:$PORT" "tcp:$PORT"
    echo "[s25-ultra] OpenAI server started on S25 Ultra and forwarded to http://127.0.0.1:$PORT/v1"
    echo "[s25-ultra] Hermes can now use it via: hermes --provider littlebit (or http://127.0.0.1:$PORT/v1)"
    ;;
  *)
    echo "Unknown action: $ACTION (use bench | run | serve)" >&2
    exit 1
    ;;
esac
