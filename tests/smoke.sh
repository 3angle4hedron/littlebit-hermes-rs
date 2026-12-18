#!/bin/sh
# Post-build smoke test for the repo checkout: the binary answers --help, verifies all 9 packs,
# lists the 5 pack templates and doctor reports a clean install. No network, no model call.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
bin=${LITTLEBIT_BIN:-}
if [ -z "$bin" ]; then
  for cand in "$here/target/release/littlebit" "$here/target/debug/littlebit"; do
    [ -x "$cand" ] && bin="$cand" && break
  done
fi
[ -n "$bin" ] || { echo "build first: cargo build --release --locked" >&2; exit 1; }

d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT

"$bin" --help >/dev/null
"$bin" --root "$here" packs verify >"$d/verify.json" || { echo "packs verify failed" >&2; exit 1; }
grep -q '"ok": true' "$d/verify.json" || { echo "packs verify not ok" >&2; exit 1; }
grep -q '"pack_count": 9' "$d/verify.json" || { echo "expected 9 packs" >&2; exit 1; }
"$bin" --root "$here" packs templates | grep -q '"template_id": "code-builder"' || {
  echo "templates missing code-builder" >&2
  exit 1
}
"$bin" --root "$here" doctor >"$d/doctor.json"
grep -q '"ok": true' "$d/doctor.json" || { echo "doctor not ok" >&2; exit 1; }
echo "smoke ok: packs=9 templates ok doctor ok"
