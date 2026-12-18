# Windows

**Download:** [`littlebit-hermes-windows-x86_64.zip`](https://github.com/hunterlaidlawwork/littlebit-hermes/releases/download/v0.1.3/littlebit-hermes-windows-x86_64.zip)
from the v0.1.3 release — 19 MB, sha256 `5f3c507c5e966daf2a6770d0c470d9bff52c992a228377cc0c54b0ff74443cc5`.
Exercised under Wine, and run once on a real Windows 11 image (tiny11 build 10.0.22000.708) in QEMU/KVM — not yet on physical Windows hardware.

**What this build is not.** The zip holds `llama-server.exe`, two batch files and a
README — no Python, no Mission Control, no reflex router, no skill packs. The
Abstain-First gate that refuses a skill it was never trained on is not in this build;
it lives in the Linux console. A Windows user gets a private local chat model, not the
skill runtime, and the stock server here does not load LittleBit-format GGUFs (hence
the default Qwen3-0.6B Q4_K_M).


`packaging/windows/` builds two zips. The first is the chat one below: the official
llama.cpp b12257 Windows CPU server, pruned to the files the server loads, plus a
batch launcher that downloads the default model, verifies its SHA-256, starts the
server and opens its built-in chat page.

## Mission Control console zip

The second zip carries the full console (`hub/`), the reflex router, the skill packs,
the trainer and the `media/` job store / Media Studio, on the official CPython 3.12.10
**embeddable** package: no installer, no pip, no PyInstaller, no Electron, no admin
rights. Everything the console imports is stdlib-only, so the embeddable interpreter is
the whole Python dependency (see Media Studio below for what it cannot do).

Published as a v0.1.3 release asset — download it, no build:
`littlebit-hermes-console-windows-x86_64.zip` (33,579,793 bytes, sha256
`fbda7e439f30dd1f72ac5d5080c8ec8ec5f781e90b1fdab7154958a45fb0514a`). To rebuild
from the tree:

```sh
packaging/windows/build-console-zip.sh
# -> dist/windows-x86_64/littlebit-hermes-console-windows-x86_64.zip
```

Both downloads are SHA-256 pinned in the script (`python-3.12.10-embed-amd64.zip`,
`4acbed6d…`; `llama-b12257-bin-win-cpu-x64.zip`, `9dbb472a…`); `PYTHON_EMBED_ZIP` /
`LLAMA_WIN_ZIP` reuse local copies. The built zip is 33,579,793 bytes (204 files,
77,179,726 bytes uncompressed, sha256 `fbda7e439f30dd1f72ac5d5080c8ec8ec5f781e90b1fdab7154958a45fb0514a`), which is the asset on the v0.1.3 release:

```
python\            CPython 3.12.10 embeddable-amd64 (python.exe, python312.dll, python312.zip)
app\               hub\ reflex\ packs\ littlebit3\ media\ littlebit_version.py
llama\             llama-server.exe + DLLs, start-littlebit.bat, open-browser.bat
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
  manifest link (re-run on the rebuilt 33,579,793-byte asset: `GET /` 200 70,817,
  `/api/status` 200, `/api/media/catalog` 200);
- `GET /api/status`, `/api/models` and `/api/hardware` returned `200` JSON;
- the console printed `A LittleBit Of Hermes Mission Control running at
  http://127.0.0.1:11458`;
- after `media/` was bundled: `GET /api/media/catalog` returned `200` with the eight
  manifest rows and `GET /api/media/jobs` returned `200` with an empty job list.

**Media Studio in this zip.** The zip carries the job store and the panel, but no
Python with `torch`/`diffusers`, so `LITTLEBIT_MEDIA_PYTHON` is unset and generation
is refused with that reason instead of failing halfway. To run image jobs on Windows,
point `LITTLEBIT_MEDIA_PYTHON` at an interpreter with the generator packages (see
`docs/MEDIA.md`; only `probe-echo` and `image-sd-turbo` have adapters).

**Not measured yet:** no run on a Windows 11 VM or physical Windows, and the old
Windows 11 guest image has not been re-tested with this zip. The llama branch
(`start-console.bat` starting `llama\start-littlebit.bat`) was not exercised under
Wine — it reuses the chat launcher that was, but the port hand-off is untested. The
console's own Start/Stop buttons resolve `dist\linux-x86_64\llama-server` and Linux
`/proc` paths, so on Windows start the model server with the batch file, not from the
panel. The zip is unsigned, so SmartScreen will warn on first run.

## What the user does

Unzip, double-click `start-littlebit.bat`. That is the whole install: no
Python, no cmake, no installer, no admin rights.

1. First run downloads `Qwen3-0.6B-Q4_K_M.gguf` (378 MiB, 396.7 MB) to
   `%LOCALAPPDATA%\LittleBitHermes\` with `curl.exe` (PowerShell
   `Invoke-WebRequest` fallback), into a `.part` file.
2. `certutil -hashfile … SHA256` checks it against the hash in
   `scripts/get-model.sh`; the `.part` is moved into place only on a match.
3. `llama-server.exe` starts on `http://127.0.0.1:8080/` (`--alias littlebit`,
   `-c 4096`) and the browser opens the embedded chat page. Closing the console
   window stops the server.

