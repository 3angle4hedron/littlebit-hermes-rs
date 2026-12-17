LittleBit Hermes - Mission Control for Windows x86_64
=====================================================

The full console (hub/web_server.py: Mission Control, reflex gates, skill ledger,
packs) bundled with a private CPython 3.12.10 (the official python.org embeddable
package) and the stock llama.cpp b12257 Windows CPU server. No installer, no
admin rights, no system Python, no pip.

Run
  Double-click start-console.bat.
  - Mission Control opens at http://127.0.0.1:11437/
  - The bundled llama-server starts in a minimized window on 127.0.0.1:11435;
    its first run downloads Qwen3-0.6B-Q4_K_M.gguf (378 MiB) into
    %LOCALAPPDATA%\LittleBitHermes and checks its SHA-256 before serving
  - Close the console window to stop the console; close the minimized
    "LittleBit Hermes" window to stop the model server
  - To start only the console: set LITTLEBIT_NO_LLAMA=1 before running

Files
  python\                    CPython 3.12.10 embeddable-amd64 (python.org)
  app\                       hub\ reflex\ packs\ littlebit3\ littlebit_version.py
  llama\                     llama-server.exe + DLLs (llama.cpp b12257)
                             start-littlebit.bat, open-browser.bat
  start-console.bat          starts the server, the console, and opens the page
  open-console.bat           waits for /api/status, then opens the browser

Options (set before running)
  LITTLEBIT_HUB_PORT         console port (default 11437)
  LITTLEBIT_API_PORT         model server port (default 11435)
  LITTLEBIT_MODELS_DIR       where GGUFs are looked for
                             (default %LOCALAPPDATA%\LittleBitHermes)
  LITTLEBIT_MODEL            path to a GGUF for the bundled server
  LITTLEBIT_NO_LLAMA=1       start only the console, not llama-server
  LITTLEBIT_NO_BROWSER=1     do not open the console page

Media Studio
  The Media Studio tab lists image/speech/music/video rows and runs jobs through
  a separate Python that has the generator packages (torch, diffusers, ...).
  This zip does not bundle one, so set LITTLEBIT_MEDIA_PYTHON to such an
  interpreter before starting; until then the tab reports that it is unset and
  refuses generation rather than failing halfway. Only the image sd-turbo row
  has an adapter today; the other rows are manifest-only.

Notes
  The bundled server is stock upstream llama.cpp b12257 win-cpu-x64: it runs
  standard GGUF models such as the default Qwen3-0.6B. LittleBit-format GGUFs
  need the patched runtime (Linux prebuilt binary or a source build from
  runtime/), not this zip.
  The console is Python standard library only; the embeddable interpreter has
  no site-packages and does not need any.
