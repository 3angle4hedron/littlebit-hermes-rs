#!/usr/bin/env bash
# One command for a first run on Linux x86_64.
#
#   bash scripts/install.sh                setup + prebuilt llama-server + 378 MiB model
#   bash scripts/install.sh --desktop      also write the desktop entry (no root)
#   bash scripts/install.sh --start        hand over to ./start.sh when it is done
#   bash scripts/install.sh --help
#
# Each step is skipped when its artefact already exists and passes the same
# check ./start.sh --check uses, so running it twice changes nothing.
set -euo pipefail

ROOT="${LITTLEBIT_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
RELEASE="https://github.com/hunterlaidlawwork/littlebit-hermes/releases/download/v0.1.3"
TAR_URL="$RELEASE/llama-server-linux-x86_64.tar.gz"
TAR_SHA="596acc7713ac7ac26dc495a27c1e011094d5f2709a0a97b96b64f7f3a8ee9f34"
DIST="$ROOT/dist/linux-x86_64"
BIN="$DIST/llama-server"

DESKTOP=0
START=0
for arg in "$@"; do
  case "$arg" in
    --desktop) DESKTOP=1 ;;
    --start)   START=1 ;;
    -h|--help) sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "install.sh: unknown option '$arg' (try --help)" >&2; exit 2 ;;
  esac
done

step() { printf '\n== %s\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

step "1/4 checking what the installer needs"
for tool in bash curl tar sha256sum; do
  have "$tool" || { echo "  missing: $tool"; exit 1; }
done
PY="${LITTLEBIT_PYTHON:-$(command -v python3 || true)}"
[ -n "$PY" ] || { echo "  missing: python3 (3.10 or newer)"; exit 1; }
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
  || { echo "  python3 is $("$PY" -V 2>&1); 3.10 or newer is required"; exit 1; }
echo "  python3 $("$PY" -c 'import sys; print(".".join(map(str, sys.version_info[:3])))')"

step "2/4 setup (venv + doctor)"
make --no-print-directory -C "$ROOT" setup PYTHON="$PY"

step "3/4 llama-server (prebuilt, no cmake)"
if [ -x "$BIN" ]; then
  echo "  already present: $BIN ($(stat -c %s "$BIN") bytes)"
else
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  echo "  downloading $TAR_URL"
  curl -fL --retry 3 -o "$tmp/llama-server.tar.gz" "$TAR_URL"
  echo "$TAR_SHA  $tmp/llama-server.tar.gz" | sha256sum -c -
  mkdir -p "$DIST"
  tar xzf "$tmp/llama-server.tar.gz" -C "$DIST"
  ( cd "$DIST" && sha256sum -c SHA256SUMS )
  chmod 755 "$BIN"
  echo "  installed: $BIN ($(stat -c %s "$BIN") bytes)"
fi

step "4/4 model (Qwen3-0.6B Q4_K_M, 378 MiB)"
MODEL="$ROOT/models/qwen3-0.6b-base/qwen3-0.6b-base-q4_k_m.gguf"
if [ -f "$MODEL" ]; then
  echo "  already present: $MODEL"
else
  bash "$ROOT/scripts/get-model.sh"
fi

if [ "$DESKTOP" = 1 ]; then
  step "desktop entry"
  bash "$ROOT/scripts/install-desktop.sh"
fi

if [ "$START" = 1 ]; then
  step "starting"
  exec bash "$ROOT/start.sh"
fi

echo
echo "ready. start it with:  ./start.sh"
echo "console on http://127.0.0.1:11437   API on http://127.0.0.1:11435"
