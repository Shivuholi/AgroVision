from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import Optional
import httpx
import random
import time
from datetime import datetime, timedelta
import math

from ..database import get_db
from .. import models
from ..services.prediction import (
    calculate_evapotranspiration,
    predict_moisture_drop,
    calculate_dynamic_threshold,
    calculate_predictive_water_need
)

router = APIRouter(
    prefix="/api/weather",
    tags=["weather"],
)

WEATHER_CACHE_TTL_SECONDS = 300  # Cache real Open-Meteo responses for 5 minutes

_location_state = {
    "latitude": None,
    "longitude": None,
    "location_name": "Detecting location...",
    "source": "auto-ip",
    "initialized": False,
}

_cached_weather = {
    "timestamp": 0.0,
    "lat": None,
    "lon": None,
    "forecast": None,
    "hourly": None,
}


class LocationUpdate(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    city: Optional[str] = None


def _decode_wmo_code(code: int, is_day: bool = True) -> str:
    """Convert Open-Meteo WMO weather interpretation code to human label."""
    if code == 0:
        return "Sunny" if is_day else "Clear Night"
    if code in (1, 2):
        return "Partly Cloudy" if is_day else "Partly Cloudy Night"
    if code == 3:
        return "Cloudy" if is_day else "Cloudy Night"
    if code in (45, 48):
        return "Foggy"
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82):
        return "Rain Showers" if code >= 80 else ("Rainy" if is_day else "Rainy Night")
    if code in (71, 73, 75, 77, 85, 86):
        return "Snow"
    if code in (95, 96, 99):
        return "Thunderstorm"
    return "Partly Cloudy"


def _reverse_geocode(lat: float, lon: float) -> str:
    """Resolve coordinates into a readable village/city + state label via Nominatim."""
    try:
        r = httpx.get(
            "https://nominatim.openstreetmap.org/reverse",
            params={"format": "json", "lat": lat, "lon": lon},
            headers={"User-Agent": "AgroVision-SmartAgri/1.0"},
            timeout=4.0,
        )
        if r.status_code == 200:
            addr = r.json().get("address", {})
            place = (
                addr.get("village")
                or addr.get("town")
                or addr.get("suburb")
                or addr.get("city")
                or addr.get("county")
                or addr.get("state_district")
            )
            state = addr.get("state") or addr.get("country")
            if place and state and place != state:
                return f"{place}, {state}"
            return place or state or f"{lat:.2f}, {lon:.2f}"
    except Exception:
        pass
    return f"{lat:.2f}°, {lon:.2f}°"


def _forward_geocode(city: str) -> Optional[tuple]:
    """Resolve a city/village name (e.g. 'Kakati, Karnataka') to (lat, lon, display_name)."""
    try:
        r = httpx.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": city, "format": "json", "limit": 1, "addressdetails": 1},
            headers={"User-Agent": "AgroVision-SmartAgri/1.0"},
            timeout=5.0,
        )
        if r.status_code == 200 and r.json():
            hit = r.json()[0]
            lat = float(hit["lat"])
            lon = float(hit["lon"])
            addr = hit.get("address", {})
            place = (
                addr.get("village")
                or addr.get("town")
                or addr.get("city")
                or hit.get("name")
            )
            state = addr.get("state") or addr.get("country")
            label = f"{place}, {state}" if (place and state and place != state) else (place or city)
            return lat, lon, label
    except Exception:
        pass
    return None


