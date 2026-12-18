# Windows

**Download:** [`littlebit-hermes-windows-x86_64.zip`](https://github.com/hunterlaidlawwork/littlebit-hermes/releases/download/v0.1.3/littlebit-hermes-windows-x86_64.zip)
from the v0.1.3 release — 4.5 MB, sha256 `1becaee04019b5552fcce859f7d63696a46d84feb759a52d180dcc58eb26c79a`.
Exercised under Wine 12, built and run on a GitHub `windows-latest` runner (Windows Server), and
run once on a Windows 11 image (tiny11 build 10.0.22000.708) in QEMU/KVM — not yet on physical
Windows hardware.

**What this build is not.** The zip holds `llama-server.exe`, `ui/index.html`, two batch
files, the llama.cpp licence and a README — no Python, no Mission Control, no reflex
router, no skill packs. The Abstain-First gate that refuses a skill it was never trained
on is not in this build; it lives in the Linux console. A Windows user gets a private
local chat model, not the skill runtime. The server **is** the LittleBit-patched build,
so it runs both standard GGUF models (the default Qwen3-0.6B) and LittleBit-format GGUFs.


`packaging/windows/` builds two zips. The first is the chat one below: llama.cpp
b12257 built from this repo's `runtime/` (LittleBit patch applied) by
`.github/workflows/windows-server.yml` on `windows-latest`, static (no DLLs), plus the
bundled chat page and a batch launcher that downloads the default model, verifies its
SHA-256, starts the server with `--path ui` and opens that page. Without
`LITTLEBIT_WIN_SERVER_DIR` the build script falls back to the stock upstream b12257
Windows zip with its DLLs and built-in web UI.

## Mission Control console zip

The second zip carries the full console (`hub/`), the reflex router, the skill packs,
the trainer and the `media/` job store / Media Studio, on the official CPython 3.12.10
**embeddable** package: no installer, no pip, no PyInstaller, no Electron, no admin
rights. Everything the console imports is stdlib-only, so the embeddable interpreter is
the whole Python dependency (see Media Studio below for what it cannot do).

Published as a v0.1.3 release asset — download it, no build:
`littlebit-hermes-console-windows-x86_64.zip` (15,830,225 bytes, sha256
`56a754881637a0b8604bf93cb3203fbc658f52bfff4b79ee5bf6c875ac0c8601`). Its
`llama\` is the LittleBit-patched `llama-server.exe` from the Windows server CI
job, so it loads LittleBit-format GGUFs as well as standard ones; pass the build
directory as `LITTLEBIT_WIN_SERVER_DIR` to ship that binary. Without it the script
falls back to the upstream b12257 zip (33.6 MB). To rebuild from the tree:

```sh
packaging/windows/build-console-zip.sh
# -> dist/windows-x86_64/littlebit-hermes-console-windows-x86_64.zip
```

Both downloads are SHA-256 pinned in the script (`python-3.12.10-embed-amd64.zip`,
`4acbed6d…`; `llama-b12257-bin-win-cpu-x64.zip`, `9dbb472a…`); `PYTHON_EMBED_ZIP` /
`LLAMA_WIN_ZIP` reuse local copies. With `LITTLEBIT_WIN_SERVER_DIR` set (the
released asset) the zip is 15,830,225 bytes, 104 files, 34,567,398 bytes
uncompressed, sha256 `56a754881637a0b8604bf93cb3203fbc658f52bfff4b79ee5bf6c875ac0c8601`:

```
python\            CPython 3.12.10 embeddable-amd64 (python.exe, python312.dll, python312.zip)
app\               hub\ reflex\ packs\ littlebit3\ media\ littlebit_version.py
llama\             patched llama-server.exe (10,913,280 B), ui\index.html, start-littlebit.bat, open-browser.bat
start-console.bat  starts the bundled server (minimized), opens the console page, runs hub\web_server.py
open-console.bat   waits for /api/status, then opens http://127.0.0.1:11437/
README.txt
```

`app/media/` was added to the bundle after the Media Studio tab landed: `web_server.py`
imports `media.catalog` and `media.jobs` at module level, so a console zip without it
fails at import. `tests/test_windows_console_zip.py` now walks `web_server.py`'s
top-level `from X` imports and asserts every non-stdlib, non-hub package is under
`app/`.

`start-console.bat` sets `LITTLEBIT_ROOT=app\`, `LITTLEBIT_MODELS_DIR` to
`%LOCALAPPDATA%\LittleBitHermes` when unset, exports `LITTLEBIT_PORT=11435` and
`LITTLEBIT_NO_BROWSER=1` to the bundled chat launcher so the model server serves the
port the console expects and only the console page opens. `LITTLEBIT_NO_LLAMA=1`
starts the console alone.

**Measured under Wine 12.0-rc1** (prefix `~/.wine-lb`), zip extracted into an empty
directory, `LITTLEBIT_HUB_PORT=11458 LITTLEBIT_NO_LLAMA=1 LITTLEBIT_NO_BROWSER=1
wine cmd /c start-console.bat`:

- `GET /` returned `200`, 70,817 bytes — the Mission Control HTML, including the PWA
  manifest link (an earlier 33,579,793-byte stock-server build of the zip answered the
  same three routes — `GET /` 200 70,817, `/api/status` 200, `/api/media/catalog` 200;
  the released zip is the 15,830,225-byte one with the patched server and the Windows runtime_mgr);
- `GET /api/status`, `/api/models` and `/api/hardware` returned `200` JSON;
- the console printed `A LittleBit Of Hermes Mission Control running at
  http://127.0.0.1:11458`;
- after `media/` was bundled: `GET /api/media/catalog` returned `200` with the eight
  manifest rows and `GET /api/media/jobs` returned `200` with an empty job list.

The LittleBit-patched build inside the released console zip, under the same Wine 12
prefix with `LITTLEBIT_MODEL` pointed at the 123 MiB LittleBit-3
`qwen3-0.6b-hermes-lb3-q4_k.gguf` and `LITTLEBIT_PORT=18400`: `/health` 200, `GET /`
200 7,862 B (the `ui/index.html` the launcher serves with `--path`), `/completion`
answered with `model: littlebit`. The console itself (second run, `LITTLEBIT_NO_LLAMA=1`)
answered `GET /` 200 70,817, `/api/status` 200, `/api/reflex/packs` 200.

**Media Studio in this zip.** The zip carries the job store and the panel, but no
Python with `torch`/`diffusers`, so `LITTLEBIT_MEDIA_PYTHON` is unset and generation
is refused with that reason instead of failing halfway. To run image jobs on Windows,
point `LITTLEBIT_MEDIA_PYTHON` at an interpreter with the generator packages (see
`docs/MEDIA.md`; only `probe-echo` and `image-sd-turbo` have adapters).

**Not measured yet:** no run on a Windows 11 VM or physical Windows, and the old
Windows 11 guest image has not been re-tested with this zip. The llama branch
(`start-console.bat` starting `llama\start-littlebit.bat`) was not exercised under
Wine — it reuses the chat launcher that was, but the port hand-off is untested. The
zip is unsigned, so SmartScreen will warn on first run.

**The console's own Start/Stop on Windows (measured under Wine 12).** `runtime_mgr`
now looks for `llama\llama-server.exe` beside `app\`, reads pids with
`OpenProcess`/`GetExitCodeProcess` instead of `os.kill(pid, 0)` (which on Windows
calls `TerminateProcess` — polling `/api/status` would have killed the server), skips
the `pgrep`/`/proc` port reap, and launches with `CREATE_NO_WINDOW` and CPU-only flags.
Run: console started with `LITTLEBIT_NO_LLAMA=1` on `:11458`, then
`POST /api/serve {"model": "Z:\\...\\qwen3-0.6b-hermes-lb3-q4_k.gguf"}` →
`{"ok": true, "pid": 620}`, `GET :18500/health` `{"status":"ok"}`, `/api/status`
`running: true` and the server still healthy after, `POST /api/stop` →
`{"ok": true, "stopped": true}`, port refuses afterwards.

## What the user does

Unzip, double-click `start-littlebit.bat`. That is the whole install: no
Python, no cmake, no installer, no admin rights.

1. First run downloads `Qwen3-0.6B-Q4_K_M.gguf` (378 MiB, 396.7 MB) to
   `%LOCALAPPDATA%\LittleBitHermes\` with `curl.exe` (PowerShell
   `Invoke-WebRequest` fallback), into a `.part` file.
2. `certutil -hashfile … SHA256` checks it against the hash in
   `scripts/get-model.sh`; the `.part` is moved into place only on a match.
3. `llama-server.exe` starts on `http://127.0.0.1:8080/` (`--alias littlebit`,
   `-c 4096`, `--path ui` when `ui/index.html` is present) and the browser opens the
   chat page. Closing the console window stops the server.

