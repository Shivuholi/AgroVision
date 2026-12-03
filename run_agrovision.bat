@echo off
title Agrovision Hardware IoT Launcher (Local Mosquitto MQTT)
color 0A

echo =========================================================
echo   Starting Agrovision Local Real-Time IoT System...
echo =========================================================

:: Change to the directory where this script is located
cd /d "%~dp0"

:: Display local Wi-Fi IPv4 so ESP32 firmware mqtt_server can be verified
echo.
echo [INFO] Local IPv4 Addresses (verify ESP32 mqtt_server matches Wi-Fi IP):
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /C:"IPv4 Address"') do echo        %%a
echo.

:: [1/4] Start Local Eclipse Mosquitto Broker if not already listening on 1883
echo [1/4] Checking Local Eclipse Mosquitto MQTT Broker (port 1883)...
netstat -ano | findstr ":1883 " | findstr "LISTENING" >nul
if %errorlevel%==0 (
    echo [OK] Mosquitto Broker is already running on port 1883.
) else (
    set "MOSQ_EXE="
    where mosquitto >nul 2>&1 && set "MOSQ_EXE=mosquitto"
    if not defined MOSQ_EXE if exist "C:\Program Files\mosquitto\mosquitto.exe" set "MOSQ_EXE=C:\Program Files\mosquitto\mosquitto.exe"
    if not defined MOSQ_EXE if exist "C:\Program Files (x86)\mosquitto\mosquitto.exe" set "MOSQ_EXE=C:\Program Files (x86)\mosquitto\mosquitto.exe"

    if defined MOSQ_EXE (
        echo [START] Launching local Mosquitto Broker with mosquitto.conf...
        start "AgroVision Mosquitto Broker" "%MOSQ_EXE%" -c "%~dp0mosquitto.conf" -v
        timeout /t 2 /nobreak >nul
    ) else (
        echo [WARN] Eclipse Mosquitto is not installed at "C:\Program Files\mosquitto\mosquitto.exe".
        echo        Please install Eclipse Mosquitto and allow port 1883 in Windows Firewall.
    )
)

echo [2/4] Opening Dashboard in your default browser...
start "" "http://localhost:8000/"

echo [3/4] Changing to backend directory...
cd backend

echo [4/4] Starting FastAPI server...
if exist "venv\Scripts\python.exe" (
    venv\Scripts\python.exe -c "import uvicorn" >nul 2>&1
    if %errorlevel%==0 (
        call venv\Scripts\activate.bat
        echo Server is starting via venv and listening on ALL network interfaces... (Press CTRL+C to stop)
        python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
        goto :eof
    )
)
echo Server is starting via system Python and listening on ALL network interfaces... (Press CTRL+C to stop)
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
