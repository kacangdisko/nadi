"""Baselines: Naive and Seasonal Naive with empirical prediction intervals.

The point forecast is the last value (Naive) or the value one season earlier (Seasonal
Naive). Intervals come from the series' own historical h-step log changes, so even the
baselines produce honest probabilistic forecasts.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from .base import Forecaster


def _empirical_change_quantiles(y: np.ndarray, h: int, quantiles: Sequence[float], lag_fn,
                                window: int) -> np.ndarray:
    """(h, n_quantiles) quantiles of historical log changes used to build intervals."""
    ly = np.log(y[-window:])
    out = np.zeros((h, len(quantiles)))
    for step in range(1, h + 1):
        lag = lag_fn(step)
        if len(ly) <= lag + 5:
            continue
        diffs = ly[lag:] - ly[:-lag]
        diffs = diffs[np.isfinite(diffs)]
        if len(diffs):
            out[step - 1] = np.quantile(diffs, quantiles)
    return out


class NaiveForecaster(Forecaster):
    name = "naive"

    def __init__(self, min_history: int = 30, window: int = 750):
        super().__init__(min_history)
        self.window = window

    def predict(self, h: int, quantiles: Sequence[float]) -> pd.DataFrame:
        uids, last_ds, values = [], [], []
        for uid, g in self.train_.groupby("unique_id"):
            y = g.sort_values("ds")["y"].ffill().dropna().to_numpy()
            last = y[-1]
            changes = _empirical_change_quantiles(y, h, quantiles, lambda s: s, self.window)
            pred = last * np.exp(changes)
            if 0.5 in quantiles:  # the point forecast of a naive model is exactly the last value
                pred[:, list(quantiles).index(0.5)] = last
            uids.append(uid)
            last_ds.append(g["ds"].max())
            values.append(pred)
        return self._frame(uids, last_ds, np.array(values).reshape(len(uids), h, len(quantiles)), quantiles)


class SeasonalNaiveForecaster(Forecaster):
    name = "snaive"

    def __init__(self, season_length: int = 5, min_history: int = 30, window: int = 750):
        super().__init__(min_history)
        self.season = season_length
        self.window = window

    def predict(self, h: int, quantiles: Sequence[float]) -> pd.DataFrame:
        m = self.season
        uids, last_ds, values = [], [], []
        for uid, g in self.train_.groupby("unique_id"):
            y = g.sort_values("ds")["y"].ffill().dropna().to_numpy()
            # y_{T+h} = y_{T+h-m*k}, k = ceil(h/m); T is position len(y) - 1
            idx = [len(y) - 1 + step - m * int(np.ceil(step / m)) for step in range(1, h + 1)]
            base = y[np.clip(idx, 0, len(y) - 1)]
            changes = _empirical_change_quantiles(y, h, quantiles,
                                                  lambda s: m * int(np.ceil(s / m)), self.window)
            pred = base[:, None] * np.exp(changes)
            if 0.5 in quantiles:
                pred[:, list(quantiles).index(0.5)] = base
            uids.append(uid)
            last_ds.append(g["ds"].max())
            values.append(pred)
        return self._frame(uids, last_ds, np.array(values).reshape(len(uids), h, len(quantiles)), quantiles)
