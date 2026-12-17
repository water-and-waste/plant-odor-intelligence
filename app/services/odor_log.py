"""
Reads the building odor log and sorts each entry by what it says about the likely source.

The log contains staff names, medical details and legal matters. This module reads the
free text only to classify it. Names, narrative text and dollar amounts never leave this
module, so they cannot reach the API or the browser.

The classes describe evidence in the wording of the entry. They are leads, not findings:
outdoor air can enter a unit through HVAC, a lateral can vent outdoors, and street-level
odor can come from a sewer in the street rather than the plant.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from app import config as c

CLASS_OUTDOOR = "outdoor"
CLASS_SHARED = "shared_space"
CLASS_BUILDING = "building_signal"
CLASS_UNCLEAR = "indoor_unclear"

CLASS_LABELS = {
    CLASS_OUTDOOR: "Street or grounds",
    CLASS_SHARED: "Garage, hallway or rooftop",
    CLASS_BUILDING: "Indoor, building-source signal",
    CLASS_UNCLEAR: "Indoor, source unclear",
}

# Order matters: the first rule that matches decides the class.
RESIDENT_RULES = [
    (r"from outside the building|prevent opening windows", CLASS_OUTDOOR, "Resident describes odor from outside"),
    (r"windows and doors closed", CLASS_BUILDING, "Odor with windows and doors closed"),
    (r"closed an identified vent", CLASS_BUILDING, "Improved after a vent was closed"),
    (r"vent/filter replacement", CLASS_BUILDING, "Noticed after vent or filter work"),
    (r"concerns regarding the water|odor\. the smell.*water|contact with the water", CLASS_BUILDING,
     "Odor associated with tap water"),
]

STAFF_RULES = [
    (r"vacant unit", CLASS_BUILDING, "Vacant unit"),
    (r"\bin unit\b", CLASS_UNCLEAR, "Inside an occupied or unspecified unit"),
    (c.ADJACENT_STREET_PATTERN, CLASS_OUTDOOR, "Adjacent street"),
    (r"around (the )?property|walking around", CLASS_OUTDOOR, "Around the property"),
    # Before the Adjacent street rule's class is trusted: plumbing vents discharge at the roof,
    # so a rooftop odor can come from the building's own laterals.
    (r"rooftop", CLASS_SHARED, "Rooftop, where plumbing vents discharge"),
    (r"garage|hallway", CLASS_SHARED, "Garage or hallway"),
]


@dataclass
class ResidentComplaint:
    unit: str
    date: str
    source_class: str
    evidence: str
    time_hint: str | None


@dataclass
class StaffObservation:
    date: str | None
    start_local: str | None
    end_local: str | None
    time_text: str
    recurring_daily: bool
    source_class: str
    evidence: str
    unit: str | None


def classify(text: str, rules) -> tuple[str, str]:
    low = re.sub(r"\s+", " ", str(text)).lower()
    for pattern, cls, why in rules:
        if re.search(pattern, low):
            return cls, why
    return CLASS_UNCLEAR, "Indoor report with no source detail"


def _time_hint(text: str) -> str | None:
    low = str(text).lower()
    if "every morning" in low or "morning" in low:
        return "morning"
    if "late evening" in low or "evening" in low:
        return "evening"
    return None


_CLOCK = r"(\d{1,2}):(\d{2})\s*([ap]m)?"


def parse_time_range(text: str) -> tuple[time, time] | None:
    """'5:49PM' or '12:00-1:30PM'. A start with no am/pm takes the end's, unless that
    would put it after the end (11:00-1:30PM starts in the morning)."""
    found = re.findall(_CLOCK, str(text).strip().lower())
    if not found:
        return None

    def to_minutes(h, m, mer):
        h = int(h) % 12
        return (h + (12 if mer == "pm" else 0)) * 60 + int(m)

    end_h, end_m, end_mer = found[-1]
    if not end_mer:
        return None
    end = to_minutes(end_h, end_m, end_mer)
    start = end
    if len(found) > 1:
        h, m, mer = found[0]
        start = to_minutes(h, m, mer or end_mer)
        if start > end:
            start = to_minutes(h, m, "am" if (mer or end_mer) == "pm" else "pm")
    as_time = lambda v: time(v // 60, v % 60)
    return as_time(start), as_time(end)


def parse_residents(df: pd.DataFrame) -> list[ResidentComplaint]:
    cols = {str(k).strip().lower(): k for k in df.columns}
    out = []
    for _, r in df.iterrows():
        when = pd.to_datetime(r[cols["date of complaint"]], errors="coerce")
        if pd.isna(when):
            continue
        text = r[cols["complaint"]]
        cls, why = classify(text, RESIDENT_RULES)
        out.append(ResidentComplaint(
            unit=str(r[cols["unit"]]).split(".")[0].strip(),
            date=when.date().isoformat(),
            source_class=cls, evidence=why, time_hint=_time_hint(text),
        ))
    return sorted(out, key=lambda x: x.date)


def parse_staff(df: pd.DataFrame, vacant: list[str] | None = None) -> list[StaffObservation]:
    """Blank date cells continue the row above. 'Daily' rows have no usable date.
    A note about a unit on the vacant list counts as a building-source signal."""
    vacant = vacant or []
    cols = {str(k).strip().lower(): k for k in df.columns}
    tz = ZoneInfo(c.TZ)
    out, last_date, last_daily = [], None, False
    for _, r in df.iterrows():
        raw = r[cols["date"]]
        if isinstance(raw, str) and raw.strip().lower() == "daily":
            last_daily, last_date = True, None
        elif pd.notna(raw):
            parsed = pd.to_datetime(raw, errors="coerce")
            if pd.isna(parsed):
                continue
            last_daily, last_date = False, parsed.date()
        time_text = str(r[cols["time"]]).strip()
        rng = parse_time_range(time_text)
        text = r[cols["complaint"]]
        cls, why = classify(text, STAFF_RULES)
        unit = re.search(r"\b(\d{4})\b", str(text))
        start = end = None
        if rng and last_date and not last_daily:
            start = datetime.combine(last_date, rng[0], tz).isoformat()
            end = datetime.combine(last_date, rng[1], tz).isoformat()
        out.append(StaffObservation(
            date=last_date.isoformat() if last_date and not last_daily else None,
            start_local=start, end_local=end, time_text=time_text,
            recurring_daily=last_daily, source_class=cls, evidence=why,
            unit=unit.group(1) if unit else None,
        ))
    return sorted(out, key=lambda x: (x.start_local or "9999"))


def parse_vacant(df: pd.DataFrame) -> list[str]:
    values = pd.concat([pd.Series([df.columns[0]]), df.iloc[:, 0]], ignore_index=True)
    return [m.group(0) for v in values if (m := re.fullmatch(r"\d{4}", str(v).split(".")[0].strip()))]


def stack_of(unit: str) -> str:
    """First digit and last two digits, a guess at building and riser (9328 becomes 9-28)
    until the plans confirm it. The middle digit looks like the floor."""
    return f"{unit[0]}-{unit[-2:]}"


def stack_summary(residents: list[ResidentComplaint], vacant: list[str]) -> list[dict]:
    units: dict[str, dict] = {}
    for r in residents:
        units.setdefault(r.unit, {"reports": 0, "vacant": False})["reports"] += 1
    for v in vacant:
        units.setdefault(v, {"reports": 0, "vacant": False})["vacant"] = True
    stacks: dict[str, list[str]] = {}
    for unit in units:
        stacks.setdefault(stack_of(unit), []).append(unit)
    rows = [{
        "stack": s, "units": sorted(us),
        "reports": sum(units[u]["reports"] for u in us),
        "vacant_units": sorted(u for u in us if units[u]["vacant"]),
    } for s, us in stacks.items()]
    return sorted(rows, key=lambda x: (-len(x["units"]), -x["reports"], x["stack"]))


def load(path: Path | None = None) -> dict:
    path = Path(path or c.ODOR_LOG_PATH)
    if not path.exists():
        return {"available": False, "reason": "Odor log not found at the configured ODOR_LOG_PATH"}
    book = pd.read_excel(path, sheet_name=None)
    residents = parse_residents(book["ResidentComplaints"])
    vacant = parse_vacant(book["Vacant Units - Odor"])
    staff = parse_staff(book["October Staff Timestamps"], vacant)
    return {
        "available": True,
        "residents": [asdict(r) for r in residents],
        "staff": [asdict(s) for s in staff],
        "vacant_units": vacant,
        "stacks": stack_summary(residents, vacant),
        "class_labels": CLASS_LABELS,
    }


def timed_observations(log: dict) -> list[dict]:
    return [s for s in log.get("staff", []) if s["start_local"]]
