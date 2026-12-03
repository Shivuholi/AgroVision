from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
import asyncio
import json

from . import models
from .database import engine, SessionLocal
from .routers import sensors, control, weather
from .services.control_loop import run_control_loop
from .services.mqtt_service import start_mqtt_service, stop_mqtt_service
from .services.live_stream import (
    register_loop,
    subscribe,
    unsubscribe,
    build_runtime_snapshot,
)

# Create database tables
models.Base.metadata.create_all(bind=engine)

app = FastAPI(title="Smart Agriculture IoT Irrigation API")

# Configure CORS for frontend access
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(sensors.router)
app.include_router(control.router)
app.include_router(weather.router)


@app.on_event("startup")
async def startup_event():
    # Register main event loop so MQTT thread can push SSE updates instantly
    register_loop(asyncio.get_running_loop())
    # 1. Start the real-time MQTT bridge service (<50ms latency)
    start_mqtt_service()
    # 2. Start the periodic control loop background task
    asyncio.create_task(run_control_loop())


@app.on_event("shutdown")
def shutdown_event():
    stop_mqtt_service()


@app.get("/api/stream/live")
async def stream_live_updates(request: Request, device_id: str = "ESP32_01"):
    """Server-Sent Events (SSE) stream for sub-50ms browser motor & telemetry updates."""
    queue = subscribe()

    async def event_generator():
        try:
            # Push initial snapshot immediately upon connect
            db = SessionLocal()
            try:
                latest_sensor = db.query(models.SensorData).filter(
                    models.SensorData.device_id == device_id
                ).order_by(models.SensorData.timestamp.desc()).first()
                sensor_dict = None
                if latest_sensor:
                    sensor_dict = {
                        "id": latest_sensor.id,
                        "device_id": latest_sensor.device_id,
                        "timestamp": latest_sensor.timestamp.isoformat() if latest_sensor.timestamp else None,
                        "temperature": latest_sensor.temperature,
                        "humidity": latest_sensor.humidity,
                        "soil_moisture": latest_sensor.soil_moisture,
                        "lux": latest_sensor.lux,
                        "ppfd": latest_sensor.ppfd,
                        "solar_radiation": latest_sensor.solar_radiation,
                    }
                init_payload = json.dumps({
                    "type": "state_update",
                    "data": {
                        "device_id": device_id,
                        "sensor": sensor_dict,
                        "runtime": build_runtime_snapshot(device_id, db),
                        "logs": [],
                    }
                }, default=str)
                yield f"data: {init_payload}\n\n"
            finally:
                db.close()

            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/health")
def read_root():
    return {
        "status": "online",
        "message": "Welcome to the Smart Agriculture API (Real-Time MQTT & SSE Enabled)"
    }


FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
