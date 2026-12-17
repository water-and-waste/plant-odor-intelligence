"""All records here are invented. Never copy real log text into this repo."""
import json
from datetime import time

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import main
from app.services import analysis, odor_log as ol
from app.services.composite import score_frame

SECRET_NAME = "Zebulon"
SECRET_TEXT = "invented medical detail"


def write_log(path):
    residents = pd.DataFrame({
        "Unit": [1111, 1211, 1322, 1433, 1544],
        "Date of Complaint": pd.to_datetime(["2026-01-05", "2026-02-05", "2026-03-05", "2026-04-05", "2026-05-05"]),
        "Complaint": [
            f"Odor from outside the building. {SECRET_TEXT}",
            "Noticed it with windows and doors closed",
            "Staff closed an identified vent, which helped",
            "Concerns regarding the water and its smell",
            "Noticed the smell every morning",
        ],
        "Approximate Revenue lost due to odor": [100, 200, 300, 400, 500],
    })
    staff = pd.DataFrame({
        "Staff Name": [SECRET_NAME, None, "Other", "Other", "Other", None],
        "Date": ["2026-10-11", None, "2026-10-12", "2026-10-13", "Daily", None],
        "Time": ["8:00-8:20AM", "12:00-1:30PM", "5:49PM", "7:22pm", "5:00AM", "6:30AM"],
        "Complaint": ["Odor noted along Adjacent St", "Odor noted along Adjacent St",
                      "Entire vacant unit (9442) smelled", "Smell on the Rooftop",
                      "Smell around property", "Bad smell in the parking garage"],
    })
    vacant = pd.DataFrame({"Vacant Units- Odor Detected": [9331, 9442]})
    with pd.ExcelWriter(path) as xl:
        residents.to_excel(xl, sheet_name="ResidentComplaints", index=False)
        staff.to_excel(xl, sheet_name="October Staff Timestamps", index=False)
        vacant.to_excel(xl, sheet_name="Vacant Units - Odor", index=False)
    return path


@pytest.fixture
def log(tmp_path):
    return ol.load(write_log(tmp_path / "log.xlsx"))


@pytest.mark.parametrize("text,start,end", [
    ("5:49PM", time(17, 49), time(17, 49)),
    ("8:00-8:20AM", time(8, 0), time(8, 20)),
    ("12:00-1:30PM", time(12, 0), time(13, 30)),
    ("6:00-8:00PM", time(18, 0), time(20, 0)),
    ("7:22pm", time(19, 22), time(19, 22)),
    ("11:00-1:30PM", time(11, 0), time(13, 30)),
    ("12:19AM", time(0, 19), time(0, 19)),
])
def test_time_parsing(text, start, end):
    assert ol.parse_time_range(text) == (start, end)


def test_unparseable_time_is_none():
    assert ol.parse_time_range("evening") is None


def test_blank_date_continues_row_above_and_daily_has_no_date(log):
    timed = [s for s in log["staff"] if s["start_local"]]
    assert sorted(s["date"] for s in timed) == ["2026-10-11", "2026-10-11", "2026-10-12", "2026-10-13"]
    assert sum(s["recurring_daily"] for s in log["staff"]) == 2


def test_resident_classification(log):
    by_unit = {r["unit"]: r for r in log["residents"]}
    assert by_unit["1111"]["source_class"] == ol.CLASS_OUTDOOR
    assert by_unit["1211"]["source_class"] == ol.CLASS_BUILDING
    assert by_unit["1322"]["source_class"] == ol.CLASS_BUILDING
    assert by_unit["1433"]["source_class"] == ol.CLASS_BUILDING
    assert by_unit["1544"]["source_class"] == ol.CLASS_UNCLEAR
    assert by_unit["1544"]["time_hint"] == "morning"


def test_staff_classification(log):
    classes = {s["evidence"]: s["source_class"] for s in log["staff"]}
    assert classes["Adjacent street"] == ol.CLASS_OUTDOOR
    assert classes["Vacant unit"] == ol.CLASS_BUILDING
    assert classes["Rooftop, where plumbing vents discharge"] == ol.CLASS_SHARED
    assert classes["Garage or hallway"] == ol.CLASS_SHARED


