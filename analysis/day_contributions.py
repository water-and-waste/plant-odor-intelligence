"""
Contribution of each weather part and plant area on every logged odor day.
Writes data/private/day_contributions.json.

Run from the repo root: .venv\\Scripts\\python -m analysis.day_contributions

This is adapted from the driver method of an earlier sensor-based odor nowcast. As
there, it is a regularized logistic model where a contribution is the coefficient times how
far the value sits from typical, and group shares add signed contributions within a group,
then drop a negative group. A day where every group is negative has no split.

It differs from the sensor-based tool in three ways. Inputs are percentile anomalies against days within
30 days on either side, not standardized raw features, which removes season. The target is
a logged odor day, not an H2S reading in the next 3 hours. Bars and shares come from the
month-blocked models, where the sensor-based tool's driver shares use a model fit on all history.

A day without a log entry is treated as a non-odor day, though odor may simply have gone
unrecorded, so the model is a screening tool and not a measure of cause.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

from analysis.driver_breakdown import PLANT_AREAS, WEATHER_PARTS, abnormality, area_scores, load_plant, percentile_series
from app.services import analysis as a
from app.services import composite as cp
from app.services import odor_log as ol
from app.services import weather as w

OUTPUT = Path("data/private/day_contributions.json")
START, END = pd.Timestamp("2025-10-01"), pd.Timestamp("2026-11-03")
C_REG = 0.03                 # same regularization as the sensor-based nowcast
PERCENTILE_SD = 28.9         # standard deviation of a uniform 0-100 percentile
ROLL_STEP = 3
MIN_ROLL = 7
STRONG_PIECE_P = 0.10
UNUSUAL_Z = 2.0              # a plant variable this far from its trailing median is called out


def features() -> pd.DataFrame:
    wx = w.add_rain_24h(w.history(days=1200))
    wall = a.to_wall_clock(cp.score_frame(wx))
    daily = wall[list(WEATHER_PARTS)].resample("D").mean().rename(columns=WEATHER_PARTS)
    plant = area_scores(load_plant())
    raw = pd.concat([daily, plant], axis=1)
    return raw.apply(percentile_series)


def out_of_fold(X: pd.DataFrame, y: pd.Series) -> tuple[pd.DataFrame, pd.Series, dict]:
    """Per-day contributions, total score and coefficients from models trained on the other months."""
    months = X.index.to_period("M")
    contrib = pd.DataFrame(index=X.index, columns=X.columns, dtype=float)
    coefficients = {}
    for month in months.unique():
        test = months == month
        if y[~test].sum() < 5:
            continue
        model = LogisticRegression(C=C_REG, class_weight="balanced", max_iter=2000)
        model.fit(X[~test], y[~test])
        contrib.loc[test] = model.coef_[0] * X[test].to_numpy()
        coefficients[month] = model.coef_[0]
    return contrib, contrib.sum(axis=1), coefficients


def group_shares(contrib: pd.DataFrame, groups: dict[str, list[str]]) -> tuple[pd.Series, int]:
    """The sensor-based tool's driver shares: add signed contributions within each group, drop negative
    groups, and average over the days with a positive group. Also returns how many days those are."""
    positive = pd.DataFrame({name: contrib[cols].sum(axis=1) for name, cols in groups.items()}).clip(lower=0)
    total = positive.sum(axis=1)
    usable = total > 0
    return positive[usable].div(total[usable], axis=0).mean(), int(usable.sum())


def rolled_auc(X: pd.DataFrame, y: pd.Series) -> dict:
    """AUC against rolling the odor days around the calendar together, which keeps their
    clustering. Each roll refits the month-blocked models."""
    observed = roc_auc_score(y, out_of_fold(X, y)[1])
    n = len(y)
    null = []
    for shift in range(MIN_ROLL, n - MIN_ROLL, ROLL_STEP):
        rolled = pd.Series(np.roll(y.to_numpy(), shift), index=y.index)
        null.append(roc_auc_score(rolled, out_of_fold(X, rolled)[1]))
    null = np.array(null)
    return {"auc": round(float(observed), 3), "p_value": round(float((np.sum(null >= observed) + 1) / (len(null) + 1)), 3),
            "null_median": round(float(np.median(null)), 3), "rolls": len(null)}


def describe_day(day: pd.Timestamp, wall: pd.DataFrame, log: dict, plant: pd.DataFrame) -> dict:
    """Weather, staff note conditions and unusual plant variables for one day. Staff notes
    contribute only their time and evidence label, never their text."""
    hours = wall.loc[str(day.date())]
    near = wall.loc[day - pd.Timedelta(days=a.CONTROL_DAYS): day + pd.Timedelta(days=a.CONTROL_DAYS) + pd.Timedelta(hours=23)]
    daily = near[["composite", "wind_speed_mps", "relative_humidity_pct"]].resample("D").mean()

    def value_and_pct(col: str) -> dict:
        return {"value": round(float(daily.loc[day, col]), 1), "percentile": round(float((daily[col] < daily.loc[day, col]).mean() * 100))}

    calm = hours["wind_direction_deg"].isna().to_numpy()
    best_start, best_len, run = None, 0, 0
    for i, is_calm in enumerate(calm):
        run = run + 1 if is_calm else 0
        if run > best_len:
            best_start, best_len = i - run + 1, run

    notes = []
    for s in log["staff"]:
        if str(s["date"]) == str(day.date()) and s["start_local"]:
            when = pd.Timestamp(s["start_local"]).tz_localize(None)
            row = hours[hours.index.hour == when.hour]
            direction = None if row.empty or pd.isna(row["wind_direction_deg"].iloc[0]) else round(float(row["wind_direction_deg"].iloc[0]))
            previous = hours[hours.index.hour == when.hour - 1]
            notes.append({
                "time": when.strftime("%I:%M %p").lstrip("0"), "evidence": s["evidence"], "source_class": s["source_class"],
                "wind_direction_deg": direction,
                "from_plant": bool(not row.empty and row["wind_direction_pts"].iloc[0] >= cp.c.POINTS_WIND_DIRECTION * np.cos(np.radians(45))),
                "composite": None if row.empty else round(float(row["composite"].iloc[0])),
                "composite_previous_hour": None if previous.empty else round(float(previous["composite"].iloc[0])),
            })

    unusual = []
    for area, variables in PLANT_AREAS.items():
        for var_id, name in variables.items():
            if var_id in plant:
                z = abnormality(plant[var_id]).get(day, np.nan)
                if pd.notna(z) and z >= UNUSUAL_Z:
                    unusual.append({"area": area, "name": name, "z": round(float(z), 1), "value": round(float(plant[var_id][day]), 3)})
    return {
        "composite": value_and_pct("composite"), "wind_speed": value_and_pct("wind_speed_mps"),
        "humidity": value_and_pct("relative_humidity_pct"),
        "longest_calm_hours": best_len, "calm_starts_hour": best_start,
        "staff_notes": notes, "unusual_plant_variables": unusual,
    }


def main() -> dict:
    log = ol.load()
    residents = {pd.Timestamp(r["date"]) for r in log["residents"]}
    staff = {pd.Timestamp(s["date"]) for s in log["staff"] if s["start_local"]}
    odor_days = sorted(d for d in residents | staff if START <= d <= END)

    pct = features().loc[START:END]
    X = ((pct - 50) / PERCENTILE_SD).fillna(0.0)
    y = pd.Series(X.index.isin(odor_days).astype(int), index=X.index)
    contrib, score, coefficients = out_of_fold(X, y)

    rows = []
    for d in odor_days:
        if d not in contrib.index:
            continue
        s = float(score[d])
        # Models differ by month, so rank against non-odor days scored by this day's own model.
        other = X[y == 0].to_numpy() @ coefficients[d.to_period("M")]
        p = float((np.sum(other >= s) + 1) / (len(other) + 1))
        pieces = {}
        for name in X.columns:
            piece_pct = pct.loc[d, name]
            pieces[name] = {
                "contribution": round(float(contrib.loc[d, name]), 3),
                "percentile": None if pd.isna(piece_pct) else round(float(piece_pct), 1),
                "strong": False if pd.isna(piece_pct) else bool(2 * min(piece_pct, 100 - piece_pct) / 100 < STRONG_PIECE_P),
            }
        rows.append({
            "date": str(d.date()),
            "source": "Both" if d in residents and d in staff else "Resident" if d in residents else "Staff",
            "score": round(s, 3),
            "rank_percentile": round(float((other < s).mean() * 100), 1),
            "p_value": round(p, 3),
            "pieces": pieces,
        })

    # Piece shares compare pieces with each other. The weather and plant split uses the sensor-based tool's grouping.
    scored = contrib.loc[[d for d in odor_days if d in contrib.index]]
    positive = scored.clip(lower=0)
    shares = positive.div(positive.sum(axis=1).replace(0, np.nan), axis=0).mean().dropna()
    weather_names = list(WEATHER_PARTS.values())
    split, split_days = group_shares(scored, {"weather": weather_names, "plant": list(PLANT_AREAS)})

    # Details behind the days that rank highest, and which variables drive filtration
    wall = a.to_wall_clock(cp.score_frame(w.add_rain_24h(w.history(days=1200))))
    plant = load_plant()
    for r in rows:
        if r["p_value"] < 0.05:
            r["detail"] = describe_day(pd.Timestamp(r["date"]), wall, log, plant)
    area_z = plant.apply(abnormality).loc[START:END]
    variable_mean_z = {area: {name: round(float(area_z[i].mean()), 2) for i, name in variables.items() if i in area_z}
                       for area, variables in PLANT_AREAS.items()}

    result = {
        "variable_mean_z": variable_mean_z,
        "pieces": {"weather": weather_names, "plant": list(PLANT_AREAS)},
        "days": rows,
        "n_days": int(len(y)), "odor_days": int(y.sum()),
        "shares_pct": {k: round(float(v) * 100, 1) for k, v in shares.items()},
        "weather_share_pct": round(float(split["weather"]) * 100, 1),
        "plant_share_pct": round(float(split["plant"]) * 100, 1),
        "split_days": split_days,
        "model": {
            "all_days": rolled_auc(X, y),
            "resident_days": rolled_auc(X, pd.Series(X.index.isin(residents).astype(int), index=X.index)),
            "staff_days": rolled_auc(X, pd.Series(X.index.isin(staff).astype(int), index=X.index)),
        },
        "days_below_p05": sum(1 for r in rows if r["p_value"] < 0.05),
        "days_expected_below_p05": round(len(rows) * 0.05, 1),
        "strong_pieces": sum(1 for r in rows for v in r["pieces"].values() if v["strong"]),
        "total_pieces": sum(len(r["pieces"]) for r in rows),
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, indent=1), encoding="utf8")
    return result


if __name__ == "__main__":
    r = main()
    print(json.dumps({k: v for k, v in r.items() if k != "days"}, indent=1))
    for d in r["days"]:
        print(d["date"], d["source"][:5], d["score"], d["rank_percentile"], d["p_value"],
              {k[:9]: v["contribution"] for k, v in d["pieces"].items()})