def _ensure_location() -> None:
    """Auto-detect approximate location from public IP if GPS hasn't been sent yet."""
    if _location_state["initialized"] and _location_state["latitude"] is not None:
        return

    try:
        r = httpx.get(
            "http://ip-api.com/json/?fields=status,city,regionName,country,lat,lon",
            timeout=4.0,
        )
        if r.status_code == 200:
            d = r.json()
            if d.get("status") == "success":
                _location_state["latitude"] = float(d["lat"])
                _location_state["longitude"] = float(d["lon"])
                city = d.get("city") or ""
                region = d.get("regionName") or d.get("country") or ""
                _location_state["location_name"] = f"{city}, {region}".strip(", ") or "Local Area"
                _location_state["source"] = "auto-ip"
                _location_state["initialized"] = True
                return
    except Exception:
        pass

    # Fallback if offline during startup
    _location_state["latitude"] = 15.8497
    _location_state["longitude"] = 74.4977
    _location_state["location_name"] = "Belagavi Region (Offline Default)"
    _location_state["source"] = "default"
    _location_state["initialized"] = True


def _fetch_live_open_meteo(lat: float, lon: float) -> Optional[tuple]:
    """Fetch real-time current weather & 24h hourly rain probability from Open-Meteo."""
    try:
        resp = httpx.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code,shortwave_radiation,is_day",
                "hourly": "temperature_2m,relative_humidity_2m,precipitation_probability,weather_code,is_day",
                "wind_speed_unit": "ms",
                "forecast_days": 2,
                "timezone": "auto",
            },
            timeout=6.0,
        )
        if resp.status_code != 200:
            return None

        payload = resp.json()
        cur = payload.get("current", {})
        hourly = payload.get("hourly", {})

        times = hourly.get("time", [])
        temps = hourly.get("temperature_2m", [])
        hums = hourly.get("relative_humidity_2m", [])
        probs = hourly.get("precipitation_probability", [])
        codes = hourly.get("weather_code", [])
        is_days = hourly.get("is_day", [])

        # Find starting index matching current local time returned by Open-Meteo
        cur_time_str = cur.get("time", "")[:13]  # YYYY-MM-DDTHH
        start_idx = 0
        for idx, t in enumerate(times):
            if t.startswith(cur_time_str):
                start_idx = idx
                break

        hourly_list = []
        next_24_probs = []
        for offset in range(24):
            idx = start_idx + offset
            if idx >= len(times):
                break
            dt = datetime.fromisoformat(times[idx])
            prob_val = int(probs[idx]) if idx < len(probs) and probs[idx] is not None else 0
            next_24_probs.append((offset, prob_val))
            is_day_h = bool(is_days[idx]) if idx < len(is_days) else (6 <= dt.hour <= 18)
            wmo = int(codes[idx]) if idx < len(codes) and codes[idx] is not None else 1

            hourly_list.append({
                "timestamp": dt.isoformat(),
                "time_formatted": dt.strftime("%I:%M %p"),
                "temperature_c": round(float(temps[idx]), 1),
                "humidity_percent": round(float(hums[idx]), 1),
                "condition": _decode_wmo_code(wmo, is_day_h),
                "rain_probability": prob_val,
                "is_day": is_day_h,
            })

        # Compute real P_rain and hours_until_rain from upcoming 24h forecast
        rain_event = next(((off, p) for off, p in next_24_probs if p >= 30), None)
        if rain_event is not None:
            offset_hr, rain_pct = rain_event
            p_rain = round(rain_pct / 100.0, 2)
            hours_to_rain = float(max(0.5, offset_hr))
        elif next_24_probs:
            # No significant rain (>=30%): take the current/near-term max probability
            near_probs = next_24_probs[:12]
            peak_off, peak_pct = max(near_probs, key=lambda x: x[1])
            p_rain = round(peak_pct / 100.0, 2)
            hours_to_rain = float(max(1.0, peak_off)) if peak_pct > 0 else 48.0
        else:
            p_rain = 0.0
            hours_to_rain = 48.0

        cur_is_day = bool(cur.get("is_day", 1))
        cur_wmo = int(cur.get("weather_code", 1))
        cur_cond = _decode_wmo_code(cur_wmo, cur_is_day)

        forecast_dict = {
            "temperature_c": round(float(cur.get("temperature_2m", 26.0)), 1),
            "humidity_percent": round(float(cur.get("relative_humidity_2m", 60.0)), 1),
            "wind_speed_ms": round(float(cur.get("wind_speed_10m", 2.0)), 1),
            "solar_radiation_wm2": round(float(cur.get("shortwave_radiation", 0.0)), 1),
            "condition": cur_cond,
            "rain_probability": p_rain,
            "hours_until_rain": hours_to_rain,
            "location_name": _location_state["location_name"],
            "latitude": round(lat, 4),
            "longitude": round(lon, 4),
            "location_source": _location_state["source"],
            "weather_source": "open-meteo-live",
        }

        return forecast_dict, hourly_list
    except Exception as e:
        print(f"[WEATHER WARN] Live Open-Meteo fetch failed: {e}")
        return None


