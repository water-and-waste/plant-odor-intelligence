"use strict";

const $ = (id) => document.getElementById(id);
const TZ = "America/Los_Angeles";
const CSS = getComputedStyle(document.documentElement);
const color = (name) => CSS.getPropertyValue(name).trim();

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (ch) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
const dash = (v, suffix = "") => (v === null || v === undefined ? "—" : `${v}${suffix}`);
const mph = (mps) => (mps === null || mps === undefined ? null : Math.round(mps * 2.23694));
const CARDINALS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
const cardinal = (deg) => (deg === null || deg === undefined ? null : CARDINALS[Math.round(deg / 22.5) % 16]);
const when = (iso, opts) => new Date(iso).toLocaleString("en-US", { timeZone: TZ, ...opts });

async function getJson(url) {
  const r = await fetch(url);
  if (!r.ok) {
    const body = await r.json().catch(() => ({}));
    throw new Error(body.detail || `${url} returned ${r.status}`);
  }
  return r.json();
}

function showError(id, err) {
  $(id).innerHTML = `<p class="error">${esc(err.message)}</p>`;
}

function table(headers, rows) {
  const head = headers.map((h) => `<th class="${h.num ? "num" : ""}">${esc(h.label)}</th>`).join("");
  const body = rows.map((row) => `<tr>${headers.map((h) =>
    `<td class="${h.num ? "num" : ""}">${esc(h.value(row))}</td>`).join("")}</tr>`).join("");
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

/* ---------- tooltip ---------- */
const tip = $("tooltip");
function showTip(html, x, y) {
  tip.innerHTML = html;
  tip.hidden = false;
  const w = tip.offsetWidth;
  tip.style.left = `${Math.min(x + 14, window.innerWidth - w - 8)}px`;
  tip.style.top = `${y + 14}px`;
}
const hideTip = () => { tip.hidden = true; };

/* ---------- charts: a thin line chart and a thin column chart ---------- */
function niceTicks(min, max, count) {
  const out = [];
  for (let i = 0; i <= count; i++) out.push(min + ((max - min) * i) / count);
  return out;
}

function lineChart(el, points, { min, max, height = 150, bands = [], ticks = 2, unit = "" }) {
  const width = Math.max(el.clientWidth || 300, 240);
  const pad = { l: 30, r: 10, t: 8, b: 22 };
  const iw = width - pad.l - pad.r;
  const ih = height - pad.t - pad.b;
  const n = points.length;
  const x = (i) => pad.l + (n <= 1 ? 0 : (i / (n - 1)) * iw);
  const y = (v) => pad.t + ih - ((v - min) / (max - min)) * ih;

  let path = "";
  let open = false;
  points.forEach((p, i) => {
    if (p.v === null) { open = false; return; }
    path += `${open ? "L" : "M"}${x(i).toFixed(1)} ${y(p.v).toFixed(1)}`;
    open = true;
  });

  const grid = niceTicks(min, max, ticks).map((t) =>
    `<line x1="${pad.l}" x2="${width - pad.r}" y1="${y(t)}" y2="${y(t)}" stroke="${color("--grid")}"/>
     <text class="axis-text" x="${pad.l - 6}" y="${y(t) + 4}" text-anchor="end">${Math.round(t)}</text>`).join("");
  const bandLines = bands.map((b) =>
    `<line x1="${pad.l}" x2="${width - pad.r}" y1="${y(b.value)}" y2="${y(b.value)}" stroke="${color("--muted")}"/>
     <text class="axis-text" x="${pad.l + 4}" y="${y(b.value) - 3}">${esc(b.label)}</text>`).join("");

  const midnights = points.map((p, i) => ({ p, i })).filter(({ p }) => when(p.t, { hour: "numeric", hour12: false }) === "24" || when(p.t, { hour: "numeric", hour12: false }) === "00");
  const xTicks = midnights.map(({ p, i }) =>
    `<text class="axis-text" x="${x(i)}" y="${height - 6}" text-anchor="middle">${esc(when(p.t, { weekday: "short" }))}</text>`).join("");

  const last = [...points].reverse().find((p) => p.v !== null);
  const lastI = last ? points.lastIndexOf(last) : -1;
  el.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Line chart">
    ${grid}${bandLines}${xTicks}
    <path d="${path}" fill="none" stroke="${color("--blue")}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
    ${last ? `<circle cx="${x(lastI)}" cy="${y(last.v)}" r="4" fill="${color("--blue")}" stroke="#fff" stroke-width="2"/>` : ""}
    <line class="cross" y1="${pad.t}" y2="${pad.t + ih}" stroke="${color("--muted")}" visibility="hidden"/>
    <rect x="${pad.l}" y="0" width="${iw}" height="${height}" fill="transparent"/></svg>`;

  const svg = el.querySelector("svg");
  const cross = svg.querySelector(".cross");
  svg.addEventListener("mousemove", (e) => {
    const box = svg.getBoundingClientRect();
    const sx = ((e.clientX - box.left) / box.width) * width;
    const i = Math.max(0, Math.min(n - 1, Math.round(((sx - pad.l) / iw) * (n - 1))));
    cross.setAttribute("x1", x(i));
    cross.setAttribute("x2", x(i));
    cross.setAttribute("visibility", "visible");
    showTip(`${esc(when(points[i].t, { weekday: "short", hour: "numeric" }))}<br><b>${esc(dash(points[i].v, unit))}</b>`, e.clientX, e.clientY);
  });
  svg.addEventListener("mouseleave", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
}

function columnChart(el, rows, { max, height = 190, reference = null, tipText, emphasis = () => false }) {
  const width = Math.max(el.clientWidth || 300, 240);
  const pad = { l: 30, r: 8, t: 18, b: 24 };
  const iw = width - pad.l - pad.r;
  const ih = height - pad.t - pad.b;
  const slot = iw / rows.length;
  const bar = Math.min(24, slot - 2);
  const y = (v) => pad.t + ih - (v / max) * ih;

  const grid = niceTicks(0, max, 2).map((t) =>
    `<line x1="${pad.l}" x2="${width - pad.r}" y1="${y(t)}" y2="${y(t)}" stroke="${color("--grid")}"/>
     <text class="axis-text" x="${pad.l - 6}" y="${y(t) + 4}" text-anchor="end">${Math.round(t)}</text>`).join("");
  const ref = reference === null ? "" :
    `<line x1="${pad.l}" x2="${width - pad.r}" y1="${y(reference.value)}" y2="${y(reference.value)}" stroke="${color("--muted")}"/>
     <text class="axis-text" x="${width - pad.r}" y="${y(reference.value) - 3}" text-anchor="end">${esc(reference.label)}</text>`;

  const skip = slot < 34 ? 2 : 1;
  const bars = rows.map((r, i) => {
    const cx = pad.l + slot * i + slot / 2;
    const h = Math.max(0, ih - (y(r.value) - pad.t));
    const top = pad.t + ih - h;
    const radius = Math.min(4, h, bar / 2);
    const left = cx - bar / 2;
    const d = h <= 0 ? "" :
      `M${left} ${pad.t + ih}V${top + radius}Q${left} ${top} ${left + radius} ${top}H${left + bar - radius}Q${left + bar} ${top} ${left + bar} ${top + radius}V${pad.t + ih}Z`;
    const label = i % skip === 0
      ? `<text class="axis-text" x="${cx}" y="${height - 7}" text-anchor="middle">${esc(r.label)}</text>` : "";
    const note = r.note ? `<text class="chart-label" x="${cx}" y="${Math.max(top - 5, 11)}" text-anchor="middle">${esc(r.note)}</text>` : "";
    return `<g data-i="${i}"><rect x="${pad.l + slot * i}" y="0" width="${slot}" height="${height}" fill="transparent"/>
      <path d="${d}" fill="${emphasis(r) ? color("--navy") : color("--blue")}"/>${label}${note}</g>`;
  }).join("");

  el.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Column chart">${grid}${ref}${bars}</svg>`;
  el.querySelectorAll("g[data-i]").forEach((g) => {
    const r = rows[Number(g.dataset.i)];
    g.addEventListener("mousemove", (e) => showTip(tipText(r), e.clientX, e.clientY));
    g.addEventListener("mouseleave", hideTip);
  });
}

/* ---------- Conditions now ---------- */
let leafletMap = null;

function renderContributions(n) {
  const dir = n.wind_direction_deg === null
    ? "Calm or variable, so no direction points"
    : `From ${cardinal(n.wind_direction_deg)} (${n.wind_direction_deg}°). Full points when wind comes from the plant, ${n.plant_wind_range_deg[0]}° to ${n.plant_wind_range_deg[1]}°.`;
  const rows = [
    { key: "wind_direction_pts", name: "Wind direction", reading: dir },
    { key: "wind_speed_pts", name: "Wind speed", reading: `${dash(mph(n.wind_speed_mps), " mph")}. Lighter wind dilutes odor less.` },
    { key: "humidity_pts", name: "Humidity", reading: `${dash(n.relative_humidity_pct, "%")} relative humidity` },
    { key: "rain_pts", name: "Precipitation", reading: `${dash(n.rain_24h_in, " in")} of rain in the last 24 hours. Rain can only reduce the score.` },
  ];
  $("contributions").innerHTML = rows.map((r) => {
    const max = n.maximum_points[r.key];
    const value = n[r.key] ?? 0;
    const shown = r.key === "rain_pts"
      ? `${value === 0 ? "0" : value.toFixed(1)} of −${max}`
      : `+${value.toFixed(1)} of ${max}`;
    const width = Math.min(100, (Math.abs(value) / max) * 100);
    return `<div class="contrib">
      <div class="contrib-head"><span>${esc(r.name)}</span><span class="contrib-pts">${esc(shown)}</span></div>
      <div class="contrib-reading">${esc(r.reading)}</div>
      <div class="meter" role="img" aria-label="${esc(r.name)}: ${esc(shown)} points"><i style="width:${width}%"></i></div>
    </div>`;
  }).join("") + `<div class="contrib-total"><span>Weather composite</span><span class="contrib-pts">${esc(n.composite)}</span></div>`;
}

async function renderNow() {
  try {
    const n = await getJson("/api/now");
    $("compositeValue").textContent = Math.round(n.composite);
    const badge = $("compositeLevel");
    badge.textContent = n.level;
    badge.className = `badge ${n.level}`;
    const time = when(n.time_utc, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    $("scoreTime").textContent = `${n.station} reading for ${time}` +
      (n.stale ? `. This reading is ${n.age_hours} hours old.` : "");
    renderContributions(n);
  } catch (err) {
    showError("contributions", err);
    $("compositeLevel").textContent = "Unavailable";
  }
}

async function renderMap() {
  try {
    const m = await getJson("/api/map");
    if (!leafletMap) {
      leafletMap = L.map("map", { scrollWheelZoom: false });
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19, attribution: "&copy; OpenStreetMap contributors",
      }).addTo(leafletMap);
    }
    const siteBounds = L.latLngBounds([...m.building_points.map((p) => [p.lat, p.lon]), [m.plant.lat, m.plant.lon]]);
    leafletMap.fitBounds(siteBounds.pad(0.15));
    const footprint = L.geoJSON(m.footprint, {
      style: (f) => ({ color: f.properties.color, weight: 1, fillColor: f.properties.color, fillOpacity: f.properties.fill_opacity }),
    }).addTo(leafletMap);
    L.polyline(m.building_points.map((p) => [p.lat, p.lon]), { color: color("--navy"), weight: 6, opacity: 0.55 }).addTo(leafletMap);
    const icon = (cls, text, size) => L.divIcon({ className: "", html: `<div class="${cls}" style="width:${size}px;height:${size}px">${text}</div>`, iconSize: [size, size] });
    L.marker([m.building.lat, m.building.lon], { icon: icon("marker-building", "B", 24), title: m.building.name })
      .bindPopup(`<b>${esc(m.building.name)}</b>`).addTo(leafletMap)
      .bindTooltip(esc(m.building.name), { permanent: true, direction: "right", offset: [12, 0] });
    L.marker([m.plant.lat, m.plant.lon], { icon: icon("marker-plant", "P", 24), title: m.plant.name })
      .bindPopup(`<b>${esc(m.plant.name)}</b>`).addTo(leafletMap)
      .bindTooltip(esc(m.plant.name), { permanent: true, direction: "right", offset: [12, 0] });

    if (m.footprint.features.length) leafletMap.fitBounds(siteBounds.extend(footprint.getBounds()).pad(0.15));

    const p = m.footprint.properties;
    $("mapNote").textContent = `The center of the complex is ${m.distance_m} m from the plant's NW manholes. ` +
      `Footprint mode: ${p.mode}, reaching about ${p.reach_m} m (${p.stability_text}). ` +
      "It shows wind transport from the plant only, not laterals or sewer sources. " +
      "The NW manholes are treated as the plant's odor source, at a position estimated from an aerial image.";
  } catch (err) {
    showError("mapNote", err);
  }
}