def test_vacant_units_read_from_header_row_too(tmp_path):
    df = pd.DataFrame({"9331": [9442, "note"]})
    assert ol.parse_vacant(df) == ["9331", "9442"]


def test_stack_groups_by_last_two_digits():
    residents = [ol.ResidentComplaint("9328", "2026-01-01", ol.CLASS_UNCLEAR, "", None),
                 ol.ResidentComplaint("9428", "2026-01-02", ol.CLASS_UNCLEAR, "", None)]
    rows = ol.stack_summary(residents, ["9528", "8428", "9999"])
    assert rows[0]["stack"] == "9-28"
    assert rows[0]["units"] == ["9328", "9428", "9528"]
    assert rows[0]["reports"] == 2
    assert rows[0]["vacant_units"] == ["9528"]
    assert "8428" not in rows[0]["units"]   # a different building digit is a different stack


def test_missing_file_is_reported(tmp_path):
    assert ol.load(tmp_path / "absent.xlsx")["available"] is False


def test_api_never_returns_names_narrative_or_money(tmp_path, monkeypatch):
    path = write_log(tmp_path / "log.xlsx")
    monkeypatch.setattr(ol.c, "ODOR_LOG_PATH", path)
    body = TestClient(main.app).get("/api/log").text
    assert SECRET_NAME not in body
    assert SECRET_TEXT not in body
    assert "Revenue" not in body
    payload = json.loads(body)
    assert all(set(r) == {"unit", "date", "source_class", "evidence", "time_hint"} for r in payload["residents"])


def _weather(hours=24 * 70, start="2026-09-01"):
    idx = pd.date_range(start, periods=hours, freq="h", tz="UTC")
    rng = pd.Series(range(hours), index=idx)
    return pd.DataFrame({
        "wind_speed_mps": 1.0 + (rng % 7) * 0.5,
        "wind_direction_deg": (rng * 37 % 360).astype(float) + 1,
        "relative_humidity_pct": 40.0 + (rng * 13 % 50),
        "temperature_f": 70.0,
        "precip_in": 0.0,
        "rain_24h_in": 0.0,
    }, index=idx)


def _obs(date, hour):
    t = f"{date}T{hour:02d}:00:00-07:00"
    return {"date": date, "start_local": t, "end_local": t, "time_text": f"{hour}:00",
            "source_class": ol.CLASS_OUTDOOR, "evidence": "Adjacent street", "recurring_daily": False}


def test_wall_clock_conversion_keeps_local_hour():
    scored = analysis.to_wall_clock(score_frame(_weather()))
    assert scored.index[0].hour == 17  # 00:00 UTC on Sept 1 is 5 PM PDT on Aug 31


def test_evaluate_returns_groups_and_direction_scan():
    log = {"staff": [_obs(f"2026-10-{d:02d}", 14) for d in range(5, 13)], "residents": []}
    result = analysis.evaluate(log, _weather())
    group = result["groups"][ol.CLASS_OUTDOOR]
    assert group["observations"] == 8
    assert group["composite"]["days"] == 8
    assert 0 < group["composite"]["p_value"] <= 1
    assert {s["label"] for s in result["direction_scan"]["sectors"]} >= {"N", "S", "E", "W"}


def test_test_detects_a_planted_signal():
    wx = _weather()
    wx["wind_speed_mps"] = 6.0
    days = [f"2026-10-{d:02d}" for d in range(5, 13)]
    for d in days:
        local = pd.Timestamp(f"{d} 14:00").tz_localize("America/Los_Angeles").tz_convert("UTC")
        wx.loc[local, "wind_speed_mps"] = 0.5
    log = {"staff": [_obs(d, 14) for d in days], "residents": []}
    speed = analysis.evaluate(log, wx)["groups"][ol.CLASS_OUTDOOR]["wind_speed_pts"]
    assert speed["mean_percentile"] > 90
    assert speed["p_value"] < 0.01


def test_group_day_counts_collapse_multiple_notes_on_one_day():
    log = {"staff": [_obs("2026-10-05", h) for h in (8, 12, 18, 22)], "residents": []}
    assert analysis.evaluate(log, _weather())["groups"][ol.CLASS_OUTDOOR]["composite"]["days"] == 1
