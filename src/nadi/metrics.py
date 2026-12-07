"""Forecast accuracy metrics and the Diebold–Mariano test.

Point metrics use the median forecast (``q50``):

* MAE, RMSE: in IDR/kg
* MAPE, sMAPE: in %
* MASE: MAE scaled by the series' in-sample one-step naive MAE (``scale`` column), so
  values below 1 beat a random walk's typical daily move. Comparing against ``naive`` at
  the same horizon is the fairer benchmark.

Probabilistic metrics:

* WQL: weighted quantile loss, Σ_q 2·pinball_q / Σ|y|, averaged over quantiles
* Coverage: share of actuals inside the outer interval (q10–q90 by default, nominal 80 %)
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd
from scipy import stats

from .models.base import qcol


def pinball(y: np.ndarray, pred: np.ndarray, q: float) -> np.ndarray:
    diff = y - pred
    return np.maximum(q * diff, (q - 1) * diff)


def add_errors(preds: pd.DataFrame, quantiles: Sequence[float] = (0.1, 0.5, 0.9)) -> pd.DataFrame:
    """Add per-row error columns to a backtest frame that has ``y`` and ``scale``."""
    df = preds.dropna(subset=["y", "q50"]).copy()
    y = df["y"].to_numpy()
    f = df["q50"].to_numpy()
    df["err"] = f - y
    df["ae"] = np.abs(df["err"])
    df["se"] = df["err"] ** 2
    df["ape"] = 100 * df["ae"] / np.abs(y)
    df["sape"] = 200 * df["ae"] / (np.abs(y) + np.abs(f))
    if "scale" in df:
        df["sae"] = df["ae"] / df["scale"].replace(0, np.nan)
    pin = np.zeros(len(df))
    for q in quantiles:
        pin += pinball(y, df[qcol(q)].to_numpy(), q)
    df["pinball_sum"] = pin
    lo, hi = qcol(min(quantiles)), qcol(max(quantiles))
    df["covered"] = (y >= df[lo]) & (y <= df[hi])
    df["width_pct"] = 100 * (df[hi] - df[lo]) / np.abs(y)
    return df


def summarize(preds: pd.DataFrame, by: Sequence[str] = ("model", "h"),
              quantiles: Sequence[float] = (0.1, 0.5, 0.9)) -> pd.DataFrame:
    df = add_errors(preds, quantiles) if "ae" not in preds else preds
    g = df.groupby(list(by), observed=True)
    out = pd.DataFrame({
        "n": g.size(),
        "MAE": g["ae"].mean(),
        "RMSE": np.sqrt(g["se"].mean()),
        "MAPE": g["ape"].mean(),
        "sMAPE": g["sape"].mean(),
        "MASE": g["sae"].mean() if "sae" in df else np.nan,
        "WQL": g["pinball_sum"].sum() * 2 / len(quantiles) / g["y"].apply(lambda s: np.abs(s).sum()),
        "coverage": g["covered"].mean(),
        "width_pct": g["width_pct"].mean(),
    })
    return out.reset_index()


def relative_to(summary: pd.DataFrame, baseline: str = "naive", metric: str = "MAE",
                keys: Sequence[str] = ("h",)) -> pd.DataFrame:
    """Each model's metric divided by the baseline's at the same keys (< 1 = better)."""
    keys = list(keys)
    base = summary.loc[summary["model"] == baseline, keys + [metric]].rename(columns={metric: "_base"})
    out = summary.merge(base, on=keys, how="left")
    out[f"rel_{metric}"] = out[metric] / out["_base"]
    return out.drop(columns=["_base"])


def diebold_mariano(d: np.ndarray, h: int = 1) -> tuple[float, float]:
    """DM test (Harvey–Leybourne–Newbold correction) on a loss differential series ``d``.

    Returns (statistic, two-sided p-value). Negative statistic = first model has lower loss.
    """
    d = np.asarray(d, dtype=float)
    d = d[np.isfinite(d)]
    n = len(d)
    if n < 3:
        return np.nan, np.nan
    if np.allclose(d, 0.0):
        return 0.0, 1.0  # identical losses (e.g. seasonal naive = naive at multiples of the season)
    mean = d.mean()
    gamma = [np.mean((d[k:] - mean) * (d[:n - k] - mean)) for k in range(h)]
    var = (gamma[0] + 2 * sum(gamma[1:])) / n
    if var <= 0:
        return np.nan, np.nan
    dm = mean / np.sqrt(var)
    hln = np.sqrt((n + 1 - 2 * h + h * (h - 1) / n) / n)
    stat = dm * hln
    p = 2 * stats.t.sf(abs(stat), df=n - 1)
    return float(stat), float(p)


def dm_table(preds: pd.DataFrame, baseline: str = "naive", horizons: Sequence[int] = (5, 10, 15, 20),
             loss: str = "ae") -> pd.DataFrame:
    """DM test of every model against ``baseline`` at each horizon.

    Losses are averaged across series within each cutoff, giving one loss differential per
    cutoff. Cutoffs are at least ``h`` business days apart, so the series has no overlap
    (lag order 1); series in the same cutoff share shocks, so they are not counted as
    independent.
    """
    df = add_errors(preds) if loss not in preds else preds
    rows = []
    for h in horizons:
        sub = df[df["h"] == h]
        base = sub[sub["model"] == baseline].set_index(["unique_id", "cutoff"])[loss]
        for model, g in sub[sub["model"] != baseline].groupby("model"):
            m = g.set_index(["unique_id", "cutoff"])[loss]
            joined = pd.concat([m.rename("m"), base.rename("b")], axis=1, join="inner")
            if joined.empty:
                continue
            per_cutoff = (joined["m"] - joined["b"]).groupby(level="cutoff").mean()
            stat, p = diebold_mariano(per_cutoff.to_numpy(), h=1)
            rows.append({"model": model, "h": h, "n_cutoffs": len(per_cutoff), "n_pairs": len(joined),
                         "mean_loss_diff": float(per_cutoff.mean()), "dm_stat": stat, "p_value": p,
                         "better_than_baseline": bool(stat < 0 and p < 0.05) if np.isfinite(stat) else False})
    return pd.DataFrame(rows)
