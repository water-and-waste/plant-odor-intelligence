"""
Builds the three-slide log summary, with speaker notes, from data/private/*.json.

Run from the repo root: .venv\\Scripts\\python -m analysis.build_log_deck <output.pptx>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from analysis.build_summary_slide import BLUE, FONT, GRID, INK, MUTED, NAVY, TINT, WHITE, line, rect, text

LIGHT_LINE = RGBColor(0xB8, 0xC4, 0xD2)
WARM = (0xD9, 0x7A, 0x1E)    # complaint days higher than usual
COOL = (0x00, 0x8F, 0xD5)    # complaint days lower than usual
HIGHLIGHT = RGBColor(0xFF, 0xF4, 0xDC)


def new_slide(deck, title_text: str, subtitle: str):
    s = deck.slides.add_slide(deck.slide_layouts[5])
    t = s.shapes.title
    t.left, t.top, t.width, t.height = Inches(0.45), Inches(0.28), Inches(12.45), Inches(0.92)
    t.text_frame.word_wrap = True
    t.text_frame.vertical_anchor = MSO_ANCHOR.TOP
    t.text_frame.margin_left = t.text_frame.margin_right = t.text_frame.margin_top = t.text_frame.margin_bottom = 0
    t.text_frame.text = title_text
    p = t.text_frame.paragraphs[0]
    p.alignment = PP_ALIGN.LEFT
    for run in p.runs:
        run.font.size, run.font.bold, run.font.color.rgb, run.font.name = Pt(25), True, NAVY, FONT
    text(s, 0.45, 1.2, 12.4, 0.3, subtitle, 13, MUTED)
    return s


def tint(pct: float) -> RGBColor:
    """Diverging: blue below 50, orange above, white at 50. Strength reaches full at 30 points away."""
    strength = min(abs(pct - 50) / 30, 1) * 0.75
    base = WARM if pct > 50 else COOL
    return RGBColor(*[round(255 + (b - 255) * strength) for b in base])


def p_text(v: float) -> str:
    return f"{v:.3f}" if v < 0.1 else f"{v:.2f}"


# ------------------------------------------------------------------ slide 1
def october_slide(deck, o: dict, plant_range) -> None:
    t = o["tests"]
    m = t["Wind direction points"]
    strongest_name = max(t, key=lambda k: abs(t[k]["percentile"] - 50))
    strongest = t[strongest_name]
    s = new_slide(deck,
                  "October time stamps: notes line up with rising weather scores and wind from the plant, but neither clears the bar",
                  f"{o['timed_notes']} timed staff notes, {o['ambient_notes']} of them outdoors or in shared spaces on {o['ambient_days']} days, matched to local weather station data at that hour")

    # ---- left: when each note happened ----
    x0, y0, w, h = 1.0, 1.98, 6.6, 3.05
    text(s, 0.45, 1.6, 7.2, 0.28, "When odor was noted, and where the wind came from", 14, NAVY, True)
    day_x = lambda d: x0 + w * (d - 1) / 30
    hour_y = lambda hr: y0 + h - h * hr / 24
    for hr, label in [(0, "12 AM"), (6, "6 AM"), (12, "12 PM"), (18, "6 PM"), (24, "12 AM")]:
        line(s, x0, hour_y(hr), x0 + w, hour_y(hr), GRID)
        text(s, 0.45, hour_y(hr) - 0.11, 0.48, 0.22, label, 10, MUTED, align=PP_ALIGN.RIGHT)
    for d in (1, 8, 15, 22, 29):
        text(s, day_x(d) - 0.4, y0 + h + 0.03, 0.8, 0.22, f"Oct {d}", 10, MUTED, align=PP_ALIGN.CENTER)

    # Recurring notes have no dates, so they are drawn as bands across the month.
    for hr in (5.0, 6.5):
        line(s, x0, hour_y(hr), x0 + w, hour_y(hr), LIGHT_LINE, 1.5)
    text(s, x0 + w - 2.6, hour_y(5.0) + 0.02, 2.6, 0.2, "Also logged as daily: 5:00 and 6:30 AM", 10, MUTED, align=PP_ALIGN.RIGHT)

    colors = {"plant": BLUE, "other": RGBColor(0x8A, 0x96, 0xA5), "calm": WHITE}
    for n in o["notes"]:
        d = int(n["date"][-2:])
        key = "calm" if n["calm"] else "plant" if n["from_plant"] else "other"
        x = day_x(d)
        if n["end_hour"] - n["start_hour"] >= 0.75:
            rect(s, x - 0.035, hour_y(n["end_hour"]), 0.07, hour_y(n["start_hour"]) - hour_y(n["end_hour"]), colors["plant" if key == "plant" else "other"])
        ymid = hour_y((n["start_hour"] + n["end_hour"]) / 2)
        shape = MSO_SHAPE.OVAL if n["ambient"] else MSO_SHAPE.DIAMOND
        size = 0.15 if n["ambient"] else 0.18
        mark = rect(s, x - size / 2, ymid - size / 2, size, size, colors[key], shape)
        mark.line.color.rgb = NAVY if key == "calm" else WHITE
        mark.line.width = Pt(1.25)

    ly = y0 + h + 0.3
    entries = [("plant", MSO_SHAPE.OVAL, "Wind from the plant"), ("other", MSO_SHAPE.OVAL, "Other direction"),
               ("calm", MSO_SHAPE.OVAL, "Calm"), ("other", MSO_SHAPE.DIAMOND, "Indoors")]
    lx = x0
    for key, shape, label in entries:
        k = rect(s, lx, ly + 0.05, 0.14, 0.14, colors[key], shape)
        k.line.color.rgb = NAVY if key == "calm" else WHITE
        k.line.width = Pt(1)
        width = 0.13 * len(label) * 0.62 + 0.3
        text(s, lx + 0.2, ly, width, 0.24, label, 11, INK)
        lx += width + 0.22

    # ---- left: stat row ----
    sy = ly + 0.34
    stats = [(f"{o['share_notes_from_plant_pct']:.0f}%", f"of notes had wind from the plant's direction; {o['typical_share_from_plant_pct']:.0f}% is typical at those hours"),
             (f"{o['share_notes_calm_pct']:.0f}%", "came in calm or variable air, which station wind can't place")]
    for i, (value, label) in enumerate(stats):
        sx = 0.45 + i * 3.4
        text(s, sx, sy, 0.75, 0.62, value, 20, NAVY, True, anchor=MSO_ANCHOR.TOP)
        text(s, sx + 0.78, sy + 0.02, 2.4, 0.72, label, 10.5, INK, anchor=MSO_ANCHOR.TOP)

    # ---- right: table ----
    x, cols = 8.1, [(10.35, 0.75), (11.15, 0.75), (11.95, 0.95)]
    top = 1.6
    text(s, x, top, 2.2, 0.42, "Weather measure", 11, MUTED, True, anchor=MSO_ANCHOR.BOTTOM)
    for (cx, cw), label in zip(cols, ["Percentile", "p-value", "Adjusted p"]):
        text(s, cx, top, cw, 0.42, label, 11, MUTED, True, PP_ALIGN.RIGHT, MSO_ANCHOR.BOTTOM)
    groups = [
        ("At the logged hour", ["Composite", "Wind direction points", "Wind speed points", "Humidity points", "Precipitation points"]),
        ("Shift over the prior 3 hours", ["Composite, 3-hour change", "Humidity, 3-hour change", "Wind speed, 3-hour change", "Composite, 3-hour range", "Humidity, 3-hour range", "Wind speed, 3-hour range"]),
    ]
    names = {"Wind direction points": "Wind direction", "Wind speed points": "Wind speed", "Humidity points": "Humidity",
             "Precipitation points": "Precipitation"}
    y = top + 0.47
    rh = 0.27
    for head, rows in groups:
        rect(s, x - 0.08, y, 4.88, rh, TINT)
        text(s, x, y, 3.5, rh, head, 11.5, NAVY, True)
        y += rh
        for name in rows:
            r = t[name]
            strong = name == strongest_name
            if strong:
                rect(s, x - 0.08, y, 4.88, rh, HIGHLIGHT)
            text(s, x + 0.12, y, 2.2, rh, names.get(name, name), 11.5, NAVY if strong else INK, strong)
            for (cx, cw), value in zip(cols, [f"{r['percentile']:.0f}", p_text(r["p"]), p_text(r["adjusted_p"])]):
                text(s, cx, y, cw, rh, value, 11.5, NAVY if strong else INK, strong, PP_ALIGN.RIGHT)
            y += rh
    text(s, x, y + 0.08, 4.8, 0.92, [
        [("Nothing clears 0.05 once all 11 measures are counted. ", True),
         (f"{strongest_name} is the strongest (p = {strongest['p']:.3f}, adjusted {p_text(strongest['adjusted_p'])}). Wind direction scores {m['percentile']:.0f} (p = {m['p']:.3f}, adjusted {m['adjusted_p']:.2f}).", False)],
    ], 12, anchor=MSO_ANCHOR.TOP)

    text(s, 0.45, 6.96, 12.45, 0.38,
         f"Percentile: 50 means no difference from the same clock hour on other days within 30 days. p-values here are two-sided, so they differ from the earlier one-sided values. "
         f"The plant's odor source is its NW manholes, at an estimated position; wind from the plant means within 45° of {plant_range[0]}°–{plant_range[1]}°. "
         "Staff noted odor only when present.", 9.5, MUTED, anchor=MSO_ANCHOR.TOP)


# ------------------------------------------------------------------ slide 2
def resident_slide(deck, res: dict, facts: dict) -> None:
    wx = res["weather"]
    iqr = wx["Humidity|IQR"]
    swing = wx["Humidity|Largest swing"]
    var = wx["Other|Direction variability"]
    lag = res["sensitivity_top"]["Day before filing"]["Humidity|IQR"]
    s = new_slide(deck,
                  "Resident complaint days: steadier humidity is the one pattern, and it doesn't hold up yet",
                  f"{res['reports']} reports on {res['days']} filing dates, Oct 2025 to Oct 2026, with each calendar day described by local weather station data and shifts between parts of the day")

    # ---- heat table ----
    metrics = ["Mean", "Max", "Min", "Range", "IQR", "SD", "Night to morning", "Morning to afternoon", "Afternoon to evening", "Evening to night", "Largest swing"]
    heads = ["Mean", "Max", "Min", "Range", "IQR", "SD", "Night→ morn.", "Morn.→ aft.", "Aft.→ eve.", "Eve.→ night", "Largest swing"]
    rows = ["Wind speed", "Wind direction points", "Humidity", "Composite"]
    labels = {"Wind direction points": "Wind direction"}
    x, y = 0.45, 1.62
    label_w, cell_w = 1.3, 0.52
    text(s, x + label_w, y, cell_w * 6, 0.22, "Across the day", 11, MUTED, True, PP_ALIGN.CENTER)
    text(s, x + label_w + cell_w * 6, y, cell_w * 5, 0.22, "Shift between parts of the day", 11, MUTED, True, PP_ALIGN.CENTER)
    y += 0.24
    for i, h in enumerate(heads):
        text(s, x + label_w + i * cell_w + 0.02, y, cell_w - 0.04, 0.42, h, 10, MUTED, False, PP_ALIGN.CENTER, MSO_ANCHOR.BOTTOM)
    y += 0.46
    rh = 0.42
    for row in rows:
        text(s, x, y, label_w - 0.05, rh, labels.get(row, row), 12, INK)
        for i, metric in enumerate(metrics):
            r = wx[f"{row}|{metric}"]
            cell = rect(s, x + label_w + i * cell_w + 0.015, y + 0.015, cell_w - 0.03, rh - 0.03, tint(r["percentile"]))
            sig = r["adjusted_p"] <= 0.05
            mark = "†" if sig else "*" if r["p"] < 0.05 else ""
            text(s, x + label_w + i * cell_w, y, cell_w, rh, f"{r['percentile']:.0f}{mark}", 11.5, INK, sig, PP_ALIGN.CENTER)
        y += rh

    # ---- legend ----
    y += 0.08
    lx = x + label_w
    for pct, label in [(25, "Lower than usual"), (50, "No difference (50)"), (75, "Higher than usual")]:
        swatch = rect(s, lx, y + 0.04, 0.22, 0.16, tint(pct))
        if pct == 50:
            swatch.line.color.rgb, swatch.line.width = LIGHT_LINE, Pt(0.75)
        text(s, lx + 0.28, y, 1.45, 0.24, label, 10.5, INK)
        lx += 1.72
    y += 0.26
    text(s, x + label_w, y, 5.7, 0.22, "* p below 0.05 before adjusting    † adjusted p of 0.05 or below", 10, MUTED)
    y += 0.3

    # ---- other daily measures ----
    def strip(title: str, items: list[tuple[str, dict]], top: float) -> float:
        text(s, x, top, 7.05, 0.24, title, 11, MUTED, True)
        top += 0.25
        width = 7.05 / max(len(items), 1)
        for i, (label, r) in enumerate(items):
            rect(s, x + i * width + 0.015, top, width - 0.03, 0.3, tint(r["percentile"]))
            mark = "*" if r["p"] < 0.05 else ""
            text(s, x + i * width, top, width, 0.3, f"{r['percentile']:.0f}{mark}", 11.5, INK, False, PP_ALIGN.CENTER)
            text(s, x + i * width + 0.02, top + 0.31, width - 0.04, 0.38, label, 10, INK, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.TOP)
        return top + 0.72

    y = strip("Wind direction and precipitation", [
        ("Direction variability", var), ("Calm hours", wx["Other|Calm or variable hours"]),
        ("Hours from plant", wx["Other|Hours wind from plant"]),
        ("Rain total", wx["Other|Rain total"]), ("Wet hours", wx["Other|Wet hours"]), ("Rain, prior 3 days", wx["Other|Rain in prior 3 days"]),
    ], y)
    pl = res["plant"]
    y = strip("Plant daily data: how far from typical", [
        ("Plant overall", pl["Plant|Plant composite"]), ("Influent, force main", pl["Plant|Influent and force main"]),
        ("Primary", pl["Plant|Primary"]), ("Secondary", pl["Plant|Secondary"]),
        ("Filtration", pl["Plant|Filtration"]), ("Chlorination", pl["Plant|Chlorination"]),
    ], y)

    # ---- right: reading it ----
    rx, rw = 8.05, 4.85
    text(s, rx, 1.62, rw, 0.28, "What stands out", 14, NAVY, True)
    text(s, rx, 1.93, rw, 1.55, [
        [("Steadier humidity: ", True), (f"the daily IQR was {iqr['complaint_day_median']:.0f} percentage points on complaint days versus {iqr['other_day_median']:.0f} on other days (adjusted p = {iqr['adjusted_p']:.2f}). The largest part-of-day swing was {swing['complaint_day_median']:.0f} versus {swing['other_day_median']:.0f} (adjusted p = {swing['adjusted_p']:.2f}).", False)],
        [("More variable wind: ", True), (f"direction variability was {var['complaint_day_median']:.0f}° versus {var['other_day_median']:.0f}° (p = {var['p']:.3f}, adjusted p = {var['adjusted_p']:.2f}).", False)],
    ], 12, anchor=MSO_ANCHOR.TOP)
    line(s, rx, 3.55, rx + rw, 3.55)
    text(s, rx, 3.65, rw, 0.28, "Why it's not a finding yet", 14, NAVY, True)
    text(s, rx, 3.96, rw, 1.3, [
        [("It disappears a day earlier. ", True), (f"On the day before filing, humidity IQR ranks {lag:.0f}, which is no difference.", False)],
        [("Filing dates aren't odor dates. ", True), (facts["report_duration"], False)],
    ], 12, anchor=MSO_ANCHOR.TOP)
    line(s, rx, 5.25, rx + rw, 5.25)
    text(s, rx, 5.35, rw, 0.28, "What shows no pattern", 14, NAVY, True)
    text(s, rx, 5.66, rw, 0.95,
         f"The weather composite ({wx['Composite|Mean']['percentile']:.0f} on its daily mean), wind from the plant, rain on the day, and every plant process area.",
         12, anchor=MSO_ANCHOR.TOP)

    text(s, 0.45, 6.96, 12.45, 0.38,
         f"Numbers are percentiles against days within 30 days either side; 50 means no difference. {res['metrics_tested']} weather measures tested, with p-values from sliding all dates together and adjusted across the table. "
         "Night 12–6 AM, morning 6 AM–12 PM, afternoon 12–6 PM, evening 6 PM–12 AM; evening to night uses the next night. Plant scores measure distance from the trailing 30-day median.",
         9.5, MUTED, anchor=MSO_ANCHOR.TOP)


# ------------------------------------------------------------------ slide 3
def confidence_word(p: float) -> str:
    return "Higher" if p < 0.05 else "Medium" if p < 0.20 else "Low"


def contributions_slide(deck, c: dict, bias: dict) -> None:
    model = c["model"]["all_days"]
    days = c["days"]
    s = new_slide(deck, "Day by day, no single weather or plant piece drives odor days, and the model does no better than chance",
                  f"Contribution of each piece on all {len(days)} logged odor days, adapted from an earlier sensor-based tool's driver method: coefficient times how far that day sits from typical")
    short = {"Wind direction": "Wind direction", "Wind speed": "Wind speed", "Humidity": "Humidity", "Precipitation": "Precip.",
             "Influent and force main": "Influent, force main", "Primary": "Primary", "Secondary": "Secondary",
             "Filtration": "Filtration", "Chlorination": "Chlorin."}
    weather, plant = c["pieces"]["weather"], c["pieces"]["plant"]
    pieces = weather + plant

    x_date, x_source = 0.45, 1.08
    x_bars, col_w = 1.62, 0.73
    x_rank = x_bars + col_w * len(pieces) + 0.05
    x_p, x_conf = x_rank + 0.44, x_rank + 1.0
    top = 1.56
    text(s, x_bars, top, col_w * 4 - 0.06, 0.2, "Weather", 11, NAVY, True, PP_ALIGN.CENTER)
    rect(s, x_bars + 0.03, top + 0.21, col_w * 4 - 0.06, 0.03, BLUE)
    text(s, x_bars + col_w * 4, top, col_w * 5 - 0.06, 0.2, "Plant", 11, NAVY, True, PP_ALIGN.CENTER)
    rect(s, x_bars + col_w * 4 + 0.03, top + 0.21, col_w * 5 - 0.06, 0.03, NAVY)
    head_y = top + 0.25
    text(s, x_date, head_y, 0.62, 0.36, "Date", 10, MUTED, True, anchor=MSO_ANCHOR.BOTTOM)
    text(s, x_source, head_y, 0.5, 0.36, "Log", 10, MUTED, True, anchor=MSO_ANCHOR.BOTTOM)
    for i, name in enumerate(pieces):
        text(s, x_bars + i * col_w + 0.02, head_y, col_w - 0.04, 0.36, short[name], 10, MUTED, False, PP_ALIGN.CENTER, MSO_ANCHOR.BOTTOM)
    text(s, x_rank, head_y, 0.46, 0.36, "Day rank", 10, MUTED, True, PP_ALIGN.RIGHT, MSO_ANCHOR.BOTTOM)
    text(s, x_p, head_y, 0.54, 0.36, "p-value", 10, MUTED, True, PP_ALIGN.RIGHT, MSO_ANCHOR.BOTTOM)
    text(s, x_conf, head_y, 0.8, 0.36, "Confidence", 10, MUTED, True, PP_ALIGN.RIGHT, MSO_ANCHOR.BOTTOM)

    y0 = head_y + 0.39
    rh = 0.172
    scale = max(abs(v["contribution"]) for d in days for v in d["pieces"].values())
    half = col_w / 2 - 0.05
    light = {True: RGBColor(0xA6, 0xD8, 0xF0), False: RGBColor(0xB5, 0xB0, 0xCF)}
    y = y0
    last_month = None
    for d in days:
        when = pd_date(d["date"])
        month = d["date"][:7]
        if last_month is not None and month != last_month:
            line(s, x_date, y, x_conf + 0.8, y, GRID)
        last_month = month
        strong_day = d["p_value"] < 0.05
        if strong_day:
            rect(s, x_date - 0.04, y + 0.005, x_conf + 0.84 - x_date, rh - 0.01, HIGHLIGHT)
        text(s, x_date, y, 0.62, rh, when, 9.5, INK, strong_day)
        text(s, x_source, y, 0.52, rh, d["source"], 9.5, MUTED)
        for i, name in enumerate(pieces):
            v = d["pieces"][name]
            center = x_bars + i * col_w + col_w / 2
            is_weather = name in weather
            length = abs(v["contribution"]) / scale * half
            if length >= 0.006:
                color = (BLUE if is_weather else NAVY) if v["strong"] else light[is_weather]
                left = center if v["contribution"] > 0 else center - length
                rect(s, left, y + 0.03, length, rh - 0.06, color)
        text(s, x_rank, y, 0.46, rh, f"{d['rank_percentile']:.0f}", 9.5, INK, strong_day, PP_ALIGN.RIGHT)
        text(s, x_p, y, 0.54, rh, f"{d['p_value']:.2f}" if d["p_value"] >= 0.1 else f"{d['p_value']:.3f}", 9.5, INK, strong_day, PP_ALIGN.RIGHT)
        text(s, x_conf, y, 0.8, rh, confidence_word(d["p_value"]), 9.5, INK, strong_day, PP_ALIGN.RIGHT)
        y += rh
    for i in range(len(pieces)):
        center = x_bars + i * col_w + col_w / 2
        line(s, center, y0, center, y, MUTED, 0.5)

    # ---- right: reading it ----
    rx = x_conf + 1.0
    rw = 12.9 - rx
    higher = c["days_below_p05"]
    text(s, rx, 1.58, rw, 0.26, "Model check", 13, NAVY, True)
    text(s, rx, 1.86, rw, 0.5, f"{model['auc']:.2f}", 28, NAVY, True)
    text(s, rx, 2.36, rw, 1.0, f"AUC, where 0.50 is a coin flip (p = {model['p_value']:.2f}). So treat the bars as description, not cause.", 10.5, INK, anchor=MSO_ANCHOR.TOP)
    line(s, rx, 3.42, rx + rw, 3.42)
    text(s, rx, 3.48, rw, 0.26, "Confidence", 13, NAVY, True)
    text(s, rx, 3.76, rw, 1.42, [
        f"{higher} of {len(days)} days are Higher (p < 0.05); about {c['days_expected_below_p05']:.0f} would be by chance.",
        "Medium is p < 0.20. Dark bars are pieces in the outer 10% for that time of year.",
    ], 10.5, INK, anchor=MSO_ANCHOR.TOP)
    line(s, rx, 5.2, rx + rw, 5.2)
    text(s, rx, 5.26, rw, 0.26, "How to read", 13, NAVY, True)
    text(s, rx, 5.54, rw, 1.3, "A bar right of center pushes the day toward odor, left pushes away. Day rank compares its total with days with no log entry.", 10.5, INK, anchor=MSO_ANCHOR.TOP)

    text(s, 0.45, 6.98, 12.45, 0.36,
         f"Using the sensor-based tool's grouping, weather is {c['weather_share_pct']:.0f}% and plant {c['plant_share_pct']:.0f}% on the {c['split_days']} days where at least one group is positive; the other {len(days) - c['split_days']} have no split. This is not a finding given the model check. With {bias['equal_variables']['variables_per_area']} variables per area, plant is {bias['equal_variables']['plant_split_median_pct']:.0f}% (typical range {bias['equal_variables']['plant_split_5_95_pct'][0]:.0f}–{bias['equal_variables']['plant_split_5_95_pct'][1]:.0f}%). "
         "Each month is scored by a model trained on the other months. Days without a log entry count as non-odor days. Resident dates are filing dates, and staff logging covers October only.",
         9.5, MUTED, anchor=MSO_ANCHOR.TOP)


def pd_date(iso: str) -> str:
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    year, month, day = iso.split("-")
    return f"{months[int(month) - 1]} {int(day)}" + (" '25" if year == "2025" else "")


# ------------------------------------------------------------------ speaker notes
def ordinal(n: float) -> str:
    n = round(n)
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def october_notes(o: dict, breakdown: dict) -> str:
    t = o["tests"]
    rising, wind = t["Composite, 3-hour change"], t["Wind direction points"]
    source = breakdown["source_comparison"]
    return f"""KEY MESSAGE