async function renderHistory() {
  try {
    const rows = await getJson("/api/history?hours=72");
    const series = (key) => rows.map((r) => ({ t: r.time_utc, v: r[key] }));
    const now = await getJson("/api/now");
    lineChart($("chartComposite"), series("composite"), {
      min: 0, max: 100, height: 200, ticks: 2,
      bands: [{ value: now.bands.high, label: "High" }, { value: now.bands.moderate, label: "Moderate" }],
    });
    const m = now.maximum_points;
    lineChart($("chartDirection"), series("wind_direction_pts"), { min: 0, max: m.wind_direction_pts, unit: " pts" });
    lineChart($("chartSpeed"), series("wind_speed_pts"), { min: 0, max: m.wind_speed_pts, unit: " pts" });
    lineChart($("chartHumidity"), series("humidity_pts"), { min: 0, max: m.humidity_pts, unit: " pts" });
    lineChart($("chartRain"), series("rain_pts"), { min: -m.rain_pts, max: 0, unit: " pts" });
    $("tableHistory").innerHTML = table([
      { label: "Hour", value: (r) => when(r.time_utc, { month: "short", day: "numeric", hour: "numeric" }) },
      { label: "Composite", num: true, value: (r) => dash(r.composite) },
      { label: "Direction", num: true, value: (r) => dash(r.wind_direction_pts) },
      { label: "Speed", num: true, value: (r) => dash(r.wind_speed_pts) },
      { label: "Humidity", num: true, value: (r) => dash(r.humidity_pts) },
      { label: "Rain", num: true, value: (r) => dash(r.rain_pts) },
      { label: "Wind from", num: true, value: (r) => dash(r.wind_direction_deg, "°") },
      { label: "Wind mph", num: true, value: (r) => dash(mph(r.wind_speed_mps)) },
      { label: "RH %", num: true, value: (r) => dash(r.relative_humidity_pct) },
    ], [...rows].reverse());
  } catch (err) {
    showError("chartComposite", err);
  }
}

