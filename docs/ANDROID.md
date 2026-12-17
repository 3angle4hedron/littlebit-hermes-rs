# Android app

**Download:** [`littlebit-hermes.apk`](https://github.com/hunterlaidlawwork/littlebit-hermes/releases/download/v0.1.3/littlebit-hermes.apk)
from the v0.1.3 release — 5.1 MB, arm64, sha256 `5205659a7b4f52844d9d8429584dce0c49e4584f24a792dbf36e4d18fe272443`.
Built from the emulator-tested tree; read "not yet run on a physical phone" below
before relying on it.

**What this build is not.** Same shape as the Windows zip: the APK bundles an arm64
`llama-server` and a WebView chat page. There is no gate, no ledger, no skill pack in
it — those run in the Linux Python console. The phone gets a private local chat model;
the abstain-first runtime is not in this APK.


`android-app/` is a one-screen Android client for the local runtime. It is a
single `Activity` in Java with no AndroidX, built by a shell script — no Gradle
project, no dependency downloads.

What the app does, in order:

1. Downloads `Qwen3-0.6B-Q4_K_M.gguf` (378 MiB, from the same URL and SHA-256
   as `scripts/get-model.sh`) into `files/models/` on first launch, with a
   progress bar. The hash is re-checked on every launch; a mismatch deletes the
   partial file and fails loudly.
2. Starts the bundled `llama-server` from `nativeLibraryDir` on
   `127.0.0.1:8080` (`--ctx-size 4096`, `--alias littlebit`), logging to
   `files/llama-server.log`.
3. Loads `assets/chat.html` into a full-screen `WebView` (base URL
   `http://127.0.0.1:8080/`), which streams replies from
   `/v1/chat/completions` with `chat_template_kwargs: {enable_thinking: false}`.
   There is no Python and no Mission Control server on the phone; the chat page
   talks to `llama-server` directly.

Cleartext HTTP is permitted only for `127.0.0.1` and `localhost`; the only
requested permission is `INTERNET`.

## Install on a phone

1. On the phone: Settings → About phone → tap **Build number** seven times →
   Developer options → **USB debugging** on. Plug in and tap **Allow** on the RSA prompt.
2. From the computer, with the ADB in `platform-tools`:

```sh
adb devices -l                       # the phone's serial must be listed, not "unauthorized"
adb install -r littlebit-hermes.apk
adb shell am start -n com.littlebit.hermes/.MainActivity
```

Or one command for all three steps plus the `/health` wait:
`scripts/android-smoke.sh [path/to/littlebit-hermes.apk]` — it exits 2 with a
line saying why when the phone is absent, unauthorized, or twice-attached, and
only exits 0 when `http://127.0.0.1:8080/health` answers `{"status":"ok"}`.

3. The first launch downloads the 378 MiB model with a progress bar and starts the
   server when the SHA-256 matches. To check from the computer without looking at the
   screen (about 50 s after first launch):

```sh
adb forward tcp:8080 tcp:8080
curl -s http://127.0.0.1:8080/health   # {"status":"ok"}
```

The app is `com.littlebit.hermes`, one launcher activity (`.MainActivity`), one
permission. A second launch re-checks the model hash instead of downloading again.

## Build

Requires an Android SDK (`ANDROID_HOME` or `~/Android/Sdk`) with `build-tools`
and at least one `platforms/android-*/android.jar`, a JDK (`javac`, `keytool`),
and the arm64 `llama-server` in `dist/android-s25-ultra/` (gitignored; build it
from `runtime/` with the NDK, or point `LLAMA_SERVER_BIN=` at another binary):

```sh
android-app/build-apk.sh
# -> android-app/build/littlebit-hermes.apk
```

The build is `aapt2` → `javac` → `d8` → `zip` → `zipalign` → `apksigner`.
The APK is signed with the standard debug key at `~/.android/debug.keystore`
(created if absent; override with `ANDROID_DEBUG_KEYSTORE`), so `adb install -r`
works across rebuilds.

Environment overrides for other ABIs / test builds:

```sh
ABI=x86_64 LLAMA_SERVER_BIN=/path/to/x86_64/llama-server \
  OUT=/tmp/lb-x86.apk BUILD_DIR=/tmp/lb-x86-build android-app/build-apk.sh
```

`--vulkan` uses `dist/android-s25-ultra-vulkan/llama-server` instead (larger,
built for the S25 Ultra; untested elsewhere).

## What has been measured

- `tests/test_android_apk.py` builds the arm64 APK into a temp dir and checks:
  package `com.littlebit.hermes`, label `LittleBit Hermes`, `INTERNET` only,
  `native-code: 'arm64-v8a'`, min SDK 28, target SDK 33, launcher activity,
  `lib/arm64-v8a/libllamaserver.so` is a 64-bit aarch64 ELF, `assets/chat.html`
  talks to `/v1/chat/completions`, `apksigner verify` passes, and the model
  hash/URL matches `scripts/get-model.sh`. Skipped where no SDK is installed.
- Arm64 APK: 5,141,223 bytes, version 0.1.3 (compresses to about 5 MB: stripped
  `llama-server`, chat page, manifest).
- **Run on an Android 13 (API 33) x86_64 emulator** with an x86_64
  `llama-server` built from `runtime/` with the NDK 27 toolchain:
  fresh install → in-app download of the 378 MiB model → SHA check → server
  starts → `/health` returns `{"status":"ok"}` about 50 s after first launch;
  a message typed through `adb input` into the chat page (`Say hello in three
  words`) got a streamed reply `Hello!` from the model; `adb forward` +
  `curl /v1/chat/completions` reproduced `content: "hello"`.
- **Not yet run on a physical phone.** The arm64 binary inside the shipped APK
  is verified as aarch64 ELF with no missing shared libraries (`libm`, `libdl`,
  `libc` only), but nobody has installed this APK on real arm64 hardware yet.
  The emulator cannot close that gap either: an arm64 system image refuses to
  start on an x86_64 host — `Avd's CPU Architecture 'arm64' is not supported by
  the QEMU2 emulator on x86_64 host. System image must match the host
  architecture.` The emulator run above used an x86_64 build of the same code.
  Until someone does, the README keeps its "Linux x86_64" support statement.
