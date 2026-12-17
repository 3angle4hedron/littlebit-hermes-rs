@echo off
if not defined LITTLEBIT_HUB_PORT set "LITTLEBIT_HUB_PORT=11437"
powershell -NoProfile -Command "for($i=0;$i -lt 30;$i++){ try { $r=Invoke-WebRequest -UseBasicParsing -Uri ('http://127.0.0.1:%LITTLEBIT_HUB_PORT%/api/status') -TimeoutSec 1; if($r.StatusCode -eq 200){ break } } catch {}; Start-Sleep -Seconds 1 }; Start-Process ('http://127.0.0.1:%LITTLEBIT_HUB_PORT%/')"
exit /b 0
