"""
Weather composite: how favorable is the weather for plant odor reaching the building?

The score is a plain sum of named contributions, so the dashboard can always show
exactly why it reads what it reads:

    composite = wind direction + wind speed + humidity + rain (a reduction)

It describes weather only. It knows nothing about plant operations or the building's
plumbing, so odor from a building lateral can occur at any composite value.
"""
from __future__ import annotations

from math import asin, atan2, cos, degrees, radians, sin, sqrt

import numpy as np
import pandas as pd

from app import config as c

CONTRIBUTIONS = ["wind_direction_pts", "wind_speed_pts", "humidity_pts", "rain_pts"]


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = radians(lat1), radians(lat2)
    dl = radians(lon2 - lon1)
    y = sin(dl) * cos(p2)
    x = cos(p1) * sin(p2) - sin(p1) * cos(p2) * cos(dl)
    return (degrees(atan2(y, x)) + 360) % 360


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = radians(lat1), radians(lat2)
    a = sin((p2 - p1) / 2) ** 2 + cos(p1) * cos(p2) * sin(radians(lon2 - lon1) / 2) ** 2
    return 2 * 6_371_008.8 * asin(sqrt(a))


def plant_to_building_bearing() -> float:
    return bearing_deg(c.PLANT["lat"], c.PLANT["lon"], c.BUILDING["lat"], c.BUILDING["lon"])


def complex_bearings() -> list[float]:
    """Bearing from the plant to each end and the center of the complex."""
    return [bearing_deg(c.PLANT["lat"], c.PLANT["lon"], p["lat"], p["lon"]) for p in c.BUILDING_POINTS]


def plant_wind_range() -> tuple[int, int]:
    """Wind directions (from) that blow straight from the plant to some part of the complex."""
    froms = [(b + 180) % 360 for b in complex_bearings()]
    return round(min(froms)), round(max(froms))


def level(score: float | None) -> str | None:
    if score is None or pd.isna(score):
        return None
    return "High" if score >= c.BAND_HIGH else "Moderate" if score >= c.BAND_MODERATE else "Low"


def score_frame(wx: pd.DataFrame, source_bearing: float | None = None) -> pd.DataFrame:
    """Add contribution columns and the composite. Needs wind_speed_mps,
    wind_direction_deg (NaN when calm or variable), relative_humidity_pct and rain_24h_in."""
    bearings = complex_bearings() if source_bearing is None else [source_bearing]
    out = wx.copy()
    ws = out["wind_speed_mps"].astype(float)
    wd = out["wind_direction_deg"].astype(float)

    # Direction: 1 when wind blows straight from the plant to some part of the complex,
    # 0 at 90 degrees or more off all of it. Calm or variable air has no direction, which
    # earns no direction points.
    wind_toward = (wd + 180.0) % 360.0
    offs = [np.abs((wind_toward - b + 180.0) % 360.0 - 180.0) for b in bearings]
    aligned = np.max([np.clip(np.cos(np.radians(o)), 0, None) for o in offs], axis=0)
    aligned = np.where(wd.isna() & ws.notna(), 0.0, aligned)
    aligned = np.where(ws.isna(), np.nan, aligned)
    out["wind_direction_pts"] = c.POINTS_WIND_DIRECTION * aligned

    # Speed: lighter wind dilutes less. Full points at or below calm.
    speed = np.exp(-np.clip(ws - c.CALM_MPS, 0, None) / c.SPEED_DECAY_MPS)
    out["wind_speed_pts"] = c.POINTS_WIND_SPEED * speed

    # Humidity: damp, often stable air tends to hold odor and carries it more noticeably.
    span = c.HUMIDITY_HIGH_PCT - c.HUMIDITY_LOW_PCT
    hum = ((out["relative_humidity_pct"].astype(float) - c.HUMIDITY_LOW_PCT) / span).clip(0, 1)
    out["humidity_pts"] = c.POINTS_HUMIDITY * hum

    base = out[["wind_direction_pts", "wind_speed_pts", "humidity_pts"]].sum(axis=1, min_count=3)

    # Rain: recent rain is assumed to scrub and dilute. It can only reduce the score, and
    # never below zero, so the four contributions always sum to the composite.
    rain = (out["rain_24h_in"].astype(float).fillna(0.0) / c.RAIN_FULL_IN).clip(0, 1)
    penalty = (c.POINTS_RAIN_MAX_PENALTY * rain).clip(upper=base)
    out["rain_pts"] = -penalty
    out["composite"] = base - penalty
    return out
