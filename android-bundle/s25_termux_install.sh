#!/usr/bin/env bash
# Standalone Zero-PC Termux installer for Samsung Galaxy S25 Ultra (runs completely offline on-device!).
# Copy dist/android-s25-ultra/* and hub/*.py to your phone (e.g. /sdcard/littlebit-hermes) and run this inside Termux.
set -euo pipefail

SRC_DIR="${1:-/sdcard/littlebit-hermes}"
DEST="$HOME/littlebit-hermes"
mkdir -p "$DEST/bin" "$DEST/models" "$DEST/hub"

cp -f "$SRC_DIR/littlebit" "$SRC_DIR/llama-server" "$SRC_DIR/liblittlebit.so" "$DEST/bin/"
chmod 755 "$DEST/bin/littlebit" "$DEST/bin/llama-server"
[ -d "$SRC_DIR/hub" ] && cp -f "$SRC_DIR/hub"/*.py "$DEST/hub/" || true

cat > "$DEST/serve.sh" <<'EOF'
#!/usr/bin/env bash
MODEL="${1:?Usage: ./serve.sh /path/to/model.gguf [port]}"
PORT="${2:-11435}"
export LD_LIBRARY_PATH="$HOME/littlebit-hermes/bin:${LD_LIBRARY_PATH:-}"
exec "$HOME/littlebit-hermes/bin/llama-server" \
  -m "$MODEL" --host 127.0.0.1 --port "$PORT" \
  -t 6 -c 4096 -ctk q8_0 -ctv q8_0 -fa on --jinja
EOF
chmod 755 "$DEST/serve.sh"

echo "Installed LittleBit-3 S25 Ultra runtime to $DEST"
echo "Run a model offline:  $DEST/serve.sh $DEST/models/<model>.gguf"
echo "Open chat in Chrome:  http://127.0.0.1:11435"
echo "Run Model Hub UI:     python $DEST/hub/web_server.py --host 127.0.0.1 --port 11437"
