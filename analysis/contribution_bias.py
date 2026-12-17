"""
How much do the contribution bars depend on how many variables each plant area has?
Writes data/private/contribution_bias.json.

Run from the repo root: .venv\\Scripts\\python -m analysis.contribution_bias

Three checks:
1. Equal variables: repeat the model with the same number of randomly chosen variables per area.
2. Primary and secondary link: correlation of their scores, and of BOD and TSS measured at
   primary effluent and in the secondary process.
3. Merged: treat primary and secondary as one piece, so credit can't be split between them.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from analysis.day_contributions import END, PERCENTILE_SD, START, features, group_shares, out_of_fold
from analysis.driver_breakdown import PLANT_AREAS, WEATHER_PARTS, abnormality, load_plant, percentile_series, plant_data_dir
from app.services import odor_log as ol

OUTPUT = Path("data/private/contribution_bias.json")
N_DRAWS = 100
VARIABLES_PER_AREA = 3
PADDING = pd.Timedelta(days=45)


def shares(X: pd.DataFrame, y: pd.Series, days: list[pd.Timestamp]) -> tuple[pd.Series, float, float]:
    """Piece shares, AUC, and the plant share using the sensor-based tool's grouping."""
    contrib, score, _ = out_of_fold(X, y)
    positive = contrib.loc[days].clip(lower=0)
    weather = list(WEATHER_PARTS.values())
    split, _ = group_shares(contrib.loc[days], {"weather": weather, "plant": [c for c in X.columns if c not in weather]})
    return (positive.div(positive.sum(axis=1).replace(0, np.nan), axis=0).mean(),
            float(roc_auc_score(y, score)), float(split["plant"]))


def to_features(pct: pd.DataFrame) -> pd.DataFrame:
    return ((pct - 50) / PERCENTILE_SD).fillna(0.0)


def main() -> dict:
    log = ol.load()
    days = sorted({pd.Timestamp(r["date"]) for r in log["residents"]}
                  | {pd.Timestamp(s["date"]) for s in log["staff"] if s["start_local"]})
    days = [d for d in days if START <= d <= END]

    all_pct = features()
    weather_cols = list(WEATHER_PARTS.values())
    area_cols = list(PLANT_AREAS)
    pct = all_pct.loc[START:END]
    y = pd.Series(pct.index.isin(days).astype(int), index=pct.index)
    base, base_auc, base_plant = shares(to_features(pct), y, days)

    plant = load_plant()
    z = plant.apply(abnormality)
    z_window = z.loc[START - PADDING: END]

    # 1. Equal variables per area
    rng = np.random.default_rng(21)
    draws = []
    for _ in range(N_DRAWS):
        frame = pct[weather_cols].copy()
        for area, variables in PLANT_AREAS.items():
            cols = [i for i in variables if i in z_window]
            picked = rng.choice(cols, min(VARIABLES_PER_AREA, len(cols)), replace=False)
            score = z_window[list(picked)].mean(axis=1)
            frame[area] = percentile_series(score).reindex(frame.index)
        share, auc, plant_split = shares(to_features(frame), y, days)
        draws.append({**share.to_dict(), "auc": auc, "plant_split": plant_split})
    balanced = pd.DataFrame(draws)

    # 2. Primary and secondary link
    area_pct = pct[area_cols]
    area_corr = area_pct.corr(method="spearman").round(2)
    named = {"Primary effluent TSS": 10, "Secondary effluent TSS": 50, "Average MLSS": 29, "Primary sludge flow": 36}
    links = {}
    v = pd.read_csv(plant_data_dir() / "variables.csv")
    daily = pd.read_csv(plant_data_dir() / "daily_long.csv.gz",
                        usecols=["VarID", "DateTime", "Value"], parse_dates=["DateTime"]).dropna(subset=["Value"])
    daily = daily[(daily.DateTime >= "2023-01-01")]
    names = v.set_index("VarID").ParameterName.astype(str)
    bod = names[names.str.contains(r"\bBOD\b", regex=True) & ~names.str.contains("MOV|LBS|%|REMOVAL|002|R1|R2|EFF LBS", regex=True)]
    counts = daily[daily.VarID.isin(bod.index)].groupby("VarID").size()
    found = {int(i): names[i] for i in counts[counts >= 100].index}
    wide = daily[daily.VarID.isin(list(found) + list(named.values()))].pivot_table(index="DateTime", columns="VarID", values="Value", aggfunc="mean")
    for a_name, a_id in [("Primary effluent TSS", 10)] + [(n, i) for i, n in found.items() if "PRI" in n.upper()]:
        for b_name, b_id in [("Secondary effluent TSS", 50), ("Average MLSS", 29)] + [(n, i) for i, n in found.items() if "SEC" in n.upper() or "AERATION" in n.upper()]:
            if a_id in wide and b_id in wide and a_id != b_id:
                pair = wide[[a_id, b_id]].dropna()
                if len(pair) >= 30:
                    links[f"{a_name} vs {b_name}"] = {"rho": round(float(pair.corr(method="spearman").iloc[0, 1]), 2), "n": int(len(pair))}

    # 3. Primary and secondary as one piece
    merged = pct[weather_cols + ["Influent and force main", "Filtration", "Chlorination"]].copy()
    cols = [i for area in ("Primary", "Secondary") for i in PLANT_AREAS[area] if i in z_window]
    merged["Primary and secondary"] = percentile_series(z_window[cols].mean(axis=1)).reindex(merged.index)
    merged_share, merged_auc, _ = shares(to_features(merged), y, days)

    def summary(s: pd.Series) -> dict:
        return {k: round(float(v) * 100, 1) for k, v in s.items()}

    result = {
        "variables_per_area": {a: len(v) for a, v in PLANT_AREAS.items()},
        "base": {"auc": round(base_auc, 3), "shares_pct": summary(base),
                 "weather_pct": round(float(base[weather_cols].sum()) * 100, 1), "plant_pct": round(float(base[area_cols].sum()) * 100, 1),
                 "plant_split_pct": round(base_plant * 100, 1)},
        "equal_variables": {
            "draws": N_DRAWS, "variables_per_area": VARIABLES_PER_AREA,
            "auc_median": round(float(balanced.auc.median()), 3),
            "shares_median_pct": summary(balanced[area_cols + weather_cols].median()),
            "shares_5_95_pct": {c: [round(float(balanced[c].quantile(.05)) * 100, 1), round(float(balanced[c].quantile(.95)) * 100, 1)] for c in area_cols},
            "plant_median_pct": round(float(balanced[area_cols].sum(axis=1).median()) * 100, 1),
            "plant_split_median_pct": round(float(balanced.plant_split.median()) * 100, 1),
            "plant_split_5_95_pct": [round(float(balanced.plant_split.quantile(.05)) * 100, 1), round(float(balanced.plant_split.quantile(.95)) * 100, 1)],
        },
        "primary_secondary_area_rho": float(area_corr.loc["Primary", "Secondary"]),
        "area_correlations": area_corr.to_dict(),
        "bod_variables_found": found,
        "variable_links": links,
        "merged": {"auc": round(merged_auc, 3), "shares_pct": summary(merged_share)},
    }
    OUTPUT.write_text(json.dumps(result, indent=1), encoding="utf8")
    return result


if __name__ == "__main__":
    print(json.dumps(main(), indent=1))
