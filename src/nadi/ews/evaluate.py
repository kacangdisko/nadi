"""Event-based evaluation of the early-warning system.

**Spike event**: on day t, the price ``horizon`` business days later is at least ``rise``
above today's (``y[t+20] / y[t] − 1 ≥ 10%`` by default).

The historical evaluation replays the momentum and disparity signals day by day; both
use only past data. The forecast signal is scored separately on the backtest cutoffs,
because it needs a fresh model fit at each date.

Reported:

* **Day-level**: precision = P(spike | alert ≥ level), recall = P(alert ≥ level | spike),
  false-alarm rate, and the base rate of spikes.
* **Episode-level**: an episode is a run of consecutive spike days. Its *realization
  date* is the first day the price actually reaches +``rise`` over the episode's starting
  price. An episode is *caught* if an alert fires between ``horizon`` days before the
  episode starts and the realization date. *Lead time* is the number of business days
  from that first alert to the realization date.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .alerts import assign_levels
from .signals import compute_signals


def label_spikes(panel: pd.DataFrame, horizon: int = 20, rise: float = 0.10) -> pd.DataFrame:
    df = panel.sort_values(["unique_id", "ds"]).reset_index(drop=True).copy()
    fut = df.groupby("unique_id", sort=False)["y"].shift(-horizon)
    df["future_change"] = fut / df["y"] - 1
    df["spike"] = (df["future_change"] >= rise).astype("boolean")
    df.loc[df["future_change"].isna(), "spike"] = pd.NA  # the future is not known yet
    return df


def historical_levels(panel: pd.DataFrame, settings) -> pd.DataFrame:
    e = settings["ews"]
    sig = compute_signals(panel, int(e["momentum_window"]), int(e["zscore_lookback"]), float(e.get("z_scale_floor", 0.01)))
    sig["forecast_rise"] = np.nan  # not available day by day
    sig["reference_gap"] = np.nan
    if e.get("reference_prices"):
        ref = sig["item_id"].map({str(k): float(v) for k, v in e["reference_prices"].items()})
        sig["reference_gap"] = sig["y"] / ref - 1
    return assign_levels(sig, e["thresholds"], e.get("momentum_min_change"))


def day_level_metrics(levels: pd.DataFrame, spikes: pd.DataFrame) -> pd.DataFrame:
    df = levels[["unique_id", "ds", "level"]].merge(spikes[["unique_id", "ds", "spike"]], on=["unique_id", "ds"])
    df = df.dropna(subset=["spike"])
    df["spike"] = df["spike"].astype(bool)
    rows = []
    base_rate = df["spike"].mean()
    for lvl, name in [(1, "≥ Waspada"), (2, "≥ Siaga"), (3, "Awas")]:
        alert = df["level"] >= lvl
        tp = int((alert & df["spike"]).sum())
        fp = int((alert & ~df["spike"]).sum())
        fn = int((~alert & df["spike"]).sum())
        tn = int((~alert & ~df["spike"]).sum())
        rows.append({
            "threshold": name,
            "alert_days": int(alert.sum()),
            "precision": tp / (tp + fp) if tp + fp else np.nan,
            "recall": tp / (tp + fn) if tp + fn else np.nan,
            "false_alarm_rate": fp / (fp + tn) if fp + tn else np.nan,
            "base_rate": base_rate,
            "lift": (tp / (tp + fp)) / base_rate if tp + fp and base_rate else np.nan,
        })
    return pd.DataFrame(rows)


def episode_metrics(levels: pd.DataFrame, spikes: pd.DataFrame, horizon: int = 20, rise: float = 0.10,
                    min_level: int = 1) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (episodes table, summary)."""
    df = spikes.merge(levels[["unique_id", "ds", "level"]], on=["unique_id", "ds"], how="left")
    episodes = []
    for uid, g in df.groupby("unique_id", sort=False):
        g = g.sort_values("ds").reset_index(drop=True)
        sp = g["spike"].astype("boolean").fillna(False).to_numpy(dtype=bool)
        y = g["y"].to_numpy()
        lv = g["level"].fillna(0).to_numpy()
        i = 0
        while i < len(sp):
            if not sp[i]:
                i += 1
                continue
            start = i
            while i < len(sp) and sp[i]:
                i += 1
            base = y[start]
            later = np.flatnonzero(y[start:] >= base * (1 + rise))
            real = start + int(later[0]) if len(later) else min(len(y) - 1, start + horizon)
            lo = max(0, start - horizon)
            fired = np.flatnonzero(lv[lo:real + 1] >= min_level)
            first = lo + int(fired[0]) if len(fired) else None
            episodes.append({
                "unique_id": uid,
                "start": g["ds"].iloc[start],
                "realized": g["ds"].iloc[real],
                "caught": first is not None,
                "first_alert": g["ds"].iloc[first] if first is not None else pd.NaT,
                "lead_days": (real - first) if first is not None else np.nan,
                "peak_change": float(np.nanmax(y[start:min(len(y), start + 2 * horizon)]) / base - 1),
            })
    ep = pd.DataFrame(episodes)
    if ep.empty:
        return ep, pd.DataFrame([{"episodes": 0}])
    caught = ep[ep["caught"]]
    summary = pd.DataFrame([{
        "episodes": len(ep),
        "caught": int(ep["caught"].sum()),
        "hit_rate": ep["caught"].mean(),
        "median_lead_days": float(caught["lead_days"].median()) if len(caught) else np.nan,
        "share_lead_ge_5": float((caught["lead_days"] >= 5).mean()) if len(caught) else np.nan,
    }])
    return ep, summary


