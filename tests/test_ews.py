import numpy as np
import pandas as pd
import pytest

from nadi.ews.alerts import assign_levels, build_alerts, signal_level
from nadi.ews.signals import _robust_z
from nadi.ews.spillover import connectedness_table, fit_var, gfevd
from nadi.pipeline import focus_panels

THRESHOLDS = {"waspada": {"momentum_z": 1.5, "forecast_rise": 0.05},
              "siaga": {"momentum_z": 2.0, "forecast_rise": 0.10},
              "awas": {"momentum_z": 3.0, "forecast_rise": 0.15}}


def test_signal_level_thresholds():
    s = pd.Series([0.0, 1.5, 2.2, 3.5, np.nan])
    assert signal_level(s, THRESHOLDS, "momentum_z").tolist() == [0, 1, 2, 3, 0]


def test_highest_signal_wins_and_min_change_gate():
    df = pd.DataFrame({"momentum_z": [3.5, 3.5, 0.0], "forecast_rise": [0.0, 0.0, 0.12],
                       "r20": [np.log1p(0.05), np.log1p(0.005), 0.0]})
    out = assign_levels(df, THRESHOLDS, min_change=0.02)
    assert out["level"].tolist() == [3, 0, 2]
    assert out["level_name"].tolist() == ["Awas", "Normal", "Siaga"]


def test_robust_z_floor_keeps_flat_series_sane():
    x = pd.Series(np.r_[np.zeros(300), 0.01])  # a 1% move after 300 flat days: MAD = 0
    z = _robust_z(x, pd.Series(0, index=x.index), lookback=250, min_periods=120, floor=0.01)
    assert z.iloc[-1] == pytest.approx(1.0)  # needs ~2·min_periods of history (median, then MAD)


def test_build_alerts_has_reasons(project, store):
    panel, _ = focus_panels(project)
    alerts = build_alerts(panel, None, project)
    assert len(alerts) == panel["unique_id"].nunique()
    assert alerts["level"].between(0, 3).all()
    assert alerts["reasons"].str.len().gt(0).all()


def test_gfevd_rows_sum_to_one_and_index_in_range():
    rng = np.random.default_rng(1)
    n = 300
    e = rng.normal(size=(n, 3))
    x = np.zeros((n, 3))
    for t in range(1, n):
        x[t] = 0.3 * x[t - 1] + e[t] + np.array([0, 0.5 * e[t - 1][0], 0])
    ret = pd.DataFrame(x, columns=["A", "B", "C"], index=pd.date_range("2020-01-03", periods=n, freq="W-FRI"))
    theta = gfevd(fit_var(ret, 2), horizon=10)
    assert np.allclose(theta.sum(axis=1), 1.0)
    table, total = connectedness_table(theta, ret.columns)
    assert 0 < total < 100


def test_forecast_signal_metrics_lift():
    from nadi.ews.evaluate import forecast_signal_metrics
    preds = pd.DataFrame({"model": "m", "h": 20, "last_y": 100.0,
                          "q50": [120.0, 120.0, 100.0, 100.0], "y": [115.0, 100.0, 100.0, 112.0]})
    out = forecast_signal_metrics(preds, horizon=20, rise=0.10, thresholds=(0.15,)).iloc[0]
    # alerts on rows 0–1, spikes on rows 0 and 3 -> TP 1, FP 1, FN 1
    assert (out["alerts"], out["spikes"]) == (2, 2)
    assert out["precision"] == pytest.approx(0.5) and out["recall"] == pytest.approx(0.5)
    assert out["base_rate"] == pytest.approx(0.5) and out["lift"] == pytest.approx(1.0)


def test_episode_caught_with_lead_time():
    from nadi.ews.evaluate import episode_metrics, label_spikes
    y = [100.0] * 30 + [103.0, 106.0, 109.0, 112.0, 115.0] + [115.0] * 15
    ds = pd.bdate_range("2025-01-01", periods=len(y))
    panel = pd.DataFrame({"unique_id": "a", "ds": ds, "y": y})
    spikes = label_spikes(panel, horizon=5, rise=0.10)
    assert spikes["spike"].dtype == "boolean" and spikes["spike"].tail(5).isna().all()
    assert spikes.index[spikes["spike"].fillna(False)].tolist() == [28, 29, 30]
    levels = panel.assign(level=0)
    levels.loc[26, "level"] = 1
    ep, summary = episode_metrics(levels, spikes, horizon=5, rise=0.10)
    assert len(ep) == 1 and bool(ep["caught"].iloc[0])
    assert ep["realized"].iloc[0] == ds[33]  # first day at ≥ +10% over the episode start
    assert ep["lead_days"].iloc[0] == 7 and summary["hit_rate"].iloc[0] == 1.0
