# PROJECT_TECHNICAL_DOSSIER.md

**Project:** AgroVision: Smart Sustainable IoT Irrigation System with Predictive Micro-Climate Modeling  
**Repository Root:** `d:\Major_project`  
**Audit Date:** 2026-12-03  
**Audit Basis:** Direct read-only inspection of all source code, firmware, configurations, SQLite databases, git history, and bench-test PDFs in `d:\Major_project`.

---

## 1. Executive Summary

**AgroVision** is a three-tier IoT precision irrigation prototype designed to automate soil watering using real-time micro-climate telemetry, light-stress-adaptive soil moisture thresholding, predictive rain-offset demand scaling, and multi-layer actuator safety interlocks.

In its **current implemented state** (as of git commit `e7155b6`, 2026-12-03), the system comprises:
1. **Edge Node (`Esp32_code_irrigation/src/main.cpp` and identical `esp32_example.ino`):** An `esp32doit-devkit-v1` microcontroller running Arduino-framework C++ that samples ambient temperature and relative humidity (`DHT11` on `GPIO 4`), capacitive soil moisture (`GPIO 34` / `ADC1_CH6` with a 10-sample trimmed-mean RF-noise filter), and ambient illuminance (`BH1750` over I2C `GPIO 21`/`GPIO 22`). Telemetry is published every `5000 ms` over Wi-Fi to a self-hosted **Eclipse Mosquitto** MQTT broker (`1883/TCP`). Actuation commands (`PUMP_ON`, `PUMP_OFF`) arrive asynchronously via MQTT subscription and drive `ONBOARD_LED` (`GPIO 2`) and (when `ENABLE_RELAY = true`) an active-LOW relay (`GPIO 26`), guarded by an `esp_timer` hardware-timer cutoff, a `millis()` polling fallback, Wi-Fi-loss failsafe, and MQTT Last Will and Testament (LWT).
2. **Backend Control & Intelligence Tier (`backend/`):** A Python **FastAPI** (`0.110.0`) + **SQLAlchemy** (`2.0.28`) + **SQLite** (`backend/smart_agri.db`) + **Paho-MQTT** (`2.2.0`) server that subscribes to `agrovision/nodes/+/telemetry` and `agrovision/nodes/+/status`. Upon telemetry arrival—and also via a parallel `asyncio` 5-second background polling loop (`control_loop.py`)—the backend computes Photosynthetic Photon Flux Density ($\text{PPFD}$), solar radiation ($R_s$), a continuous PPFD-adaptive soil moisture target threshold ($30.0\%\text{–}52.0\%$), a simplified linear evapotranspiration heuristic ($\text{ET}_0, \text{ET}_c$), and a predictive water-need index ($W_{\text{now}}$) incorporating simulated weather forecasts (`weather.py`). Actuation is gated by rain delay ($W_{\text{now}} \le 0\%$), a `60 s` anti-short-cycling soak hold (`COOLDOWN_SOAK_SECONDS`), a `15 s` runtime / `threshold + 5.0%` hysteresis shutoff, and a `3`-cycle / `15`-minute safety lockout (`MAX_CONSECUTIVE_CYCLES`). State changes are pushed to connected browsers over **Server-Sent Events (SSE)** via `/api/stream/live`.
3. **Presentation Tier (`frontend/`):** A static HTML5/CSS3/Vanilla JS + Chart.js observatory dashboard (`index.html`, `css/style.css`, `js/app.js`, `js/charts.js`) styled in an "Agricultural Tradition" palette, rendering live gauges, actuator state/runtime counters, simulated 24-hour diurnal weather cards, manual NPK nutrient entry, historical trend charts, and interactive mathematical explainer modals ($\text{ET}_c$, $W_{\text{now}}$, and dynamic threshold).

**Key Verification Caveats:**
- **Actuator Relay Disabled in Current Firmware:** `ENABLE_RELAY` is set to `false` in `Esp32_code_irrigation/src/main.cpp:25` and `esp32_example.ino:25`; only `ONBOARD_LED` (`GPIO 2`) is physically driven unless recompiled with `ENABLE_RELAY = true`.
- **Weather Source is Simulated:** `backend/app/routers/weather.py` generates synthetic random weather (`/api/weather/forecast`) and a deterministic diurnal sine wave (`/api/weather/hourly`); no external meteorological API is integrated.
- **No Automated Test Suite & Limited Bench Evidence:** No unit/integration test suite exists. Empirical evidence in the workspace consists of two single-session sensor bench sheets (`Reports/BH1750...pdf` with 27 readings; `Reports/Capacitive Soil Moisture Sensor v2.0...pdf` with 30 readings) and operational SQLite logs (`backend/smart_agri.db`, 745 `sensor_data` rows mixing `simulate.py` runs and bench ESP32 runs). End-to-end physical agronomic yield, water-saving percentage, and physical pump hydraulic flow have **NOT** been experimentally measured.

---

## 2. Project Background

Agricultural irrigation in smallholder and hobbyist deployments commonly relies on fixed-interval timers or static single-threshold soil moisture switches. Existing project documentation (`Reports/Agrovision_Report.md`, `generate_viva_pdf.py`) frames AgroVision as an effort to bridge complex agronomic modeling (evapotranspiration and light-stress demand) with low-cost consumer IoT hardware (`ESP32`, `DHT11`, `BH1750`, capacitive moisture probe) and asynchronous Python web services.

Repository git history reveals two major architectural phases:
1. **Phase A — Initial HTTP Polling Prototype (`29c867e`, preserved in `backups/hardware_pre_fix/`):** The ESP32 read sensors (5-sample simple average for soil moisture) and issued blocking HTTP `POST` requests every 5 seconds to `/api/sensors/telemetry`, receiving `{"pump_on": bool}` in the HTTP response. The frontend polled REST endpoints every few seconds.
2. **Phase B — Real-Time Event-Driven Architecture (`31f7607` through `e7155b6`, 2026-11-20 to 2026-12-03):**
   - Migrated telemetry and actuation from HTTP polling to **MQTT** (`PubSubClient` on ESP32, `paho-mqtt` on FastAPI) with LWT offline detection (`31f7607`).
   - Replaced the 5-sample mean ADC read with a **10-sample trimmed-mean filter** (`readSoilMoisturePercent`).
   - Added silicon-level **`esp_timer` hardware cutoff** on ESP32 (`a665052`).
   - Switched from public `broker.emqx.io` to a **self-hosted local Eclipse Mosquitto broker** (`mosquitto.conf`, `df6d3f6`).
   - Added **SSE (`/api/stream/live`)** for push-based dashboard updates (`6f24b41`).
   - Tested and reverted Cloudflare Tunnel remote hosting (`95ccaa0`–`74bec30`) and redesigned the dashboard UI (`e7155b6`).

---

## 3. Problem Statement

As implemented and documented in the codebase, AgroVision addresses four concrete engineering and agronomic limitations of naive threshold irrigation:
1. **Static Soil-Moisture Threshold Blindness:** Fixed moisture thresholds ignore plant transpiration demand driven by solar irradiance. Under intense photosynthetically active radiation (high PPFD), plants transpire rapidly and require higher root-zone moisture reserves to avoid midday water deficit stress, whereas under low-light/night conditions a lower baseline threshold suffices.
2. **Weather-Blind Actuation:** Irrigating solely from local soil moisture wastes water if rainfall is imminent, while blindly suppressing irrigation for distant or uncertain rain risks severe drought stress if root moisture is already critically low.
3. **Telemetry & Actuation Latency in HTTP Polling:** When an edge node polls via HTTP every 5 s and a backend loop runs asynchronously every 5 s, worst-case command-to-actuator latency can reach 10 s (`generate_viva_pdf.py:991`), delaying pump turn-on and shutoff.
4. **Edge & Closed-Loop Actuator Safety Hazards:** Without edge-enforced maximum runtimes, Wi-Fi-loss failsafes, soak intervals, and dry-run/sensor-fault lockouts, a crashed server, dropped network packet, or disconnected moisture probe (`0.0%` reading) can leave an irrigation pump running continuously, causing flooding or dry-run motor burnout.

---

## 4. Objectives and Scope

### 4.1 Verified Implemented Objectives
- **Edge Sensing & Noise Filtering:** Acquire temperature, humidity, illuminance (lux), and RF-noise-filtered capacitive soil moisture (`0–100%`) at `5 s` intervals (`Esp32_code_irrigation/src/main.cpp:54, 130–165, 338–380`).
- **Biological Soft-Sensor Derivation:** Convert raw illuminance (lux) to solar radiation ($R_s$, $\text{W/m}^2$) and $\text{PPFD}$ ($\mu\text{mol/m}^2/\text{s}$), and compute a continuous PPFD-adaptive moisture threshold ($30.0\%\text{–}52.0\%$) (`backend/app/models.py:16–22`, `backend/app/services/prediction.py:17–32`).
- **Predictive Demand Gating ($W_{\text{now}}$):** Modulate baseline irrigation demand ($100\%$) by rain probability ($P_{\text{rain}}$), lead-time certainty ($C_{\text{rain}}$), and root-zone drought stress ($M_{\text{stress}}$) (`prediction.py:43–113`).
- **Low-Latency Local Transport:** Replace public broker and HTTP polling with local LAN Eclipse Mosquitto MQTT (`mosquitto.conf`) and SSE push streaming (`live_stream.py`).
- **Defense-in-Depth Safety Interlocks:** Enforce backend max runtime (`15 s`), hysteresis shutoff (`> threshold + 5.0%` after `>= 8 s`), `60 s` soak cooldown, `3`-cycle / `15`-minute safety lockout, MQTT LWT offline cleanup, ESP32 Wi-Fi-loss cutoff, `millis()` fallback cutoff (`20 s`), and `esp_timer` cutoff (clamped to `<= 30 s`).
- **Observability & Simulation Tooling:** Provide a real-time web dashboard (`frontend/`), a virtual ESP32 MQTT simulator (`backend/simulate.py`), and a live MQTT frame-efficiency/latency sniffer (`backend/network_inspector.py`).

