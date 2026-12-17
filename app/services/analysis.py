"""
Tests the weather composite against the staff timestamps.

Staff logged when they noticed odor, so timestamps follow work schedules as well as odor.
Two choices keep that from faking a signal:

* Percentile: each observed hour is ranked only against the same clock hour on other
  days within CONTROL_DAYS.
* Null test: each observation day is slid to a random other date, keeping its clock
  hours. Observations from one day move together, so a single smelly day that was logged
  five times counts as one day, not five independent results.

With this few days, a non-significant result does not show that weather is unrelated.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app import config as c
from app.services.composite import CONTRIBUTIONS, level, plant_to_building_bearing, plant_wind_range, score_frame
from app.services.odor_log import CLASS_OUTDOOR

CONTROL_DAYS = 30
N_RESAMPLES = 20_000
MEASURES = ["composite", *CONTRIBUTIONS]
ALIGNED_DEG = 45.0
MIN_CONTROLS = 10
SHIFTS = [s for s in range(-CONTROL_DAYS, CONTROL_DAYS + 1) if s != 0]
SCAN_SECTORS = [(0, "N"), (45, "NE"), (90, "E"), (135, "SE"), (180, "S"), (225, "SW"), (270, "W"), (315, "NW")]


def to_wall_clock(scored: pd.DataFrame) -> pd.DataFrame:
    """Index by local clock time. The repeated hour at the end of daylight time keeps its first reading."""
    out = scored.copy()
    out.index = out.index.tz_convert(c.TZ).tz_localize(None)
    return out[~out.index.duplicated()]


def _hours(obs: dict) -> pd.DatetimeIndex:
    # Nearest hour slot: a 5:49 PM note pairs with the station's 5:53 PM report (the 6 PM slot).
    start = pd.Timestamp(obs["start_local"]).tz_localize(None).round("h")
    end = pd.Timestamp(obs["end_local"]).tz_localize(None).round("h")
    return pd.date_range(start, end, freq="h")


def _rank(value: float, controls: np.ndarray) -> float:
    """Mid-rank percentile, so ties (common for a zero contribution) count as half."""
    return float(((controls < value).mean() + 0.5 * (controls == value).mean()) * 100)


class _Ranker:
    """Percentile lookups for one measure, remembering each hour's control set."""

    def __init__(self, values: pd.Series):
        self.values = values
        self.cache: dict[pd.Timestamp, np.ndarray] = {}

    def controls(self, t: pd.Timestamp) -> np.ndarray:
        if t not in self.cache:
            span = pd.Timedelta(days=CONTROL_DAYS)
            v = self.values
            near = v[(v.index >= t - span) & (v.index <= t + span) & (v.index.hour == t.hour)]
            self.cache[t] = near.dropna().to_numpy()
        return self.cache[t]

    def day_percentile(self, hours, shift_days: int = 0) -> float | None:
        ranks = []
        for t in hours:
            controls = self.controls(t)
            v = self.values.get(t + pd.Timedelta(days=shift_days))
            if len(controls) >= MIN_CONTROLS and v is not None and pd.notna(v):
                ranks.append(_rank(float(v), controls))
        return float(np.mean(ranks)) if ranks else None


def _day_tables(day_hours: dict, values: pd.Series) -> tuple[list[float], np.ndarray]:
    """Observed percentile per day, and a days-by-shifts table of shifted percentiles."""
    ranker = _Ranker(values)
    observed, rows = [], []
    for hours in day_hours.values():
        real = ranker.day_percentile(hours)
        if real is None:
            continue
        observed.append(real)
        rows.append([ranker.day_percentile(hours, s) for s in SHIFTS])
    table = np.array(rows, dtype=float) if rows else np.empty((0, len(SHIFTS)))
    return observed, table


def _null_means(tables: list[np.ndarray], rng) -> list[np.ndarray]:
    """Mean percentile under random day shifts. Every table uses the same shifts, so a
    direction scan compares directions on identical shifted days."""
    first = tables[0]
    picks = np.empty((first.shape[0], N_RESAMPLES), dtype=int)
    usable = ~np.isnan(np.stack(tables)).any(axis=0)
    for i in range(first.shape[0]):
        picks[i] = rng.choice(np.flatnonzero(usable[i]), N_RESAMPLES)
    rows = np.arange(first.shape[0])[:, None]
    return [t[rows, picks].mean(axis=0) for t in tables]


def _exceedance(null: np.ndarray, observed: float) -> float:
    return round(float(((null >= observed).sum() + 1) / (N_RESAMPLES + 1)), 3)


def day_shift_test(day_hours: dict, values: pd.Series, seed: int = 7) -> dict:
    """Mean day percentile and how often randomly shifted days do at least as well."""
    observed, table = _day_tables(day_hours, values)
    if not observed:
        return {"days": 0, "mean_percentile": None, "p_value": None}
    null = _null_means([table], np.random.default_rng(seed))[0]
    mean = float(np.mean(observed))
    return {"days": len(observed), "mean_percentile": round(mean, 1), "p_value": _exceedance(null, mean)}


