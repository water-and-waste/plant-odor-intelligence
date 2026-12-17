"""
The plant's H2S odor survey, for reference only.

It covers a few scattered days, so nothing here feeds the composite or the tests.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pandas as pd

SURVEY_PATH = Path(os.getenv(
    "SURVEY_PATH",
    "data/private/odor_survey.xlsx",
))
SITE = re.compile(r"^([PCO])\d+$")
GROUP_NAMES = {"P": "perimeter", "C": "critical"}
SLOT_COUNT = 6


def parse_sheet(d: pd.DataFrame) -> dict | None:
    """Sheets place their labels in column A or B, so find the 'Sample Date' cell first."""
    label_col = None
    for col in range(min(2, d.shape[1])):
        if (d.iloc[:, col].astype(str).str.strip() == "Sample Date").any():
            label_col = col
            break
    if label_col is None:
        return None
    labels = d.iloc[:, label_col].astype(str).str.strip()
    date_rows = d.index[labels == "Sample Date"]
    site_rows = d.index[labels.str.startswith("Site")]
    if not len(site_rows):
        return None
    date = pd.to_datetime(d.iloc[date_rows[0], label_col + 1], errors="coerce")
    first = label_col + 1
    slots = [str(v).strip() for v in d.iloc[site_rows[0], first:first + SLOT_COUNT]]
    readings = {g: [[] for _ in slots] for g in GROUP_NAMES}
    for i in range(site_rows[0] + 1, len(d)):
        m = SITE.match(str(d.iloc[i, label_col]).strip())
        if not m or m.group(1) not in readings:
            continue
        for j in range(len(slots)):
            v = pd.to_numeric(d.iloc[i, first + j], errors="coerce")
            if pd.notna(v):
                readings[m.group(1)][j].append(float(v))
    mean = lambda xs: round(sum(xs) / len(xs), 4) if xs else None
    return {
        "date": None if pd.isna(date) else date.date().isoformat(),
        "slots": slots,
        **{f"{name}_avg_ppm": [mean(x) for x in readings[g]] for g, name in GROUP_NAMES.items()},
    }


def load(path: Path | None = None) -> dict:
    path = Path(path or SURVEY_PATH)
    if not path.exists():
        return {"available": False, "days": []}
    book = pd.read_excel(path, sheet_name=None, header=None)
    days = [r for d in book.values() if (r := parse_sheet(d))]
    return {"available": True, "days": sorted(days, key=lambda x: x["date"] or "")}