### 4.2 Scope Boundaries & Implemented vs. Planned Distinction

| Feature / Capability | Status | Evidence / Location |
| :--- | :--- | :--- |
| Single-node ESP32 sensing (`DHT11`, `BH1750`, Capacitive Soil) | **Implemented** | `Esp32_code_irrigation/src/main.cpp` |
| Trimmed-mean 10-sample ADC filter | **Implemented** | `main.cpp:130–165` |
| Physical relay actuation on `GPIO 26` | **Implemented in code, disabled by flag** | `ENABLE_RELAY = false` (`main.cpp:25`) |
| `esp_timer` + `millis()` + Wi-Fi-loss safety cutoff | **Implemented** | `main.cpp:80–125, 249–256, 313–335` |
| Local Mosquitto MQTT pub/sub + LWT | **Implemented** | `mosquitto.conf`, `mqtt_service.py`, `main.cpp` |
| PPFD, Solar Radiation, Dynamic Threshold ($30\%\text{–}52\%$) | **Implemented** | `models.py:16–22`, `prediction.py:17–32` |
| Simplified $\text{ET}_0 / \text{ET}_c$ & $W_{\text{now}}$ calculation | **Implemented** | `prediction.py:3–15, 43–113` |
| 12-hour `predict_moisture_drop` look-ahead | **Partially implemented (computed, unused)** | `prediction.py:34–41`, `control_loop.py:64–68` |
| Manual NPK entry & storage/display | **Implemented (UI + DB), unused in control** | `sensors.py:63–76`, `control_loop.py:47–49` (`pass`) |
| Real meteorological weather API | **Not implemented (simulated)** | `weather.py:27–100` uses `random` & sine wave |
| SSE real-time push dashboard (`/api/stream/live`) | **Implemented** | `main.py:53–111`, `live_stream.py`, `app.js:212–238` |
| Legacy HTTP endpoints (`/api/sensors/telemetry`, `/api/control/schedule`) | **Implemented (legacy compatibility)** | `sensors.py:21–48`, `control.py:15–27` |
| Remote Cloudflare Tunnel hosting | **Removed / Reverted** | Reverted in commit `74bec30` |
| LSTM $K_c$ prediction, multi-zone solenoid multiplexing, FCM mobile push | **Planned only (not implemented)** | `Reports/Agrovision_Report.md:173–175` |

### 4.3 Functional & Non-Functional Requirements (Derived from Implementation)
- **Functional:** Sample 4 environmental variables every `5 s`; persist telemetry to SQLite; compute PPFD, dynamic threshold, and $W_{\text{now}}$; actuate pump (`PUMP_ON`/`PUMP_OFF`) automatically when `soil_moisture < dynamic_threshold` and `W_now > 0`, subject to soak and lockout limits; expose historical trends, logs, math modals, and manual NPK logging on web UI.
- **Non-Functional:** Local LAN MQTT operation without internet dependency (`mosquitto.conf`, `127.0.0.1:1883`); non-blocking ESP32 main loop; `512 B` MQTT buffer (`main.cpp:293`); `50`-message bounded SSE subscriber queues (`live_stream.py:25`); multi-layer failsafe pump shutoff ($\le 15\text{ s}$ server, $\le 20\text{ s}$ default / $\le 30\text{ s}$ clamped ESP32 timer).

---

## 5. Existing System Analysis

Based on the project's baseline comparison (`backups/hardware_pre_fix/`, `Reports/Agrovision_Report.md`, `backend/network_inspector.py`, and `generate_viva_pdf.py`), conventional and early-prototype irrigation systems exhibit three limitations that AgroVision targets:
1. **Fixed-Threshold Reactive Control:** Standard soil-moisture controllers actuate at a fixed moisture percentage regardless of solar irradiance or impending precipitation.
2. **HTTP Request/Response Overhead:** In the pre-fix prototype (`backups/hardware_pre_fix/Esp32_code_irrigation/src/main.cpp`), every 5-second cycle opened a non-reused TCP/HTTP connection (`http.setReuse(false)`), incurred ~850 bytes of estimated HTTP header overhead (`network_inspector.py:86`), and could only receive actuation state synchronously inside the HTTP POST response (`pump_on`), introducing up to 5–10 s of polling alignment delay.
3. **Lack of Edge Hardware Watchdogs:** The pre-fix firmware (`backups/hardware_pre_fix/.../main.cpp`) only turned the LED/relay off on Wi-Fi disconnect or when a subsequent HTTP `200` response returned `pump_on: false`; it lacked an autonomous on-device hardware timer cutoff and MQTT Last Will and Testament.

---

## 6. Proposed System

AgroVision replaces reactive HTTP polling with a **hybrid edge-to-local-broker closed-loop control system**:
1. **Asynchronous Local Pub/Sub + Push Architecture:** An on-premise Eclipse Mosquitto broker (`1883/TCP`) decouples the ESP32 node from the FastAPI control backend, while FastAPI's `/api/stream/live` SSE endpoint pushes combined sensor, runtime, and log snapshots to the browser immediately upon MQTT arrival or control-loop state transitions.
2. **Soft-Sensor & Light-Stress Adaptation:** Raw illuminance (lux) from the `BH1750` is converted to $\text{PPFD}$ and continuously adjusts the irrigation trigger threshold between `30.0%` and `52.0%`.
3. **Probabilistic Rain-Offset & Stress Modulation ($W_{\text{now}}$):** Rainfall probability and lead-time certainty suppress unnecessary watering (`W_now <= 0%`) or discount demand, while severe root dryness (`< 25.0%`) applies a `1.2x` urgency multiplier.
4. **4-Layer Safety Envelope:** Combines edge `esp_timer` (`<= 30 s` clamp), edge `millis()` + Wi-Fi-loss cutoff, MQTT LWT `offline` motor cleanup, and backend `15 s` runtime limit + `60 s` soak hold + `3`-cycle / `15`-minute safety lockout.

---

## 7. Complete System Architecture

### 7.1 Overall Three-Tier Architecture

```mermaid
flowchart LR
    subgraph Edge["Tier 1: Edge Node (ESP32 DevKit V1 / simulate.py)"]
        DHT["DHT11 (GPIO 4)<br/>Temp & Humidity"] --> MCU["ESP32 Main Loop<br/>(5s Telemetry, Non-blocking MQTT)"]
        SOIL["Capacitive Soil Sensor<br/>(GPIO 34 / ADC1_CH6)<br/>10-Sample Trimmed Mean"] --> MCU
        LUX["BH1750 Light Sensor<br/>(I2C: SDA 21, SCL 22)"] --> MCU
        MCU --> TMR["esp_timer Watchdog<br/>(<=30s Hardware Cutoff)"]
        MCU --> LED["Onboard LED (GPIO 2)"]
        MCU -. "ENABLE_RELAY = false" .-> RELAY["Active-LOW Relay (GPIO 26)"]
        TMR --> LED
        TMR -.-> RELAY
    end

    subgraph Broker["Local Message Bus"]
        MOSQ["Eclipse Mosquitto Broker<br/>(0.0.0.0:1883, persistence=false)"]
    end

    subgraph Backend["Tier 2: FastAPI Intelligence & Persistence (Python)"]
        MQTT["mqtt_service.py<br/>(paho-mqtt Thread)"]
        LOOP["control_loop.py<br/>(5s Asyncio Task)"]
        PRED["prediction.py<br/>(PPFD, Thresh, ET, W_now)"]
        WEATH["weather.py<br/>(Simulated Weather & 60s Cache)"]
        SSE["live_stream.py<br/>(asyncio.Queue SSE Broadcaster)"]
        DB[("SQLite: backend/smart_agri.db<br/>5 Tables")]
        REST["REST Routers<br/>/api/sensors, /api/control, /api/weather"]

        MQTT <--> DB
        MQTT --> PRED
        MQTT --> SSE
        LOOP <--> DB
        LOOP --> PRED
        LOOP --> SSE
        WEATH --> MQTT
        WEATH --> LOOP
        WEATH --> SSE
        REST <--> DB
        REST --> MQTT
        REST --> SSE
    end

    subgraph Client["Tier 3: Web Observatory (frontend/)"]
        UI["index.html + app.js<br/>(EventSource + 15s Fallback)"]
        CH["charts.js<br/>(Chart.js Dual Line Charts)"]
        UI --> CH
    end

    MCU -- "MQTT Pub (QoS 0):<br/>agrovision/nodes/ESP32_01/telemetry" --> MOSQ
    MCU -- "MQTT Pub/LWT (QoS 1, Retain):<br/>agrovision/nodes/ESP32_01/status" --> MOSQ
    MOSQ -- "MQTT Sub (QoS 1):<br/>agrovision/nodes/ESP32_01/cmd" --> MCU
    MOSQ <--> MQTT
    SSE -- "SSE GET /api/stream/live" --> UI
    REST <-- "HTTP REST (localhost:8000)" --> UI
```

### 7.2 Closed-Loop Control & Safety Decision Pipeline

