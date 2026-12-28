@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "if (!(Test-Path web/dist/index.html) -or (Get-ChildItem web/src,web/index.html,web/package-lock.json -File -Recurse | Where-Object LastWriteTime -gt (Get-Item web/dist/index.html).LastWriteTime)) { exit 1 }"
if errorlevel 1 (
  pushd web
  call npm.cmd run build
  if errorlevel 1 goto failed
  popd
)
start "" /b powershell -NoProfile -Command "Start-Sleep -Seconds 2; Start-Process 'http://127.0.0.1:8200/'"
.venv\Scripts\python.exe -m nba_research.cli serve --port 8200
if not errorlevel 1 exit /b
:failed
echo Could not start NBA Picks. Check setup.
pause
