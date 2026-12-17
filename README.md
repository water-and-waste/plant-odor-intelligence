# Plant Odor Intelligence

A dashboard for odor at a local multiple-residential building next to a California water reclamation plant.
It shows how favorable the weather is for plant odor reaching the building, and tests that
score against the building odor log. There are no H2S sensors, so it does not predict
concentrations.

## Run it

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open http://127.0.0.1:8000. Run the tests with `.venv\Scripts\python -m pytest`.

Copy `.env.example` to `.env` and set `SITE_LAT`, `SITE_LON` and `WEATHER_STATION_ID`. The
coordinates in this public copy are placeholders, and no weather station is set.

Keep it bound to `127.0.0.1`. The app has no login, and it shows unit numbers from the log.

## The odor log stays out of this repo

The log contains staff names, medical details and legal matters. The app reads it from
`ODOR_LOG_PATH`, which defaults to `data/private/odor_log.xlsx`.
`.gitignore` blocks Excel files, PowerPoint decks and `data/private/`. The API returns source
labels, dates and unit numbers, never names, narrative text or dollar amounts. Tests use invented
records only.

## How this differs from the sensor-based tool

This repo started from the approach of an earlier sensor-based odor tool, but it answers a different question.

| | Sensor-based tool | This project |
|---|---|---|
| **Odor evidence** | H2S sensors | Complaint and staff log; no sensors |
| **What the model targets** | H2S of 20 ppb or more in the next 3 hours | Whether a day has a log entry |
| **Weather** | Its own station | Local weather station, a few miles from the site |
| **Time step** | 15 minutes | Hourly weather; daily plant data and model |
| **Model inputs** | About 30 standardized weather and H2S features | Four weather scores and five plant-area scores, as percentile anomalies |
| **Risk score** | Learned from H2S readings | Fixed engineering-judgment points |
| **Driver shares** | Model fit on all history | Models trained on the other months |

The same logistic settings, bar formula and weather and plant grouping are used. Details are in
[docs/METHOD.md](docs/METHOD.md#how-this-compares-with-the-sensor-based-tool).

## Data

| Source | Use | Status |
|---|---|---|
| Local weather station (Iowa Environmental Mesonet archive, National Weather Service for recent hours) | Composite score | Live |
| Building odor log | Source labels and testing the composite | Local file |
| Plant H2S odor survey | Reference table only; never scored | Local file |
| California plant daily data (WIMS) | Plant vs. weather breakdown in `analysis/` | Numeric copy in `data/plant/`, not yet on the dashboard |
| Collection system sites | Planned footprint sources | Not mapped |
| Hand-marked building plan | Shown on the Odor log tab | Local file at `data/private/site_map.png`, gitignored |

## Plant data in this repo

`data/plant/` holds daily WIMS readings from 1997 on, as `VarID, DateTime, Value`, plus each
variable's location, name, units, type and statistic. The analysis uses it unless `WIMS_DATA_DIR`
points to a full pull. Plant and place names in the variable list are generalized.

It leaves out `TextValue`, which can hold names such as who collected a sample, along with text-type
variables, SCADA tags, and the hourly, 15-minute and workbook files. `Value` keeps WIMS's coding: ND
is stored as 0 or a reporting limit, and Light/Medium/Heavy as 1/2/3.

To refresh it from a new pull:

```powershell
.venv\Scripts\python -m analysis.export_plant_data "<WIMS pull folder>"
```

## Plant vs. weather breakdown

```powershell
.venv\Scripts\python -m analysis.driver_breakdown
.venv\Scripts\python -m analysis.build_summary_slide "<output>.pptx"
```

The three-slide log summary with speaker notes (October time stamps, resident complaint days, contributions by day):

```powershell
.venv\Scripts\python -m analysis.log_summaries
.venv\Scripts\python -m analysis.day_contributions
.venv\Scripts\python -m analysis.contribution_bias
.venv\Scripts\python -m analysis.build_log_deck "<output>.pptx"
```

Results go to the gitignored `data/private/` folder because they derive from the private log. The
deck also needs `data/private/deck_log_facts.json`, which holds a few facts read by hand from the
log's free text (`report_duration`, `date_conflict` and `lateral_signals`).

See [docs/METHOD.md](docs/METHOD.md) for how the score and the tests work and what they can't show.