```mermaid
flowchart TD
    START(["Telemetry Received (MQTT on_message) OR 5s Poll (control_loop)"]) --> SAVE["Insert SensorData row into SQLite"]
    SAVE --> DERIVE["Compute PPFD = lux * 0.0185<br/>Compute dynamic_threshold = clamp(30 + PPFD/1000 * 22, 30, 52)"]
    DERIVE --> WNOW["Fetch simulated weather (60s cache)<br/>Compute W_now = W_need * clamp(1 - P_rain*C_rain, 0, 1) * M_stress"]
    WNOW --> CHECK_ON{"Active MotorLog<br/>(status='ON', end_time IS NULL)?"}

    CHECK_ON -- Yes --> SHUTOFF{"run_duration >= 15s OR<br/>(run_duration >= 8s AND soil > dynamic_threshold + 5.0)?"}
    SHUTOFF -- Yes --> STOP["Close MotorLog.end_time = UTC now<br/>Publish MQTT PUMP_OFF<br/>Log info + broadcast SSE"]
    SHUTOFF -- No --> HOLD_ON["Keep Motor ON; broadcast SSE"]

    CHECK_ON -- No --> MOIST_LOW{"soil_moisture < dynamic_threshold?"}
    MOIST_LOW -- No --> IDLE["Standby; broadcast SSE"]
    MOIST_LOW -- Yes --> RAIN_CHK{"W_now percentage <= 0.0?"}
    RAIN_CHK -- Yes --> RAIN_SKIP["Suppress irrigation (Rain Delay);<br/>broadcast SSE"]
    RAIN_CHK -- No --> SOAK_CHK{"Time since last MotorLog.end_time<br/>< 60s (COOLDOWN_SOAK_SECONDS)?"}
    SOAK_CHK -- Yes --> SOAK_HOLD["Hold OFF (SOAK HOLD); broadcast SSE"]
    SOAK_CHK -- No --> LOCK_CHK{"Completed MotorLogs in last 15 min<br/>>= 3 (MAX_CONSECUTIVE_CYCLES)?"}
    LOCK_CHK -- Yes --> LOCKOUT["Hold OFF (Safety Lockout); broadcast SSE"]
    LOCK_CHK -- No --> PUMP_ON["Insert open MotorLog(status='ON')<br/>Publish MQTT PUMP_ON (duration=15s)<br/>Log success + broadcast SSE"]
```

### 7.3 Subsystems and Responsibilities
- **Edge Firmware (`Esp32_code_irrigation/src/main.cpp`):** Sensor acquisition, 10-sample trimmed-mean ADC filtering, JSON serialization, MQTT client management with LWT, command parsing, and 3-layer hardware/software runtime cutoff.
- **MQTT Bridge (`backend/app/services/mqtt_service.py`):** Thread-backed `paho-mqtt` client listening for telemetry and LWT status, persisting telemetry, executing real-time actuation rules, publishing `PUMP_ON`/`PUMP_OFF`, and triggering SSE broadcasts.
- **Periodic Control Loop (`backend/app/services/control_loop.py`):** `asyncio` coroutine running every `5 s` to clean up stale open motor logs on startup, evaluate the latest `SensorData` row, manage `ControlCommand` records, and enforce shutoff/soak/lockout rules. *(Note architectural overlap documented in Section 18.)*
- **Agronomic Prediction Engine (`backend/app/services/prediction.py`):** Pure-Python mathematical functions for $\text{ET}_0$, $\text{ET}_c$, $R_s$, $\text{PPFD}$, dynamic threshold, moisture drop projection, $C_{\text{rain}}$, $M_{\text{stress}}$, and $W_{\text{now}}$.
- **Weather Simulation Router (`backend/app/routers/weather.py`):** Generates synthetic current weather (60 s TTL cache) and 24-hour diurnal forecasts, and exposes `/api/weather/et_intelligence` and `/api/weather/water_recommendation`.
- **Live SSE Broadcaster (`backend/app/services/live_stream.py`):** Bridges `paho-mqtt` worker thread and `asyncio` loop via `loop.call_soon_threadsafe`, computing runtime/water/biomass snapshots and pushing `state_update` JSON events to connected browsers.
- **Web Dashboard (`frontend/`):** Renders telemetry cards, manual NPK form, live 1 Hz interpolated motor runtime/soak counters, Chart.js time-series plots, 24 h weather scroller, system alerts log, and 3 math modals.

### 7.4 Fault Management & Safety Interlocks
1. **Backend Max Runtime Cutoff:** `run_duration >= 15 s` closes `MotorLog` and sends `PUMP_OFF` (`mqtt_service.py:151`, `control_loop.py:99`).
2. **Backend Stale Motor Auto-Cleanup:** Startup closes any unclosed `MotorLog` (`control_loop.py:23–34`), and `build_runtime_snapshot` closes any open `MotorLog` exceeding `25 s` (`live_stream.py:114–124`).
3. **Anti-Short-Cycling Soak Hold:** `COOLDOWN_SOAK_SECONDS = 60` blocks re-triggering for 60 s after pump turn-off (`mqtt_service.py:21, 183–189`, `control_loop.py:18, 150–159`).
4. **Dry-Run / Sensor-Fault Lockout:** `MAX_CONSECUTIVE_CYCLES = 3` within a `15`-minute window halts further actuation (`mqtt_service.py:22, 192–202`, `control_loop.py:19, 162–184`).
5. **MQTT Last Will & Testament (LWT):** Broker publishes `"offline"` (QoS 1, retained) on `agrovision/nodes/ESP32_01/status` if ESP32 drops ungracefully; `mqtt_service.py:77–94` logs a `critical` event and closes open `MotorLog` rows.
6. **Edge Wi-Fi-Loss Failsafe:** If `WiFi.status() != WL_CONNECTED` while `isPumpRunning`, `main.cpp:312–317` immediately invokes `setPumpState(false, "WIFI_LOST_FAILSAFE")`.
7. **Edge `esp_timer` Cutoff & `millis()` Fallback:** On `PUMP_ON`, `setPumpState` arms `pumpTimerHandle` (`esp_timer_start_once`) for `duration * 1000` ms (default `15 s` from MQTT, `20 s` default `MAX_PUMP_RUN_MS`, clamped `<= 30000 ms` at `main.cpp:99`), plus a polling `millis() - pumpStartTime >= configuredPumpMaxMs` check (`main.cpp:330–335`).

---

## 8. Hardware Design and Components

### 8.1 Verified Component Inventory

| Subsystem | Component / Board | Exact Identifier in Project | Source Evidence | Confirmation Needed |
| :--- | :--- | :--- | :--- | :--- |
| **Microcontroller** | DOIT ESP32 DevKit V1 | `board = esp32doit-devkit-v1` (Arduino framework) | `Esp32_code_irrigation/platformio.ini:1–4` | Exact module silicon revision (e.g. ESP-WROOM-32); note `Agrovision_Report.md:22` mentions "ESP32-S3" inaccurately |
| **Temp & Humidity Sensor** | DHT11 Digital Sensor | `#define DHT_TYPE DHT11` | `main.cpp:12–13` | Exact breakout PCB vendor & pull-up resistor value |
| **Ambient Light Sensor** | BH1750 Digital Lux Sensor (I2C) | `BH1750::CONTINUOUS_HIGH_RES_MODE` | `main.cpp:5, 64, 260`; `Reports/BH1750...pdf` | Breakout board (e.g. GY-30 / GY-302) & ADDR pin tie (default `0x23` in library) |
| **Soil Moisture Sensor** | Capacitive Soil Moisture Sensor | Analog output (`SOIL_PIN = 34`); PDF cites `v2.0`, report cites `v1.2` | `main.cpp:14, 30–31`; `Reports/Capacitive...v2.0...pdf`; `Agrovision_Report.md:113` | Exact PCB hardware revision (`v1.2` vs `v2.0`), supply voltage (`3.3V` vs `5V`), and probe waterproof sealing |
| **Visual Indicator** | Built-in Blue LED | `#define ONBOARD_LED 2` | `main.cpp:19` | Series resistor integrated on DevKit V1 |
| **Relay Module** | Active-LOW Relay Module | `RELAY_PIN = 26`, `RELAY_ON = LOW`, `RELAY_OFF = HIGH`, **`ENABLE_RELAY = false`** | `main.cpp:20–25`; `Agrovision_Report.md:114` | Exact relay module part number (e.g., SRD-05VDC-SL-C / opto-isolated 3.3V trigger), coil current, and physical wiring status |
| **Water Pump** | Submersible DC Pump | Mentioned generically as "5V/12V Submersible DC Water Pump" | `Agrovision_Report.md:115`; flow assumed `100 g/s` in `live_stream.py:88` | Exact pump model, rated voltage/current, flyback diode, external PSU, and measured hydraulic flow rate |

### 8.2 Pin Assignments & Hardware Interfacing (`Esp32_code_irrigation/src/main.cpp:12–25`)

| ESP32 GPIO | Direction / Mode | Peripheral / Function | Electrical / Firmware Notes |
| :--- | :--- | :--- | :--- |
| `GPIO 4` | Digital Bidirectional (1-wire proprietary) | `DHT_PIN` (`DHT11`) | Read via `adafruit/DHT sensor library@1.4.7` |
| `GPIO 34` | Analog Input (`ADC1_CH6`) | `SOIL_PIN` (Capacitive Soil Sensor) | Input-only GPIO; `analogReadResolution(12)` (`0–4095`). Chosen on ADC1 because ADC2 conflicts with ESP32 Wi-Fi driver (`main.cpp:14`). |
| `GPIO 21` | I2C `SDA` | `I2C_SDA_PIN` (`BH1750`) | `Wire.begin(21, 22)` (`main.cpp:259`) |
| `GPIO 22` | I2C `SCL` | `I2C_SCL_PIN` (`BH1750`) | `Wire.begin(21, 22)` (`main.cpp:259`) |
| `GPIO 2` | Digital `OUTPUT` | `ONBOARD_LED` | Active HIGH; driven `LOW` on boot and on pump stop/ISR (`main.cpp:245–246, 82, 101, 120`) |
| `GPIO 26` | Digital `OUTPUT` (when enabled) | `RELAY_PIN` | Pre-loaded with `digitalWrite(RELAY_PIN, RELAY_OFF)` (`HIGH`) *before* `pinMode(..., OUTPUT)` to prevent active-LOW boot chatter (`main.cpp:242–243`). Currently inactive because `ENABLE_RELAY = false`. |