October notes lean toward wind from the plant and a rising weather composite, but nothing clears the 0.05 bar once all 11 measures are counted.

HOW TO READ
Each marker is a timed staff note: date across, time of day up. Color shows the wind at that hour. Diamonds are the {o['timed_notes'] - o['ambient_notes']} of {o['timed_notes']} notes logged inside a unit, where odor could come from building plumbing rather than outdoor air. The table leaves them out and uses the {o['ambient_notes']} outdoor and shared-space notes on {o['ambient_days']} days. Percentile compares each note's hour with the same clock hour on days within 30 days either side; 50 is typical.

MAIN NUMBERS
Composite rising over the prior 3 hours: percentile {rising['percentile']:.0f}, p = {rising['p']:.3f}, adjusted p = {rising['adjusted_p']:.3f}. This is the closest lead.
Wind direction: percentile {wind['percentile']:.0f}, p = {wind['p']:.3f}, adjusted p = {wind['adjusted_p']:.2f}. {o['share_notes_from_plant_pct']:.0f}% of notes had wind from the plant, against {o['typical_share_from_plant_pct']:.0f}% typically at those hours.
Composite at the logged hour: percentile {t['Composite']['percentile']:.0f}, which is no real difference.

CAUTIONS
Time-of-day patterns on this chart are visual only and were not tested.
Notes exist only when staff were present and noticed odor, so nothing records hours without odor.
The local weather station is a few miles from the site and reports calm or variable wind for many hours, so {o['share_notes_calm_pct']:.0f}% of notes have no usable direction.
The NW manholes are treated as the odor source based on plant knowledge, at a position estimated from an aerial image. That choice was made after the first wind results, and it matters: with the process tanks as the source, wind direction drops from percentile {source['NW manholes']['wind_direction']['mean_percentile']:.0f} (one-sided p = {source['NW manholes']['wind_direction']['p_value']:.3f}) to {source['Plant tanks']['wind_direction']['mean_percentile']:.0f} (p = {source['Plant tanks']['wind_direction']['p_value']:.2f}). It needs confirming with new data."""


def resident_notes(res: dict, facts: dict) -> str:
    wx, pl = res["weather"], res["plant"]
    iqr, swing, var = wx["Humidity|IQR"], wx["Humidity|Largest swing"], wx["Other|Direction variability"]
    lag = res["sensitivity_top"]["Day before filing"]["Humidity|IQR"]
    return f"""KEY MESSAGE