def direction_scan(day_hours: dict, wx: pd.DataFrame, seed: int = 11) -> dict:
    """Which wind direction do these observations favor, setting the plant's bearing aside?

    Scanning several directions and reporting the best overstates the result, so the
    adjusted p-value compares the best direction with the best direction under each
    random shift: would any direction stand out this much by chance?"""
    sectors, tables = [], []
    for wind_from, label in SCAN_SECTORS:
        values = to_wall_clock(score_frame(wx, (wind_from + 180) % 360))["wind_direction_pts"]
        observed, table = _day_tables(day_hours, values)
        if not observed:
            return {"days": 0, "sectors": [], "best": None, "adjusted_p_value": None}
        sectors.append({"wind_from_deg": wind_from, "label": label,
                        "mean_percentile": round(float(np.mean(observed)), 1)})
        tables.append(table)
    nulls = _null_means(tables, np.random.default_rng(seed))
    best = max(sectors, key=lambda x: x["mean_percentile"])
    return {"days": tables[0].shape[0], "sectors": sectors, "best": best,
            "adjusted_p_value": _exceedance(np.max(nulls, axis=0), best["mean_percentile"])}


def monthly_summary(scored: pd.DataFrame, residents: list[dict]) -> list[dict]:
    """Weather by month next to resident reports by filing month. Partial months are skipped."""
    counts: dict[str, int] = {}
    for r in residents:
        counts[r["date"][:7]] = counts.get(r["date"][:7], 0) + 1
    rows = []
    for period, g in scored.groupby(scored.index.to_period("M")):
        if g["composite"].notna().sum() < 24 * 20:
            continue
        rows.append({
            "month": str(period),
            "mean_composite": round(float(g["composite"].mean()), 1),
            "share_high_pct": round(float((g["composite"] >= c.BAND_HIGH).mean()) * 100, 1),
            "mean_wind_mps": round(float(g["wind_speed_mps"].mean()), 2),
            "mean_humidity_pct": round(float(g["relative_humidity_pct"].mean())),
            "rain_in": round(float(g["precip_in"].sum()), 2),
            "resident_reports": counts.get(str(period), 0),
        })
    return rows


def evaluate(log: dict, wx: pd.DataFrame) -> dict:
    scored = to_wall_clock(score_frame(wx))
    timed = [o for o in log.get("staff", []) if o["start_local"]]
    groups: dict = {}
    for cls in sorted({o["source_class"] for o in timed}):
        members = [o for o in timed if o["source_class"] == cls]
        day_hours: dict[str, list] = {}
        for o in members:
            day_hours.setdefault(o["date"], []).extend(_hours(o))
        groups[cls] = {"observations": len(members),
                       **{m: day_shift_test(day_hours, scored[m]) for m in MEASURES}}

    rows = []
    for o in timed:
        present = scored.reindex(_hours(o)).dropna(subset=["composite"])
        if present.empty:
            continue
        # Direction averages on the circle, so 350 and 10 degrees give 0 rather than 180.
        wd = present["wind_direction_deg"].dropna()
        wind_from = None
        if len(wd):
            r = np.radians(wd)
            wind_from = round(float(np.degrees(np.arctan2(np.sin(r).mean(), np.cos(r).mean())) % 360))
        rows.append({
            "date": o["date"], "time_text": o["time_text"], "source_class": o["source_class"],
            "evidence": o["evidence"],
            "composite": round(float(present["composite"].mean()), 1),
            **{m: round(float(present[m].mean()), 1) for m in CONTRIBUTIONS},
            "wind_from_deg": wind_from,
            "wind_mps": round(float(present["wind_speed_mps"].mean()), 1),
            "humidity_pct": round(float(present["relative_humidity_pct"].mean())),
            "rain_24h_in": round(float(present["rain_24h_in"].mean()), 2),
        })

    street_days: dict[str, list] = {}
    for o in timed:
        if o["source_class"] == CLASS_OUTDOOR:
            street_days.setdefault(o["date"], []).extend(_hours(o))

    window = scored.iloc[0:0]
    if timed:
        dates = sorted({o["date"] for o in timed})
        window = scored[(scored.index >= pd.Timestamp(dates[0]))
                        & (scored.index < pd.Timestamp(dates[-1]) + pd.Timedelta(days=1))]
    aligned = window["wind_direction_pts"] >= c.POINTS_WIND_DIRECTION * np.cos(np.radians(ALIGNED_DEG))
    return {
        "groups": groups,
        "observations": rows,
        "direction_scan": direction_scan(street_days, wx),
        "plant_wind_from_deg": round((plant_to_building_bearing() + 180) % 360),
        "plant_wind_range_deg": list(plant_wind_range()),
        "monthly": monthly_summary(scored, log.get("residents", [])),
        "level_counts": {lv: sum(1 for r in rows if level(r["composite"]) == lv)
                         for lv in ("Low", "Moderate", "High")},
        "share_hours_wind_from_plant": round(float(aligned.mean()) * 100, 1) if len(window) else None,
        "hours_with_recent_rain": int((window["rain_24h_in"] > 0.001).sum()) if len(window) else 0,
        "window_hours": int(len(window)),
        "control_days": CONTROL_DAYS,
        "excluded_recurring_daily": sum(1 for s in log.get("staff", []) if s["recurring_daily"]),
    }
