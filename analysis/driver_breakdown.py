"""
Plant vs. weather breakdown of the building odor log. Writes data/private/driver_breakdown.json.

Run from the repo root: .venv\\Scripts\\python -m analysis.driver_breakdown

The plant variables below were chosen before testing, and each stands for one process
area. WIMS TextValue is never read because it can hold personal names. Results go to the
gitignored private folder because they derive from the private odor log.

Two questions, each answered for weather and plant:

1. October odor days: was the driver unusual on days with ambient odor notes? Weather is
   read at the logged hours against the same clock hours on other days. Plant data is
   daily, so it is read by day. Both report a percentile, where 50 means no difference.
2. Late-September change: how unusual was the change around Sept 25, compared with the
   same before-and-after comparison at every other start date over about three years?
"""
from __future__ import annotations

import itertools
import json
import math
import os
from pathlib import Path

import numpy as np
import pandas as pd

from app import config as c
from app.services import analysis as a
from app.services import composite as cp
from app.services import odor_log as ol
from app.services import weather as w

OUTPUT = Path("data/private/driver_breakdown.json")

PLANT_AREAS: dict[str, dict[int, str]] = {
    "Influent and force main": {2306: "Satellite pump station force main flow", 2198: "Gravity flow", 97: "Peak influent flow",
                                333: "Influent temperature", 336: "Influent pH"},
    "Primary": {10: "Primary effluent TSS", 36: "Primary sludge flow", 2293: "Primary blanket, max depth"},
    "Secondary": {29: "Average MLSS", 43: "SVI", 1229: "Combined RAS TSS", 50: "Secondary effluent TSS",
                  2294: "Secondary blanket, max depth", 1250: "Waste rate"},
    "Filtration": {56: "Filter flow", 69: "Filter influent turbidity", 64: "Filtered effluent turbidity",
                   46: "Polymer use"},
    "Chlorination": {117: "Hypochlorite use", 109: "CCT3 total chlorine residual", 1367: "CCT1 ammonia",
                     1181: "Aqueous ammonia use", 111: "Bisulfite use"},
}
WEATHER_PARTS = {"wind_direction_pts": "Wind direction", "wind_speed_pts": "Wind speed",
                 "humidity_pts": "Humidity", "rain_pts": "Precipitation"}

# Center of the process tanks, kept only to check how much the source position matters.
PROCESS_TANKS = c.offset_point(65, -75)

LOG_WINDOW = ("2026-10-01", "2026-10-31")
AMBIENT = {ol.CLASS_OUTDOOR, ol.CLASS_SHARED}
CHANGE_DATE = pd.Timestamp("2026-09-25")
BEFORE_DAYS, GAP_DAYS, AFTER_DAYS = 82, 4, 41
PLACEBO_START = pd.Timestamp("2023-10-01")
CONTROL_DAYS = a.CONTROL_DAYS
MAX_SHIFT = 180
BASELINE_DAYS = 30
Z_CLIP = 6.0
N_BOOT = 400


def plant_data_dir() -> Path:
    """The repo's numeric copy of the daily data, unless WIMS_DATA_DIR points to a full pull."""
    return Path(os.environ.get("WIMS_DATA_DIR", "data/plant"))


def load_plant() -> pd.DataFrame:
    folder = plant_data_dir()
    ids =[i for area in PLANT_AREAS.values() for i in area]
    d = pd.read_csv(folder / "daily_long.csv.gz", usecols=["VarID", "DateTime", "Value"], parse_dates=["DateTime"])
    d = d[d.VarID.isin(ids) & (d.DateTime >= "2023-01-01")].dropna(subset=["Value"])
    d["day"] = d.DateTime.dt.normalize()
    wide = d.pivot_table(index="day", columns="VarID", values="Value", aggfunc="mean")
    return wide.reindex(pd.date_range(wide.index.min(), wide.index.max(), freq="D"))


