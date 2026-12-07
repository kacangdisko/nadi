"""Common forecaster interface and output format.

Every model takes a panel (``unique_id, region_id, item_id, ds, y``) and returns
probabilistic forecasts in one long format::

    unique_id | ds | h | q10 | q50 | q90 | model

``h`` is the step in business days (1 = next business day). ``q50`` (the median) is the
point forecast for every model, so all models are scored the same way.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence

import numpy as np
import pandas as pd

from ..features.panel import future_dates, last_values


def qcol(q: float) -> str:
    """Column name for a quantile: 0.1 -> 'q10', 0.5 -> 'q50', 0.975 -> 'q97.5'."""
    pct = q * 100
    return f"q{int(round(pct))}" if abs(pct - round(pct)) < 1e-9 else f"q{pct:g}"


def quantile_columns(quantiles: Sequence[float]) -> list[str]:
    return [qcol(q) for q in quantiles]


class Forecaster(ABC):
    """Base class. Subclasses implement ``fit`` and ``predict``."""

    name: str = "base"

    def __init__(self, min_history: int = 30):
        self.min_history = min_history
        self.train_: pd.DataFrame | None = None
        self.last_: pd.DataFrame | None = None

    def fit(self, train: pd.DataFrame, wholesale: pd.DataFrame | None = None) -> Forecaster:
        """Keep series with enough history whose last value is observed at the panel end."""
        train = train.sort_values(["unique_id", "ds"])
        end = train["ds"].max()
        counts = train.dropna(subset=["y"]).groupby("unique_id").size()
        last = last_values(train)
        ok = last[(last["last_ds"] == end)]
        ok = ok[ok["unique_id"].map(counts).fillna(0) >= self.min_history]
        self.train_ = train[train["unique_id"].isin(ok["unique_id"])].copy()
        self.last_ = ok.reset_index(drop=True)
        self._fit(self.train_, wholesale)
        return self

    def _fit(self, train: pd.DataFrame, wholesale: pd.DataFrame | None) -> None:  # noqa: B027
        """Optional model training hook."""

    @abstractmethod
    def predict(self, h: int, quantiles: Sequence[float]) -> pd.DataFrame:
        ...

    def forecast(self, h: int, quantiles: Sequence[float]) -> pd.DataFrame:
        """``predict`` plus each series' last observed price (``last_y``), the base for % changes."""
        out = self.predict(h, quantiles)
        return out.merge(self.last_[["unique_id", "last_y"]], on="unique_id", how="left")

    # helpers -----------------------------------------------------------------------
    def _frame(self, uids, last_ds, values: np.ndarray, quantiles: Sequence[float]) -> pd.DataFrame:
        """values: array (n_series, h, n_quantiles) -> long output frame."""
        n, h, _ = values.shape
        values = np.sort(values, axis=2)  # remove any quantile crossing
        rows = {
            "unique_id": np.repeat(np.asarray(uids), h),
            "ds": np.concatenate([future_dates(d, h).values for d in last_ds]) if n else np.array([], dtype="datetime64[ns]"),
            "h": np.tile(np.arange(1, h + 1), n),
        }
        for j, q in enumerate(quantiles):
            rows[qcol(q)] = values[:, :, j].reshape(-1)
        out = pd.DataFrame(rows)
        out["model"] = self.name
        return out


def interpolate_quantiles(levels: Sequence[float], values: np.ndarray, wanted: Sequence[float]) -> np.ndarray:
    """Linear interpolation across the last axis from ``levels`` to ``wanted`` quantiles."""
    levels = np.asarray(levels, dtype=float)
    out = np.empty(values.shape[:-1] + (len(wanted),), dtype=float)
    for j, q in enumerate(wanted):
        if q <= levels[0]:
            out[..., j] = values[..., 0]
        elif q >= levels[-1]:
            out[..., j] = values[..., -1]
        else:
            k = np.searchsorted(levels, q)
            lo, hi = levels[k - 1], levels[k]
            w = (q - lo) / (hi - lo)
            out[..., j] = (1 - w) * values[..., k - 1] + w * values[..., k]
    return out


def series_matrix(train: pd.DataFrame, uids, context_length: int, fill: bool = True) -> list[np.ndarray]:
    """Last ``context_length`` values of each series (NaN gaps interpolated if ``fill``)."""
    out = []
    grouped = {u: g for u, g in train.groupby("unique_id")}
    for u in uids:
        y = grouped[u].sort_values("ds")["y"].reset_index(drop=True)
        first = y.first_valid_index()
        y = y.iloc[first:] if first is not None else y.iloc[0:0]
        y = y.tail(context_length)
        if fill:
            y = y.interpolate(limit_direction="both")
        out.append(y.to_numpy(dtype=float))
    return out
