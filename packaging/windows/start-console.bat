@echo off
setlocal EnableExtensions
title LittleBit Hermes - Mission Control
cd /d "%~dp0"

if not defined LITTLEBIT_HUB_PORT set "LITTLEBIT_HUB_PORT=11437"
if not defined LITTLEBIT_API_PORT set "LITTLEBIT_API_PORT=11435"
if not defined LITTLEBIT_ROOT set "LITTLEBIT_ROOT=%~dp0app"
if not defined LITTLEBIT_MODELS_DIR set "LITTLEBIT_MODELS_DIR=%LOCALAPPDATA%\LittleBitHermes"

rem Start the bundled llama-server (stock llama.cpp) unless told not to. It reuses
rem the chat zip's launcher: downloads the default model to %LOCALAPPDATA%, verifies
rem its SHA-256, serves on the same port the console expects, and does not open a
rem browser of its own (the console page is what opens).
if exist "%~dp0llama\start-littlebit.bat" (
  if not defined LITTLEBIT_NO_LLAMA (
    set "LITTLEBIT_PORT=%LITTLEBIT_API_PORT%"
    set "LITTLEBIT_NO_BROWSER=1"
    start "LittleBit llama-server" /min cmd /c "%~dp0llama\start-littlebit.bat"
  )
)

if not defined LITTLEBIT_NO_BROWSER start "" /min "%~dp0open-console.bat"
echo.
echo   LittleBit Hermes - Mission Control
echo   http://127.0.0.1:%LITTLEBIT_HUB_PORT%/
echo   Close this window to stop the console.
echo.
"%~dp0python\python.exe" "%~dp0app\hub\web_server.py" --host 127.0.0.1 --port %LITTLEBIT_HUB_PORT%
if errorlevel 1 pause
exit /b %errorlevel%