### 8.3 Power & Electrical Characteristics
- **Verified from Code:** `analogReadResolution(12)` sets 12-bit ADC scale (`0–4095`). `Capacitive Soil Moisture Sensor v2.0 Analyzer Readings - Sheet1.pdf` reports an observed ADC span of `1,542` counts (`1,364` to `2,906`) corresponding to `1,250 mV` to `2,497 mV` (`1,247 mV` span), consistent with a `3.3 V` sensor/ADC operating envelope.
- **Not Verified in Workspace:** ESP32 USB/Vin supply source, pump external DC power rail, relay coil isolation/flyback protection, and quiescent/active current draw. *(Note: `generate_viva_pdf.py:963` cites `~50–70 mA` relay current and `~240 mA` ESP32 current, which are unverified textbook/estimate figures without bench multimeter measurements in the repo.)*

---

## 9. Software Architecture

### 9.1 Technology Stack & Exact Dependency Versions

**Firmware (`Esp32_code_irrigation/platformio.ini` & `.pio/libdeps/esp32doit-devkit-v1/`):**
- Platform: `espressif32`, Board: `esp32doit-devkit-v1`, Framework: `arduino`
- `bblanchon/ArduinoJson`: specified `^7.0.4`, installed `7.4.3`
- `adafruit/DHT sensor library`: specified `^1.4.6`, installed `1.4.7`
- `adafruit/Adafruit Unified Sensor`: specified `^1.1.14`, installed `1.1.15`
- `claws/BH1750`: specified `^1.3.0`, installed `1.3.0`
- `knolleary/PubSubClient`: specified `^2.8`, installed `2.8`
- Native ESP-IDF timer header: `<esp_timer.h>`

**Backend (`backend/requirements.txt` & system Python `pip list`):**
- `fastapi==0.110.0`, `uvicorn==0.29.0`, `sqlalchemy==2.0.28`, `httpx==0.27.0`, `python-dotenv==1.0.1`
- `pydantic`: `requirements.txt` specifies `2.6.4`, system Python has `2.13.4` (`pydantic_core 2.46.4`)
- `paho-mqtt`: `requirements.txt` specifies `>=2.0.0`, system Python and `backend/venv` have `2.2.0`
- Note: `backend/venv` contains PDF-generation dependencies (`reportlab 4.5.0`, `xhtml2pdf 0.2.17`, `Markdown 3.10.2`) and `paho-mqtt 2.2.0`, but does **not** have `uvicorn` or `fastapi` installed; `run_agrovision.bat:46–56` tests `venv\Scripts\python.exe -c "import uvicorn"` and falls back to system Python.

**Message Broker & Frontend:**
- **Eclipse Mosquitto** (self-hosted Windows binary, configured via `mosquitto.conf`, `listener 1883 0.0.0.0`, `allow_anonymous true`, `persistence false`).
- **Frontend:** Vanilla HTML5/CSS3/ES6+ JavaScript with `Chart.js` loaded from `https://cdn.jsdelivr.net/npm/chart.js` and Google Fonts (`Fraunces`, `Plus Jakarta Sans`).

### 9.2 Database Schema (`backend/app/models.py`)

SQLite database at `sqlite:///./smart_agri.db` (`backend/smart_agri.db` when run from `backend/`):
1. `sensor_data` (`SensorData`): `id` (PK), `timestamp` (UTC `func.now()`, indexed), `device_id` (indexed string), `temperature` (Float), `humidity` (Float), `soil_moisture` (Float), `lux` (Float, nullable, default `0.0`). Computed Python properties: `solar_radiation`, `ppfd`.
2. `nutrient_entries` (`NutrientEntry`): `id` (PK), `timestamp`, `npk_n`, `npk_p`, `npk_k` (all Float).
3. `control_commands` (`ControlCommand`): `id` (PK), `timestamp`, `device_id` (indexed), `command_type` (`"PUMP_ON"`, `"PUMP_OFF"`), `status` (`"PENDING"`, `"EXECUTED"`).
4. `motor_logs` (`MotorLog`): `id` (PK), `device_id` (indexed), `status` (`"ON"`), `start_time` (DateTime), `end_time` (DateTime, nullable — `NULL` denotes currently active pump).
5. `system_logs` (`SystemLog`): `id` (PK), `timestamp` (indexed), `device_id` (indexed), `level` (`"info"`, `"warning"`, `"success"`, `"critical"`), `message` (String).

### 9.3 REST & SSE API Endpoints

| Method | Path | Handler (`file:line`) | Purpose |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | `main.py:114–119` | Health/status JSON |
| `GET` | `/api/stream/live` | `main.py:53–111` | SSE stream (`state_update` JSON + 15 s keepalive) |
| `POST` | `/api/sensors/data` | `sensors.py:13–19` | Direct `SensorDataCreate` ingestion |
| `POST` | `/api/sensors/telemetry` | `sensors.py:21–48` | Legacy HTTP telemetry endpoint; returns `pump_on` boolean |
| `GET` | `/api/sensors/history` | `sensors.py:50–54` | Chronological latest `limit` sensor rows (default 100) |
| `GET` | `/api/sensors/latest` | `sensors.py:56–61` | Most recent `SensorData` row |
| `POST` | `/api/sensors/nutrients` | `sensors.py:63–69` | Store manual N-P-K entry |
| `GET` | `/api/sensors/nutrients/latest` | `sensors.py:71–76` | Fetch latest N-P-K entry |
| `GET` | `/api/sensors/logs` | `sensors.py:78–81` | Fetch latest `SystemLog` entries (default 10) |
| `GET` | `/api/control/schedule` | `control.py:15–27` | Fetch `PENDING` `ControlCommand` rows & mark `EXECUTED` |
| `POST` | `/api/control/command` | `control.py:29–40` | Create command, publish via MQTT, broadcast SSE |
| `GET` | `/api/control/runtime` | `control.py:42–44` | Compute and return `build_runtime_snapshot` |
| `GET` | `/api/weather/forecast` | `weather.py:27–57` | Synthetic current weather (60 s TTL cache) |
| `GET` | `/api/weather/hourly` | `weather.py:59–100` | Synthetic 24-hour diurnal sine-wave forecast |
| `GET` | `/api/weather/et_intelligence` | `weather.py:102–116` | Simulated weather + `calculate_evapotranspiration(..., kc=1.2)` |
| `GET` | `/api/weather/water_recommendation` | `weather.py:118–146` | Latest telemetry + `calculate_predictive_water_need` |

---

## 10. Algorithmic and Mathematical Foundations

All equations below are transcribed directly from `Esp32_code_irrigation/src/main.cpp`, `backend/app/models.py`, `backend/app/services/prediction.py`, `backend/app/services/live_stream.py`, and `backend/app/routers/weather.py`.

### 10.1 Trimmed-Mean ADC Filtering & Calibration (`main.cpp:130–165`)
Given $N = 10$ raw 12-bit ADC samples $x_1, \dots, x_{10} \in [0, 4095]$ acquired at `5 ms` intervals and sorted in ascending order $x_{(1)} \le \dots \le x_{(10)}$:

$$\bar{x}_{\text{trim}} = \left\lfloor \frac{1}{6} \sum_{i=3}^{8} x_{(i)} \right\rfloor$$

The lowest 2 and highest 2 samples are discarded to reject Wi-Fi RF transmit spikes. The integer mean $\bar{x}_{\text{trim}}$ is clamped to $[1400, 3200]$ and linearly mapped to soil moisture percentage $S \in [0, 100]$ (`SOIL_AIR_VALUE = 3200`, `SOIL_WATER_VALUE = 1400`):

$$S = \text{clamp}\!\left(\frac{3200 - \text{clamp}(\bar{x}_{\text{trim}}, 1400, 3200)}{3200 - 1400} \times 100,\; 0,\; 100\right)$$

### 10.2 Optical-to-Biological Soft-Sensors (`models.py:16–22`, `prediction.py:17–23`)
From `BH1750` illuminance $L$ (lux):

$$R_s = 0.0079 \cdot L \quad [\text{W/m}^2]$$

$$\text{PPFD} = 0.0185 \cdot L \quad [\mu\text{mol/m}^2/\text{s}]$$

*(Code uses `lux * 0.0079 if self.lux else 0.0` in `models.py:18, 22`.)*

### 10.3 Continuous Light-Stress Dynamic Threshold (`prediction.py:25–32`, `app.js:302–306`)

$$\theta_{\text{dyn}}(\text{PPFD}) = \text{round}_1\!\left(\text{clamp}\!\left(30.0 + \frac{\text{PPFD}}{1000.0} \times 22.0,\; 30.0,\; 52.0\right)\right)$$

- At $\text{PPFD} = 0$ (darkness): $\theta_{\text{dyn}} = 30.0\%$.
- At $\text{PPFD} \ge 1000\;\mu\text{mol/m}^2/\text{s}$ ($L \ge 54{,}054\;\text{lx}$): saturates at $\theta_{\text{dyn}} = 52.0\%$.

### 10.4 Simplified Evapotranspiration Heuristic (`prediction.py:3–15`)
Although labeled a "Penman-Monteith heuristic" in `prediction.py:4` and UI modals, the implemented equation is a linear empirical heuristic rather than FAO-56 Penman-Monteith:

$$\text{ET}_0 = \max\!\left(0.1,\; 0.1 \cdot T + 0.01 \cdot R_s + 0.5 \cdot u - 0.05 \cdot \text{RH}\right)$$