Resident complaint days mostly look like other days, in both weather and plant data. Steadier humidity is the only one of {res['metrics_tested']} weather measures to clear the adjusted bar, and it doesn't hold up yet.

HOW TO READ
Numbers are average percentiles across the {res['days']} filing dates; 50 is typical. Each day is compared with all days within 30 days either side. That window includes other complaint days, so this isn't strictly a comparison with no-complaint days. It tests whether complaint days differ, not correlation. p-values come from sliding all the dates together, which keeps their clustering.

MAIN NUMBERS
Humidity IQR: {iqr['complaint_day_median']:.0f} percentage points on complaint days vs. {iqr['other_day_median']:.0f} on other days, percentile {iqr['percentile']:.0f}, adjusted p = {iqr['adjusted_p']:.3f}.
Largest part-of-day humidity swing: {swing['complaint_day_median']:.0f} vs. {swing['other_day_median']:.0f}, adjusted p = {swing['adjusted_p']:.2f}.
Wind direction variability: {var['complaint_day_median']:.0f} degrees vs. {var['other_day_median']:.0f}, adjusted p = {var['adjusted_p']:.2f}.
Composite daily mean: percentile {wx['Composite|Mean']['percentile']:.0f}. Plant overall: percentile {pl['Plant|Plant composite']['percentile']:.0f} (adjusted p = {pl['Plant|Plant composite']['adjusted_p']:.2f}). No plant area stands out.

