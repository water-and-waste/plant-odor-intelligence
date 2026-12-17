"""
Builds the one-page plant vs. weather summary from data/private/driver_breakdown.json.

Run from the repo root: .venv\\Scripts\\python -m analysis.build_summary_slide <output.pptx>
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

NAVY = RGBColor(0x0D, 0x00, 0x4C)
BLUE = RGBColor(0x00, 0x8F, 0xD5)
INK = RGBColor(0x2C, 0x34, 0x40)
MUTED = RGBColor(0x5A, 0x68, 0x78)
GRID = RGBColor(0xDC, 0xE4, 0xEE)
TINT = RGBColor(0xEE, 0xF7, 0xFC)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
FONT = "Aptos"


def text(slide, x, y, w, h, value, size=12, color=INK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.MIDDLE):
    """value is a string or a list of paragraphs, each a string or a list of (text, bold) runs."""
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = box.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = anchor
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    paragraphs = value if isinstance(value, list) else [value]
    for i, para in enumerate(paragraphs):
        p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        p.alignment = align
        if i:
            p.space_before = Pt(4)
        for run_text, run_bold in ([(para, bold)] if isinstance(para, str) else para):
            r = p.add_run()
            r.text = run_text
            r.font.size, r.font.bold, r.font.color.rgb, r.font.name = Pt(size), run_bold, color, FONT
    return box


def rect(slide, x, y, w, h, fill, shape=MSO_SHAPE.RECTANGLE):
    s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    s.fill.solid()
    s.fill.fore_color.rgb = fill
    s.line.fill.background()
    s.shadow.inherit = False
    return s


def line(slide, x1, y1, x2, y2, color=GRID, width=0.75):
    """A thin filled rectangle, which renders crisper than a themed connector."""
    weight = width / 72
    if y1 == y2:
        return rect(slide, x1, y1 - weight / 2, x2 - x1, weight, color)
    return rect(slide, x1 - weight / 2, y1, weight, y2 - y1, color)


def build(r: dict, out: Path) -> None:
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    s = deck.slides.add_slide(deck.slide_layouts[5])
    title = s.shapes.title
    title.left, title.top, title.width, title.height = Inches(0.45), Inches(0.28), Inches(12.45), Inches(0.92)
    title.text_frame.word_wrap = True
    title.text_frame.margin_left = title.text_frame.margin_right = 0
    title.text_frame.margin_top = title.text_frame.margin_bottom = 0
    title.text_frame.vertical_anchor = MSO_ANCHOR.TOP
    title.text_frame.text = "Neither plant nor weather explains the building's odor yet; the best lead is the plant's northwest manholes"
    p = title.text_frame.paragraphs[0]
    p.alignment = PP_ALIGN.LEFT
    for run in p.runs:
        run.font.size, run.font.bold, run.font.color.rgb, run.font.name = Pt(25), True, NAVY, FONT

    text(s, 0.45, 1.2, 12.4, 0.3,
         f"{r['timed_ambient_notes']} timed street, garage and rooftop notes on {r['odor_day_count']} days in October 2026, "
         "compared with local weather station data and daily WIMS plant data", 13, MUTED)

    # ---- Left: the breakdown ----
    x_name, x_plot, plot_w, x_p, x_change = 0.45, 3.2, 2.75, 6.2, 7.0
    top = 1.68
    text(s, x_name, top, 2.6, 0.5, "Driver", 11, MUTED, True, anchor=MSO_ANCHOR.BOTTOM)
    text(s, x_plot, top, plot_w, 0.5, "October odor days: percentile (50 = no link)", 11, MUTED, True, anchor=MSO_ANCHOR.BOTTOM)
    text(s, x_p, top, 0.65, 0.5, "p-value", 11, MUTED, True, PP_ALIGN.RIGHT, MSO_ANCHOR.BOTTOM)
    text(s, x_change, top, 1.3, 0.5, "Late-Sept change: how unusual", 11, MUTED, True, PP_ALIGN.RIGHT, MSO_ANCHOR.BOTTOM)

    w, pl, wc, pc = r["weather"], r["plant"], r["weather_change"], r["plant_change"]
    rows = [("Weather composite", w["composite"], wc["composite"], "weather_head")]
    rows += [(k, w["parts"][k], wc["parts"][k], "weather") for k in w["parts"]]
    rows += [("Plant composite", pl["composite"], pc["composite"], "plant_head")]
    rows += [("Influent and force main*" if k.startswith("Influent") else k, pl["areas"][k], pc["areas"][k], "plant") for k in pl["areas"]]

    y = top + 0.56
    row_h = 0.3
    plot_top = y
    for label, odor, change, kind in rows:
        head = kind.endswith("_head")
        color = BLUE if kind.startswith("weather") else NAVY
        if head:
            rect(s, x_name - 0.08, y, 8.43, row_h, TINT)
        text(s, x_name + (0 if head else 0.18), y, 2.6, row_h, label, 12, NAVY if head else INK, head)
        pct = odor["mean_percentile"]
        line(s, x_plot, y + row_h / 2, x_plot + plot_w, y + row_h / 2)
        dot = rect(s, x_plot + plot_w * pct / 100 - 0.07, y + row_h / 2 - 0.07, 0.14, 0.14, color, MSO_SHAPE.OVAL)
        dot.line.color.rgb, dot.line.width = WHITE, Pt(1.5)
        text(s, x_plot + plot_w + 0.06, y, 0.3, row_h, f"{pct:.0f}", 12, INK, head)
        text(s, x_p, y, 0.65, row_h, f"{odor['p_value']:.2f}", 12, INK, head, PP_ALIGN.RIGHT)
        text(s, x_change, y, 1.3, row_h, f"{change['unusual_percentile']:.0f}", 12, INK, head, PP_ALIGN.RIGHT)
        y += row_h
    line(s, x_plot + plot_w / 2, plot_top, x_plot + plot_w / 2, y, MUTED, 1)

    # Manhole check, set apart because the test was chosen after seeing the wind pattern
    m = r["source_comparison"]["NW manholes"]["wind_direction"]
    y += 0.1
    rect(s, x_name - 0.08, y, 8.43, row_h + 0.02, RGBColor(0xFF, 0xF4, 0xDC))
    text(s, x_name, y, 2.75, row_h, "Wind from NW manholes†", 12, NAVY, True)
    line(s, x_plot, y + row_h / 2, x_plot + plot_w, y + row_h / 2, RGBColor(0xD8, 0xCF, 0xB8))
    dot = rect(s, x_plot + plot_w * m["mean_percentile"] / 100 - 0.07, y + row_h / 2 - 0.07, 0.14, 0.14, BLUE, MSO_SHAPE.OVAL)
    dot.line.color.rgb, dot.line.width = WHITE, Pt(1.5)
    text(s, x_plot + plot_w + 0.06, y, 0.3, row_h, f"{m['mean_percentile']:.0f}", 12, NAVY, True)
    text(s, x_p, y, 0.65, row_h, f"{m['p_value']:.3f}", 12, NAVY, True, PP_ALIGN.RIGHT)
    text(s, x_change, y, 1.3, row_h, "n/a", 12, MUTED, False, PP_ALIGN.RIGHT)
    y += row_h + 0.1

    text(s, x_name, y, 7.85, 0.62, [
        "Higher means more favorable weather, or a less typical plant day. A p-value below 0.05 is the usual bar.",
        "*Added to your four process areas because of the force main. †Chosen after seeing the west-wind pattern, using a manhole position estimated from an aerial image.",
    ], 10, MUTED, anchor=MSO_ANCHOR.TOP)

    # ---- Right: reading it ----
    x, width = 8.95, 3.95
    share = r["share"]
    ws, ps = share["weather_share_pct"], share["plant_share_pct"]
    lo, hi = share["weather_share_range_pct"]
    text(s, x, 1.72, width, 0.28, "Plant vs. weather split", 14, NAVY, True)
    bar_y, bar_h, gap = 2.04, 0.34, 0.03
    weather_w = (width - gap) * ws / (ws + ps)
    for bx, bw, fill, label in [(x, weather_w, BLUE, f"Weather {ws:.0f}%"),
                                (x + weather_w + gap, width - gap - weather_w, NAVY, f"Plant {ps:.0f}%")]:
        rect(s, bx, bar_y, bw, bar_h, fill)
        text(s, bx + 0.1, bar_y, bw - 0.15, bar_h, label, 12, WHITE, True)
    text(s, x, 2.43, width, 0.72,
         f"Not a finding yet. Weather's share could be anywhere from {lo:.0f}% to {hi:.0f}%, and the fit "
         f"(R² {share['r2']:.2f}) is below what random patterns reach ({share['r2_by_chance_median']:.2f}).",
         12, INK, anchor=MSO_ANCHOR.TOP)

    line(s, x, 3.23, x + width, 3.23)
    text(s, x, 3.3, width, 0.28, "What stands out", 14, NAVY, True)
    tanks = r["source_comparison"]["Plant tanks"]["wind_direction"]
    variables = {k: v for a in pl["areas"].values() for k, v in a["variables"].items()}
    v = lambda name: f"{variables[name]['unusual_percentile']:.0f}"
    text(s, x, 3.6, width, 1.95, [
        [("Manholes: ", True), (f"wind from there scores {m['mean_percentile']:.0f} (p = {m['p_value']:.3f}), versus {tanks['mean_percentile']:.0f} from the tanks (p = {tanks['p_value']:.2f}).", False)],
        [("Fall change: ", True), (f"no process area stands out. Variables to ask about: CCT1 ammonia ({v('CCT1 ammonia')}), peak influent flow ({v('Peak influent flow')}), primary blanket ({v('Primary blanket, max depth')}), polymer ({v('Polymer use')}).", False)],
        [("Lighter wind ", True), (f"ranks {wc['parts']['Wind speed']['unusual_percentile']:.0f}, but October wind has been about the same for four years, so it is seasonal.", False)],
    ], 12, anchor=MSO_ANCHOR.TOP)

    line(s, x, 5.5, x + width, 5.5)
    text(s, x, 5.57, width, 0.28, "Next steps", 14, NAVY, True)
    text(s, x, 5.87, width, 1.0, [
        "1. Inspect and log H₂S at the NW manholes.",
        "2. Ask operators what changed in late September.",
        "3. Check traps, vents and risers in vacant units: lateral signals are outside this test.",
    ], 12, anchor=MSO_ANCHOR.TOP)

    text(s, 0.45, 6.98, 12.45, 0.36,
         "Weather is read at logged hours, plant data by day. Late-Sept column ranks the Sept 25 change against other start dates since Oct 2023. "
         "Notes record odor only when someone was present, and the local weather station is a few miles away. Internal draft.",
         10, MUTED, anchor=MSO_ANCHOR.TOP)
    deck.save(out)


if __name__ == "__main__":
    data = json.loads(Path("data/private/driver_breakdown.json").read_text(encoding="utf8"))
    build(data, Path(sys.argv[1]))