def _build_offline_fallback() -> tuple:
    """Graceful fallback only when internet is completely unavailable."""
    is_rainy = random.random() > 0.75
    p_rain = round(random.uniform(0.65, 0.85), 2) if is_rainy else round(random.uniform(0.0, 0.15), 2)
    hours_to_rain = round(random.uniform(2.0, 5.5), 1) if is_rainy else 24.0
    forecast_dict = {
        "temperature_c": 26.0,
        "humidity_percent": 62.0,
        "wind_speed_ms": 2.2,
        "solar_radiation_wm2": 320.0,
        "condition": "Rainy" if is_rainy else "Partly Cloudy",
        "rain_probability": p_rain,
        "hours_until_rain": hours_to_rain,
        "location_name": _location_state["location_name"],
        "latitude": _location_state["latitude"],
        "longitude": _location_state["longitude"],
        "location_source": _location_state["source"],
        "weather_source": "offline-fallback",
    }

    now = datetime.now()
    hourly_list = []
    for i in range(24):
        target_time = now + timedelta(hours=i)
        hour = target_time.hour
        temp = 25.0 + 7.0 * math.sin((hour - 8) / 24 * 2 * math.pi)
        is_day = 6 <= hour <= 18
        rain_prob = int(p_rain * 100)
        hourly_list.append({
            "timestamp": target_time.isoformat(),
            "time_formatted": target_time.strftime("%I:%M %p"),
            "temperature_c": round(temp, 1),
            "humidity_percent": round(max(35.0, 95.0 - temp * 1.4), 1),
            "condition": "Partly Cloudy" if is_day else "Clear Night",
            "rain_probability": rain_prob,
            "is_day": is_day,
        })
    return forecast_dict, hourly_list


def _get_or_refresh_weather(force: bool = False):
    _ensure_location()
    lat = _location_state["latitude"]
    lon = _location_state["longitude"]
    now = time.time()

    cache_valid = (
        not force
        and _cached_weather["forecast"] is not None
        and _cached_weather["lat"] == round(lat, 3)
        and _cached_weather["lon"] == round(lon, 3)
        and (now - _cached_weather["timestamp"] < WEATHER_CACHE_TTL_SECONDS)
    )
    if cache_valid:
        return _cached_weather["forecast"], _cached_weather["hourly"]

    live = _fetch_live_open_meteo(lat, lon)
    if live is not None:
        forecast_dict, hourly_list = live
    else:
        forecast_dict, hourly_list = _build_offline_fallback()

    _cached_weather["timestamp"] = now
    _cached_weather["lat"] = round(lat, 3)
    _cached_weather["lon"] = round(lon, 3)
    _cached_weather["forecast"] = forecast_dict
    _cached_weather["hourly"] = hourly_list
    return forecast_dict, hourly_list


@router.get("/location")
def get_current_location():
    _ensure_location()
    return {
        "status": "success",
        "data": {
            "latitude": _location_state["latitude"],
            "longitude": _location_state["longitude"],
            "location_name": _location_state["location_name"],
            "source": _location_state["source"],
        },
    }