Environment overrides: `LITTLEBIT_MODEL` (use a GGUF you already have, skipped
if it hashes to a different file), `LITTLEBIT_PORT` (default 8080),
`LITTLEBIT_NO_BROWSER=1`.

## Build

```sh
packaging/windows/build-windows-zip.sh
# -> dist/windows-x86_64/littlebit-hermes-windows-x86_64.zip + SHA256SUMS
```

For the patched build, point the script at the artifact from the `Windows server`
workflow (job artifact `windows-server-x86_64`, which holds `llama-server.exe` and
`llama-quantize.exe`):

```sh
gh run download <run-id> -n windows-server-x86_64 -D /tmp/lb-winsrv
LITTLEBIT_WIN_SERVER_DIR=/tmp/lb-winsrv packaging/windows/build-windows-zip.sh
```

It stages `llama-server.exe`, `runtime/LICENSE`, `ui/index.html` (from
`android-app/assets/chat.html`) and both `.bat` files with CRLF line endings.
Without that variable it downloads `llama-b12257-bin-win-cpu-x64.zip` from the
llama.cpp releases (pinned SHA-256), keeps only the server binary, its DLLs, the CPU
variant DLLs and the OpenMP runtime. `LLAMA_WIN_ZIP=/path/to/zip` reuses a local copy
of the upstream zip instead of downloading it.

