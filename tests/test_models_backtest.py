import json

import numpy as np
import pandas as pd
import pytest

from nadi.backtest import make_cutoffs, run_backtest
from nadi.features.calendar import calendar_features
from nadi.features.panel import to_panel
from nadi.metrics import diebold_mariano, pinball, summarize
from nadi.models import make_model
from nadi.models.base import Forecaster
from nadi.pipeline import backtest_cutoffs, focus_panels, run_backtests, summarize_backtests

from .conftest import synthetic_prices


@pytest.fixture
def panel():
    return to_panel(synthetic_prices(n_days=400, regions=[0, 11, 12], items=["com_3", "com_16"], price_types=(1,)),
                    1, ["com_3", "com_16"])


class Spy(Forecaster):
    """Records the last training date it was given and forecasts the last value."""

    name = "spy"
    seen: list = []

    def _fit(self, train, wholesale=None):
        Spy.seen.append(train["ds"].max())

    def predict(self, h, quantiles):
        vals = np.repeat(self.last_["last_y"].to_numpy()[:, None, None], h, axis=1).repeat(len(quantiles), axis=2)
        return self._frame(self.last_["unique_id"], self.last_["last_ds"], vals, quantiles)


def test_backtest_never_trains_on_data_after_the_cutoff(panel):
    Spy.seen = []
    cutoffs = make_cutoffs(panel, n_cutoffs=3, step=20, h=20)
    preds = run_backtest(panel, lambda: Spy(min_history=100), cutoffs, 20, [0.1, 0.5, 0.9])
    assert Spy.seen == cutoffs
    assert (preds["ds"] > preds["cutoff"]).all()
    assert preds["h"].between(1, 20).all() and preds["y"].notna().all()


def test_cutoffs_are_saved_and_reused(project, store, tmp_path):
    panel, _ = focus_panels(project)
    out = tmp_path / "bt"
    first = backtest_cutoffs(project, panel, out, n_cutoffs=3, step=10, horizon=20)
    saved = json.loads((out / "cutoffs.json").read_text())
    assert len(saved["cutoffs"]) == 3
    later = backtest_cutoffs(project, panel.iloc[:-500], out, n_cutoffs=5, step=20, horizon=20)
    assert later == first
    assert backtest_cutoffs(project, panel, out, n_cutoffs=2, step=20, horizon=20, new=True) != first


def test_lightgbm_features_use_only_the_past(panel):
    from nadi.models.lgbm import BASE_FEATURES, build_features

    t0 = panel["ds"].sort_values().unique()[300]
    a = build_features(panel)
    changed = panel.copy()
    changed.loc[changed["ds"] > t0, "y"] *= 3.0
    b = build_features(changed)
    cols = [c for c in BASE_FEATURES if c in a.columns]
    left = a[a["ds"] <= t0].set_index(["unique_id", "ds"])[cols]
    right = b[b["ds"] <= t0].set_index(["unique_id", "ds"])[cols]
    pd.testing.assert_frame_equal(left, right)


def test_models_run_and_order_quantiles(project, store):
    panel, wholesale = focus_panels(project)
    for name in ["naive", "snaive", "lightgbm"]:
        fc = make_model(name, project).fit(panel, wholesale=wholesale).forecast(20, [0.1, 0.5, 0.9])
        assert fc["h"].max() == 20 and fc["unique_id"].nunique() == panel["unique_id"].nunique()
        assert (fc["q10"] <= fc["q50"]).all() and (fc["q50"] <= fc["q90"]).all(), name
        assert (fc["q50"] > 0).all()


def test_seasonal_naive_repeats_the_last_season():
    from nadi.models.baselines import SeasonalNaiveForecaster

    ds = pd.bdate_range("2024-01-01", periods=60)
    y = 1000.0 + np.arange(60)  # strictly increasing, so every position has its own value
    panel = pd.DataFrame({"unique_id": "a", "region_id": 0, "item_id": "com_3", "ds": ds, "y": y})
    fc = SeasonalNaiveForecaster(season_length=5, min_history=10).fit(panel).forecast(20, [0.5])  # median only: no interval sorting
    T = len(y) - 1
    expected = [y[T + s - 5 * int(np.ceil(s / 5))] for s in range(1, 21)]
    assert fc.sort_values("h")["q50"].tolist() == expected
    assert expected[4] == expected[19] == y[T]  # every multiple of the season equals the last value


def test_lightgbm_does_not_beat_naive_on_a_random_walk(project, store):
    """On pure random walks nothing beats the last value; a big win would mean leakage."""
    run_backtests(project, ["naive", "lightgbm"], n_cutoffs=3, step=20)
    s = summarize_backtests(project)["summary"]
    rel = s[(s["model"] == "lightgbm") & (s["h"] == 20)]["rel_MAE"].iloc[0]
    assert rel > 0.9


def test_metrics():
    y = np.array([100.0, 100.0])
    assert pinball(y, np.array([90.0, 110.0]), 0.5).tolist() == [5.0, 5.0]
    preds = pd.DataFrame({"model": "m", "h": 1, "y": [100.0, 200.0], "q10": [105.0, 150.0], "q50": [110.0, 200.0],
                          "q90": [120.0, 260.0], "scale": [10.0, 10.0]})
    s = summarize(preds, ["model", "h"], [0.1, 0.5, 0.9])
    assert s["MAE"].iloc[0] == pytest.approx(5.0)
    assert s["coverage"].iloc[0] == pytest.approx(0.5)
    stat, p = diebold_mariano(np.full(30, -1.0) + np.random.default_rng(0).normal(0, 0.1, 30), h=1)
    assert stat < 0 and p < 0.01


def test_calendar_features_around_eid():
    f = calendar_features(pd.to_datetime(["2026-03-10", "2026-03-20", "2026-03-25"]), prefix="")
    assert f["days_to_eid"].tolist()[:2] == [10, 0]
    assert f["ramadan"].tolist() == [1, 0, 0]
    assert f["days_since_eid"].iloc[2] == 5


def test_diebold_mariano_identical_losses_mean_no_difference():
    assert diebold_mariano(np.zeros(10)) == (0.0, 1.0)
    stat, p = diebold_mariano(np.r_[-np.ones(12), -1.5 * np.ones(12)] + np.linspace(0, 0.1, 24))
    assert stat < 0 and p < 0.05