/* ---------- Weather vs. odor ---------- */
const pct = (t) => (t.mean_percentile === null ? "—" : `${t.mean_percentile}`);
function ordinal(value) {
  const n = Math.round(value);
  const tens = n % 100;
  const suffix = tens >= 11 && tens <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th");
  return `${n}${suffix}`;
}

function renderFindings(v, logData) {
  const street = v.groups.outdoor;
  const scan = v.direction_scan;
  const oct = v.monthly.find((m) => m.month === "2026-10");
  const sep = v.monthly.find((m) => m.month === "2026-09");
  const octPrior = v.monthly.find((m) => m.month === "2025-10");
  const cards = [];

  if (street) {
    const c = street.composite;
    cards.push([c.p_value < 0.05 ? "Street odors fall in higher-scoring hours" : "The composite does not clearly track the street odors",
      `${street.observations} street and grounds notes across ${c.days} days average the ${ordinal(c.mean_percentile)} percentile for their clock hour (p = ${c.p_value}). 50 would mean no link.`]);
  }
  if (scan.best) {
    const [lo, hi] = v.plant_wind_range_deg;
    const fromPlant = scan.best.wind_from_deg >= lo - 22.5 && scan.best.wind_from_deg <= hi + 22.5;
    cards.push([`Those notes favor wind from the ${scan.best.label}` + (fromPlant ? ", the plant's direction" : ""),
      `Wind from the ${scan.best.label} ranks at the ${ordinal(scan.best.mean_percentile)} percentile (adjusted p = ${scan.adjusted_p_value}). The plant lies ${lo}° to ${hi}° from the complex. ` +
      (fromPlant
        ? "This fits odor from the force main and gravity sewer manholes on the plant's northwest side."
        : "That points away from the plant and toward another source in that direction.")]);
  }
  if (oct && sep && octPrior) {
    cards.push(["Weather does not explain the fall increase",
      `Reports rose to ${oct.resident_reports} in October, yet the composite averaged ${oct.mean_composite}, below September (${sep.mean_composite}) and October 2025 (${octPrior.mean_composite}). ` +
      "That points toward a change in the plant, collection system or building, or in how reports were collected. Daily plant data has not pinned down a cause."]);
  }
  const building = logData.residents.filter((r) => r.source_class === "building_signal").length;
  cards.push(["The log contains building-source signals",
    `${logData.vacant_units.length} vacant units smell, and ${building} resident reports mention closed windows, vents or tap water. ` +
    "This fits your lateral suspicion but does not prove it. Trap, vent and riser inspections could."]);
  cards.push(["These results are early",
    `The hourly tests rest on ${v.observations.length} timed notes from one month, all written when someone noticed odor, using a weather station a few miles away. ` +
    `${v.level_counts.Low} notes fell in Low hours, ${v.level_counts.Moderate} in Moderate and ${v.level_counts.High} in High.`]);

  $("findings").innerHTML = cards.map(([h, p]) =>
    `<div class="finding"><h3>${esc(h)}</h3><p>${esc(p)}</p></div>`).join("");
}