## What the server is — and is not

The released zip ships **llama.cpp b12257 built from `runtime/`** with the LittleBit
patch (MSVC 19.52 x64, static: `llama-server.exe` 10,913,280 bytes, sha256
`27e19c41fea28cf64412d7ecf1ae79fda00c141b659558a6d19997a7bbf226ae`; version line
`0.9.0-dev (build 12257, commit 17701e48)`, fingerprint `b12257-17701e48`). It runs
standard GGUFs and LittleBit-format GGUFs.

That runtime build sets `LLAMA_BUILD_UI=OFF`, so it has **no built-in web page** —
`GET /` is a 404 — which is why the zip carries `ui/index.html` and the launcher
passes `--path ui`. The artifact also contains `llama-quantize.exe`; the chat zip
does not ship it. No gate, reflex router or skill pack is here: those are Python and
live in the console zip / Linux console.

## What has been measured

On Linux Mint with Wine 12.0-rc1 (Windows 10 mode, prefix `~/.wine-lb`),
extracting the built zip into an empty directory and running
`wine cmd /c start-littlebit.bat` with `LITTLEBIT_MODEL` pointed at the
downloaded model and `LITTLEBIT_PORT=18080`:

- `/health` returned `200` 3 seconds after the launcher started;
- `GET /` returned `200`, 7,862 bytes — the bundled chat page (`<title>LittleBit Hermes`);
- `POST /v1/chat/completions` (with `chat_template_kwargs.enable_thinking=false`)
  answered `"content": "Hello! 🌸"` from model `littlebit`, fingerprint
  `b12257-17701e48`;
- the launcher printed its start message and the server log, and did not delete
  the pre-existing model file when its hash check was unavailable.

The released zip is 4,478,558 bytes, 7 files: `llama-server.exe`, `ui/index.html`,
`start-littlebit.bat`, `open-browser.bat`, `README.txt`, `LICENSE-llama.cpp`, and
SHA-256 `1becaee04019b5552fcce859f7d63696a46d84feb759a52d180dcc58eb26c79a`.
`tests/test_windows_zip.py` checks the contents (server exe, no DLLs in the patched
layout, ui page, `--path` in the launcher, CRLF batch files, model URL and SHA match
`scripts/get-model.sh`, `SHA256SUMS` matches the zip); it skips when no built zip is
present, as on CI.

## Real Windows run (GitHub `windows-latest`)

`.github/workflows/windows-server.yml` runs on a GitHub-hosted Windows runner (run
50212743759, `aecb15c`, `success`). It does two things:

1. **Builds and smokes the server.** `cmake -S runtime` applies the LittleBit patch to
   llama.cpp b12257 (the `*.patch` rule in `.gitattributes` keeps the patch LF; the runner's default
   `core.autocrlf=true` had made `git apply` fail on every hunk), builds static x64
   `llama-server.exe` (10,913,280 B) and `llama-quantize.exe` with MSVC 19.52.37032.0.
   `--version` prints `0.9.0-dev (build 12257, commit 17701e48)`. It downloads
   Qwen3-0.6B with `Invoke-WebRequest`, checks SHA-256 `ac2d9771…`, starts the server
   on `127.0.0.1:8080`, gets `/health` `{"status":"ok"}`, and posts one completion:
   `content: "Hello! 🌸"`, `model: littlebit`, fingerprint `b12257-17701e48`.
2. **Runs the launcher end to end, no pre-supplied model.** The step assembles the zip's
   exact layout (patched `llama-server.exe`, `start-littlebit.bat`, `open-browser.bat`,
   `ui/index.html`), sets only `LITTLEBIT_NO_BROWSER=1` and `LITTLEBIT_PORT=18300`, and
   runs `cmd /c start-littlebit.bat`. The log shows the launcher's own words — `first
   run: downloading Qwen3-0.6B (378 MB)` then `is starting on
   http://127.0.0.1:18300/` — with no "certutil could not hash" line, i.e. `curl.exe`
   completed the 378 MiB download, `certutil -hashfile` matched the pinned SHA-256, the
   `.part` was moved into place and the server started with `--path ui`. Then `/health`
   `200`, `GET /` `200` 8,037 bytes with `<title>LittleBit Hermes`, and a completion
   `"Hello! 🌸"` from `model: littlebit`.