def spread_floor(s: pd.Series) -> float:
    """Smallest spread a variable is scored against: its usual recording step, or 10% of its
    spread with the top and bottom 1% of readings removed, whichever is larger.

    The step stops one recorded unit on a coarse variable from reaching the maximum score.
    Trimming stops a few extreme readings from flattening every other day's score."""
    values = s.dropna()
    if values.empty:
        return 1e-9
    low, high = values.quantile([0.01, 0.99])
    spread = values[values.between(low, high)].std()
    steps = np.diff(np.unique(values.round(6))).round(6)
    step = float(pd.Series(steps).mode().min()) if len(steps) else 0.0
    return max(step, 0.0 if pd.isna(spread) else float(spread) * 0.1, 1e-9)


def abnormality(s: pd.Series) -> pd.Series:
    """How far a reading sits from its trailing 30-day median, ignoring direction. The odor
    link could run either way, and a slow shift should not count as unusual forever."""
    past = s.shift(1).rolling(BASELINE_DAYS, min_periods=10)
    median = past.median()
    mad = (s.shift(1) - median).abs().rolling(BASELINE_DAYS, min_periods=10).median() * 1.4826
    return ((s - median).abs() / mad.clip(lower=spread_floor(s))).clip(upper=Z_CLIP)


def area_scores(plant: pd.DataFrame) -> pd.DataFrame:
    z = plant.apply(abnormality)
    out = pd.DataFrame(index=plant.index)
    for area, variables in PLANT_AREAS.items():
        cols = [i for i in variables if i in z]
        out[area] = z[cols].mean(axis=1).where(z[cols].notna().sum(axis=1) >= len(cols) / 2)
    return out


def percentile_series(s: pd.Series) -> pd.Series:
    """Each day's percentile against days within CONTROL_DAYS on either side."""
    values = s.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    for i, v in enumerate(values):
        if np.isnan(v):
            continue
        near = values[max(0, i - CONTROL_DAYS): i + CONTROL_DAYS + 1]
        near = near[~np.isnan(near)]
        if len(near) >= a.MIN_CONTROLS:
            out[i] = a._rank(v, near)
    return pd.Series(out, index=s.index)


def daily_test(s: pd.Series, days: list[pd.Timestamp]) -> dict:
    """Mean percentile on odor days. The p-value slides the whole set of days together by
    up to 180 days either way, which keeps runs of similar days from looking independent.
    It is two-sided because plant variables have no assumed direction."""
    pct = percentile_series(s)
    observed = pct.reindex(days).mean()
    if pd.isna(observed):
        return {"mean_percentile": None, "p_value": None, "days": 0}
    null = []
    for shift in range(-MAX_SHIFT, MAX_SHIFT + 1):
        if abs(shift) <= 7:
            continue
        m = pct.reindex([d + pd.Timedelta(days=shift) for d in days]).mean()
        if pd.notna(m):
            null.append(m)
    null = np.array(null)
    p = (np.sum(np.abs(null - 50) >= abs(observed - 50)) + 1) / (len(null) + 1)
    return {"mean_percentile": round(float(observed), 1), "p_value": round(float(p), 3),
            "days": int(pct.reindex(days).notna().sum())}


def step(s: pd.Series, when: pd.Timestamp) -> float | None:
    before = s[when - pd.Timedelta(days=GAP_DAYS + BEFORE_DAYS): when - pd.Timedelta(days=GAP_DAYS + 1)].dropna()
    after = s[when: when + pd.Timedelta(days=AFTER_DAYS - 1)].dropna()
    if len(before) < 30 or len(after) < 15 or before.std() <= 0:
        return None
    return float((after.mean() - before.mean()) / before.std())


def step_table(frame: pd.DataFrame) -> pd.DataFrame:
    dates = pd.date_range(PLACEBO_START, CHANGE_DATE, freq="7D").append(pd.DatetimeIndex([CHANGE_DATE])).unique()
    return pd.DataFrame({col: {d: step(frame[col], d) for d in dates} for col in frame.columns})