async function renderEvidence() {
  try {
    const [v, logData, survey] = await Promise.all([getJson("/api/validation"), getJson("/api/log"), getJson("/api/survey")]);
    if (!v.available) { $("findings").innerHTML = `<p class="error">${esc(v.reason)}</p>`; return; }
    renderFindings(v, logData);

    const [plantLo, plantHi] = v.plant_wind_range_deg;
    const isPlant = (s) => s.wind_from_deg >= plantLo - 22.5 && s.wind_from_deg <= plantHi + 22.5;
    const scanRows = v.direction_scan.sectors.map((s) => ({
      label: s.label, value: s.mean_percentile, wind: s.wind_from_deg,
      note: isPlant(s) ? "Plant" : "",
      highest: s === v.direction_scan.best,
    }));
    columnChart($("chartScan"), scanRows, {
      max: 100, height: 220, reference: { value: 50, label: "Typical" },
      emphasis: (r) => r.wind === v.direction_scan.best.wind_from_deg,
      tipText: (r) => `Wind from ${esc(r.label)}<br><b>${ordinal(r.value)} percentile</b>`,
    });
    $("tableScan").innerHTML = table([
      { label: "Wind from", value: (r) => `${r.label} (${r.wind}°)` },
      { label: "Mean percentile", num: true, value: (r) => r.value },
      { label: "Note", value: (r) => [r.note === "Plant" ? "Toward the plant" : "", r.highest ? "Highest" : ""].filter(Boolean).join(", ") },
    ], scanRows);

    const measures = [["composite", "Composite"], ["wind_direction_pts", "Direction"], ["wind_speed_pts", "Speed"], ["humidity_pts", "Humidity"], ["rain_pts", "Rain"]];
    const groupRows = Object.entries(v.groups).map(([k, g]) => ({ key: k, ...g }));
    $("tableGroups").innerHTML = table([
      { label: "Source evidence", value: (r) => logData.class_labels[r.key] || r.key },
      { label: "Notes", num: true, value: (r) => r.observations },
      { label: "Days", num: true, value: (r) => r.composite.days },
      ...measures.map(([k, label]) => ({ label, num: true, value: (r) => pct(r[k]) })),
      { label: "Composite p", num: true, value: (r) => dash(r.composite.p_value) },
    ], groupRows);

    const monthLabel = (m) => new Date(`${m}-15T12:00:00Z`).toLocaleString("en-US", { month: "short", timeZone: "UTC" });
    const monthly = v.monthly.map((m) => ({ ...m, label: monthLabel(m.month) }));
    columnChart($("chartReports"), monthly.map((m) => ({ label: m.label, value: m.resident_reports, month: m.month })), {
      max: Math.max(4, ...monthly.map((m) => m.resident_reports)),
      tipText: (r) => `${esc(r.month)}<br><b>${r.value} reports</b>`,
    });
    columnChart($("chartMonthly"), monthly.map((m) => ({ label: m.label, value: m.mean_composite, month: m.month })), {
      max: 100, tipText: (r) => `${esc(r.month)}<br><b>Composite ${r.value}</b>`,
    });
    $("tableMonthly").innerHTML = table([
      { label: "Month", value: (r) => r.month },
      { label: "Resident reports", num: true, value: (r) => r.resident_reports },
      { label: "Mean composite", num: true, value: (r) => r.mean_composite },
      { label: "Hours High %", num: true, value: (r) => r.share_high_pct },
      { label: "Wind m/s", num: true, value: (r) => r.mean_wind_mps },
      { label: "RH %", num: true, value: (r) => r.mean_humidity_pct },
      { label: "Rain in", num: true, value: (r) => r.rain_in },
    ], monthly);

    if (survey.available && survey.days.length) {
      const slots = survey.days[0].slots;
      const rows = survey.days.flatMap((d) => [
        { date: d.date, group: "Perimeter average", values: d.perimeter_avg_ppm },
        { date: d.date, group: "Critical-site average", values: d.critical_avg_ppm },
      ]);
      $("tableSurvey").innerHTML = table([
        { label: "Date", value: (r) => r.date },
        { label: "Sites", value: (r) => r.group },
        ...slots.map((s, i) => ({ label: s, num: true, value: (r) => dash(r.values[i]) })),
      ], rows);
    } else {
      $("tableSurvey").innerHTML = '<p class="muted">Survey file not found.</p>';
    }
  } catch (err) {
    showError("findings", err);
  }
}

