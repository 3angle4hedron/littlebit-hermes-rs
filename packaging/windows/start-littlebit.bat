@echo off
setlocal EnableExtensions
title LittleBit Hermes
cd /d "%~dp0"

if not defined LITTLEBIT_PORT set "PORT=8080"
if defined LITTLEBIT_PORT set "PORT=%LITTLEBIT_PORT%"
set "FOLDER=%LOCALAPPDATA%\LittleBitHermes"
set "MODEL=%FOLDER%\qwen3-0.6b-base-q4_k_m.gguf"
set "SHA=ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a"
set "URL=https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/resolve/main/Qwen3-0.6B-Q4_K_M.gguf?download=true"

if defined LITTLEBIT_MODEL set "MODEL=%LITTLEBIT_MODEL%"
if not defined LITTLEBIT_MODEL (
  if not exist "%FOLDER%" mkdir "%FOLDER%"
)

if exist "%MODEL%" goto :verify_existing
echo.
echo   LittleBit Hermes - first run: downloading Qwen3-0.6B (378 MB)
where curl.exe >nul 2>&1
if errorlevel 1 goto :try_powershell
rem --ssl-no-revoke: Schannel on Windows checks the certificate revocation list
rem during the TLS handshake. On an offline, proxied or freshly-installed
rem machine it cannot reach the CRL servers and curl exits 35 before
rem downloading anything. Seen on a Windows 11 VM; the bytes are still
rem SHA-256 checked against the value at the top of this file.
curl.exe -L --fail --retry 3 --ssl-no-revoke -o "%MODEL%.part" "%URL%"
if errorlevel 1 goto :download_failed
goto :accept_download

:try_powershell
where powershell.exe >nul 2>&1
if errorlevel 1 goto :no_downloader
powershell.exe -NoProfile -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%URL%' -OutFile '%MODEL%.part'"
if errorlevel 1 goto :download_failed
goto :accept_download

:verify_existing
call :hashof "%MODEL%"
if not defined HASH goto :unverified
if /i "%HASH%"=="%SHA%" goto :run
echo.
echo   This file is not the Qwen3-0.6B-Q4_K_M model this launcher expects:
echo     %MODEL%
echo   Move or rename it, then run this again. Nothing was deleted.
pause
exit /b 1

:accept_download
call :hashof "%MODEL%.part"
if not defined HASH goto :move_download
if /i "%HASH%"=="%SHA%" goto :move_download
echo.
echo   The downloaded model failed its SHA-256 check and was deleted.
echo   Run this again to re-download it.
del /f /q "%MODEL%.part"
pause
exit /b 1

:move_download
move /y "%MODEL%.part" "%MODEL%" >nul
goto :run

:unverified
echo   (certutil could not hash the model; skipping the SHA-256 check)
goto :run

:download_failed
echo.
echo   Download failed. Check your internet connection and run this again.
if exist "%MODEL%.part" del /f /q "%MODEL%.part"
pause
exit /b 1

:no_downloader
echo.
echo   Neither curl.exe nor powershell.exe was found. Windows 10 1803 or newer is needed.
pause
exit /b 1

:run
echo.
echo   LittleBit Hermes is starting on http://127.0.0.1:%PORT%/
echo   Close this window to stop the server.
if not defined LITTLEBIT_NO_BROWSER start "" /min "%~dp0open-browser.bat"
set "WEBUI="
if exist "%~dp0ui\index.html" set "WEBUI=--path "%~dp0ui""
llama-server.exe -m "%MODEL%" %WEBUI% --host 127.0.0.1 --port %PORT% -c 4096 --alias littlebit
if errorlevel 1 pause
exit /b %errorlevel%

:hashof
set "HASH="
for /f "skip=1 delims=" %%H in ('certutil -hashfile "%~1" SHA256 2^>nul') do if not defined HASH set "HASH=%%H"
if defined HASH set "HASH=%HASH: =%"
exit /b 0
