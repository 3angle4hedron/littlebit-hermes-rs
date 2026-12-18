#!/usr/bin/env bash
# Install the arm64 APK on a USB-attached phone, launch it, and wait for /health.
#
#   scripts/android-smoke.sh [path/to/littlebit-hermes.apk] [--timeout 180] [--port N]
#
# The four commands this replaces are in docs/ANDROID.md under "Install on a
# phone". It refuses to guess: no device, an "unauthorized" device (RSA prompt
# not tapped on the phone) or more than one device all stop with exit 2 and a
# line saying which. Exit 0 only when http://127.0.0.1:8080/health answers
# {"status":"ok"} after the launch.
set -euo pipefail

APK="android-app/build/littlebit-hermes.apk"
TIMEOUT=180
PORT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --timeout) TIMEOUT="${2:-120}"; shift 2 ;;
    --port) PORT="${2:?--port needs a number}"; shift 2 ;;
    -h|--help) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) APK="$1"; shift ;;
  esac
done

command -v adb >/dev/null 2>&1 || { echo "adb not on PATH (Android platform-tools)" >&2; exit 2; }
[ -f "$APK" ] || { echo "APK not found: $APK" >&2; exit 2; }

adb start-server >/dev/null 2>&1 || true
mapfile -t SERIALS < <(adb devices | awk 'NR>1 && NF >= 2 {print $1}')
STATES=()
while read -r s st; do [ -n "${s:-}" ] && STATES+=("$s=$st"); done < <(adb devices | awk 'NR>1 && NF>=2 {print $1, $2}')

if [ "${#SERIALS[@]}" -eq 0 ]; then
  echo "no device attached — adb devices is empty." >&2
  echo "  plug the phone in with USB debugging on, tap Allow on the RSA prompt." >&2
  exit 2
fi
if [ "${#SERIALS[@]}" -gt 1 ]; then
  echo "more than one device: ${STATES[*]} — set ANDROID_SERIAL to pick one." >&2
  exit 2
fi
STATE=$(adb devices | awk 'NR>1 && NF>=2 {print $2}' | head -1)
if [ "$STATE" != "device" ]; then
  echo "device is '$STATE', not 'device' — tap Allow on the phone's USB debugging prompt, then re-run." >&2
  exit 2
fi

if [ -z "$PORT" ]; then
  PORT=$(python3 - <<'PY'
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()
PY
)
fi

echo "== device: $SERIALS  |  host port $PORT -> phone 8080"
adb install -r "$APK" | tail -1
adb shell am start -n com.littlebit.hermes/.MainActivity >/dev/null
adb forward "tcp:$PORT" tcp:8080 >/dev/null
cleanup() { adb forward --remove "tcp:$PORT" >/dev/null 2>&1 || true; }
trap cleanup EXIT

echo "== waiting up to ${TIMEOUT}s for http://127.0.0.1:$PORT/health"
deadline=$(( $(date +%s) + TIMEOUT ))
while [ "$(date +%s)" -lt "$deadline" ]; do
  if body=$(curl -s -m 3 "http://127.0.0.1:$PORT/health" 2>/dev/null) && [ -n "$body" ]; then
    echo "health: $body"
    case "$body" in
      *'"status":"ok"'*|*'"status": "ok"'*)
        echo "== chat probe: POST /v1/chat/completions"
        # Same as the phone's own chat page: Qwen3 spends its budget in
        # reasoning_content unless enable_thinking is false, which leaves
        # content empty and finish_reason=length. Retry without the kwarg at a
        # larger cap for servers that ignore chat_template_kwargs.
        content=""
        for PROBE in \
          '{"model":"littlebit","messages":[{"role":"user","content":"Say hello in three words"}],"max_tokens":64,"chat_template_kwargs":{"enable_thinking":false}}' \
          '{"model":"littlebit","messages":[{"role":"user","content":"Say hello in three words"}],"max_tokens":512}'; do
          if reply=$(curl -s -m 120 "http://127.0.0.1:$PORT/v1/chat/completions" \
              -H "Content-Type: application/json" -d "$PROBE" 2>/dev/null); then
            content=$(printf "%s" "$reply" | python3 -c 'import json,sys
d=json.load(sys.stdin)
print((((d.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip())' 2>/dev/null || true)
            [ -n "$content" ] && break
          fi
        done
        if [ -n "$content" ]; then
          echo "chat: $content"
          echo "== android smoke: PASS"
          exit 0
        fi
        echo "chat: empty or unparseable reply from /v1/chat/completions" >&2
        echo "== android smoke: FAIL — /health was ok but the server did not answer a completion" >&2
        exit 1
        ;;
    esac
  fi
  sleep 2
done
echo "== android smoke: FAIL — no /health after ${TIMEOUT}s (first launch downloads 378 MiB)" >&2
exit 1
