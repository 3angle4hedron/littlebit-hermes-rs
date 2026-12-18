#!/usr/bin/env bash
# Build a signed debug APK without Gradle: aapt2 + javac + d8 + apksigner.
# Needs an Android SDK (ANDROID_HOME or ~/Android/Sdk) and the arm64 llama-server
# in dist/android-s25-ultra (make runtime-android, or the release).
set -euo pipefail

APP="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$APP/.." && pwd)"
SDK="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"
BUILD="${BUILD_DIR:-$APP/build}"
OUT="${OUT:-$BUILD/littlebit-hermes.apk}"
ABI="${ABI:-arm64-v8a}"
VERSION="$(python3 -c "import re,sys; print(re.search(r'__version__\s*=\s*[\"\\']([^\"\\']+)', open('$ROOT/littlebit_version.py').read()).group(1))")"

BINARY="${LLAMA_SERVER_BIN:-$ROOT/dist/android-s25-ultra/llama-server}"
if [ "${1:-}" = "--vulkan" ]; then
  BINARY="$ROOT/dist/android-s25-ultra-vulkan/llama-server"
fi
if [ ! -f "$BINARY" ]; then
  echo "missing llama-server for $ABI: $BINARY (build with make runtime-android)" >&2
  exit 1
fi
if [ ! -d "$SDK" ]; then
  echo "Android SDK not found: set ANDROID_HOME" >&2
  exit 1
fi

BT="$(ls -d "$SDK"/build-tools/* 2>/dev/null | sort -V | tail -1)"
PLATFORM_JAR="$(ls "$SDK"/platforms/android-*/android.jar 2>/dev/null | sort -V | tail -1)"
AAPT2="$BT/aapt2"; D8="$BT/d8"; ZIPALIGN="$BT/zipalign"; APKSIGNER="$BT/apksigner"
KEYTOOL="$(dirname "$(readlink -f "$(command -v javac)")")/keytool"
[ -x "$KEYTOOL" ] || KEYTOOL="$(command -v keytool || true)"
for t in "$AAPT2" "$D8" "$ZIPALIGN" "$APKSIGNER"; do
  [ -x "$t" ] || { echo "missing Android build tool: $t" >&2; exit 1; }
done
[ -f "$PLATFORM_JAR" ] || { echo "no platforms/android-*/android.jar under $SDK" >&2; exit 1; }

rm -rf "$BUILD"
mkdir -p "$BUILD/compiled" "$BUILD/gen" "$BUILD/classes" "$BUILD/dex" "$BUILD/native/lib/$ABI"

echo "== aapt2 compile + link"
"$AAPT2" compile --dir "$APP/res" -o "$BUILD/compiled/res.zip"
"$AAPT2" link \
  -o "$BUILD/unsigned.apk" \
  -I "$PLATFORM_JAR" \
  --manifest "$APP/AndroidManifest.xml" \
  -A "$APP/assets" \
  -R "$BUILD/compiled/res.zip" \
  --java "$BUILD/gen" \
  --auto-add-overlay

echo "== javac"
find "$APP/src" "$BUILD/gen" -name '*.java' > "$BUILD/sources.txt"
javac -source 8 -target 8  -bootclasspath "$PLATFORM_JAR:$BT/core-lambda-stubs.jar" -classpath "$PLATFORM_JAR" \
  -d "$BUILD/classes" @"$BUILD/sources.txt"

echo "== d8"
"$D8" --release --lib "$PLATFORM_JAR" --min-api 28 --output "$BUILD/dex" $(find "$BUILD/classes" -name '*.class')

echo "== package dex + native library"
cp "$BINARY" "$BUILD/native/lib/$ABI/libllamaserver.so"
(cd "$BUILD/dex" && zip -q "$BUILD/unsigned.apk" classes.dex)
(cd "$BUILD/native" && zip -q -r "$BUILD/unsigned.apk" lib)

echo "== zipalign + sign"
"$ZIPALIGN" -f 4 "$BUILD/unsigned.apk" "$BUILD/aligned.apk"
if [ -n "${ANDROID_KEYSTORE:-}" ]; then
  # Release key: pass ANDROID_KEYSTORE, ANDROID_KEYSTORE_PASS and (optionally)
  # ANDROID_KEY_ALIAS / ANDROID_KEY_PASS. The key never lives in the repo.
  # Changing the signer means the debug-signed build must be uninstalled once.
  : "${ANDROID_KEYSTORE_PASS:?ANDROID_KEYSTORE_PASS required with ANDROID_KEYSTORE}"
  KS_ALIAS="${ANDROID_KEY_ALIAS:-littlebit}"
  "$APKSIGNER" sign --ks "$ANDROID_KEYSTORE" --ks-key-alias "$KS_ALIAS" \
    --ks-pass "pass:$ANDROID_KEYSTORE_PASS" \
    --key-pass "pass:${ANDROID_KEY_PASS:-$ANDROID_KEYSTORE_PASS}" \
    --out "$OUT" "$BUILD/aligned.apk"
else
# One stable debug key (~/.android/debug.keystore, what Android Studio uses) so
# "adb install -r" keeps working across rebuilds; a keystore inside build/ would
# be wiped and every rebuild would demand an uninstall first.
KEYSTORE="${ANDROID_DEBUG_KEYSTORE:-$HOME/.android/debug.keystore}"
mkdir -p "$(dirname "$KEYSTORE")"
if [ ! -f "$KEYSTORE" ]; then
  "$KEYTOOL" -genkeypair -keystore "$KEYSTORE" -storepass android -alias androiddebugkey \
    -keypass android -dname "CN=Android Debug,O=Android,C=US" -keyalg RSA -keysize 2048 \
    -validity 10000 >/dev/null 2>&1
fi
"$APKSIGNER" sign --ks "$KEYSTORE" --ks-pass pass:android --key-pass pass:android \
  --out "$OUT" "$BUILD/aligned.apk"
fi
"$APKSIGNER" verify --print-certs "$OUT" >/dev/null

echo "== done: $OUT ($(stat -c%s "$OUT") bytes, version $VERSION)"
"$AAPT2" dump badging "$OUT" | grep -E "^package:|^application-label:|uses-permission: name='android.permission.INTERNET'|native-code:"
