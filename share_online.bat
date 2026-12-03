@echo off
title AgroVision Public Cloudflare Tunnel
color 0B

echo =========================================================
echo   Exposing AgroVision Dashboard via Cloudflare Tunnel...
echo =========================================================
echo.

set "CF_EXE="
where cloudflared >nul 2>&1 && set "CF_EXE=cloudflared"
if not defined CF_EXE if exist "%LOCALAPPDATA%\Programs\cloudflared\cloudflared.exe" set "CF_EXE=%LOCALAPPDATA%\Programs\cloudflared\cloudflared.exe"
if not defined CF_EXE if exist "C:\Program Files (x86)\cloudflared\cloudflared.exe" set "CF_EXE=C:\Program Files (x86)\cloudflared\cloudflared.exe"
if not defined CF_EXE if exist "C:\Program Files\cloudflared\cloudflared.exe" set "CF_EXE=C:\Program Files\cloudflared\cloudflared.exe"

if not defined CF_EXE (
    echo [ERROR] cloudflared.exe not found!
    pause
    exit /b 1
)

echo [INFO] Ensure AgroVision backend is running on port 8000 (run_agrovision.bat).
echo [INFO] Starting public HTTPS tunnel... Watch below for your *.trycloudflare.com URL!
echo.
"%CF_EXE%" tunnel --protocol http2 --url http://127.0.0.1:8000
pause
