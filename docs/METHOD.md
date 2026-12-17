# Method

This file describes the method only. Result numbers come from the private odor log, so they
appear in the running dashboard and the deck, not in this repo. The deck scripts do contain
headline wording that describes the conclusions, such as slide titles.

## Weather composite

The composite is a plain sum, so it can always be split into its parts:

| Contribution | Points | How it is scored |
|---|---|---|
| Wind direction | 0 to 40 | Full when wind blows straight from the plant's NW manholes to the northwest end, center or southeast end of the complex, falling with the cosine of the angle to the nearest of those, and 0 at 90° or more off all of them. Calm or variable air earns 0. |
| Wind speed | 0 to 35 | Full at or below 1 m/s, decaying exponentially as wind strengthens. |
| Humidity | 0 to 25 | 0 at or below 40%, rising evenly to full at 90%. |
| Precipitation | 0 to −20 | Reduces the score in step with 24-hour rain, reaching the full reduction at 0.25 in. |

Levels: Low below 40, Moderate from 40, High from 65.

**These values are engineering judgment, not fitted to data.** The log has too few timed
entries to fit them. All of them are in `app/config.py`. Assuming that rain lowers odor is
the least certain choice, since rain can also disturb sewers.

The composite covers weather only. It knows nothing about plant operations or the
building's plumbing. A low score does not rule out odor.

## Source evidence labels

`app/services/odor_log.py` labels each entry from its wording:

| Label | Examples |
|---|---|
| Street or grounds | Adjacent street, around the property, a resident describing odor from outside |
| Garage, hallway or rooftop | Mixed spaces. Rooftops are here because plumbing vents discharge there. |
| Indoor, building-source signal | Vacant units, odor with windows closed, changes after vent work, tap water odor |
| Indoor, source unclear | Everything else reported inside a unit |

The labels are leads, not findings. Outdoor air can reach a unit through HVAC, a lateral can
vent outdoors, and a street odor can come from a sewer in the street.

## Testing the composite

Only staff notes with both a date and a time are tested. Resident reports have filing dates
but no odor times, and "daily" notes have no dates.

Staff note odors while they are on site, so timestamps follow work schedules as well as odor.
Two choices keep that from creating a false signal:

1. Each observed hour is ranked only against the same clock hour within 30 days either side.
2. The p-value comes from sliding each observation day to a random other date and keeping its
   clock hours. Notes from the same day move together, so one smelly day logged five times
   counts as one day.

The direction scan ranks eight wind directions with the plant's bearing set aside. Because the
best of eight looks better than it should, its p-value is adjusted: each random shift is
scored by its own best direction.

## Log summaries

`analysis/log_summaries.py` looks at the two parts of the log separately.

- **October staff notes:** weather at the logged hour, plus how it changed over the prior three
  hours, against the same clock hour on other days.
- **Resident complaints:** each calendar day gets its mean, max, min, range, IQR and standard
  deviation, plus shifts between night, morning, afternoon and evening. Direction uses circular
  statistics. Filing dates are not odor dates, so the day before and three days before are tested too.

Each table has many metrics, so each p-value has an adjusted version: how often the strongest metric
in the table is at least that extreme when dates are shifted at random. A metric should clear the
adjusted p-value, and hold when the dates are lagged, before it is treated as a finding.

## Contributions by day

`analysis/day_contributions.py` is adapted from the driver method of an earlier sensor-based odor nowcast: a regularized
logistic model where a contribution is the coefficient times how far the day sits from typical.
Inputs are percentile anomalies against days within 30 days, which removes season. Each month is
scored by a model trained on the other months. A day's p-value is the share of non-odor days scoring
at least as high under that day's model. The AUC is checked by rolling the odor days around the
calendar and refitting. If the AUC is near 0.5, the contributions only describe those days and don't
explain them.

### How this compares with the sensor-based tool

The same: the model type and settings (C = 0.03, balanced classes), the bar formula, and the
weather and plant split, which adds signed contributions within each group and then drops a negative
group. A day where both groups are negative has no split.

Different:

- **Target:** a logged odor day, because this site has no H2S sensors. The sensor-based tool predicts a sensor
  reading of 20 ppb or more in the next 3 hours.
- **Inputs:** four weather scores and five plant-area scores by day, as percentile anomalies.
  The sensor-based tool uses about 30 standardized weather and H2S features every 15 minutes.
- **Bars and shares:** these come from the held-out months. The sensor-based tool's driver shares use a model
  fit on all history, so this site's check is stricter.
- **Composite weights:** these are fixed judgment values. The sensor-based tool's live score learns its weights
  from H2S readings. The composite is closer to the sensor-based tool's unused prototype.

### What sets bar size

A bar is the model coefficient times the day's percentile anomaly. Each area's score is an average
of its variables, then ranked, so every piece has the same spread however many variables it has.
That removes the direct effect of variable count, but not all of it: an area with more variables
has more chances to carry a useful or chance signal, and which variables are measured still shapes
each score. `analysis/contribution_bias.py` tests this by giving every area the same number of
randomly chosen variables, by merging primary and secondary, and by checking how closely they track.

## Known limits

- There are only a few weeks of timed notes, and all are positive reports, so nothing records
  when odor was absent.
- The local weather station is a few miles from the site, and local wind can differ, especially near the building
  courtyard and in light air. The station reports calm or variable wind for many hours.
- The plant's odor source is treated as the NW manholes, where the force main and gravity sewer
  arrive, based on plant knowledge. Their position and the complex's are read from an aerial image.
- Reports depend on occupancy and on how the log is kept. Resident dates are filing dates.
- The footprint draws wind transport from the plant only. It is not a dispersion model.

## Plant vs. weather breakdown

`analysis/driver_breakdown.py` compares weather with plant data, whose variables for each process
area were chosen before testing. WIMS hourly data ends in February 2026, so plant data is read by
day. A process area's daily score is how far its variables sit from their trailing 30-day medians,
ignoring direction, because the link to odor could run either way. Distance is divided by the
variable's recent spread, with a minimum of its usual recording step or 10% of its spread without
the top and bottom 1% of readings. That stops one recorded unit on a coarse variable, like polymer
use, from reaching the maximum score, and stops a few extreme readings, as in SVI, from flattening
every other day.

- **October odor days:** each driver's percentile on days with ambient odor notes. The plant p-value
  slides the whole set of days together by up to 180 days, because plant readings are similar from
  day to day.
- **Late-September change:** the size of the Sept 25 change ranked against the same comparison at
  every other start date since October 2023. This compares across seasons, so a normal seasonal
  shift can rank high.
- **Split:** Shapley shares of R-squared across 31 October days, with a bootstrap range and the
  R-squared random day patterns reach. With nine predictors, chance alone produces a large fit,
  so the split should not be read as a result unless the fit clearly beats chance.
- **Source check:** repeats the wind tests with the source moved from the NW manholes to the process
  tanks, to show how much the source position matters.