def change_rank(values: pd.Series) -> dict:
    """Size of the Sept 25 change and how it ranks among all other start dates."""
    values = values.dropna()
    actual = values.get(CHANGE_DATE)
    if actual is None or pd.isna(actual):
        return {"change_sd": None, "unusual_percentile": None}
    others = values.drop(CHANGE_DATE)
    return {"change_sd": round(float(actual), 2),
            "unusual_percentile": round(float((others.abs() < abs(actual)).mean() * 100), 1)}


def shapley_shares(y: np.ndarray, X: np.ndarray) -> tuple[np.ndarray, float]:
    """How much R-squared each predictor adds, averaged over every order of adding them."""
    n, k = X.shape

    def r2(cols: tuple[int, ...]) -> float:
        design = np.column_stack([np.ones(n), X[:, list(cols)]])
        beta, *_ = np.linalg.lstsq(design, y, rcond=None)
        res = y - design @ beta
        return 1 - float(res @ res) / max(float(((y - y.mean()) ** 2).sum()), 1e-12)

    cache = {cols: r2(cols) for size in range(k + 1) for cols in itertools.combinations(range(k), size)}

    weights = {size: math.factorial(size) * math.factorial(k - size - 1) / math.factorial(k) for size in range(k)}
    out = np.zeros(k)
    for j in range(k):
        others = [i for i in range(k) if i != j]
        for size in range(k):
            for cols in itertools.combinations(others, size):
                out[j] += weights[size] * (cache[tuple(sorted(cols + (j,)))] - cache[cols])
    return out, cache[tuple(range(k))]


def dissection(weather: pd.DataFrame, areas: pd.DataFrame, days: list[pd.Timestamp]) -> dict:
    """Share of explained day-to-day variation in October, with a bootstrap range and the
    R-squared that random day patterns reach with the same number of predictors."""
    span = pd.date_range(*LOG_WINDOW, freq="D")
    x = pd.concat([weather.reindex(span), areas.reindex(span)], axis=1)
    x = x.fillna(x.median())
    y = span.isin(days).astype(float)
    Xz = ((x - x.mean()) / x.std().replace(0, 1)).to_numpy()
    k_weather = weather.shape[1]
    shares, total = shapley_shares(y, Xz)

    rng = np.random.default_rng(3)
    weather_share = []
    for _ in range(N_BOOT):
        idx = rng.integers(0, len(y), len(y))
        if y[idx].std() == 0:
            continue
        s, t = shapley_shares(y[idx], Xz[idx])
        if t > 0:
            weather_share.append(s[:k_weather].sum() / t)
    chance = []
    for _ in range(N_BOOT):
        perm = rng.permutation(y)
        design = np.column_stack([np.ones(len(y)), Xz])
        beta, *_ = np.linalg.lstsq(design, perm, rcond=None)
        res = perm - design @ beta
        chance.append(1 - float(res @ res) / float(((perm - perm.mean()) ** 2).sum()))
    return {
        "n_days": int(len(y)), "odor_days": int(y.sum()),
        "r2": round(total, 3),
        "r2_by_chance_median": round(float(np.median(chance)), 3),
        "r2_by_chance_p95": round(float(np.percentile(chance, 95)), 3),
        "weather_share_pct": round(float(shares[:k_weather].sum() / total * 100), 1),
        "plant_share_pct": round(float(shares[k_weather:].sum() / total * 100), 1),
        "weather_share_range_pct": [round(float(np.percentile(weather_share, q) * 100), 1) for q in (5, 95)],
        "items_pct": {name: round(float(v / total * 100), 1) for name, v in zip(x.columns, shares)},
    }


