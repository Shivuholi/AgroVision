import asyncio
import json
from datetime import datetime, timezone
from typing import Optional, Set
from sqlalchemy.orm import Session

from .. import models
from .prediction import calculate_dynamic_threshold, calculate_predictive_water_need
from ..routers.weather import get_weather_forecast

COOLDOWN_SOAK_SECONDS = 60

_main_loop: Optional[asyncio.AbstractEventLoop] = None
_subscribers: Set[asyncio.Queue] = set()


def register_loop(loop: asyncio.AbstractEventLoop) -> None:
    """Register FastAPI's main asyncio event loop for thread-safe broadcasts."""
    global _main_loop
    _main_loop = loop


def subscribe() -> asyncio.Queue:
    """Register a new SSE client queue."""
    q: asyncio.Queue = asyncio.Queue(maxsize=50)
    _subscribers.add(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    """Remove an SSE client queue on disconnect."""
    _subscribers.discard(q)


def _enqueue_nowait(message: str) -> None:
    for q in list(_subscribers):
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(message)
        except asyncio.QueueFull:
            pass


def broadcast_event(event_type: str, data: dict) -> None:
    """Thread-safe broadcast to all connected SSE browser clients (<10ms)."""
    if not _subscribers or _main_loop is None:
        return
    payload = json.dumps({"type": event_type, "data": data}, default=str)
    try:
        running_loop = asyncio.get_running_loop()
    except RuntimeError:
        running_loop = None

    if running_loop is _main_loop:
        _enqueue_nowait(payload)
    else:
        _main_loop.call_soon_threadsafe(_enqueue_nowait, payload)


def build_runtime_snapshot(device_id: str, db: Session) -> dict:
    """Compute current motor runtime, biological metrics, dynamic threshold, and soak state."""
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    logs_today = db.query(models.MotorLog).filter(
        models.MotorLog.device_id == device_id,
        models.MotorLog.start_time >= today_start
    ).all()

    total_seconds_today = 0.0
    current_runtime_seconds = 0.0
    is_on = False

    for log in logs_today:
        start = log.start_time.replace(tzinfo=timezone.utc) if log.start_time.tzinfo is None else log.start_time
        if log.status == "ON":
            if log.end_time:
                end = log.end_time.replace(tzinfo=timezone.utc) if log.end_time.tzinfo is None else log.end_time
                total_seconds_today += (end - start).total_seconds()
            else:
                is_on = True
                now = datetime.now(timezone.utc)
                current_runtime_seconds = (now - start).total_seconds()
                total_seconds_today += current_runtime_seconds

    total_water_pumped_grams = total_seconds_today * 100
    estimated_biomass_grams = total_water_pumped_grams / 500

    latest_data = db.query(models.SensorData).filter(
        models.SensorData.device_id == device_id
    ).order_by(models.SensorData.timestamp.desc()).first()

    dynamic_threshold = 30.0
    soil_moisture = 32.0
    if latest_data:
        dynamic_threshold = calculate_dynamic_threshold(latest_data.ppfd)
        soil_moisture = latest_data.soil_moisture

    weather = get_weather_forecast()["data"]
    p_rain = weather.get("rain_probability", 0.70 if "Rain" in weather.get("condition", "") else 0.15)
    hours_to_rain = weather.get("hours_until_rain", 4.0 if "Rain" in weather.get("condition", "") else 20.0)

    water_calc = calculate_predictive_water_need(
        w_need=100.0,
        p_rain=p_rain,
        hours_until_rain=hours_to_rain,
        soil_moisture=soil_moisture,
        target_threshold=dynamic_threshold
    )

    # Safety: Auto-cleanup stale running logs if motor has been running > 25 seconds
    if is_on and current_runtime_seconds > 25:
        open_motor = db.query(models.MotorLog).filter(
            models.MotorLog.device_id == device_id,
            models.MotorLog.status == "ON",
            models.MotorLog.end_time == None
        ).first()
        if open_motor:
            open_motor.end_time = datetime.now(timezone.utc)
            db.commit()
            is_on = False
            current_runtime_seconds = 0.0

    cooldown_remaining_seconds = 0
    last_finished_motor = db.query(models.MotorLog).filter(
        models.MotorLog.device_id == device_id,
        models.MotorLog.status == "ON",
        models.MotorLog.end_time != None
    ).order_by(models.MotorLog.end_time.desc()).first()

    if last_finished_motor and last_finished_motor.end_time and not is_on:
        end_time_utc = last_finished_motor.end_time.replace(tzinfo=timezone.utc) if last_finished_motor.end_time.tzinfo is None else last_finished_motor.end_time
        time_since_off = (datetime.now(timezone.utc) - end_time_utc).total_seconds()
        if time_since_off < COOLDOWN_SOAK_SECONDS:
            cooldown_remaining_seconds = int(COOLDOWN_SOAK_SECONDS - time_since_off)

    if is_on:
        state_status = "RUNNING"
    elif cooldown_remaining_seconds > 0:
        state_status = f"SOAK HOLD ({cooldown_remaining_seconds}s)"
    else:
        state_status = "STANDBY"

    return {
        "is_on": is_on,
        "current_runtime_seconds": int(current_runtime_seconds),
        "total_runtime_today_seconds": int(total_seconds_today),
        "total_water_pumped_grams": int(total_water_pumped_grams),
        "estimated_biomass_grams": int(estimated_biomass_grams),
        "dynamic_threshold": float(dynamic_threshold),
        "water_need": water_calc,
        "cooldown_remaining_seconds": cooldown_remaining_seconds,
        "state_status": state_status
    }


def broadcast_live_state(device_id: str, db: Session) -> None:
    """Build combined sensor + actuator + recent logs payload and push to all browsers."""
    if not _subscribers:
        return

    latest_sensor = db.query(models.SensorData).filter(
        models.SensorData.device_id == device_id
    ).order_by(models.SensorData.timestamp.desc()).first()

    sensor_dict = None
    if latest_sensor:
        sensor_dict = {
            "id": latest_sensor.id,
            "device_id": latest_sensor.device_id,
            "timestamp": latest_sensor.timestamp.isoformat() if latest_sensor.timestamp else datetime.now(timezone.utc).isoformat(),
            "temperature": latest_sensor.temperature,
            "humidity": latest_sensor.humidity,
            "soil_moisture": latest_sensor.soil_moisture,
            "lux": latest_sensor.lux,
            "ppfd": latest_sensor.ppfd,
            "solar_radiation": latest_sensor.solar_radiation,
        }

    recent_logs = db.query(models.SystemLog).order_by(models.SystemLog.timestamp.desc()).limit(5).all()
    logs_list = [
        {
            "id": l.id,
            "timestamp": l.timestamp.isoformat() if l.timestamp else None,
            "device_id": l.device_id,
            "level": l.level,
            "message": l.message,
        }
        for l in recent_logs
    ]

    runtime_dict = build_runtime_snapshot(device_id, db)

    broadcast_event("state_update", {
        "device_id": device_id,
        "sensor": sensor_dict,
        "runtime": runtime_dict,
        "logs": logs_list,
    })