/* ---------- Odor log ---------- */
async function renderLog() {
  try {
    const [d, v] = await Promise.all([getJson("/api/log"), getJson("/api/validation").catch(() => null)]);
    if (!d.available) { $("logTiles").innerHTML = `<p class="error">${esc(d.reason)}</p>`; return; }
    const timed = d.staff.filter((s) => s.start_local);
    const daily = d.staff.filter((s) => s.recurring_daily);
    const tiles = [
      [d.residents.length, "Resident reports"],
      [timed.length, "Timed staff notes"],
      [daily.length, "Recurring “daily” notes"],
      [d.vacant_units.length, "Vacant units with odor"],
      [new Set(d.residents.map((r) => r.unit)).size, "Units reporting"],
    ];
    $("logTiles").innerHTML = tiles.map(([value, label]) =>
      `<div class="tile"><div class="value">${esc(value)}</div><div class="label">${esc(label)}</div></div>`).join("");

    const entries = [...d.residents, ...d.staff];
    const total = entries.length;
    const classes = Object.keys(d.class_labels).map((k) => ({
      key: k, label: d.class_labels[k],
      residents: d.residents.filter((r) => r.source_class === k).length,
      staff: d.staff.filter((s) => s.source_class === k).length,
    }));
    $("classBars").innerHTML = classes.map((c) => {
      const n = c.residents + c.staff;
      return `<div class="class-row"><span>${esc(c.label)}</span>
        <div class="meter" role="img" aria-label="${esc(c.label)}: ${n} of ${total} entries"><i style="width:${(n / total) * 100}%"></i></div>
        <span class="num">${c.residents} resident, ${c.staff} staff</span></div>`;
    }).join("");

    const obs = v && v.available ? v.observations : [];
    $("tableStaff").innerHTML = table([
      { label: "Date", value: (r) => r.date },
      { label: "Time", value: (r) => r.time_text },
      { label: "Where", value: (r) => r.evidence },
      { label: "Source evidence", value: (r) => d.class_labels[r.source_class] },
      { label: "Composite", num: true, value: (r) => r.composite },
      { label: "Wind from", num: true, value: (r) => (r.wind_from_deg === null ? "Calm" : `${cardinal(r.wind_from_deg)} ${r.wind_from_deg}°`) },
      { label: "Wind mph", num: true, value: (r) => mph(r.wind_mps) },
      { label: "RH %", num: true, value: (r) => r.humidity_pct },
      { label: "Rain 24h in", num: true, value: (r) => r.rain_24h_in },
    ], obs);
    $("dailyNote").textContent = daily.length
      ? `Also logged as recurring: ${daily.map((s) => `${s.time_text} (${s.evidence.toLowerCase()})`).join(" and ")}. These have no dates, so they are left out of the tests.`
      : "";

    $("tableResidents").innerHTML = table([
      { label: "Filed", value: (r) => r.date },
      { label: "Unit", value: (r) => r.unit },
      { label: "Source evidence", value: (r) => d.class_labels[r.source_class] },
      { label: "Why", value: (r) => r.evidence },
      { label: "Timing mentioned", value: (r) => r.time_hint || "—" },
    ], d.residents);

    const stacks = d.stacks.filter((s) => s.units.length > 1);
    $("tableStacks").innerHTML = table([
      { label: "Possible stack", value: (r) => r.stack },
      { label: "Units", value: (r) => r.units.join(", ") },
      { label: "Resident reports", num: true, value: (r) => r.reports },
      { label: "Vacant with odor", value: (r) => r.vacant_units.join(", ") || "—" },
    ], stacks);
  } catch (err) {
    showError("logTiles", err);
  }
}