$$\text{ET}_c = K_c \cdot \text{ET}_0$$

where $T$ is temperature ($^\circ\text{C}$), $R_s$ is solar radiation ($\text{W/m}^2$), $u$ is wind speed ($\text{m/s}$), $\text{RH}$ is relative humidity ($\%$), and $K_c = 1.2$ at all call sites (`control_loop.py:60`, `weather.py:110`).

### 10.5 Red-Soil Moisture Drop Projection (`prediction.py:34–41`) *(Computed in `control_loop.py:64–68`, unused downstream)*

$$S_{\text{pred}}(t + h) = \max\!\left(0.0,\; S(t) - \frac{0.8 \cdot \text{ET}_c}{24.0} \cdot h\right)$$

with $h = 12\;\text{hours}$ in `control_loop.py:67`.

### 10.6 Predictive Water Need $W_{\text{now}}$ (`prediction.py:43–113`)
Given baseline demand $W_{\text{need}} = 100.0$, forecast rain probability $P_{\text{rain}} \in [0, 1]$, and hours until rain $t_{\text{rain}}$:

$$C_{\text{rain}}(t_{\text{rain}}) = \begin{cases} 1.00 & t_{\text{rain}} \le 6.0 \\ 0.75 & 6.0 < t_{\text{rain}} \le 12.0 \\ 0.50 & 12.0 < t_{\text{rain}} \le 24.0 \\ 0.00 & t_{\text{rain}} > 24.0 \end{cases}$$

$$M_{\text{stress}}(S, \theta_{\text{dyn}}) = \begin{cases} 1.20 & S < 25.0 \\ 1.00 & 25.0 \le S < \theta_{\text{dyn}} \\ 0.00 & S \ge \theta_{\text{dyn}} \end{cases}$$

$$f_{\text{rain}} = \text{clamp}\!\left(1.0 - P_{\text{rain}} \cdot C_{\text{rain}},\; 0.0,\; 1.0\right)$$

$$W_{\text{now}} = W_{\text{need}} \cdot f_{\text{rain}} \cdot M_{\text{stress}}, \qquad W_{\text{pct}} = \frac{W_{\text{now}}}{W_{\text{need}}} \times 100.0$$

Note that when $S < 25.0\%$ and $P_{\text{rain}} \cdot C_{\text{rain}} < 0.167$, $W_{\text{pct}}$ exceeds $100\%$ (up to $120\%$), which is observed in `backend/smart_agri.db` logs (e.g., `Demand: 115.8%`).

### 10.7 Water Volume & Dry Biomass Proxy (`live_stream.py:88–89`)

$$W_{\text{pumped,g}} = 100 \cdot t_{\text{total,today,s}}, \qquad B_{\text{est,g}} = \frac{W_{\text{pumped,g}}}{500}$$

This assumes a fixed constant pump flow rate of $100\;\text{g/s}$ ($6\;\text{L/min}$) and a fixed transpiration-to-biomass ratio of $500\;\text{g water per } 1\;\text{g dry biomass}$. Neither constant is calibrated to a physical pump measurement in the repository.

### 10.8 Synthetic Diurnal Weather Model (`weather.py:60–96`)

$$T(h) = 25.0 + 10.0 \cdot \sin\!\left(\frac{h - 8}{24} \cdot 2\pi\right), \quad P_{\text{rain,hr}}(h) = \max\!\left(5,\; \left\lfloor 40 + 35 \cdot \sin\!\left(\frac{h - 12}{24} \cdot 2\pi\right) \right\rfloor\right)$$

$$\text{RH}(h) = \max(30.0,\; 100.0 - 1.5 \cdot T(h)) + \mathcal{U}(-3, 3)$$

### 10.9 Pseudocode: Edge Firmware & Backend Closed-Loop Controller

```text
ALGORITHM 1: ESP32 Edge Node Loop (Esp32_code_irrigation/src/main.cpp)
-----------------------------------------------------------------------
1. On Boot (setup):
   - Pre-set RELAY_PIN = HIGH (RELAY_OFF); if ENABLE_RELAY: configure OUTPUT.
   - Set ONBOARD_LED = OUTPUT LOW.
   - Create esp_timer `pumpTimerHandle` bound to `onPumpHardwareTimerTimeout`.
   - Init I2C (SDA=21, SCL=22), BH1750 (CONTINUOUS_HIGH_RES_MODE), DHT11 (GPIO 4), 12-bit ADC.
   - Connect Wi-Fi (<=10s blocking attempt) and configure PubSubClient (512 B buffer).
2. In loop():
   - If WiFi != CONNECTED:
       if isPumpRunning: setPumpState(false, "WIFI_LOST_FAILSAFE")
   - Else:
       if !mqttClient.connected() and 5s elapsed: reconnectMqtt() with LWT ("offline", QoS 1, retained)
       else: mqttClient.loop()
   - If hwTimerCutoffFired: clear flag, log, publish "ERR_HW_TIMER_CUTOFF" on status topic.
   - If isPumpRunning and (millis() - pumpStartTime >= configuredPumpMaxMs):
       setPumpState(false, "AUTONOMOUS_HARDWARE_LIMIT_EXCEEDED")
   - Every 5000 ms:
       Read DHT11 temp/hum (fallback to 26.0 C / 60.0% on NaN), 10-sample trimmed soil %, BH1750 lux.
       Serialize JSON {device_id, temperature, humidity, soil_moisture, lux, pump_active}.
       Publish to "agrovision/nodes/ESP32_01/telemetry" (QoS 0).
3. On MQTT Command (onMqttMessageReceived):
   - Deserialize JSON {action, duration=15}.
   - If action == "PUMP_ON":
       clamp duration*1000 <= 30000 ms; turn ON LED (and RELAY if ENABLE_RELAY);
       arm esp_timer_start_once(duration_us).
   - If action == "PUMP_OFF":
       stop esp_timer; turn OFF LED (and RELAY if ENABLE_RELAY).
```

```text
ALGORITHM 2: Backend Reactive Actuation (mqtt_service.py::on_message)
----------------------------------------------------------------------
1. On topic "agrovision/nodes/{device_id}/status":
   - If payload == "offline": log critical LWT event, close any open MotorLog rows, broadcast SSE.
2. On topic "agrovision/nodes/{device_id}/telemetry":
   - Persist SensorData(device_id, temperature, humidity, soil_moisture, lux).
   - Compute ppfd = lux * 0.0185; dynamic_threshold = calculate_dynamic_threshold(ppfd).
   - Fetch cached weather -> compute water_calc = calculate_predictive_water_need(...).
   - Query active MotorLog (status="ON", end_time IS NULL).
   - If active_motor exists:
       run_duration = now_utc - start_time_utc
       If run_duration >= 15 OR (run_duration >= 8 AND soil > dynamic_threshold + 5.0):
           active_motor.end_time = now_utc
           publish_command(device_id, "PUMP_OFF")
           insert SystemLog(info); commit;
       broadcast_live_state(device_id, db); return.
   - Else (pump is OFF):
       If soil < dynamic_threshold:
           If water_calc.percentage <= 0.0: broadcast_live_state; return (Rain Delay).
           If elapsed_since_last_end_time < 60s: broadcast_live_state; return (Soak Hold).
           If count(completed MotorLog in last 15 min) >= 3: broadcast_live_state; return (Lockout).
           publish_command(device_id, "PUMP_ON", duration=15)
           insert MotorLog(status="ON") + SystemLog(success); commit.
       broadcast_live_state(device_id, db).
```

---

## 11. Detailed Implementation & Code-Level Traceability

### 11.1 Edge Firmware Traceability (`Esp32_code_irrigation/src/main.cpp` & `esp32_example.ino`)
*(Note: Both files were verified line-for-line identical via `Compare-Object`.)*
- **Pin & Constant Config (`L12–L56`):** `DHT_PIN 4`, `DHT_TYPE DHT11`, `SOIL_PIN 34`, `I2C_SDA_PIN 21`, `I2C_SCL_PIN 22`, `ONBOARD_LED 2`, `RELAY_PIN 26`, `RELAY_ON LOW`, `RELAY_OFF HIGH`, `ENABLE_RELAY = false`, `SOIL_AIR_VALUE = 3200`, `SOIL_WATER_VALUE = 1400`, `ssid = "galaxy_A26"`, `mqtt_server = "10.37.82.62"`, `mqtt_port = 1883`, `DEVICE_ID = "ESP32_01"`, `TELEMETRY_INTERVAL_MS = 5000`, `MAX_PUMP_RUN_MS = 20000`, `RECONNECT_INTERVAL_MS = 5000`.
- **Hardware Timer Callback (`L76–L87`):** `onPumpHardwareTimerTimeout(void* arg)` clears LED/relay, sets `isPumpRunning = false` and `hwTimerCutoffFired = true`. *(Technical observation: Callback is marked `IRAM_ATTR`, yet `pumpTimerArgs.dispatch_method` on `L252` is `ESP_TIMER_TASK`, meaning it executes in the FreeRTOS `esp_timer` task rather than a hardware ISR; this makes `digitalWrite()` safe from IRAM-flash cache exceptions, though the `IRAM_ATTR` attribute itself is unnecessary under `ESP_TIMER_TASK`.)*
- **Actuator State Machine (`setPumpState`, `L92–L125`):** Clamps `configuredPumpMaxMs` to `<= 30000 ms`, stops any prior timer, and calls `esp_timer_start_once(pumpTimerHandle, (uint64_t)configuredPumpMaxMs * 1000ULL)`.
- **Trimmed-Mean Soil Filter (`readSoilMoisturePercent`, `L130–L165`):** Collects 10 ADC samples (`delay(5)` per sample = `~50 ms`), bubble-sorts, averages indices `2..7`, constrains to `[1400, 3200]`, maps to `[0, 100]`.
- **MQTT Callback & LWT (`onMqttMessageReceived`, `L170–L195`; `reconnectMqtt`, `L200–L226`):** Parses JSON via `ArduinoJson` v7 `JsonDocument`; connects with LWT (`TOPIC_STATUS`, QoS 1, retain `true`, `"offline"`), publishes `"online"` retained, subscribes to `TOPIC_COMMAND` at QoS 1.
- **Sensor Fallback Behavior (`L348–L359`):** Retries `lightMeter.begin(...)` if `BH1750` was absent at boot; substitutes `temp = 26.0`, `hum = 60.0` if `DHT11` returns `NaN`.

