#!/usr/bin/env bash
# Download the base chat model and verify it byte-for-byte.
#
#   bash scripts/get-model.sh                 Qwen3-0.6B Q4_K_M (378 MiB)
#   bash scripts/get-model.sh --f16           the 1.5 GiB f16 reference
#
# The SHA-256 below is the value Hugging Face publishes in its LFS metadata, so
# a truncated or tampered download fails here instead of at inference time.
set -euo pipefail

ROOT="${LITTLEBIT_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
if [ -n "${LITTLEBIT_MODEL_DIR:-}" ]; then
  DEST="$LITTLEBIT_MODEL_DIR"
else
  MODELS_ROOT="${LITTLEBIT_MODELS_DIR:-$ROOT/models}"
  if [ -n "${LITTLEBIT_MODELS_DIR:-}" ] && [ -d "${LITTLEBIT_MODELS_DIR}/models" ]; then
    MODELS_ROOT="${LITTLEBIT_MODELS_DIR}/models"
  fi
  DEST="$MODELS_ROOT/qwen3-0.6b-base"
fi

case "${1:-}" in
  --f16)
    FILE="Qwen3-0.6B-BF16.gguf"
    SHA="f9c9f1d3c1e21755b82d4e165f88dbbbd4355646d632fb5d6cef7c66ed4ee04e"
    SIZE_NOTE="1.1 GiB"
    OUT_NAME="qwen3-0.6b-base-bf16.gguf"
    ;;
  "")
    FILE="Qwen3-0.6B-Q4_K_M.gguf"
    SHA="ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a"
    SIZE_NOTE="378 MiB"
    OUT_NAME="qwen3-0.6b-base-q4_k_m.gguf"
    ;;
  -h|--help)
    sed -n '2,9p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 0
    ;;
  *)
    echo "get-model.sh: unknown option '$1' (try --help)" >&2
    exit 2
    ;;
esac

URL="https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/resolve/main/${FILE}?download=true"
OUT="$DEST/$OUT_NAME"

for tool in curl sha256sum; do
  command -v "$tool" >/dev/null || { echo "get-model.sh: $tool is required" >&2; exit 1; }
done

mkdir -p "$DEST"
echo "model : $FILE  ($SIZE_NOTE)"
echo "from  : $URL"
echo "to    : $OUT"
echo ""

if [ -f "$OUT" ] && [ -s "$OUT" ]; then
  if [ -z "$SHA" ]; then
    echo "already present, no checksum published for this file: $OUT"
    exit 0
  fi
  echo "found existing file, verifying…"
else
  curl -fL --retry 3 --retry-delay 2 -C - --progress-bar -o "$OUT.part" "$URL"
  mv "$OUT.part" "$OUT"
fi

if [ -n "$SHA" ]; then
  ACTUAL="$(sha256sum "$OUT" | awk '{print $1}')"
  if [ "$ACTUAL" != "$SHA" ]; then
    echo "" >&2
    echo "checksum mismatch — deleting the bad file." >&2
    echo "  expected $SHA" >&2
    echo "  actual   $ACTUAL" >&2
    rm -f "$OUT"
    exit 1
  fi
  echo "sha256 verified: $ACTUAL"
fi

echo ""
echo "ready. start the stack with:  ./start.sh"
echo "or point another client at:   http://127.0.0.1:${LITTLEBIT_API_PORT:-11435}/v1"
