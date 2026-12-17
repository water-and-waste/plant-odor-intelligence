"""
Two summaries of the building odor log. Writes data/private/log_summaries.json.

Run from the repo root: .venv\\Scripts\\python -m analysis.log_summaries

October staff notes (by time stamp): weather at the logged hour and how it was shifting in
the three hours before, ranked against the same clock hour on other days.

Resident complaints (by day): each calendar day is described by summary statistics and by
shifts between parts of the day, and complaint days are ranked against days within 30 days
on either side. Filing dates are not odor dates, so lags are tested as well.

So many metrics are tested that some will look significant by luck. Each p-value therefore
has an adjusted version: how often the strongest metric in the whole table is at least this
extreme when the dates are shifted at random.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from analysis.driver_breakdown import AMBIENT, area_scores, load_plant, percentile_series
from app import config as c
from app.services import analysis as a
from app.services import composite as cp
from app.services import odor_log as ol
from app.services import weather as w

OUTPUT = Path("data/private/log_summaries.json")
N_RESAMPLES = 20_000
MAX_SHIFT = 180
MIN_SHIFT = 7

PERIODS = {"Night": (0, 6), "Morning": (6, 12), "Afternoon": (12, 18), "Evening": (18, 24)}
STATS = ["Mean", "Max", "Min", "Range", "IQR", "SD"]
SHIFTS = ["Night to morning", "Morning to afternoon", "Afternoon to evening", "Evening to night", "Largest swing"]
ELEMENTS = {"Wind speed": "wind_speed_mps", "Wind direction points": "wind_direction_pts",
            "Humidity": "relative_humidity_pct", "Composite": "composite"}


# ---------------------------------------------------------------- daily description
def _period_means(s: pd.Series) -> pd.DataFrame:
    """Mean per part of each calendar day, in local clock time."""
    out = {}
    for name, (start, end) in PERIODS.items():
        part = s[(s.index.hour >= start) & (s.index.hour < end)]
        out[name] = part.groupby(part.index.normalize()).mean()
    return pd.DataFrame(out)


def daily_metrics(s: pd.Series) -> pd.DataFrame:
    """Summary statistics and part-of-day shifts for one hourly series. Each day needs at
    least 18 hours of data, since a partial day would understate its range."""
    g = s.groupby(s.index.normalize())
    enough = g.count() >= 18
    q = g.quantile([0.25, 0.75]).unstack()
    out = pd.DataFrame({
        "Mean": g.mean(), "Max": g.max(), "Min": g.min(), "Range": g.max() - g.min(),
        "IQR": q[0.75] - q[0.25], "SD": g.std(),
    }).where(enough)
    p = _period_means(s)
    next_night = p["Night"].shift(-1, freq="D").reindex(p.index)
    out["Night to morning"] = p["Morning"] - p["Night"]
    out["Morning to afternoon"] = p["Afternoon"] - p["Morning"]
    out["Afternoon to evening"] = p["Evening"] - p["Afternoon"]
    out["Evening to night"] = next_night - p["Evening"]
    out["Largest swing"] = p.max(axis=1) - p.min(axis=1)
    return out


def direction_metrics(wall: pd.DataFrame) -> pd.DataFrame:
    """Direction needs circular statistics, so it gets its own day description."""
    wd = wall["wind_direction_deg"]
    rad = np.radians(wd)
    day = wall.index.normalize()
    resultant = np.hypot(np.sin(rad).groupby(day).mean(), np.cos(rad).groupby(day).mean())
    moving = wall["wind_speed_mps"].notna()
    return pd.DataFrame({
        "Direction variability": np.degrees(np.sqrt(-2 * np.log(resultant.clip(1e-6, 1)))),
        "Calm or variable hours": (wd.isna() & moving).groupby(day).sum().astype(float),
        "Hours wind from plant": (wall["wind_direction_pts"] >= c.POINTS_WIND_DIRECTION * np.cos(np.radians(45))).groupby(day).sum().astype(float),
    })


def rain_metrics(wall: pd.DataFrame) -> pd.DataFrame:
    rain = wall["precip_in"].fillna(0.0)
    g = rain.groupby(wall.index.normalize())
    total = g.sum()
    return pd.DataFrame({
        "Rain total": total, "Wettest hour": g.max(), "Wet hours": (rain > 0.001).groupby(wall.index.normalize()).sum().astype(float),
        "Rain in prior 3 days": total.shift(1).rolling(3, min_periods=1).sum(),
    })


# ---------------------------------------------------------------- daily test
def table_test(metrics: pd.DataFrame, days: list[pd.Timestamp], seed: int = 5) -> pd.DataFrame:
    """Percentile on complaint days, with raw and table-wide adjusted two-sided p-values.
    All days shift together, because the complaints cluster in time and so does weather."""
    pct = metrics.apply(percentile_series)
    index = pct.index
    positions = np.array([index.get_loc(d) for d in days if d in index])
    shifts = np.array([s for s in range(-MAX_SHIFT, MAX_SHIFT + 1)
                       if abs(s) > MIN_SHIFT and positions.min() + s >= 0 and positions.max() + s < len(index)])
    values = pct.to_numpy()
    observed = np.nanmean(values[positions], axis=0)
    null = np.array([np.nanmean(values[positions + s], axis=0) for s in shifts])
    distance = np.abs(null - 50)
    strongest = np.nanmax(distance, axis=1)
    raw = (np.sum(distance >= np.abs(observed - 50), axis=0) + 1) / (len(shifts) + 1)
    adjusted = np.array([(np.sum(strongest >= abs(o - 50)) + 1) / (len(shifts) + 1) for o in observed])
    other = ~index.isin(days)
    return pd.DataFrame({
        "percentile": np.round(observed, 1), "p": np.round(raw, 3), "adjusted_p": np.round(adjusted, 3),
        "complaint_day_median": metrics.reindex(days).median().round(2).to_numpy(),
        "other_day_median": metrics.loc[other].median().round(2).to_numpy(),
    }, index=metrics.columns)


# ---------------------------------------------------------------- October time stamps
def hourly_shifts(wall: pd.DataFrame) -> dict[str, pd.Series]:
    def change(col, hours=3):
        return wall[col] - wall[col].shift(hours)

    def spread(col, hours=3):
        r = wall[col].rolling(hours + 1, min_periods=hours)
        return r.max() - r.min()

    return {
        "Wind speed, 3-hour change": change("wind_speed_mps"),
        "Humidity, 3-hour change": change("relative_humidity_pct"),
        "Composite, 3-hour change": change("composite"),
        "Wind speed, 3-hour range": spread("wind_speed_mps"),
        "Humidity, 3-hour range": spread("relative_humidity_pct"),
        "Composite, 3-hour range": spread("composite"),
    }


def _two_sided(day_hours: dict, measures: dict[str, pd.Series], seed: int = 9) -> dict:
    """Mean percentile with two-sided raw and table-wide adjusted p-values. Each day shifts
    on its own within 30 days, keeping its clock hours."""
    observed, tables = {}, {}
    for name, series in measures.items():
        obs, table = a._day_tables(day_hours, series)
        observed[name] = float(np.mean(obs))
        tables[name] = table
    nulls = dict(zip(tables, a._null_means(list(tables.values()), np.random.default_rng(seed))))
    strongest = np.max([np.abs(n - 50) for n in nulls.values()], axis=0)
    out = {}
    for name, pct in observed.items():
        out[name] = {
            "percentile": round(pct, 1),
            "p": round(float((np.sum(np.abs(nulls[name] - 50) >= abs(pct - 50)) + 1) / (a.N_RESAMPLES + 1)), 3),
            "adjusted_p": round(float((np.sum(strongest >= abs(pct - 50)) + 1) / (a.N_RESAMPLES + 1)), 3),
        }
    return out


def october(log: dict, wall: pd.DataFrame) -> dict:
    timed = [o for o in log["staff"] if o["start_local"]]
    ambient = [o for o in timed if o["source_class"] in AMBIENT]
    day_hours: dict[str, list] = {}
    for o in ambient:
        day_hours.setdefault(o["date"], []).extend(a._hours(o))

    measures = {
        "Composite": wall["composite"], "Wind direction points": wall["wind_direction_pts"],
        "Wind speed points": wall["wind_speed_pts"], "Humidity points": wall["humidity_pts"],
        "Precipitation points": wall["rain_pts"],
        **hourly_shifts(wall),
    }
    notes = []
    for o in timed:
        hours = a._hours(o)
        present = wall.reindex(hours)
        start = pd.Timestamp(o["start_local"]).tz_localize(None)
        end = pd.Timestamp(o["end_local"]).tz_localize(None)
        wd = present["wind_direction_deg"].dropna()
        wind_from = None
        if len(wd):
            r = np.radians(wd)
            wind_from = round(float(np.degrees(np.arctan2(np.sin(r).mean(), np.cos(r).mean())) % 360))
        notes.append({
            "date": o["date"], "start_hour": start.hour + start.minute / 60, "end_hour": end.hour + end.minute / 60,
            "source_class": o["source_class"], "ambient": o["source_class"] in AMBIENT,
            "wind_from_deg": wind_from, "wind_mps": round(float(present["wind_speed_mps"].mean()), 1),
            "from_plant": bool(present["wind_direction_pts"].mean() >= c.POINTS_WIND_DIRECTION * np.cos(np.radians(45))),
            "calm": wind_from is None,
        })
    amb = [n for n in notes if n["ambient"]]

    # How often does wind blow from the plant at these same clock hours in the same weeks?
    series = wall["wind_direction_pts"]
    shares = []
    for hours in day_hours.values():
        for t in hours:
            near = series[(series.index >= t - pd.Timedelta(days=30)) & (series.index <= t + pd.Timedelta(days=30)) & (series.index.hour == t.hour)]
            shares.append(float((near >= c.POINTS_WIND_DIRECTION * np.cos(np.radians(45))).mean()))
    typical_from_plant = round(float(np.mean(shares)) * 100, 1)

    return {
        "timed_notes": len(timed), "ambient_notes": len(ambient), "ambient_days": len(day_hours),
        "recurring_daily": [s["time_text"] for s in log["staff"] if s["recurring_daily"]],
        "notes": notes,
        "tests": _two_sided(day_hours, measures),
        "one_sided": {k: a.day_shift_test(day_hours, v) for k, v in list(measures.items())[:5]},
        "share_notes_from_plant_pct": round(100 * sum(n["from_plant"] for n in amb) / len(amb), 1),
        "share_notes_calm_pct": round(100 * sum(n["calm"] for n in amb) / len(amb), 1),
        "typical_share_from_plant_pct": typical_from_plant,
    }


# ---------------------------------------------------------------- resident complaints
def residents(log: dict, wall: pd.DataFrame) -> dict:
    frames = {name: daily_metrics(wall[col]) for name, col in ELEMENTS.items()}
    wide = pd.concat({f"{name}|{metric}": frames[name][metric] for name in frames for metric in frames[name]}, axis=1)
    extras = pd.concat([direction_metrics(wall), rain_metrics(wall)], axis=1)
    extras.columns = [f"Other|{m}" for m in extras.columns]
    plant = area_scores(load_plant())
    plant_columns = plant.rename(columns=lambda x: f"Plant|{x}")
    plant_columns["Plant|Plant composite"] = plant.mean(axis=1)

    weather = pd.concat([wide, extras], axis=1)
    weather = weather[weather.index <= pd.Timestamp("2026-11-03")]
    all_days = sorted({pd.Timestamp(r["date"]) for r in log["residents"]})
    excl = sorted({pd.Timestamp(r["date"]) for r in log["residents"] if r["source_class"] != ol.CLASS_BUILDING})

    def run(days, shift=0):
        d = [x - pd.Timedelta(days=shift) for x in days]
        return table_test(weather, d)

    main_table = run(all_days)
    sensitivity = {"Without building signals": run(excl), "Day before filing": run(all_days, 1),
                   "Three days before filing": run(all_days, 3)}

    def to_dict(t):
        return {col: {k: (None if pd.isna(v) else float(v)) for k, v in row.items()} for col, row in t.iterrows()}

    top = main_table.assign(d=(main_table.percentile - 50).abs()).sort_values("adjusted_p").head(6)
    sens_top = {name: {m: float(s.loc[m, "percentile"]) for m in top.index} for name, s in sensitivity.items()}
    sens_best = {name: {"best_adjusted_p": float(s.adjusted_p.min()), "metric": str(s.adjusted_p.idxmin()),
                        "percentile": float(s.loc[s.adjusted_p.idxmin(), "percentile"])} for name, s in sensitivity.items()}

    plant_table = table_test(plant_columns[plant_columns.index <= pd.Timestamp("2026-11-03")], all_days)
    return {
        "reports": len(log["residents"]), "days": len(all_days), "days_without_building": len(excl),
        "first": str(all_days[0].date()), "last": str(all_days[-1].date()),
        "weather": to_dict(main_table), "plant": to_dict(plant_table),
        "sensitivity_top": sens_top, "sensitivity_best": sens_best,
        "metrics_tested": int(weather.shape[1]),
    }


def main() -> dict:
    log = ol.load()
    wx = w.add_rain_24h(w.history(days=1200))
    wall = a.to_wall_clock(cp.score_frame(wx))
    result = {"october": october(log, wall), "residents": residents(log, wall),
              "plant_range": list(cp.plant_wind_range())}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, indent=1), encoding="utf8")
    return result


if __name__ == "__main__":
    r = main()
    o = r["october"]
    print({k: v for k, v in o.items() if k not in ("notes", "tests", "one_sided")})
    print(pd.DataFrame(o["tests"]).T.to_string())
    print({k: (v["mean_percentile"], v["p_value"]) for k, v in o["one_sided"].items()})
    print(pd.DataFrame(o["notes"]).to_string())
    res = r["residents"]
    print({k: res[k] for k in ("reports", "days", "days_without_building", "first", "last", "metrics_tested", "sensitivity_best")})
    t = pd.DataFrame(res["weather"]).T
    pd.set_option("display.width", 200, "display.max_rows", 200)
    print(t.to_string())
    print(pd.DataFrame(res["plant"]).T.to_string())
    print(json.dumps(res["sensitivity_top"]))
    print(r["plant_range"])