Environment overrides: `LITTLEBIT_MODEL` (use a GGUF you already have, skipped
if it hashes to a different file), `LITTLEBIT_PORT` (default 8080),
`LITTLEBIT_NO_BROWSER=1`.

## Build

```sh
packaging/windows/build-windows-zip.sh
# -> dist/windows-x86_64/littlebit-hermes-windows-x86_64.zip + SHA256SUMS
```

The script downloads `llama-b12257-bin-win-cpu-x64.zip` from the llama.cpp
releases (pinned SHA-256), keeps only the server binary, its DLLs, the CPU
variant DLLs and the OpenMP runtime, writes both `.bat` files with CRLF line
endings, zips, and prints the zip hash. `LLAMA_WIN_ZIP=/path/to/zip` reuses a
local copy of the upstream zip instead of downloading it.

## What the server is — and is not

The zip ships the **stock upstream b12257** server (`system_fingerprint`
`b12257-17701e48d`), because that is what upstream publishes for Windows.
It runs standard GGUF models, including the default Qwen3-0.6B, and its web UI
is the upstream chat page (gzip-compressed HTML at `/`). It does **not** carry
this repo's LittleBit-format patch; a LittleBit GGUF needs the Linux prebuilt
binary (`llama-server-linux-x86_64.tar.gz`) or a build from `runtime/`.

## What has been measured

On Linux Mint with Wine 12.0-rc1 (Windows 10 mode, prefix `~/.wine-lb`),
extracting the built zip into an empty directory and running
`wine cmd /c start-littlebit.bat` with `LITTLEBIT_MODEL` pointed at the
downloaded model and `LITTLEBIT_PORT=18080`:

- `/health` returned `200` 3 seconds after the launcher started;
- `GET /` returned `200`, 1,302 bytes of gzip HTML for the upstream chat page;
- `POST /v1/chat/completions` (with `chat_template_kwargs.enable_thinking=false`)
  answered `"content": "hello"` from model `littlebit`, fingerprint
  `b12257-17701e48d`;
- the launcher printed its start message and the server log, and did not delete
  the pre-existing model file when its hash check was unavailable.

The released zip is 19,140,241 bytes (47,337,835 bytes / 26 files uncompressed,
SHA-256 `5f3c507c5e966daf2a6770d0c470d9bff52c992a228377cc0c54b0ff74443cc5`).
`tests/test_windows_zip.py` checks the contents (server exe, DLLs, CRLF batch
files, model URL and SHA match `scripts/get-model.sh`, `SHA256SUMS` matches the
zip); it skips when no built zip is present, as on CI.

## Windows 11 run (QEMU/KVM, tiny11)

Inside a running Windows 11 tiny11 guest with no route to the host except a
read-only file share, using the released zip:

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

- **No physical Windows machine.** It has run on a Windows 11 guest in
  QEMU/KVM (above) and under Wine; no laptop or desktop has run it, so the
  README support line stays at Linux.
- The **download branch** does not complete yet in the Windows 11 guest: curl
  exited 35 on the certificate-revocation check (now fixed with
  `--ssl-no-revoke`), and with the flag the 307 was not followed through the
  guest's egress proxy. So a finished 378 MiB download and the **certutil
  SHA-256 match path** are still unobserved on Windows — Wine's `curl.exe` and
  `powershell.exe` do not exist, and its `certutil` is a stub that prints nothing.
- `open-browser.bat` (4 lines: wait, then open `http://127.0.0.1:%PORT%/`) has
  not been run under Wine; it was skipped with `LITTLEBIT_NO_BROWSER=1`.
- The server has only been run with the default Qwen3-0.6B; other GGUFs are
  untested.
