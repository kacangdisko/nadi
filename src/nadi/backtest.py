"""Rolling-origin backtesting.

For each cutoff c, a fresh model is fitted on data up to c (the panel and the wholesale
panel are both cut at c) and predicts h business days ahead. Predictions are joined to the
actual prices. ``scale`` (for MASE) is each series' mean absolute one-day change up to c.
Cutoffs are spaced ``step`` business days apart, and the latest leaves exactly ``h`` days
of actuals.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence

import numpy as np
import pandas as pd

from .models.base import Forecaster

log = logging.getLogger(__name__)


def make_cutoffs(panel: pd.DataFrame, n_cutoffs: int, step: int, h: int) -> list[pd.Timestamp]:
    end = pd.Timestamp(panel["ds"].max())
    last = end - pd.offsets.BDay(h)
    cutoffs = [last - pd.offsets.BDay(step * k) for k in range(n_cutoffs)]
    return sorted(pd.Timestamp(c) for c in cutoffs)


def naive_scale(train: pd.DataFrame) -> pd.Series:
    """Mean absolute one-day change per series (in-sample, up to the cutoff)."""
    t = train.sort_values(["unique_id", "ds"])
    diff = t.groupby("unique_id")["y"].diff().abs()
    return diff.groupby(t["unique_id"]).mean().rename("scale")


def run_backtest(panel: pd.DataFrame, model_factory: Callable[[], Forecaster], cutoffs: Sequence[pd.Timestamp],
                 h: int, quantiles: Sequence[float], wholesale: pd.DataFrame | None = None) -> pd.DataFrame:
    """Return predictions with columns unique_id, cutoff, ds, h, q.., model, y, scale."""
    frames = []
    actual = panel[["unique_id", "ds", "y"]]
    for c in cutoffs:
        t0 = time.time()
        train = panel[panel["ds"] <= c]
        ws = wholesale[wholesale["ds"] <= c] if wholesale is not None else None
        model = model_factory()
        model.fit(train, wholesale=ws)
        if model.last_ is None or model.last_.empty:
            log.warning("cutoff %s: no series with enough history", c.date())
            continue
        fc = model.forecast(h, quantiles)
        fc["cutoff"] = c
        fc = fc.merge(actual, on=["unique_id", "ds"], how="left")
        fc = fc.merge(naive_scale(train).reset_index(), on="unique_id", how="left")
        frames.append(fc)
        log.info("%s cutoff %s: %d series, %.1fs", fc["model"].iloc[0] if len(fc) else "?",
                 c.date(), fc["unique_id"].nunique(), time.time() - t0)
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    cols = ["unique_id", "cutoff", "ds", "h", "model"]
    return out[cols + [c for c in out.columns if c not in cols]]


def add_series_labels(preds: pd.DataFrame) -> pd.DataFrame:
    """Add region_id and item_id columns parsed from unique_id."""
    parts = preds["unique_id"].str.split("|", n=1, expand=True)
    out = preds.copy()
    out["region_id"] = parts[0].astype(int)
    out["item_id"] = parts[1]
    return out


def save_predictions(preds: pd.DataFrame, path) -> None:
    from pathlib import Path

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    preds.to_parquet(path, index=False)


def load_predictions(paths) -> pd.DataFrame:
    frames = [pd.read_parquet(p) for p in paths]
    frames = [f for f in frames if len(f)]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def coverage_note(summary: pd.DataFrame, nominal: float = 0.8) -> pd.DataFrame:
    s = summary.copy()
    s["coverage_gap"] = s["coverage"] - nominal
    s["calibrated"] = np.abs(s["coverage_gap"]) <= 0.05
    return s
