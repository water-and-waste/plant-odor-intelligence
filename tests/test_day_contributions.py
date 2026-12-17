import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import roc_auc_score

from analysis import day_contributions as dc


def frame(seed=0, days=400):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-10-01", periods=days, freq="D")
    return pd.DataFrame(rng.normal(size=(days, 3)), index=idx, columns=["a", "b", "c"]), rng


def test_contributions_sum_to_the_score_and_never_use_their_own_month():
    X, rng = frame()
    y = pd.Series((rng.random(len(X)) < 0.1).astype(int), index=X.index)
    contrib, score, coefficients = dc.out_of_fold(X, y)
    assert contrib.sum(axis=1).to_numpy() == pytest.approx(score.to_numpy())
    # Scores are coefficient times value, using the month's own held-out model
    month = X.index[50].to_period("M")
    assert contrib.iloc[50].to_numpy() == pytest.approx(coefficients[month] * X.iloc[50].to_numpy())


def test_group_shares_net_signed_pieces_and_skip_days_with_no_positive_group():
    contrib = pd.DataFrame({"a": [3.0, -1.0, 1.0], "b": [-2.0, -1.0, 1.0], "c": [1.0, -1.0, 3.0]})
    shares, days = dc.group_shares(contrib, {"first": ["a", "b"], "second": ["c"]})
    assert days == 2
    # Day 1 nets to 1 and 1. Day 2 has no positive group. Day 3 nets to 2 and 3.
    assert shares["first"] == pytest.approx((0.5 + 0.4) / 2)
    assert shares["second"] == pytest.approx((0.5 + 0.6) / 2)


def test_month_blocked_scores_find_a_real_signal():
    X, rng = frame(1)
    y = pd.Series((X["a"] + rng.normal(0, 0.5, len(X)) > 1.3).astype(int), index=X.index)
    score = dc.out_of_fold(X, y)[1]
    assert roc_auc_score(y, score) > 0.8


def test_month_blocked_scores_stay_near_chance_on_noise():
    X, rng = frame(2)
    y = pd.Series((rng.random(len(X)) < 0.1).astype(int), index=X.index)
    assert abs(roc_auc_score(y, dc.out_of_fold(X, y)[1]) - 0.5) < 0.15
