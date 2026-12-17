@echo off
if not defined PORT set "PORT=8080"
ping -n 4 127.0.0.1 >nul
start "" "http://127.0.0.1:%PORT%/"
