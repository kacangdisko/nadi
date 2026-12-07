"""AutoETS and AutoARIMA through Nixtla's statsforecast, fitted on log prices.

Working on the log scale keeps forecasts positive and makes intervals multiplicative.
The exponential of a log-scale median or quantile is the median or quantile of the price,
so quantiles map back exactly.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from .base import Forecaster, qcol


def _levels_for(quantiles: Sequence[float]) -> list[int]:
    """Central interval levels needed for the requested quantiles (0.1/0.9 -> 80)."""
    levels = {int(round(abs(1 - 2 * q) * 100)) for q in quantiles if abs(q - 0.5) > 1e-9}
    return sorted(levels)


class StatsForecastModel(Forecaster):
    def __init__(self, kind: str = "autoets", season_length: int = 5, train_window: int = 750,
                 min_history: int = 60, n_jobs: int = -1):
        super().__init__(min_history)
        if kind not in ("autoets", "autoarima"):
            raise ValueError("kind must be 'autoets' or 'autoarima'")
        self.kind = kind
        self.name = kind
        self.season_length = season_length
        self.train_window = train_window
        self.n_jobs = n_jobs

    def _model(self):
        from statsforecast.models import AutoARIMA, AutoETS

        if self.kind == "autoets":
            return AutoETS(season_length=self.season_length, alias="m")
        return AutoARIMA(season_length=self.season_length, alias="m")

    def predict(self, h: int, quantiles: Sequence[float]) -> pd.DataFrame:
        from statsforecast import StatsForecast

        df = self.train_.sort_values(["unique_id", "ds"]).groupby("unique_id").tail(self.train_window)
        df = df.assign(y=df.groupby("unique_id")["y"].transform(lambda s: s.ffill().bfill()))
        df = df.assign(y=np.log(df["y"]))[["unique_id", "ds", "y"]]
        levels = _levels_for(quantiles)
        sf = StatsForecast(models=[self._model()], freq="B", n_jobs=self.n_jobs)
        fc = sf.forecast(df=df, h=h, level=levels or None)
        fc = fc.reset_index() if "unique_id" not in fc.columns else fc
        out = pd.DataFrame({"unique_id": fc["unique_id"].astype(str), "ds": pd.to_datetime(fc["ds"])})
        for q in quantiles:
            if abs(q - 0.5) < 1e-9:
                col = "m"
            else:
                lvl = int(round(abs(1 - 2 * q) * 100))
                col = f"m-lo-{lvl}" if q < 0.5 else f"m-hi-{lvl}"
            out[qcol(q)] = np.exp(fc[col].to_numpy())
        out["h"] = out.groupby("unique_id").cumcount() + 1
        qc = [qcol(q) for q in quantiles]
        out[qc] = np.sort(out[qc].to_numpy(), axis=1)
        out["model"] = self.name
        return out[["unique_id", "ds", "h", *qc, "model"]]