That is a cloud Windows Server VM with an ordinary internet connection, not a physical
laptop, and the browser was suppressed — but the launcher's download branch, the
certutil match path and the bundled chat page are now observed on real Windows.

## Windows 11 run (QEMU/KVM, tiny11)

Inside a running Windows 11 tiny11 guest with no route to the host except a
read-only file share, using the earlier **stock** build of the zip (the current
release ships the patched server and `ui/`, so file count differs):

- the zip was fetched into the guest from the share (19,140,052 bytes, the pre-fix build before `--ssl-no-revoke`) and
  extracted with Windows' own `tar` — 26 files, the same list as the Wine run;
- `set LITTLEBIT_MODEL=C:\Users\Admin\model.gguf`, `set LITTLEBIT_NO_BROWSER=1`,
  then `start "" /min start-littlebit.bat` — the launcher started the server;
- `curl.exe -x "" http://127.0.0.1:8080/health` returned `{"status":"ok"}` about
  15 seconds after launch;
- `curl.exe -x "" -d @req.json http://127.0.0.1:8080/completion` returned a
  completion from model `littlebit`: 20 tokens predicted, `predicted_per_second`
  26.95 on the VM's 4 emulated vCPUs.

Two things were supplied rather than exercised in that run: the model came from
`LITTLEBIT_MODEL` (a copy fetched over the share) instead of the launcher's own
download, and the browser was disabled with `LITTLEBIT_NO_BROWSER=1`. The
certutil hash result was not visible because the launcher window was minimised,
so the hash branch is still unobserved on Windows.

## Download branch, Windows 11 guest

Ran `start-littlebit.bat` from a freshly extracted copy in the same guest with no
`LITTLEBIT_MODEL` set, so the launcher took its own download path for the first
time on Windows:

- `curl.exe` exited 35 before transferring anything:

  ```
  curl: (35) schannel: next InitializeSecurityContext failed: Unknown error (0x80092013)
  - The revocation function was unable to check revocation because the revocation server was offline.
  ```

  Schannel checks the certificate revocation list during the TLS handshake; a
  machine that cannot reach the CRL servers — offline, proxied, freshly
  installed — fails here. `--ssl-no-revoke` gets past it, and the launcher now
  passes that flag.
- With the flag, the request reaches huggingface.co, which answers `307` with a
  relative `Location` for the same path (`…/qwen3-0.6b-q4_k_m.gguf?download=true`,
  a self-redirect). In this guest curl received the 109-byte redirect body and
  did not follow it; `.part` held that text. `curl.exe -w "%{http_code}
  %{num_redirects}"` printed `307 0`; `curl.exe --version` is
  `curl 7.79.1 (Windows) libcurl/7.79.1 Schannel`. The guest's
  `HTTPS_PROXY`/`HTTP_PROXY` are `http://10.0.2.100:8888` (curl honours those,
  not the WinINET system proxy) and `-x ""` fails with `Could not resolve host:
  huggingface.co`, so there is no direct path to bypass to. From the host the
  same URL returns `302` to an absolute `us.aws.cdn.hf.co` `Location`, which is
  the header a Windows machine with real internet sees. The launcher's SHA-256
  check deletes a file that fails the hash, so this is the safe path — but the
  378 MiB download did not complete here, so the branch is exercised and **not**
  proven end to end on Windows.

## What has NOT been verified

- **No physical Windows machine.** It has run on a GitHub `windows-latest` runner
  (Windows Server VM), on a Windows 11 guest in QEMU/KVM (above) and under Wine; no
  laptop or desktop has run it, so the README support line stays at Linux.
- The **download branch through the QEMU guest's proxy** still does not complete: curl
  exited 35 on the revocation check (fixed with `--ssl-no-revoke`), and with the flag
  the 307 was not followed through the guest's egress proxy. On the real-connection
  Windows runner, though, the launcher's `curl.exe` download and the **certutil
  SHA-256 match path** both completed (above); Wine's `curl.exe`/`powershell.exe` do
  not exist, and its `certutil` is a stub that prints nothing.
- `open-browser.bat` (4 lines: wait, then open `http://127.0.0.1:%PORT%/`) has
  not been run under Wine; it was skipped with `LITTLEBIT_NO_BROWSER=1`.
- The server has only been run with the default Qwen3-0.6B; other GGUFs are
  untested.