### 11.2 Backend Traceability (`backend/app/`)
- **`main.py`:** `models.Base.metadata.create_all(bind=engine)` (`L20`); CORS wildcard (`L25–L31`); `startup_event` (`L38–L45`) registers asyncio loop via `register_loop`, launches `start_mqtt_service()`, spawns `asyncio.create_task(run_control_loop())`; `shutdown_event` (`L48–L50`) stops MQTT; `stream_live_updates` (`L53–L111`) pushes initial snapshot and streams `asyncio.Queue` events with 15 s `: keepalive` heartbeats.
- **`mqtt_service.py`:** `publish_command` (`L32–L43`) publishes JSON `{"action": action, "duration": duration}` to `agrovision/nodes/{device_id}/cmd` at QoS 1. `on_connect` (`L45–L53`) subscribes to `agrovision/nodes/+/telemetry` (QoS 0) and `agrovision/nodes/+/status` (QoS 1). `on_message` (`L58–L223`) handles `status` LWT cleanup and `telemetry` ingestion + actuation.
- **`control_loop.py`:** `run_control_loop` (`L21–L214`) closes stale `MotorLog` rows at startup (`L23–L34`), then polls every `5 s` (`L214`). Notably, `L102–L107` and `L187–L192` insert `ControlCommand` rows (`PENDING`) before calling `publish_command` (which does not update `ControlCommand.status`), while `frontend/js/app.js:258` polls `GET /api/control/schedule?device_id=ESP32_01` every 15 s, flipping those rows to `EXECUTED`.
- **`live_stream.py`:** `subscribe`/`unsubscribe` manage `_subscribers: Set[asyncio.Queue]` (`maxsize=50`, oldest dropped if full in `_enqueue_nowait`, `L35–L45`). `broadcast_event` (`L48–L61`) uses `call_soon_threadsafe` when called from the Paho network thread. `build_runtime_snapshot` (`L64–L156`) aggregates today's `MotorLog` durations (UTC midnight boundary), computes `total_water_pumped_grams` and `estimated_biomass_grams`, auto-closes open `MotorLog` entries `> 25 s` (`L114–L124`), and computes `cooldown_remaining_seconds` and `state_status`.

### 11.3 Frontend Traceability (`frontend/js/app.js`, `charts.js`, `index.html`)
- **`app.js`:** Hardcodes `API_BASE_URL = 'http://localhost:8000/api'` (`L1`) and `device_id=ESP32_01` (`L218, L258–L259, L444`). Uses `EventSource` (`initLiveStream`, `L212–L238`), 1 s local UI counter interpolation (`tickRuntimeCounters`, `L240–L252`), 15 s HTTP reconciliation (`fetchData`, `L254–L300`), and 1 h weather polling (`L16`). Client-side threshold math in `calculateContinuousDynamicThreshold` (`L302–L306`) mirrors `prediction.py:25–32`. Note offline UI fallback simulations exist inside `fetchWaterIntelligence` (`L451–L469`) and `fetchEtIntelligence` (`L610–L616`) if the backend is unreachable.
- **`charts.js`:** Maintains two Chart.js line charts (`envChartInstance` with dual Y-axes for Temperature and Humidity; `soilChartInstance` bounded `[0, 100]` for Soil Moisture), updating with `'none'` animation mode (`L100, L104`) on up to 20 points.
- **`index.html` Defect (`L203–L221`):** `#water-modal` (`L203`) omits its closing `</div>` after `L219`, leaving `#thresh-modal` (`L221`) nested inside `#water-modal`.

---

## 12. Communication and Data Flow

### 12.1 MQTT Topic Matrix & Frame Format (`mosquitto.conf`, `main.cpp`, `mqtt_service.py`)

| Topic | Direction | QoS / Retain | Payload Format | Frequency / Trigger |
| :--- | :--- | :--- | :--- | :--- |
| `agrovision/nodes/ESP32_01/telemetry` | ESP32 $\rightarrow$ Broker $\rightarrow$ Backend | QoS 0 / Retain `false` | `{"device_id":"ESP32_01","temperature":29.1,"humidity":74.0,"soil_moisture":0.0,"lux":25,"pump_active":false}` | Every `5000 ms` |
| `agrovision/nodes/ESP32_01/cmd` | Backend $\rightarrow$ Broker $\rightarrow$ ESP32 | QoS 1 / Retain `false` | `{"action":"PUMP_ON","duration":15}` or `{"action":"PUMP_OFF","duration":15}` | Event-driven on decision change |
| `agrovision/nodes/ESP32_01/status` | ESP32 $\rightarrow$ Broker $\rightarrow$ Backend | QoS 1 / Retain `true` (LWT & Online); QoS 0 (HW Cutoff err) | `"online"`, `"offline"` (LWT), or `"ERR_HW_TIMER_CUTOFF"` | Connect / Ungraceful disconnect / Timer ISR |

### 12.2 Frame Efficiency Calculation (`backend/network_inspector.py:45–50, 86–88`)
`network_inspector.py` estimates raw MQTT wire frame size as:

$$B_{\text{MQTT}} = 2 + (\text{len}(\text{topic}) + 2) + \text{len}(\text{payload}), \qquad \eta_{\text{MQTT}} = \frac{\text{len}(\text{payload})}{B_{\text{MQTT}}} \times 100\%$$

and compares against an estimated HTTP header overhead of `+850` bytes (`http_equivalent_est = mqtt_frame_est + 850`). For a typical `113`-byte telemetry JSON on the `33`-byte topic `agrovision/nodes/ESP32_01/telemetry`, $B_{\text{MQTT}} \approx 150\;\text{bytes}$ vs. $\approx 1000\;\text{bytes}$ HTTP equivalent. *(Note: actual TCP/IP headers are excluded from both estimates in `network_inspector.py`.)*

### 12.3 End-to-End Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant ESP as ESP32_01 (main.cpp)
    participant MOSQ as Mosquitto (1883)
    participant MQTT as mqtt_service.py
    participant DB as SQLite (smart_agri.db)
    participant SSE as live_stream.py
    participant UI as Web Dashboard (app.js)

    ESP->>MOSQ: CONNECT (LWT: status="offline", QoS 1, retain)
    ESP->>MOSQ: PUBLISH status="online" (QoS 1, retain)
    ESP->>MOSQ: SUBSCRIBE cmd (QoS 1)

    loop Every 5000 ms
        ESP->>ESP: Read DHT11, BH1750, 10-sample trimmed Soil ADC
        ESP->>MOSQ: PUBLISH telemetry JSON (QoS 0)
        MOSQ->>MQTT: Deliver telemetry
        MQTT->>DB: INSERT sensor_data
        MQTT->>MQTT: Compute PPFD, dynamic_threshold, W_now
        alt soil < dynamic_threshold & W_now > 0 & no soak/lockout
            MQTT->>MOSQ: PUBLISH cmd {"action":"PUMP_ON","duration":15} (QoS 1)
            MOSQ->>ESP: Deliver PUMP_ON
            ESP->>ESP: LED HIGH (+Relay if enabled) & arm esp_timer(15s)
            MQTT->>DB: INSERT motor_logs(ON) + system_logs(success)
        end
        MQTT->>SSE: broadcast_live_state() via call_soon_threadsafe
        SSE-->>UI: SSE data: {"type":"state_update", ...}
    end
