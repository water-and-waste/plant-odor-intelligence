"""Site settings and the assumptions behind the weather composite, all in one place."""
from __future__ import annotations

import math
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

TZ = "America/Los_Angeles"

# Site location. The public copy ships placeholder coordinates in the open ocean, so the
# real site is not disclosed. Set SITE_LAT and SITE_LON in .env to the plant's odor source.
SITE_LAT = float(os.getenv("SITE_LAT", "33.5000"))
SITE_LON = float(os.getenv("SITE_LON", "-121.0000"))
M_PER_DEG_LAT = 111_320.0


def offset_point(east_m: float, north_m: float) -> dict:
    """A point east_m and north_m from the site origin (the plant's odor source)."""
    lat = SITE_LAT + north_m / M_PER_DEG_LAT
    lon = SITE_LON + east_m / (M_PER_DEG_LAT * math.cos(math.radians(SITE_LAT)))
    return {"lat": round(lat, 6), "lon": round(lon, 6)}


# The building's position relative to the plant, read from an aerial image and good to roughly
# 10-20 m. The complex is long, so wind is scored against its whole length.
BUILDING = {"name": "Local multiple-residential building", **offset_point(225, -25)}
BUILDING_POINTS = [
    {"name": "Northwest end", **offset_point(110, 95)},
    {"name": "Center", **offset_point(225, -25)},
    {"name": "Southeast end", **offset_point(325, -140)},
]
# The plant's odor source: the force main and gravity sewer manholes on its northwest side.
# Plant staff identify these as the main source. The position is an aerial-image estimate.
PLANT = {"name": "California plant NW manholes", "lat": SITE_LAT, "lon": SITE_LON}

# Hand-marked building plan. Kept private because it shows unit locations.
SITE_MAP_PATH = Path(os.getenv("SITE_MAP_PATH", "data/private/site_map.png"))

# The local weather station, an ASOS station a few miles from the site. Set its NWS id (for
# example KXXX) in .env. The Iowa Environmental Mesonet id is usually the same without the K.
_STATION_ID = os.getenv("WEATHER_STATION_ID", "")
WEATHER_STATION = {
    "id": _STATION_ID,
    "iem_id": os.getenv("WEATHER_STATION_IEM_ID", _STATION_ID[1:] if _STATION_ID.startswith("K") else _STATION_ID),
    "name": os.getenv("WEATHER_STATION_NAME", "Local weather station"),
}

# Outside the repo on purpose: the log holds staff names, medical and legal details.
ODOR_LOG_PATH = Path(os.getenv(
    "ODOR_LOG_PATH",
    "data/private/odor_log.xlsx",
))

# Staff notes that name the street between the plant and the building count as outdoor odor.
# Set ADJACENT_STREET_PATTERN to a lowercase regex for that street's name.
ADJACENT_STREET_PATTERN = os.getenv("ADJACENT_STREET_PATTERN", r"adjacent st")

CACHE_DIR = Path(os.getenv("WEATHER_CACHE_DIR", "data/cache"))

# ---- Weather composite assumptions ------------------------------------------
# These points are engineering judgment, not fitted values. The log has too few
# timed observations to fit them. See docs/METHOD.md.
POINTS_WIND_DIRECTION = 40.0
POINTS_WIND_SPEED = 35.0
POINTS_HUMIDITY = 25.0
POINTS_RAIN_MAX_PENALTY = 20.0

CALM_MPS = 1.0            # below this, wind direction says little
SPEED_DECAY_MPS = 3.0     # speed score falls to about 37% at 3 m/s above calm
HUMIDITY_LOW_PCT = 40.0   # no humidity points at or below this
HUMIDITY_HIGH_PCT = 90.0  # full humidity points at or above this
RAIN_FULL_IN = 0.25       # 24-hour rain that earns the full reduction

BAND_MODERATE = 40.0
BAND_HIGH = 65.0
