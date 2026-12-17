import numpy as np
import pandas as pd
import pytest

from analysis import log_summaries as ls


def hourly(day_values, start="2026-03-02"):
    """Repeats a 24-value pattern for each listed day."""
    values = np.concatenate(day_values)
    return pd.Series(values, index=pd.date_range(start, periods=len(values), freq="h"), dtype=float)


def test_daily_statistics():
    m = ls.daily_metrics(hourly([np.arange(24.0)])).iloc[0]
    assert m["Max"] == 23 and m["Min"] == 0 and m["Range"] == 23
    assert m["Mean"] == pytest.approx(11.5)
    assert m["IQR"] == pytest.approx(11.5)
    assert m["SD"] == pytest.approx(np.arange(24.0).std(ddof=1))


def test_part_of_day_shifts_use_local_periods():
    day = np.r_[np.full(6, 10.0), np.full(6, 20.0), np.full(6, 50.0), np.full(6, 30.0)]
    next_day = np.r_[np.full(6, 5.0), np.full(18, 0.0)]
    m = ls.daily_metrics(hourly([day, next_day])).iloc[0]
    assert m["Night to morning"] == 10
    assert m["Morning to afternoon"] == 30
    assert m["Afternoon to evening"] == -20
    assert m["Evening to night"] == -25       # the next day's night, 5, minus this evening, 30
    assert m["Largest swing"] == 40


def test_partial_day_gets_no_summary_statistics():
    s = hourly([np.arange(24.0)]).iloc[:10]
    assert pd.isna(ls.daily_metrics(s).iloc[0]["Range"])


def test_table_test_adjusted_p_is_at_least_raw_p():
    rng = np.random.default_rng(1)
    idx = pd.date_range("2024-01-01", periods=800, freq="D")
    metrics = pd.DataFrame(rng.normal(size=(800, 8)), index=idx, columns=[f"m{i}" for i in range(8)])
    days = list(idx[[400, 402, 410, 433, 450, 470, 481, 500]])
    out = ls.table_test(metrics, days)
    assert (out.adjusted_p >= out.p).all()


def test_table_test_finds_a_planted_effect():
    rng = np.random.default_rng(2)
    idx = pd.date_range("2024-01-01", periods=800, freq="D")
    metrics = pd.DataFrame(rng.normal(size=(800, 8)), index=idx, columns=[f"m{i}" for i in range(8)])
    days = list(idx[[400, 402, 410, 433, 450, 470, 481, 500, 520, 535]])
    metrics.loc[days, "m3"] = 6.0
    out = ls.table_test(metrics, days)
    assert out.loc["m3", "percentile"] > 90
    assert out.loc["m3", "adjusted_p"] < 0.05


def test_table_is_not_fooled_by_noise_after_adjustment():
    rng = np.random.default_rng(3)
    idx = pd.date_range("2024-01-01", periods=800, freq="D")
    metrics = pd.DataFrame(rng.normal(size=(800, 40)), index=idx, columns=[f"m{i}" for i in range(40)])
    days = list(idx[[400, 402, 410, 433, 450, 470, 481, 500]])
    assert ls.table_test(metrics, days).adjusted_p.min() > 0.05
