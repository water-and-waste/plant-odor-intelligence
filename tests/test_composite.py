import numpy as np
import pandas as pd
import pytest

from app import config as c
from app.services.composite import CONTRIBUTIONS, level, score_frame

BEARING = 90.0  # plant due west of the building, so wind from 270 blows plant to building


def frame(**kw):
    base = {"wind_speed_mps": 2.0, "wind_direction_deg": 270.0, "relative_humidity_pct": 65.0, "rain_24h_in": 0.0}
    base.update(kw)
    idx = pd.date_range("2026-10-01", periods=1, freq="h", tz="UTC")
    return pd.DataFrame({k: [v] for k, v in base.items()}, index=idx)


def test_contributions_sum_to_composite():
    r = score_frame(frame(rain_24h_in=0.1), BEARING).iloc[0]
    assert r[CONTRIBUTIONS].sum() == pytest.approx(r["composite"])


def test_direct_wind_earns_full_direction_points():
    r = score_frame(frame(), BEARING).iloc[0]
    assert r["wind_direction_pts"] == pytest.approx(c.POINTS_WIND_DIRECTION)


def test_opposite_wind_earns_no_direction_points():
    r = score_frame(frame(wind_direction_deg=90.0), BEARING).iloc[0]
    assert r["wind_direction_pts"] == pytest.approx(0)


def test_calm_air_has_no_direction_points_but_full_speed_points():
    r = score_frame(frame(wind_speed_mps=0.0, wind_direction_deg=np.nan), BEARING).iloc[0]
    assert r["wind_direction_pts"] == 0
    assert r["wind_speed_pts"] == pytest.approx(c.POINTS_WIND_SPEED)


def test_stronger_wind_scores_lower():
    light = score_frame(frame(wind_speed_mps=1.5), BEARING).iloc[0]
    strong = score_frame(frame(wind_speed_mps=8.0), BEARING).iloc[0]
    assert strong["wind_speed_pts"] < light["wind_speed_pts"]


def test_humidity_is_bounded():
    assert score_frame(frame(relative_humidity_pct=20.0), BEARING).iloc[0]["humidity_pts"] == 0
    full = score_frame(frame(relative_humidity_pct=99.0), BEARING).iloc[0]["humidity_pts"]
    assert full == pytest.approx(c.POINTS_HUMIDITY)


def test_rain_only_reduces_and_composite_stays_non_negative():
    dry = score_frame(frame(), BEARING).iloc[0]
    wet = score_frame(frame(rain_24h_in=1.0), BEARING).iloc[0]
    assert wet["composite"] == pytest.approx(dry["composite"] - c.POINTS_RAIN_MAX_PENALTY)
    tiny = score_frame(frame(wind_speed_mps=40.0, wind_direction_deg=90.0, relative_humidity_pct=10.0,
                             rain_24h_in=5.0), BEARING).iloc[0]
    assert tiny["composite"] >= 0


def test_missing_wind_gives_no_score():
    r = score_frame(frame(wind_speed_mps=np.nan), BEARING).iloc[0]
    assert pd.isna(r["composite"])
    assert level(r["composite"]) is None


def test_levels_follow_bands():
    assert level(c.BAND_MODERATE - 0.1) == "Low"
    assert level(c.BAND_MODERATE) == "Moderate"
    assert level(c.BAND_HIGH) == "High"


def test_wind_toward_any_part_of_the_complex_earns_full_points():
    from app.services.composite import complex_bearings
    for b in complex_bearings():
        wind_from = (b + 180) % 360
        r = score_frame(frame(wind_direction_deg=wind_from)).iloc[0]
        assert r["wind_direction_pts"] == pytest.approx(c.POINTS_WIND_DIRECTION)


def test_wind_away_from_the_complex_earns_no_direction_points():
    r = score_frame(frame(wind_direction_deg=60.0)).iloc[0]    # from the northeast, away from the plant
    assert r["wind_direction_pts"] == 0
