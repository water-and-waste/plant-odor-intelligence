"""Plant Odor Intelligence API. Internal use: run bound to localhost, there is no login."""
from __future__ import annotations

import threading
import time

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import config as c
from app.services import analysis, odor_log, survey, weather
from app.services.composite import CONTRIBUTIONS, distance_m, level, plant_to_building_bearing, plant_wind_range, score_frame
from app.services.plume import build_odor_plume

app = FastAPI(title="Plant Odor Intelligence", version="0.1.0")

STALE_HOURS = 3
VALIDATION_CACHE_SECONDS = 6 * 3600
_validation = {"at": 0.0, "result": None}
_validation_lock = threading.Lock()


def _num(v, digits=1):
    return None if v is None or pd.isna(v) else round(float(v), digits) + 0.0  # no -0.0


def _scored() -> pd.DataFrame:
    try:
        return score_frame(weather.combined())
    except Exception as exc:
        raise HTTPException(502, f"Local weather station unavailable: {type(exc).__name__}")


def _row(t: pd.Timestamp, r: pd.Series) -> dict:
    return {
        "time_utc": t.isoformat(),
        "composite": _num(r["composite"]),
        "level": level(r["composite"]),
        **{k: _num(r[k]) for k in CONTRIBUTIONS},
        "wind_speed_mps": _num(r["wind_speed_mps"]),
        "wind_direction_deg": _num(r["wind_direction_deg"], 0),
        "relative_humidity_pct": _num(r["relative_humidity_pct"], 0),
        "rain_24h_in": _num(r["rain_24h_in"], 2),
        "temperature_f": _num(r["temperature_f"], 0),
    }


def _latest(scored: pd.DataFrame) -> tuple[pd.Timestamp, pd.Series]:
    valid = scored.dropna(subset=["composite"])
    if valid.empty:
        raise HTTPException(503, "No complete local weather station observation is available yet")
    return valid.index[-1], valid.iloc[-1]


@app.get("/api/health")
def health():
    return {"ok": True, "service": "plant-odor-intelligence"}


@app.get("/api/now")
def now():
    t, r = _latest(_scored())
    age_h = (pd.Timestamp.now(tz="UTC") - t).total_seconds() / 3600
    return {
        **_row(t, r),
        "stale": age_h > STALE_HOURS,
        "age_hours": round(age_h, 1),
        "plant_wind_from_deg": round((plant_to_building_bearing() + 180) % 360),
        "plant_wind_range_deg": list(plant_wind_range()),
        "maximum_points": {
            "wind_direction_pts": c.POINTS_WIND_DIRECTION, "wind_speed_pts": c.POINTS_WIND_SPEED,
            "humidity_pts": c.POINTS_HUMIDITY, "rain_pts": c.POINTS_RAIN_MAX_PENALTY,
        },
        "bands": {"moderate": c.BAND_MODERATE, "high": c.BAND_HIGH},
        "station": c.WEATHER_STATION["name"],
    }


@app.get("/api/history")
def history(hours: int = 72):
    recent = _scored().tail(max(6, min(hours, 24 * 14)))
    return [_row(t, r) for t, r in recent.iterrows()]


@app.get("/api/map")
def map_layers():
    t, r = _latest(_scored())
    wind_from = None if pd.isna(r["wind_direction_deg"]) else float(r["wind_direction_deg"])
    wind = None if pd.isna(r["wind_speed_mps"]) else float(r["wind_speed_mps"])
    footprint = build_odor_plume(wind_from, wind, level(r["composite"]), float(r["composite"]),
                                 when=t.to_pydatetime())
    return {
        "footprint": footprint,
        "building": c.BUILDING,
        "building_points": c.BUILDING_POINTS,
        "plant": c.PLANT,
        "distance_m": round(distance_m(c.PLANT["lat"], c.PLANT["lon"], c.BUILDING["lat"], c.BUILDING["lon"])),
    }


@app.get("/api/log")
def log():
    return odor_log.load()


def _compute_validation() -> dict:
    data = odor_log.load()
    if not data.get("available"):
        return {"available": False, "reason": data.get("reason")}
    return {"available": True, **analysis.evaluate(data, weather.combined())}


@app.get("/api/validation")
def validation():
    with _validation_lock:
        if _validation["result"] is None or time.time() - _validation["at"] > VALIDATION_CACHE_SECONDS:
            try:
                _validation.update(result=_compute_validation(), at=time.time())
            except Exception as exc:
                raise HTTPException(502, f"Validation could not run: {type(exc).__name__}")
        return _validation["result"]


@app.get("/api/site-map")
def site_map():
    """The hand-marked plan, from the private folder. It is never committed."""
    if not c.SITE_MAP_PATH.exists():
        raise HTTPException(404, "Site map not added")
    return FileResponse(c.SITE_MAP_PATH, headers={"Cache-Control": "no-store"})


@app.get("/api/survey")
def survey_reference():
    return survey.load()


app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/")
def index():
    return FileResponse("app/static/index.html")
