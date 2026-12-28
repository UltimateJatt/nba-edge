@echo off
setlocal
set TS="C:\Program Files\Tailscale\tailscale.exe"
if not exist %TS% (
  echo Tailscale is not installed on this PC. Install it from tailscale.com first.
  pause
  exit /b 1
)
echo Linking https on your Tailscale network to NBA Picks on this PC...
echo If a tailscale.com link appears below, open it, turn on HTTPS, then run this file again.
%TS% serve --bg 8200
echo.
echo Your phone address is the https line below. Save it as a bookmark on your phone.
%TS% serve status
echo.
echo Only devices signed in to your Tailscale account can open it.
echo Run "Start NBA Picks" whenever you want to use the app.
pause