@router.post("/location")
def set_current_location(loc: LocationUpdate, db: Session = Depends(get_db)):
    """Update real-time coordinates from Browser GPS or manual city search."""
    if loc.city and loc.city.strip():
        resolved = _forward_geocode(loc.city.strip())
        if not resolved:
            raise HTTPException(status_code=404, detail=f"Could not find location: {loc.city}")
        lat, lon, label = resolved
        _location_state["latitude"] = lat
        _location_state["longitude"] = lon
        _location_state["location_name"] = label
        _location_state["source"] = "manual-search"
        _location_state["initialized"] = True
    elif loc.latitude is not None and loc.longitude is not None:
        _location_state["latitude"] = float(loc.latitude)
        _location_state["longitude"] = float(loc.longitude)
        _location_state["location_name"] = _reverse_geocode(loc.latitude, loc.longitude)
        _location_state["source"] = "browser-gps"
        _location_state["initialized"] = True
    else:
        raise HTTPException(status_code=400, detail="Provide either latitude/longitude or city name.")

    forecast_dict, hourly_list = _get_or_refresh_weather(force=True)
    print(f"[WEATHER LOCATION] Updated to {_location_state['location_name']} ({_location_state['latitude']:.4f}, {_location_state['longitude']:.4f}) [{_location_state['source']}] -> Rain Prob: {int(forecast_dict['rain_probability']*100)}%")

    # Push live state update over SSE immediately if subscribers exist
    try:
        from ..services.live_stream import broadcast_live_state
        broadcast_live_state("ESP32_01", db)
    except Exception:
        pass

    return {
        "status": "success",
        "location": {
            "latitude": _location_state["latitude"],
            "longitude": _location_state["longitude"],
            "location_name": _location_state["location_name"],
            "source": _location_state["source"],
        },
        "weather": forecast_dict,
        "hourly": hourly_list,
    }


@router.get("/forecast")
def get_weather_forecast():
    forecast_dict, _ = _get_or_refresh_weather()
    return {
        "status": "success",
        "data": forecast_dict,
    }


@router.get("/hourly")
def get_hourly_forecast():
    forecast_dict, hourly_list = _get_or_refresh_weather()
    return {
        "status": "success",
        "location": {
            "location_name": forecast_dict["location_name"],
            "latitude": forecast_dict["latitude"],
            "longitude": forecast_dict["longitude"],
            "location_source": forecast_dict["location_source"],
            "weather_source": forecast_dict["weather_source"],
        },
        "data": hourly_list,
    }


@router.get("/et_intelligence")
def get_et_intelligence():
    weather = get_weather_forecast()["data"]
    et_data = calculate_evapotranspiration(
        temp_c=weather["temperature_c"],
        humidity=weather["humidity_percent"],
        wind_speed=weather["wind_speed_ms"],
        solar_rad=weather["solar_radiation_wm2"],
        kc=1.2,
    )

    return {
        "weather": weather,
        "et_breakdown": et_data,
    }


@router.get("/water_recommendation")
def get_water_recommendation(device_id: str = "ESP32_01", db: Session = Depends(get_db)):
    weather = get_weather_forecast()["data"]

    latest_data = db.query(models.SensorData).filter(
        models.SensorData.device_id == device_id
    ).order_by(models.SensorData.timestamp.desc()).first()

    soil_moisture = latest_data.soil_moisture if latest_data else 32.0
    ppfd = latest_data.ppfd if latest_data else 15.0
    dynamic_threshold = calculate_dynamic_threshold(ppfd)

    p_rain = weather.get("rain_probability", 0.0)
    hours_to_rain = weather.get("hours_until_rain", 48.0)

    water_calc = calculate_predictive_water_need(
        w_need=100.0,
        p_rain=p_rain,
        hours_until_rain=hours_to_rain,
        soil_moisture=soil_moisture,
        target_threshold=dynamic_threshold,
    )

    return {
        "status": "success",
        "data": water_calc,
        "weather": weather,
    }
