import numpy as np
import pandas as pd
import pytest

from analysis import driver_breakdown as db


def daily(values, start="2024-01-01"):
    return pd.Series(values, index=pd.date_range(start, periods=len(values), freq="D"), dtype=float)


def test_abnormality_flags_a_spike_in_either_direction():
    rng = np.random.default_rng(0)
    base = 10 + rng.normal(0, 0.5, 200)
    up, down = base.copy(), base.copy()
    up[150], down[150] = 30, -10
    assert db.abnormality(daily(up)).iloc[150] == db.Z_CLIP
    assert db.abnormality(daily(down)).iloc[150] == db.Z_CLIP
    assert db.abnormality(daily(base)).iloc[150] < db.Z_CLIP


def test_one_recorded_unit_on_a_coarse_variable_stays_below_the_maximum():
    values = np.full(200, 5.0)
    values[::40] = 6.0    # a little long-run variation, recorded in whole units
    values[150] = 4.0
    z = db.abnormality(daily(values)).iloc[150]
    assert z == pytest.approx(1.0)


def test_a_few_extreme_readings_do_not_flatten_other_days():
    rng = np.random.default_rng(4)
    values = 100 + rng.normal(0, 5, 400)
    values[[50, 250]] = 500_000    # entry errors like those seen in SVI
    values[300] = 130
    assert db.abnormality(daily(values)).iloc[300] > 3


def test_step_measures_change_in_before_period_sd_units():
    rng = np.random.default_rng(1)
    s = daily(np.r_[rng.normal(10, 1, 100), rng.normal(13, 1, 100)])
    when = s.index[100]
    assert db.step(s, when) == pytest.approx(3, abs=0.6)


def test_step_needs_enough_data():
    s = daily(np.full(20, 1.0))
    assert db.step(s, s.index[10]) is None


def test_shapley_shares_sum_to_total_r2():
    rng = np.random.default_rng(2)
    X = rng.normal(size=(60, 4))
    y = X[:, 0] * 2 + X[:, 1] + rng.normal(size=60)
    shares, total = db.shapley_shares(y, X)
    assert shares.sum() == pytest.approx(total)
    assert shares[0] > shares[1] > shares[3]


def test_daily_test_finds_planted_days_and_ignores_random_ones():
    rng = np.random.default_rng(3)
    s = daily(rng.normal(0, 1, 900))
    days = list(s.index[[400, 420, 433, 451, 470, 488, 502, 515]])
    assert db.daily_test(s, days)["p_value"] > 0.05
    s.loc[days] = 5.0
    planted = db.daily_test(s, days)
    assert planted["mean_percentile"] > 90
    assert planted["p_value"] < 0.05


def test_every_plant_variable_is_listed_once():
    ids = [i for area in db.PLANT_AREAS.values() for i in area]
    assert len(ids) == len(set(ids))