def forecast_signal_metrics(backtest_preds: pd.DataFrame, horizon: int = 20, rise: float = 0.10,
                            thresholds=(0.05, 0.10, 0.15)) -> pd.DataFrame:
    """Score 'forecast rise ≥ threshold' against realized spikes on the backtest cutoffs."""
    p = backtest_preds[backtest_preds["h"] == horizon].dropna(subset=["y", "last_y"]).copy()
    if p.empty:
        return pd.DataFrame()
    p["pred_rise"] = p["q50"] / p["last_y"] - 1
    p["spike"] = p["y"] / p["last_y"] - 1 >= rise
    rows = []
    for model, g in p.groupby("model"):
        base_rate = g["spike"].mean()
        for t in thresholds:
            alert = g["pred_rise"] >= t
            tp = int((alert & g["spike"]).sum())
            fp = int((alert & ~g["spike"]).sum())
            fn = int((~alert & g["spike"]).sum())
            precision = tp / (tp + fp) if tp + fp else np.nan
            rows.append({"model": model, "threshold": t, "alerts": int(alert.sum()),
                         "precision": precision,
                         "recall": tp / (tp + fn) if tp + fn else np.nan,
                         "base_rate": base_rate,
                         "lift": precision / base_rate if tp + fp and base_rate else np.nan,
                         "spikes": int(g["spike"].sum()), "cases": len(g)})
    return pd.DataFrame(rows)


def evaluate_ews(panel: pd.DataFrame, settings, start=None) -> dict[str, pd.DataFrame]:
    e = settings["ews"]
    horizon, rise = int(e["spike"]["horizon"]), float(e["spike"]["rise"])
    levels = historical_levels(panel, settings)
    spikes = label_spikes(panel, horizon, rise)
    if start is not None:
        levels = levels[levels["ds"] >= pd.Timestamp(start)]
        spikes = spikes[spikes["ds"] >= pd.Timestamp(start)]
    day = day_level_metrics(levels, spikes)
    episodes, ep_summary = episode_metrics(levels, spikes, horizon, rise)
    return {"day_level": day, "episodes": episodes, "episode_summary": ep_summary}
