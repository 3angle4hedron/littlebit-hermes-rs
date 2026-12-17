# Windows

**Download:** [`littlebit-hermes-windows-x86_64.zip`](https://github.com/hunterlaidlawwork/littlebit-hermes/releases/download/v0.1.3/littlebit-hermes-windows-x86_64.zip)
from the v0.1.3 release — 19 MB, sha256 `09b6c7517225d28a2e0213384432f617da57ba02baeaacf5ed39ca1b281904df`.
Exercised under Wine only; no real Windows machine has run it.

**What this build is not.** The zip holds `llama-server.exe`, two batch files and a
README — no Python, no Mission Control, no reflex router, no skill packs. The
Abstain-First gate that refuses a skill it was never trained on is not in this build;
it lives in the Linux console. A Windows user gets a private local chat model, not the
skill runtime, and the stock server here does not load LittleBit-format GGUFs (hence
the default Qwen3-0.6B Q4_K_M).


`packaging/windows/` builds a single zip: the official llama.cpp b12257
Windows CPU server, pruned to the files the server loads, plus a batch launcher
that downloads the default model, verifies its SHA-256, starts the server and
opens its built-in chat page.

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

The zip is 19,140,052 bytes (47,337,457 bytes / 26 files uncompressed,
SHA-256 `09b6c7517225d28a2e0213384432f617da57ba02baeaacf5ed39ca1b281904df`).
`tests/test_windows_zip.py` checks the contents (server exe, DLLs, CRLF batch
files, model URL and SHA match `scripts/get-model.sh`, `SHA256SUMS` matches the
zip); it skips when no built zip is present, as on CI.

## What has NOT been verified

- **No real Windows machine.** Everything above ran under Wine; the README
  support line therefore still says Windows is untested.
- The **download branch** (`curl.exe` / PowerShell) and the **certutil SHA-256
  match path** never ran: Wine's `curl.exe` and `powershell.exe` do not exist
  and its `certutil` is a stub that prints nothing, so the launcher took its
  "certutil could not hash the model; skipping the SHA-256 check" branch.
  Those two branches are plain Windows commands and need one run on a real PC
  before the launcher's download/verify claims can be called tested.
- `open-browser.bat` (4 lines: wait, then open `http://127.0.0.1:%PORT%/`) has
  not been run under Wine; it was skipped with `LITTLEBIT_NO_BROWSER=1`.
- The server has only been run with the default Qwen3-0.6B; other GGUFs are
  untested.
