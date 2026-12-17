#!/usr/bin/env bash
# Build the Windows zip: official llama.cpp b12257 Windows CPU server (pruned to
# the files the server loads) + start-littlebit.bat + open-browser.bat.
# The server binary is the upstream release; our LittleBit-format patch is not
# in it, so it runs standard GGUF models (the default Qwen3-0.6B) only.
set -euo pipefail

APP="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$APP/../.." && pwd)"
OUT_DIR="$ROOT/dist/windows-x86_64"
VERSION="$(python3 -c "import re; print(re.search(r'__version__\s*=\s*[\"\\']([^\"\\']+)', open('$ROOT/littlebit_version.py').read()).group(1))")"
URL="https://github.com/ggml-org/llama.cpp/releases/download/b12257/llama-b12257-bin-win-cpu-x64.zip"
SHA="9dbb472a6a47cba710bc8a84df921312720e84d08af870df4398884f3d022aef"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
ZIP="$WORK/llama.zip"
if [ -n "${LLAMA_WIN_ZIP:-}" ] && [ -f "${LLAMA_WIN_ZIP}" ]; then
  cp "${LLAMA_WIN_ZIP}" "$ZIP"
else
  curl -fsSL -o "$ZIP" "$URL"
fi
echo "$SHA  $ZIP" | sha256sum -c - >/dev/null

unzip -q "$ZIP" -d "$WORK/x"
STAGE="$WORK/stage"
mkdir -p "$STAGE"
for f in llama-server.exe llama-server-impl.dll llama.dll llama-common.dll \
         ggml.dll ggml-base.dll libomp.dll mtmd.dll LICENSE-LLVM-OpenMP; do
  cp "$WORK/x/$f" "$STAGE/"
done
cp "$WORK"/x/ggml-cpu-*.dll "$STAGE/"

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

mkdir -p "$OUT_DIR"
rm -f "$OUT_DIR/littlebit-hermes-windows-x86_64.zip" "$OUT_DIR/SHA256SUMS"
(cd "$STAGE" && zip -9 -q -X -r "$OUT_DIR/littlebit-hermes-windows-x86_64.zip" .)
(cd "$OUT_DIR" && sha256sum littlebit-hermes-windows-x86_64.zip > SHA256SUMS)

SIZE="$(stat -c%s "$OUT_DIR/littlebit-hermes-windows-x86_64.zip")"
echo "== done: $OUT_DIR/littlebit-hermes-windows-x86_64.zip ($SIZE bytes, version $VERSION)"
echo "== $(cat "$OUT_DIR/SHA256SUMS")"
unzip -l "$OUT_DIR/littlebit-hermes-windows-x86_64.zip" | tail -2
