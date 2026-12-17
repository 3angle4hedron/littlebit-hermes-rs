#!/usr/bin/env bash
# Turnkey 1-command launcher for LittleBit-3.5 × Hermes Mission Control
set -euo pipefail

ROOT="/home/hunter/projects/littlebit-hermes"
PY="/home/hunter/.venvs/diffusion/bin/python"
[ -x "$PY" ] || PY="$(command -v python3.12 || command -v python3)"
mkdir -p "$ROOT/hub/logs"

echo "================================================================"
echo "  LittleBit-3.5 x Hermes Local Runtime — Starting Everything"
echo "================================================================"

# 1. Restart Mission Control Web UI on :11437 with latest code
pkill -f "$ROOT/hub/web_server.py" 2>/dev/null || true
sleep 0.3
nohup "$PY" "$ROOT/hub/web_server.py" --host 127.0.0.1 --port 11437 \
  > "$ROOT/hub/logs/hub-ui-11437.log" 2>&1 &
HUB_PID=$!

# 2. Ensure a local OpenAI model server is up on :11435 if not already serving
if ! curl -sf http://127.0.0.1:11435/health >/dev/null 2>&1; then
  DEFAULT_MODEL="$(find "$ROOT/models" -maxdepth 2 -name '*q4_k.gguf' | head -n 1 || true)"
  if [ -n "$DEFAULT_MODEL" ]; then
    echo "Starting Linux Vulkan server on :11435 with $(basename "$DEFAULT_MODEL")..."
    "$PY" "$ROOT/hub/runtime_mgr.py" start "$DEFAULT_MODEL" --port 11435 >/dev/null
  fi
fi

# 3. Verify health
sleep 0.6
HUB_OK="OFFLINE"
curl -sf http://127.0.0.1:11437/api/status >/dev/null 2>&1 && HUB_OK="ONLINE (PID $HUB_PID)"
SRV_OK="STOPPED"
curl -sf http://127.0.0.1:11435/health >/dev/null 2>&1 && SRV_OK="ONLINE"

echo ""
echo "  Mission Control UI : http://127.0.0.1:11437   [$HUB_OK]"
echo "  OpenAI API Server  : http://127.0.0.1:11435/v1 [$SRV_OK]"
echo "  S25 Ultra Bridge   : http://127.0.0.1:11436/v1 (plug USB/ADB + click Push S25)"
echo ""
echo "  Quick Hermes commands:"
echo "    /littlebit status          /littlebit models         /littlebit train status"
echo "    /model --provider littlebit   (switch Hermes to your running local model)"
echo "================================================================"
