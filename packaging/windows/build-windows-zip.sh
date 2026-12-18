#!/usr/bin/env bash
# Build the Windows zip: official llama.cpp b12257 Windows CPU server (pruned to
# the files the server loads) + start-littlebit.bat + open-browser.bat.
# By default the server binary is the upstream release; our LittleBit-format
# patch is not in it, so it runs standard GGUF models (the default Qwen3-0.6B)
# only. Set LITTLEBIT_WIN_SERVER_DIR to a directory holding llama-server.exe
# built by .github/workflows/windows-server.yml (artifact windows-server-x86_64,
# LittleBit-patched runtime/) and that binary is shipped instead: it loads
# LittleBit-format GGUFs and has no built-in web UI, so the zip then carries
# ui/index.html served with --path.
set -euo pipefail

APP="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$APP/../.." && pwd)"
OUT_DIR="$ROOT/dist/windows-x86_64"
VERSION="$(python3 -c "import re; print(re.search(r'__version__\s*=\s*[\"\\']([^\"\\']+)', open('$ROOT/littlebit_version.py').read()).group(1))")"
URL="https://github.com/ggml-org/llama.cpp/releases/download/b12257/llama-b12257-bin-win-cpu-x64.zip"
SHA="9dbb472a6a47cba710bc8a84df921312720e84d08af870df4398884f3d022aef"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
STAGE="$WORK/stage"
mkdir -p "$STAGE"
SERVER_DIR="${LITTLEBIT_WIN_SERVER_DIR:-}"
if [ -n "$SERVER_DIR" ]; then
  test -f "$SERVER_DIR/llama-server.exe" || { echo "no llama-server.exe in $SERVER_DIR" >&2; exit 1; }
  cp "$SERVER_DIR/llama-server.exe" "$STAGE/"
  [ -f "$ROOT/runtime/LICENSE" ] && cp "$ROOT/runtime/LICENSE" "$STAGE/LICENSE-llama.cpp"
  mkdir -p "$STAGE/ui"
  cp "$ROOT/android-app/assets/chat.html" "$STAGE/ui/index.html"
  echo "== server: $SERVER_DIR/llama-server.exe ($(stat -c%s "$STAGE/llama-server.exe") bytes, LittleBit-patched)"
else
  ZIP="$WORK/llama.zip"
  if [ -n "${LLAMA_WIN_ZIP:-}" ] && [ -f "${LLAMA_WIN_ZIP}" ]; then
    cp "${LLAMA_WIN_ZIP}" "$ZIP"
  else
    curl -fsSL -o "$ZIP" "$URL"
  fi
  echo "$SHA  $ZIP" | sha256sum -c - >/dev/null

  unzip -q "$ZIP" -d "$WORK/x"
  for f in llama-server.exe llama-server-impl.dll llama.dll llama-common.dll \
           ggml.dll ggml-base.dll libomp.dll mtmd.dll LICENSE-LLVM-OpenMP; do
    cp "$WORK/x/$f" "$STAGE/"
  done
  cp "$WORK"/x/ggml-cpu-*.dll "$STAGE/"
fi

# Windows batch files must be CRLF.
python3 - "$APP" "$STAGE" <<'PY'
import sys
from pathlib import Path
app, stage = Path(sys.argv[1]), Path(sys.argv[2])
for name in ("start-littlebit.bat", "open-browser.bat"):
    data = (app / name).read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    (stage / name).write_bytes(data)
PY
cp "$APP/README.txt" "$STAGE/README.txt"
if [ -n "$SERVER_DIR" ]; then
  python3 - "$STAGE/README.txt" <<'README_PATCH'
import sys
from pathlib import Path
p = Path(sys.argv[1]); t = p.read_text()
t = t.replace("""Then llama-server starts on http://127.0.0.1:8080/ and your browser opens
its chat page. Close the black window to stop the server. Nothing else
leaves this machine; the model runs on the CPU of this PC.""",
"""Then llama-server starts on http://127.0.0.1:8080/ and your browser opens
the bundled chat page (ui/index.html, served with --path). Close the black
window to stop the server. Nothing else leaves this machine; the model runs
on the CPU of this PC.""")
t = t.replace("""  llama-server.exe + DLLs   llama.cpp b12257 official win-cpu-x64 server
                            (https://github.com/ggml-org/llama.cpp/releases/tag/b12257)""",
"""  llama-server.exe          llama.cpp b12257 built from this repo's runtime/
                            with the LittleBit patch (MSVC, static, no DLLs)
  ui/index.html             the chat page the server hosts""")
t = t.replace("""Note: this server is the stock llama.cpp build. It runs standard GGUF models
such as the default Qwen3-0.6B; LittleBit-format GGUFs need the patched Linux
runtime or a source build (see the repo README).""",
"""Note: this server is the LittleBit-patched runtime build, so it runs both
standard GGUF models and LittleBit-format GGUFs. There is no gate, reflex
router or skill pack in this zip: it is the chat build.""")
p.write_text(t)
README_PATCH
fi

mkdir -p "$OUT_DIR"
rm -f "$OUT_DIR/littlebit-hermes-windows-x86_64.zip" "$OUT_DIR/SHA256SUMS"
(cd "$STAGE" && zip -9 -q -X -r "$OUT_DIR/littlebit-hermes-windows-x86_64.zip" .)
(cd "$OUT_DIR" && sha256sum littlebit-hermes-windows-x86_64.zip > SHA256SUMS)

SIZE="$(stat -c%s "$OUT_DIR/littlebit-hermes-windows-x86_64.zip")"
echo "== done: $OUT_DIR/littlebit-hermes-windows-x86_64.zip ($SIZE bytes, version $VERSION)"
echo "== $(cat "$OUT_DIR/SHA256SUMS")"
unzip -l "$OUT_DIR/littlebit-hermes-windows-x86_64.zip" | tail -2