```

---

## 13. Experimental Setup (Verified Artifacts & Environments)

Workspace evidence shows three distinct test/operational contexts:
1. **Bench Sensor Analyzer Sheets (`Reports/`):**
   - `BH1750 Ambient Light Sensor Readings - Sheet1.pdf`: 27 recorded readings across pitch dark, indoor/hallway, overcast/bright indoors, indirect daylight, and direct sunlight.
   - `Capacitive Soil Moisture Sensor v2.0 Analyzer Readings - Sheet1.pdf`: 30 recorded readings capturing raw ADC average, voltage average (mV), sample noise (counts), and mapped moisture percentage (`16.80%` to `100.00%`).
2. **Virtual MQTT Simulation (`backend/simulate.py`):** Software-in-the-loop simulator publishing synthetic telemetry every `5 s` (`soil` drying by `0.15–0.5%` per `0.5 s` tick and rising by `2.5–4.0%` per tick while `is_pumping = True`).
3. **Physical ESP32 + Local Mosquitto + FastAPI Runs (`backend/smart_agri.db`, 2026-12-03):** Operational logs containing both `simulate.py` sessions and physical ESP32 sessions on Windows (`run_agrovision.bat`) with `ENABLE_RELAY = false` (LED-only visual actuation).

**Missing Setup Documentation:** Physical soil container geometry, soil type/bulk density during bench tests, ambient lab conditions, physical pump plumbing (if any), and oscilloscope/logic-analyzer latency probes are **NOT AVAILABLE** in the repository.

---

## 14. Testing and Validation

### 14.1 Validation Status Classification

| Subsystem / Feature | Status | Supporting Evidence in Workspace |
| :--- | :--- | :--- |
| BH1750 I2C illuminance acquisition & dynamic range | **Implemented and bench-tested** | `Reports/BH1750 Ambient Light Sensor Readings - Sheet1.pdf` (26 valid + 1 I2C error) |
| Capacitive soil moisture ADC readout & noise behavior | **Implemented and bench-tested** | `Reports/Capacitive Soil Moisture Sensor v2.0 Analyzer Readings - Sheet1.pdf` (30 readings) |
| MQTT telemetry ingestion, DB persistence & SSE push | **Implemented and tested (sim + bench)** | `backend/smart_agri.db` (745 rows across 5 segments) |
| Backend 15 s timeout, 8 s + 5% hysteresis, 60 s soak, 3-cycle lockout | **Implemented and tested (sim + bench)** | `backend/smart_agri.db` (`motor_logs` ids 1–21, `system_logs` ids 1–62) |
| MQTT LWT unexpected offline shutoff | **Implemented and observed firing** | `backend/smart_agri.db` (`system_logs`: 22 critical LWT events, closed cycles 13 & 19) |
| `esp_timer` silicon cutoff (`ERR_HW_TIMER_CUTOFF`) | **Implemented, not verified in DB logs** | `main.cpp:80–87, 321–327`; no `ERR_HW_TIMER_CUTOFF` evidence logged |
| Physical relay & submersible pump hydraulic actuation | **Implemented (disabled) / Not tested** | `ENABLE_RELAY = false` in `main.cpp:25` |
| End-to-end MQTT vs HTTP latency benchmark | **Partially instrumented, not recorded** | `network_inspector.py` computes frame latency in console; no saved logs |
| Real weather API & Rain Delay suppression in DB | **Not tested / Rain Delay never logged in DB** | `system_logs` in `backend/smart_agri.db` has 0 `warning` (Rain Delay) entries |
| Manual NPK entry & `predict_moisture_drop` | **Not tested in DB / Unused in control** | `nutrient_entries` has 0 rows in both DBs; `predicted_moisture` unused |
| Automated unit/integration tests | **Not implemented** | `Esp32_code_irrigation/test/README` is empty PlatformIO template; no `pytest` suite |

---

## 15. Performance Analysis

### 15.1 Measured Sensor Bench Metrics (from `Reports/*.pdf`)

**BH1750 Ambient Light Sensor (`Reports/BH1750 Ambient Light Sensor Readings - Sheet1.pdf`, 27 total samples):**
- Valid readings: `26`; Error readings: `1` (`Error 263 / i2cRead Failed`, error rate $3.70\%$).
- Measured range: `0.00 lx` (pitch dark) to `54,612.50 lx` (direct sunlight saturation ceiling, $65535 / 1.2$).
- Mean intensity: `13,106.92 lx`; Median intensity: `2,905.42 lx`.

**Capacitive Soil Moisture Sensor v2.0 (`Reports/Capacitive Soil Moisture Sensor v2.0 Analyzer Readings - Sheet1.pdf`, 30 samples):**
- Moisture range observed: `16.80%` (Raw ADC `2,906`, `2,492 mV`) to `100.00%` (Raw ADC `1,364`, `1,250 mV`; span `83.20%`).
- Sensitivity: `14.99 mV / 1%` moisture; `18.53 ADC counts / 1%` moisture.
- Total span: `1,247 mV` (`1,250`–`2,497 mV`), `1,542` ADC counts (`1,364`–`2,906`).
- Sample noise: Mean `222.6` counts (Min `22` counts at reading 30, Max `394` counts at reading 15). *(Note: exact definition of "Sample Noise" — e.g. max-min spread across raw samples prior to trimming — is not printed in the PDF.)*

### 15.2 Unmeasured Performance Metrics (Explicitly Marked)
- **End-to-end MQTT telemetry-to-actuation latency (ms):** **NOT AVAILABLE** (claims of `<50 ms` in code comments and commit messages are design targets, not recorded experimental measurements in the workspace).
- **SSE telemetry-to-DOM render latency (ms):** **NOT AVAILABLE**.
- **Water savings (%) vs. fixed-timer baseline:** **NOT AVAILABLE**.
- **Crop yield / biomass accuracy vs. `total_water_pumped_grams / 500`:** **NOT AVAILABLE**.
- **Power consumption (mA / W) and battery life:** **NOT AVAILABLE**.
- **Wi-Fi RSSI / packet loss rate:** **NOT AVAILABLE**.

---

## 16. Results and Observations (SQLite Database Forensic Analysis)

Direct read-only inspection of `backend/smart_agri.db` (`745` rows in `sensor_data`, `21` rows in `motor_logs`, `22` rows in `control_commands`, `62` rows in `system_logs`) and root `smart_agri.db` (`3` rows) yields the following verified operational observations:

### 16.1 Telemetry Sessions in `backend/smart_agri.db` (2026-12-03 UTC)

| Segment | `sensor_data.id` | Rows | UTC Time Window | Temp ($^\circ\text{C}$) | Humidity ($\%$) | Soil Moisture ($\%$) | Lux ($\text{lx}$) | Likely Source (Inferred from Data Signature) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | `1–21` | 21 | `10:08:00–10:09:39` | `28.7` | `56.0` | `0.0` | `0.0` | Physical ESP32 (constant integer readings; dry/unconnected soil probe) |
| **2** | `22–303` | 282 | `10:14:19–10:37:45` | `25.2–33.7` | `51.7–68.2` | `10.0–95.0` | `1205.7–4493.9` | `simulate.py` (245 fractional `lux` values; continuous drift) |
| **3** | `304–327` | 24 | `10:41:58–10:43:54` | `26.0–29.6` | `62.5–66.1` | `28.6–94.3` | `1036.0–2088.8` | `simulate.py` (19 fractional `lux` values) |
| **4** | `328–525` | 198 | `10:47:36–11:04:58` | `27.8–28.9` | `54.0–59.0` | `0.0–24.0` | `0.0–3100.0` | Physical ESP32 (integer `lux` & `humidity`; `24.0%` brief contact/test) |
| **5** | `526–745` | 220 | `13:51:35–14:09:50` | `29.0–29.4` | `72.0–74.0` | `0.0–16.0` | `0.0–38.0` | Physical ESP32 (indoor low light `0–38 lx`, `0–16%` soil) |

### 16.2 Observed Control-Loop & Safety Behavior
1. **Hysteresis Shutoff Verified in Simulation:** In `motor_logs` rows `4–8` (corresponding to `simulate.py` runs), soil moisture rose rapidly (`e.g. 10.0% -> 78.5%`, `30.1% -> 95.0%`, `28.6% -> 94.3%`) and the backend terminated pumping cleanly at `10.09–10.32 s` (triggering the `run_duration >= 8s and soil > dynamic_threshold + 5.0` rule).
2. **15-Second Max Timeout & 3-Cycle Safety Lockout Verified:** When `soil_moisture` remained `0.0%` (segments 1, 4, 5), cycles ran `~15.02–15.88 s` (with `~60 s` soak gaps between consecutive starts, e.g. `14:00:10 -> 14:00:25` then `14:01:25 -> 14:01:40` then `14:02:40 -> 14:02:55`), followed cleanly by `Safety Lockout Active: 3 consecutive cycles completed without sufficient moisture rise` (`system_logs` ids `8, 15, 23, 39, 46, 54, 62`).
3. **MQTT LWT Safety Shutoff Verified:** `22` `critical` LWT events were logged; in `motor_logs` id `13` (`1.02 s`) and id `19` (`1.21 s`), an unexpected device disconnect immediately closed the active `MotorLog`.
4. **Dual-Engine Overlap Observed:** `system_logs` contains both `"Real-Time Automated Irrigation: ..."` (from `mqtt_service.py`) and `"Automated Irrigation Started: ..."` (from `control_loop.py`), confirming both control paths actively trigger cycles depending on timing. Also, `motor_logs` id `1` (`19.08 s`) and id `9` (`17.93 s`) exceeded `15 s` slightly due to timing/loop alignment before shutoff executed.

---

## 17. Technical Contributions

Based strictly on the verified codebase, the project demonstrates the following concrete engineering contributions:
1. **Decoupled Local-First Real-Time IoT Pipeline:** Migration from HTTP polling to self-hosted Eclipse Mosquitto MQTT + FastAPI SSE (`/api/stream/live`), eliminating external cloud-broker dependencies and browser polling delays.
2. **Continuous PPFD-Driven Dynamic Thresholding:** Coupling `BH1750` lux readings to $\text{PPFD}$ and shifting irrigation setpoints continuously (`30.0%–52.0%`) rather than using a static soil moisture threshold.
3. **Composite Predictive Demand Formula ($W_{\text{now}}$):** Integrating forecast rain probability, lead-time certainty ($C_{\text{rain}}$ step function), and root-zone drought urgency ($M_{\text{stress}}$) into a single interpretable gating metric.
4. **Defense-in-Depth Actuator Safety Architecture:** Coordinating edge silicon `esp_timer` cutoffs, Wi-Fi-loss shutdown, MQTT LWT state reconciliation, backend `15 s` hard timeouts, `60 s` infiltration soak holds, and `3`-cycle dry-run lockouts, plus a 10-sample trimmed-mean ADC filter to reject ESP32 Wi-Fi RF bursts.

---

## 18. Limitations (Observed in Code and Data)

1. **Duplicate Unsynchronized Control Loops:** `mqtt_service.py` and `control_loop.py` both evaluate irrigation rules against SQLite without a lock/mutex, creating potential race conditions (`MotorLog` double-insert or split `ControlCommand` tracking) and inconsistent `ControlCommand` auditing.
2. **Simulated Weather & Unused Prognostic/Nutrient Modules:** `weather.py` returns synthetic random/sine-wave weather instead of live meteorological APIs; `predict_moisture_drop` (`control_loop.py:64`) and `NutrientEntry` NPK values (`control_loop.py:47–49`) have zero influence on actuation.
3. **Simplified ET Heuristic:** `prediction.py:6` uses a linear weighted sum rather than FAO-56 Penman-Monteith thermodynamics (missing vapor pressure deficit, net radiation balance, latitude/elevation psychrometrics).
4. **Disabled Physical Relay & Uncalibrated Hydraulics:** `ENABLE_RELAY = false` leaves `GPIO 26` unconfigured; biomass and water-dispensed counters assume an unverified `100 g/s` flow rate.
5. **Single-Device & Hardcoded Networking:** `DEVICE_ID = "ESP32_01"`, Wi-Fi SSID/password, and broker LAN IP (`10.37.82.62`) are hardcoded in firmware (`main.cpp:36–46`); `control_loop.py:43` queries `SensorData` globally without `device_id` filtering.
6. **Unencrypted Anonymous Local MQTT:** `mosquitto.conf` sets `allow_anonymous true` with plaintext TCP (`1883`), suitable only for isolated LAN prototyping.
7. **Unclosed HTML Modal Tag:** `frontend/index.html:203–221` omits `</div>` on `#water-modal`, nesting `#thresh-modal` inside `#water-modal` (which hides `#thresh-modal` whenever `#water-modal` is hidden).
8. **Stale Root Database & `IRAM_ATTR` Mismatch:** A stale `smart_agri.db` exists at repo root; `onPumpHardwareTimerTimeout` uses `IRAM_ATTR` alongside `ESP_TIMER_TASK` rather than `ESP_TIMER_ISR`.

---

## 19. Future Enhancements

1. **Unify Control Engine:** Remove duplicated actuation logic from `control_loop.py` (retaining it solely as a watchdog for stale motors/soak timers) so `mqtt_service.py` is the single authoritative state machine with transactional locking.
2. **Integrate Real Weather API:** Replace `weather.py` random/sine generators with Open-Meteo or OpenWeatherMap API calls (with offline fallback caching).
3. **Implement FAO-56 Penman-Monteith & Soil-Specific Calibration:** Use actual FAO-56 equations, integrate `predict_moisture_drop` into proactive pre-irrigation, and incorporate `NutrientEntry` EC/NPK constraints.
4. **Enable & Validate Physical Relay Hardware:** Set `ENABLE_RELAY = true`, verify opto-isolated relay + flyback diode + external pump PSU, and calibrate `total_water_pumped_grams` via gravimetric flow-rate testing.
5. **Fix `#water-modal` HTML Closure & Multi-Zone Scalability:** Close `#water-modal` properly in `frontend/index.html`, parameterize `device_id` across `sensors.py`/`control_loop.py`/`app.js`, and move Wi-Fi/MQTT credentials to NVS/WiFiManager or `secrets.h`.
6. **Security & Automated Testing:** Enable Mosquitto ACLs/TLS for non-demo deployments, and add `pytest` unit/integration tests for `prediction.py`, `mqtt_service.py`, and `live_stream.py`.

---

## 20. Technical Specifications Summary

| Parameter | Verified Value | Source |
| :--- | :--- | :--- |
| **Target MCU** | DOIT ESP32 DevKit V1 (`esp32doit-devkit-v1`) | `platformio.ini:3` |
| **Serial Baud / Upload Speed** | `115200 bps` monitor / `921600 bps` upload (`COM15`) | `platformio.ini:5–8` |
| **ADC Resolution & Soil Range** | 12-bit (`0–4095`), Air `3200`, Water `1400` | `main.cpp:30–31, 268` |
| **Soil Filter** | 10 samples @ `5 ms` spacing, trimmed mean (drop 2 min, 2 max) | `main.cpp:130–156` |
| **Telemetry Interval** | `5000 ms` (edge & `simulate.py`) | `main.cpp:54`, `simulate.py:100` |
| **MQTT Broker / Buffer** | Eclipse Mosquitto `1883/TCP`, `allow_anonymous true`, `512 B` client buffer | `mosquitto.conf:5–6`, `main.cpp:293` |
| **PPFD & Radiation Factors** | $\text{PPFD} = 0.0185 \times \text{Lux}$; $R_s = 0.0079 \times \text{Lux}$ | `models.py:18, 22` |
| **Dynamic Threshold Bounds** | `30.0%` – `52.0%` (`30 + PPFD/1000 * 22`) | `prediction.py:25–32` |
| **Pump Safety Limits** | Backend: `15 s` max, `>= 8 s` + `thresh + 5%` hysteresis, `60 s` soak, `3` runs/`15 min` lockout; Edge: `20 s` default, `30 s` hard clamp | `mqtt_service.py:21–22, 151`, `main.cpp:55, 99` |
| **Backend API Server** | FastAPI `0.110.0` + Uvicorn `0.29.0` on `0.0.0.0:8000` + SQLite | `requirements.txt`, `run_agrovision.bat:51` |

---

## 21. Complete File and Module Reference

| File Path | Role & Status |
| :--- | :--- |
| `Esp32_code_irrigation/src/main.cpp` | Active PlatformIO ESP32 MQTT + `esp_timer` firmware (381 lines) |
| `esp32_example.ino` | Active Arduino IDE mirror, identical to `main.cpp` (381 lines) |
| `Esp32_code_irrigation/platformio.ini` | PlatformIO build & library dependency manifest |
| `mosquitto.conf` | Self-hosted Eclipse Mosquitto broker config (`1883/TCP`) |
| `run_agrovision.bat` | Windows launcher starting Mosquitto, browser UI, and Uvicorn |
| `reset_database.bat` | Deletes `backend/smart_agri.db` for schema resets |
| `backend/app/main.py` | FastAPI entrypoint, lifecycle hooks, SSE `/api/stream/live` |
| `backend/app/database.py` | SQLAlchemy SQLite engine & `get_db` dependency |
| `backend/app/models.py` | ORM models (`SensorData`, `NutrientEntry`, `ControlCommand`, `MotorLog`, `SystemLog`) |
| `backend/app/schemas.py` | Pydantic request/response schemas |
| `backend/app/routers/sensors.py` | Telemetry, history, NPK, and system log REST endpoints |
| `backend/app/routers/control.py` | Command creation, schedule fetch, and runtime snapshot endpoints |
| `backend/app/routers/weather.py` | Simulated weather, diurnal hourly, ET, and $W_{\text{now}}$ endpoints |
| `backend/app/services/prediction.py` | ET heuristic, radiation/PPFD, dynamic threshold, moisture drop, $W_{\text{now}}$ |
| `backend/app/services/mqtt_service.py` | Paho-MQTT bridge, LWT handler, reactive actuation |
| `backend/app/services/control_loop.py` | 5 s `asyncio` control loop & startup stale motor cleanup |
| `backend/app/services/live_stream.py` | SSE subscriber registry, runtime/water/biomass snapshot builder |
| `backend/simulate.py` | Virtual ESP32 MQTT simulator with drying/wetting physics |
| `backend/network_inspector.py` | MQTT packet sniffer, hex dump, efficiency & HTTP comparison tool |
| `backend/requirements.txt` | Python backend package pins |
| `backend/smart_agri.db` | Active operational SQLite database (745 sensor rows, 21 motor logs) |
| `smart_agri.db` | Stale root-directory SQLite database (3 rows; legacy artifact) |
| `frontend/index.html` | Web observatory markup & math explainer modals |
| `frontend/css/style.css` | Warm "Agricultural Tradition" glassmorphic dark theme |
| `frontend/js/app.js` | SSE client, polling reconciliation, gauges, modals, alerts |
| `frontend/js/charts.js` | Chart.js environmental and soil moisture line charts |
| `Reports/Agrovision_Report.md` & `.pdf` | Older HTTP-era project report (generated by `generate_pdf.py`) |
| `generate_viva_pdf.py` & `Reports/Agrovision_Viva_Guide.pdf` | Older HTTP-era viva guide generator (1361 lines) |
| `Reports/BH1750 Ambient Light Sensor Readings - Sheet1.pdf` | 27-reading BH1750 bench test dataset |
| `Reports/Capacitive Soil Moisture Sensor v2.0 Analyzer Readings - Sheet1.pdf` | 30-reading capacitive soil moisture bench analyzer dataset |
| `backups/hardware_pre_fix/` | Pre-MQTT HTTP polling firmware backup |
| `Esp32_code/`, `build/` | Empty directories |

---

## 22. Unresolved Questions and Missing Evidence

1. **Physical Hardware Revision & Wiring Details:** Exact part numbers for the relay module, submersible DC pump, external power supply, flyback protection, and whether the capacitive moisture sensor is `v1.2` or `v2.0` (and whether powered from `3.3 V` or `5 V`).
2. **Physical Relay Testing Status:** Why `ENABLE_RELAY` remains `false` in `main.cpp:25` and whether any physical wet-soil closed-loop trial with an actual powered pump has been conducted.
3. **Soil Sensor Calibration Methodology:** How `SOIL_AIR_VALUE = 3200` and `SOIL_WATER_VALUE = 1400` relate to Red Soil gravimetric/volumetric water content, and how "Sample Noise" (`222.6` avg counts) was computed in the Analyzer PDF.
4. **Latency & Resource Measurements:** Actual measured round-trip MQTT command latency (`ms`), SSE UI latency (`ms`), ESP32 free heap / Wi-Fi RSSI, and electrical power consumption.
5. **Agronomic & Water-Saving Validation:** Experimental comparison (water volume saved, moisture stability, plant health) against a fixed-threshold or timer-based control group.
6. **Hardware Timer ISR Testing:** Whether `ERR_HW_TIMER_CUTOFF` (`esp_timer` timeout) has been experimentally triggered and verified on physical silicon.