function renderSiteMap() {
  const img = $("siteMap");
  img.addEventListener("error", () => { $("siteMapCard").hidden = true; });
  img.src = "/api/site-map";
}

/* ---------- navigation ---------- */
const rendered = new Set();
function showView(name) {
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === name));
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  if (name === "now" && leafletMap) leafletMap.invalidateSize();
  // Charts measure their container, so draw a section the first time it is visible.
  if (name === "evidence" && !rendered.has(name)) { rendered.add(name); renderEvidence(); }
  if (name === "log" && !rendered.has(name)) { rendered.add(name); renderLog(); }
}
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => {
  history.replaceState(null, "", `#${b.dataset.view}`);
  showView(b.dataset.view);
}));

async function renderCaveat() {
  try {
    const v = await getJson("/api/validation");
    if (v.available) {
      $("scoreCaveat").textContent =
        `This score covers weather only and has not been shown to predict odor at the building. ` +
        `${v.level_counts.Low + v.level_counts.Moderate} of ${v.observations.length} timed staff notes came in Low or Moderate hours, so a low score does not rule out odor.`;
      return;
    }
  } catch (_) { /* the plain caveat below still applies */ }
  $("scoreCaveat").textContent = "This score covers weather only and has not been shown to predict odor at the building.";
}

renderSiteMap();
renderNow();
renderMap();
renderHistory();
renderCaveat();
const initial = location.hash.slice(1);
if (["evidence", "log"].includes(initial)) showView(initial);
setInterval(() => { renderNow(); renderHistory(); }, 10 * 60 * 1000);
