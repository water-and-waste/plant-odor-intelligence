import numpy as np
import pandas as pd
import pytest

from app.services import survey, weather as w
from app.services.plume import build_odor_plume

IEM = """station,valid,tmpf,relh,drct,sknt,p01i
XXX,2026-10-01 00:53,70.0,50.0,180.0,10.0,0.00
XXX,2026-10-01 01:53,70.0,50.0,0.0,0.0,0.10
XXX,2026-10-01 02:53,70.0,50.0,360.0,5.0,0.0001
"""


def test_iem_parsing_units_and_hour_alignment():
    d = w.parse_iem_csv(IEM)
    assert d.index[0] == pd.Timestamp("2026-10-01 01:00", tz="UTC")   # :53 report fills the next hour
    assert d.iloc[0]["wind_speed_mps"] == pytest.approx(10 * w.KNOT_TO_MPS)


def test_iem_direction_zero_means_unknown_but_360_is_north():
    d = w.parse_iem_csv(IEM)
    assert np.isnan(d.iloc[1]["wind_direction_deg"])
    assert d.iloc[2]["wind_direction_deg"] == 360


def test_rain_24h_rolls_and_gaps_are_filled():
    idx = pd.to_datetime(["2026-10-01 00:00", "2026-10-01 05:00", "2026-10-02 06:00"], utc=True)
    d = pd.DataFrame({c: 1.0 for c in w.COLUMNS}, index=idx)
    d["precip_in"] = [0.1, 0.2, 0.3]
    out = w.add_rain_24h(d)
    assert len(out) == 31
    assert out.loc["2026-10-01 05:00+00:00", "rain_24h_in"] == pytest.approx(0.3)
    assert out.iloc[-1]["rain_24h_in"] == pytest.approx(0.3)


def test_nws_parsing_converts_units():
    payload = {"features": [{"properties": {
        "timestamp": "2026-11-04T23:25:00+00:00",
        "windSpeed": {"value": 36.0}, "windDirection": {"value": 160},
        "relativeHumidity": {"value": 40.0}, "temperature": {"value": 20.0},
        "precipitationLastHour": {"value": 0.0254},
    }}]}
    r = w.parse_nws_json(payload).iloc[0]
    assert r["wind_speed_mps"] == pytest.approx(10.0)
    assert r["temperature_f"] == pytest.approx(68.0)
    assert r["precip_in"] == pytest.approx(1.0, abs=1e-3)


def test_nws_missing_values_stay_missing():
    payload = {"features": [{"properties": {"timestamp": "2026-11-04T23:25:00+00:00",
                                            "windSpeed": {"value": None}, "precipitationLastHour": None}}]}
    assert np.isnan(w.parse_nws_json(payload).iloc[0]["wind_speed_mps"])


def test_plume_points_downwind():
    out = build_odor_plume(180.0, 3.0, "High", 80.0)      # south wind blows odor north
    ring = out["features"][0]["geometry"]["coordinates"][0]
    assert max(lat for _, lat in ring) - out["properties"]["source"]["lat"] > 0.001
    assert out["properties"]["mode"] == "downwind plume"


def test_plume_pools_when_calm():
    assert build_odor_plume(None, 0.0, "Low", 40.0)["properties"]["mode"] == "calm pooling"


def test_survey_finds_labels_in_either_column():
    rows = [[None] * 8 for _ in range(6)]
    rows[0][1], rows[0][2] = "Sample Date", "2026-09-01"
    rows[1][1:8] = ["Site", "6AM", "8AM", "11AM", "2:30PM", "6PM", "8PM"]
    rows[2][1:8] = ["P0", 0.1, 0.1, 0.1, 0.1, 0.1, 0.1]
    rows[3][1:8] = ["P3", 0.3, 0.3, 0.3, 0.3, 0.3, 0.3]
    rows[4][1:8] = ["C4", 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]
    rows[5][1:8] = ["All Average", 9, 9, 9, 9, 9, 9]
    r = survey.parse_sheet(pd.DataFrame(rows))
    assert r["date"] == "2026-09-01"
    assert r["perimeter_avg_ppm"][0] == pytest.approx(0.2)
    assert r["critical_avg_ppm"][0] == pytest.approx(1.0)
