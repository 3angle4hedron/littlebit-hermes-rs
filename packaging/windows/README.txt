LittleBit Hermes for Windows x86_64
===================================

Double-click start-littlebit.bat.

First run downloads Qwen3-0.6B-Q4_K_M.gguf (378 MB) into
%LOCALAPPDATA%\LittleBitHermes and checks its SHA-256 before using it.
Then llama-server starts on http://127.0.0.1:8080/ and your browser opens
its chat page. Close the black window to stop the server. Nothing else
leaves this machine; the model runs on the CPU of this PC.

Requirements: 64-bit Windows 10 (1803 or newer) or Windows 11. No Python,
no cmake, no installer. curl.exe is built into Windows 10 1803+, with a
PowerShell fallback.

Files
  llama-server.exe + DLLs   llama.cpp b12257 official win-cpu-x64 server
                            (https://github.com/ggml-org/llama.cpp/releases/tag/b12257)
  start-littlebit.bat       download, verify, start, open the browser
  open-browser.bat          waits a few seconds, then opens the chat page

Options (set before running)
  LITTLEBIT_MODEL           path to a GGUF to use instead of the default model
  LITTLEBIT_NO_BROWSER=1    don't open a browser
  LITTLEBIT_PORT            HTTP port (default 8080)

Note: this server is the stock llama.cpp build. It runs standard GGUF models
such as the default Qwen3-0.6B; LittleBit-format GGUFs need the patched Linux
runtime or a source build (see the repo README).
