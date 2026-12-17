"""
Local weather station data, normalized to one row per UTC hour.

History comes from the Iowa Environmental Mesonet ASOS archive and recent hours from
the National Weather Service. Both are public and need no credentials.
"""
from __future__ import annotations

import io
import ssl
import time
from datetime import datetime, timedelta, timezone

import httpx
import truststore
import numpy as np
import pandas as pd

from app import config as c

IEM_URL = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
NWS_URL = f"https://api.weather.gov/stations/{c.WEATHER_STATION['id']}/observations"
HEADERS = {"User-Agent": "plant-odor-intelligence (internal prototype)"}
KNOT_TO_MPS = 0.514444
HISTORY_DAYS = 450
HISTORY_CACHE_SECONDS = 3600
LIVE_CACHE_SECONDS = 600
COLUMNS = ["wind_speed_mps", "wind_direction_deg", "relative_humidity_pct", "temperature_f", "precip_in"]

# Uses the operating system certificate store, so corporate TLS inspection verifies correctly.
TLS_CONTEXT = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)

_live_cache: dict = {"at": 0.0, "frame": None}


def parse_iem_csv(text: str) -> pd.DataFrame:
    """IEM CSV to an hourly frame. IEM reports calm and variable wind as direction 0;
    a true north wind is 360, so 0 becomes unknown."""
    d = pd.read_csv(io.StringIO(text))
    if d.empty:
        return _empty()
    out = pd.DataFrame({
        "t": pd.to_datetime(d["valid"], utc=True),
        "wind_speed_mps": pd.to_numeric(d["sknt"], errors="coerce") * KNOT_TO_MPS,
        "wind_direction_deg": pd.to_numeric(d["drct"], errors="coerce").replace(0, np.nan),
        "relative_humidity_pct": pd.to_numeric(d["relh"], errors="coerce"),
        "temperature_f": pd.to_numeric(d["tmpf"], errors="coerce"),
        "precip_in": pd.to_numeric(d["p01i"], errors="coerce"),
    })
    return _hourly(out)


def parse_nws_json(payload: dict) -> pd.DataFrame:
    rows = []
    for f in payload.get("features", []):
        p = f.get("properties") or {}
        kmh = (p.get("windSpeed") or {}).get("value")
        temp_c = (p.get("temperature") or {}).get("value")
        rain_m = (p.get("precipitationLastHour") or {}).get("value")
        rows.append({
            "t": pd.to_datetime(p.get("timestamp"), utc=True),
            "wind_speed_mps": None if kmh is None else kmh / 3.6,
            "wind_direction_deg": (p.get("windDirection") or {}).get("value"),
            "relative_humidity_pct": (p.get("relativeHumidity") or {}).get("value"),
            "temperature_f": None if temp_c is None else temp_c * 9 / 5 + 32,
            "precip_in": None if rain_m is None else rain_m * 39.3701,
        })
    if not rows:
        return _empty()
    out = pd.DataFrame(rows)
    for col in COLUMNS:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out["wind_direction_deg"] = out["wind_direction_deg"].replace(0, np.nan)
    return _hourly(out)


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=COLUMNS, index=pd.DatetimeIndex([], tz="UTC", name="t"), dtype=float)


def _hourly(rows: pd.DataFrame) -> pd.DataFrame:
    """Latest report in each clock hour. Reports at :53 count toward the following hour,
    matching how the station's routine observation describes the top of that hour."""
    rows = rows.dropna(subset=["t"]).sort_values("t")
    rows["hour"] = (rows["t"] + pd.Timedelta("7min")).dt.floor("h")
    hourly = rows.groupby("hour")[COLUMNS].last()
    hourly.index.name = "t"
    return hourly


def add_rain_24h(wx: pd.DataFrame) -> pd.DataFrame:
    if wx.empty:
        return wx.assign(rain_24h_in=pd.Series(dtype=float))
    wx = wx.sort_index()
    grid = pd.date_range(wx.index.min(), wx.index.max(), freq="h", tz="UTC", name="t")
    wx = wx.reindex(grid)
    # Missing precipitation counts as no rain over the window: the site's dry-season default.
    wx["rain_24h_in"] = wx["precip_in"].fillna(0.0).rolling(24, min_periods=1).sum()
    return wx


def _require_station() -> None:
    if not c.WEATHER_STATION["id"]:
        raise RuntimeError("Set WEATHER_STATION_ID in .env to the local weather station's NWS id")


def fetch_iem_history(start: datetime, end: datetime) -> pd.DataFrame:
    _require_station()
    params = [("station", c.WEATHER_STATION["iem_id"])]
    params += [("data", v) for v in ["tmpf", "relh", "drct", "sknt", "p01i"]]
    params += [
        ("year1", start.year), ("month1", start.month), ("day1", start.day),
        ("year2", end.year), ("month2", end.month), ("day2", end.day),
        ("tz", "Etc/UTC"), ("format", "onlycomma"), ("latlon", "no"),
        ("missing", "empty"), ("trace", "0.0001"), ("report_type", "3"),
    ]
    r = httpx.get(IEM_URL, params=params, headers=HEADERS, timeout=120, follow_redirects=True, verify=TLS_CONTEXT)
    r.raise_for_status()
    return parse_iem_csv(r.text)


def _read_cache(path) -> pd.DataFrame:
    wx = pd.read_csv(path, index_col="t")
    wx.index = pd.to_datetime(wx.index, utc=True)
    return wx


def history(days: int = HISTORY_DAYS) -> pd.DataFrame:
    """Cached archive covering the odor log, one row per hour, without rain totals."""
    c.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = c.CACHE_DIR / f"station_hourly_{days}d.csv"
    if path.exists() and time.time() - path.stat().st_mtime < HISTORY_CACHE_SECONDS:
        return _read_cache(path)
    end = datetime.now(timezone.utc) + timedelta(days=1)
    try:
        wx = fetch_iem_history(end - timedelta(days=days), end)
    except httpx.HTTPError:
        if path.exists():    # a stale archive is fine for looking back at the log
            return _read_cache(path)
        raise
    wx.to_csv(path)
    return wx


def _latest_nws() -> pd.DataFrame:
    if _live_cache["frame"] is not None and time.time() - _live_cache["at"] < LIVE_CACHE_SECONDS:
        return _live_cache["frame"]
    _require_station()
    r = httpx.get(NWS_URL, params={"limit": 24}, headers=HEADERS, timeout=30, follow_redirects=True, verify=TLS_CONTEXT)
    r.raise_for_status()
    wx = parse_nws_json(r.json())
    _live_cache.update(at=time.time(), frame=wx)
    return wx


def combined() -> pd.DataFrame:
    """Archive plus any newer NWS hours, with a 24-hour rain total. If the NWS is down the
    archive alone still works; the dashboard shows how old the newest reading is."""
    hist = history()
    try:
        latest = _latest_nws()
    except (httpx.HTTPError, ValueError):
        latest = _empty()
    newer = latest[latest.index > hist.index.max()] if len(hist) else latest
    return add_rain_24h(pd.concat([hist, newer]) if len(newer) else hist)