def source_comparison(wx: pd.DataFrame, day_hours: dict) -> dict:
    """Wind direction and composite with the source at the manholes and, as a check, the tanks."""
    original = c.PLANT
    out = {}
    try:
        for name, point in {"Plant tanks": PROCESS_TANKS, "NW manholes": original}.items():
            c.PLANT = {**original, **point}
            scored = a.to_wall_clock(cp.score_frame(wx))
            out[name] = {"wind_range_deg": list(cp.plant_wind_range()),
                         "wind_direction": a.day_shift_test(day_hours, scored["wind_direction_pts"]),
                         "composite": a.day_shift_test(day_hours, scored["composite"])}
    finally:
        c.PLANT = original
    return out


def main() -> dict:
    log = ol.load()
    timed = [o for o in log["staff"] if o["start_local"] and o["source_class"] in AMBIENT]
    day_hours: dict[str, list] = {}
    for o in timed:
        day_hours.setdefault(o["date"], []).extend(a._hours(o))
    days = sorted(pd.Timestamp(d) for d in day_hours)

    wx = w.add_rain_24h(w.history(days=1200))
    scored = cp.score_frame(wx)
    wall = a.to_wall_clock(scored)

    # ---- October odor days: weather at the logged hours ----
    weather_tree = {"composite": a.day_shift_test(day_hours, wall["composite"])}
    weather_tree["parts"] = {label: a.day_shift_test(day_hours, wall[col]) for col, label in WEATHER_PARTS.items()}
    weather_tree["without_part"] = {}
    for col, label in WEATHER_PARTS.items():
        reduced = wall["composite"] - wall[col]
        weather_tree["without_part"][label] = a.day_shift_test(day_hours, reduced)

    # ---- October odor days: plant by day ----
    plant = load_plant()
    areas = area_scores(plant)
    plant_score = areas.mean(axis=1)
    plant_tree = {"composite": daily_test(plant_score, days), "areas": {}, "without_area": {}}
    for area, variables in PLANT_AREAS.items():
        plant_tree["areas"][area] = {
            **daily_test(areas[area], days),
            "variables": {label: {**daily_test(plant[i], days),
                                  **change_rank(step_table(plant[[i]])[i])}
                          for i, label in variables.items() if i in plant},
        }
        plant_tree["without_area"][area] = daily_test(areas.drop(columns=area).mean(axis=1), days)

    # ---- Late-September change ----
    daily_weather = wall[["composite", *WEATHER_PARTS]].resample("D").mean()
    weather_steps = step_table(daily_weather)
    weather_change = {"composite": change_rank(weather_steps["composite"]),
                      "parts": {label: change_rank(weather_steps[col]) for col, label in WEATHER_PARTS.items()}}
    var_steps = step_table(plant).abs()
    area_steps = pd.DataFrame({area: var_steps[[i for i in variables if i in var_steps]].mean(axis=1)
                               for area, variables in PLANT_AREAS.items()})
    plant_change = {"composite": change_rank(area_steps.mean(axis=1)),
                    "areas": {area: change_rank(area_steps[area]) for area in area_steps}}

    # ---- Share of explained variation in October ----
    daily_parts = daily_weather[list(WEATHER_PARTS)].rename(columns=WEATHER_PARTS)
    share = dissection(daily_parts, areas, days)

    result = {
        "odor_day_count": len(days),
        "timed_ambient_notes": len(timed),
        "log_window": LOG_WINDOW,
        "weather": weather_tree,
        "plant": plant_tree,
        "weather_change": weather_change,
        "plant_change": plant_change,
        "share": share,
        "source_comparison": source_comparison(wx, day_hours),
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, indent=1), encoding="utf8")
    return result


if __name__ == "__main__":
    r = main()
    print(json.dumps({k: v for k, v in r.items() if k != "plant"}, indent=1))
    print("PLANT composite", r["plant"]["composite"])
    for area, g in r["plant"]["areas"].items():
        print(area, {k: g[k] for k in ("mean_percentile", "p_value", "days")}, "without:", r["plant"]["without_area"][area]["mean_percentile"])
        for label, x in g["variables"].items():
            print("   ", label, x)
