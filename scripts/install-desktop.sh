#!/usr/bin/env bash
# Add "LittleBit Hermes" to the current user's application menu. No root required.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
APPS="$DATA/applications"
ICONS="$DATA/icons"
mkdir -p "$APPS" "$ICONS"

cp "$ROOT/packaging/linux/littlebit-hermes.svg" "$ICONS/littlebit-hermes.svg"
chmod +x "$ROOT/scripts/desktop-launch.sh"

ENTRY="$APPS/littlebit-hermes.desktop"
esc() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }
ROOT_Q="$(esc "$ROOT")"
cat > "$ENTRY" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=LittleBit Hermes
Comment=Abstain-first local skill runtime — Mission Control console
Exec="$ROOT_Q/scripts/desktop-launch.sh"
Icon=$ICONS/littlebit-hermes.svg
Terminal=false
Categories=Development;Utility;
StartupNotify=false
EOF

echo "Installed: $ENTRY"