CAUTIONS
The humidity result disappears on the day before filing (percentile {lag:.0f}).
Filing dates aren't odor dates, and {facts['report_duration'][0].lower()}{facts['report_duration'][1:]}
{facts['date_conflict']}
Plant scores measure how unusual a day was, in either direction, against the trailing 30-day median. Scoring was corrected on Nov 5, 2026 (see the next slide's notes)."""


def higher_day_note(d: dict) -> str:
    info = d["detail"]
    lines = [f"{pd_date(d['date'])}: day rank {d['rank_percentile']:.0f}, p = {d['p_value']:.3f}. "
             f"Daily composite {info['composite']['value']:.0f} ({ordinal(info['composite']['percentile'])} percentile), "
             f"wind {info['wind_speed']['value']:.1f} m/s ({ordinal(info['wind_speed']['percentile'])}), "
             f"humidity {info['humidity']['value']:.0f}% ({ordinal(info['humidity']['percentile'])}), "
             f"longest calm or variable stretch {info['longest_calm_hours']} hours."]
    for n in info["staff_notes"]:
        wind = "calm or variable" if n["wind_direction_deg"] is None else f"{n['wind_direction_deg']} degrees" + (", from the plant" if n["from_plant"] else "")
        reading = "This fits plant odor, but it is one case." if n["from_plant"] and n["source_class"] != "building_signal" else (
            "Logged indoors, so weather doesn't point to the plant." if n["source_class"] == "building_signal" else "Weather doesn't point to the plant.")
        lines.append(f"Staff note at {n['time']} ({n['evidence'].lower()}): wind {wind}, composite {n['composite']}, was {n['composite_previous_hour']} an hour earlier. {reading}")
    if d["source"] == "Both":
        lines.append("A resident also filed that day, but only the filing date is known.")
    calmer = [k for k, v in d["pieces"].items() if v["contribution"] >= 0.1 and v["percentile"] is not None and v["percentile"] < 50
              and k in ("Influent and force main", "Primary", "Secondary", "Filtration", "Chlorination")]
    unusual = info["unusual_plant_variables"]
    lines.append("Unusual plant variables: " + (", ".join(u["name"] for u in unusual) if unusual else "none") + "."
                 + (f" {' and '.join(calmer)} push right because they were calmer than usual, not because something went wrong." if calmer else ""))
    return " ".join(lines)


def contributions_notes(c: dict, bias: dict, facts: dict) -> str:
    model = c["model"]["all_days"]
    days = c["days"]
    higher = [d for d in days if d["p_value"] < 0.05]
    eq = bias["equal_variables"]
    shares = c["shares_pct"]
    top = sorted(shares, key=shares.get, reverse=True)[:2]
    higher_text = "\n".join(higher_day_note(d) for d in higher)
    return f"""KEY MESSAGE
No single weather or plant piece explains odor days, and the model does no better than chance (AUC {model['auc']:.2f}, p = {model['p_value']:.2f}). Treat the bars as a description of each day, not as cause.

HOW TO READ
Each bar is the model coefficient times how far that piece sat from typical that day. Right pushes the day toward odor, and left pushes away. Dark bars are pieces in the outer 10% for that time of year.
Confidence compares the day's total with days that have no log entry: Higher is p < 0.05, Medium is p < 0.20, and Low is everything else. These p-values aren't adjusted: {len(higher)} of {len(days)} days are Higher and about {c['days_expected_below_p05']:.0f} would be by chance, so this is weak evidence.

HIGHER DAYS
{higher_text}

PLANT VS. WEATHER
Weather {c['weather_share_pct']:.0f}%, plant {c['plant_share_pct']:.0f}%, on the {c['split_days']} of {len(days)} days where at least one group is positive. This is not a finding given the AUC. With {eq['variables_per_area']} randomly chosen variables per area, plant is {eq['plant_split_median_pct']:.0f}% (typical range {eq['plant_split_5_95_pct'][0]:.0f}-{eq['plant_split_5_95_pct'][1]:.0f}%), so the split depends heavily on which variables are used.
Among individual pieces, {top[0]} ({shares[top[0]]:.0f}%) and {top[1]} ({shares[top[1]]:.0f}%) are largest. Secondary is {shares['Secondary']:.0f}%, or {eq['shares_median_pct']['Secondary']:.0f}% with equal variables. Primary effluent BOD isn't in the model yet, so primary's bars may understate it. Polymer use at the filters is an assumption to confirm.

METHOD
Adapted from the sensor-based tool: same logistic model settings, bar formula, and weather and plant grouping. Different from the sensor-based tool: the target is a logged odor day rather than a 20 ppb H2S reading in the next 3 hours, inputs are daily percentile scores, and each month is scored by a model trained on the other months. Days without a log entry count as non-odor days, though odor may have gone unrecorded. The composite's point weights are engineering judgment, not fitted.

SCORING CORRECTION, NOV 5, 2026
Plant scores had a flawed minimum spread. One recorded unit of polymer could reach the maximum score, and a few extreme readings left SVI and filter influent turbidity near zero on almost every day. Scores now use each variable's recording step or its spread without the top and bottom 1% of readings, so earlier versions of these bars and shares no longer apply.

MAIN POINTS AND NEXT STEPS (FROM THE REMOVED SUMMARY SLIDE)
{facts['lateral_signals']}
Next: (1) compare EQ scrubber inlet and outlet H2S with reports when that data arrives, noting monthly points show only broad trends; (2) measure H2S at the NW manholes and EQ basin; (3) log time, place and checks with no odor; (4) ask operators what changed in late September; (5) inspect traps, vents and risers, starting with vacant units."""


def build(out: Path) -> None:
    summaries = json.loads(Path("data/private/log_summaries.json").read_text(encoding="utf8"))
    breakdown = json.loads(Path("data/private/driver_breakdown.json").read_text(encoding="utf8"))
    contributions = json.loads(Path("data/private/day_contributions.json").read_text(encoding="utf8"))
    bias = json.loads(Path("data/private/contribution_bias.json").read_text(encoding="utf8"))
    # Facts read from the log's free text by hand. They stay in the private folder, not in this code.
    facts = json.loads(Path("data/private/deck_log_facts.json").read_text(encoding="utf8"))
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    october_slide(deck, summaries["october"], summaries["plant_range"])
    resident_slide(deck, summaries["residents"], facts)
    contributions_slide(deck, contributions, bias)
    notes = [october_notes(summaries["october"], breakdown), resident_notes(summaries["residents"], facts),
             contributions_notes(contributions, bias, facts)]
    for slide, note in zip(deck.slides, notes):
        slide.notes_slide.notes_text_frame.text = note
    deck.save(out)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
