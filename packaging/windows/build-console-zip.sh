#!/usr/bin/env bash
# Build the Windows console zip: official CPython 3.12 embeddable package +
# hub/ reflex/ packs/ littlebit3/ + the same stock llama.cpp b12257 Windows CPU
# server the chat zip ships + a batch launcher for Mission Control.
#
# The console is stdlib-only, so the embeddable interpreter is enough: no
# installer, no pip, no PyInstaller, no Electron. The server is the upstream
# release; it runs standard GGUF models only (LittleBit GGUFs need runtime/).
set -euo pipefail

APP="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$APP/../.." && pwd)"
OUT_DIR="$ROOT/dist/windows-x86_64"
VERSION="$(python3 -c "import re; print(re.search(r'__version__\s*=\s*[\"\\']([^\"\\']+)', open('$ROOT/littlebit_version.py').read()).group(1))")"

PY_URL="https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
PY_SHA="4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
LLAMA_URL="https://github.com/ggml-org/llama.cpp/releases/download/b12257/llama-b12257-bin-win-cpu-x64.zip"
LLAMA_SHA="9dbb472a6a47cba710bc8a84df921312720e84d08af870df4398884f3d022aef"
# Set LITTLEBIT_WIN_SERVER_DIR to a directory holding llama-server.exe built by
# .github/workflows/windows-server.yml (artifact windows-server-x86_64) and that
# LittleBit-patched binary ships instead of the upstream one. It has no built-in
# web UI, so the zip then carries llama/ui/index.html served with --path.
SERVER_DIR="${LITTLEBIT_WIN_SERVER_DIR:-}"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

fetch() {  # fetch <url> <sha> <dest> <env-override-name>
  local url="$1" sha="$2" dest="$3" override="$4"
  local local_copy="${!override:-}"
  if [ -n "$local_copy" ] && [ -f "$local_copy" ]; then
    cp "$local_copy" "$dest"
  else
    curl -fsSL -o "$dest" "$url"
  fi
  echo "$sha  $dest" | sha256sum -c - >/dev/null
}

fetch "$PY_URL" "$PY_SHA" "$WORK/python-embed.zip" PYTHON_EMBED_ZIP
fetch "$LLAMA_URL" "$LLAMA_SHA" "$WORK/llama.zip" LLAMA_WIN_ZIP

STAGE="$WORK/stage"
mkdir -p "$STAGE/python" "$STAGE/app" "$STAGE/llama"

unzip -q "$WORK/python-embed.zip" -d "$STAGE/python"
if [ -n "$SERVER_DIR" ]; then
  test -f "$SERVER_DIR/llama-server.exe" || { echo "no llama-server.exe in $SERVER_DIR" >&2; exit 1; }
  cp "$SERVER_DIR/llama-server.exe" "$STAGE/llama/"
  [ -f "$ROOT/runtime/LICENSE" ] && cp "$ROOT/runtime/LICENSE" "$STAGE/llama/LICENSE-llama.cpp"
  mkdir -p "$STAGE/llama/ui"
  cp "$ROOT/android-app/assets/chat.html" "$STAGE/llama/ui/index.html"
  echo "== server: $SERVER_DIR/llama-server.exe ($(stat -c%s "$STAGE/llama/llama-server.exe") bytes, LittleBit-patched)"
else
  unzip -q "$WORK/llama.zip" -d "$WORK/x"
  for f in llama-server.exe llama-server-impl.dll llama.dll llama-common.dll \
           ggml.dll ggml-base.dll libomp.dll mtmd.dll LICENSE-LLVM-OpenMP; do
    cp "$WORK/x/$f" "$STAGE/llama/"
  done
  cp "$WORK"/x/ggml-cpu-*.dll "$STAGE/llama/"
fi

# The console tree. Nothing here is compiled or generated; drop bytecode caches.
for d in hub reflex packs littlebit3 media; do
  cp -r "$ROOT/$d" "$STAGE/app/$d"
  find "$STAGE/app/$d" -name "__pycache__" -type d -prune -exec rm -rf {} +
done
cp "$ROOT/littlebit_version.py" "$STAGE/app/"

# Batch files must be CRLF. The chat launcher in llama/ is the one from the chat
# zip; its %~dp0-relative paths work unchanged two directories down.
python3 - "$APP" "$STAGE" <<'PY'
import sys
from pathlib import Path
app, stage = Path(sys.argv[1]), Path(sys.argv[2])
for src, dst in (("start-console.bat", stage / "start-console.bat"),
                 ("open-console.bat", stage / "open-console.bat"),
                 ("start-littlebit.bat", stage / "llama" / "start-littlebit.bat"),
                 ("open-browser.bat", stage / "llama" / "open-browser.bat")):
    data = (app / src).read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    dst.write_bytes(data)
PY
cp "$APP/console-README.txt" "$STAGE/README.txt"
cp "$APP/README.txt" "$STAGE/llama/README.txt"

mkdir -p "$OUT_DIR"
rm -f "$OUT_DIR/littlebit-hermes-console-windows-x86_64.zip" "$OUT_DIR/SHA256SUMS.console"
(cd "$STAGE" && zip -9 -q -X -r "$OUT_DIR/littlebit-hermes-console-windows-x86_64.zip" .)
(cd "$OUT_DIR" && sha256sum littlebit-hermes-console-windows-x86_64.zip > SHA256SUMS.console)

SIZE="$(stat -c%s "$OUT_DIR/littlebit-hermes-console-windows-x86_64.zip")"
echo "== done: $OUT_DIR/littlebit-hermes-console-windows-x86_64.zip ($SIZE bytes, version $VERSION)"
echo "== $(cat "$OUT_DIR/SHA256SUMS.console")"
unzip -l "$OUT_DIR/littlebit-hermes-console-windows-x86_64.zip" | tail -2
