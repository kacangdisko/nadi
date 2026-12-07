"""Combine signals into alert levels: 0 Normal, 1 Waspada, 2 Siaga, 3 Awas.

Each signal is compared with its thresholds (``ews.thresholds`` in the settings), and a
series takes the highest level that any signal reaches. Each alert carries plain-language
reasons in Indonesian, so the dashboard can show *why* something is flagged.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..reference import REGIONS, item_name, region_name
from .signals import compute_signals, forecast_signals, reference_gap

LEVELS = {0: "Normal", 1: "Waspada", 2: "Siaga", 3: "Awas"}
LEVEL_KEYS = ["waspada", "siaga", "awas"]
SIGNALS = ["momentum_z", "forecast_rise", "disparity_z", "reference_gap"]


def signal_level(values: pd.Series, thresholds: dict, key: str) -> pd.Series:
    """Level (0–3) reached by one signal."""
    level = pd.Series(0, index=values.index, dtype=int)
    for i, lvl in enumerate(LEVEL_KEYS, start=1):
        t = thresholds.get(lvl, {}).get(key)
        if t is None:
            continue
        level = level.where(~(values >= t), i)
    return level


def assign_levels(df: pd.DataFrame, thresholds: dict, min_change: float | None = None) -> pd.DataFrame:
    """Level per signal and overall. ``min_change``: the momentum signal only counts when the
    20-day rise is at least this large (e.g. 0.02 = 2%), so a tiny move in a very stable series
    (high z, little economic meaning) does not raise an alert."""
    out = df.copy()
    for key in SIGNALS:
        col = out[key] if key in out else pd.Series(np.nan, index=out.index)
        out[f"lvl_{key}"] = signal_level(col, thresholds, key)
    if min_change and "r20" in out:
        out.loc[~(out["r20"] >= np.log1p(float(min_change))), "lvl_momentum_z"] = 0
    out["level"] = out[[f"lvl_{k}" for k in SIGNALS]].max(axis=1).astype(int)
    out["level_name"] = out["level"].map(LEVELS)
    return out


def _id(value: float, fmt: str) -> str:
    """Format a number the Indonesian way (decimal comma), e.g. +4,4% or 2,3."""
    return format(value, fmt).replace(".", ",")


def _reasons(row) -> str:
    parts = []
    if row.get("lvl_momentum_z", 0) > 0:
        parts.append(f"naik {_id(np.expm1(row['r20']), '+.1%')} dalam 20 hari kerja (z={_id(row['momentum_z'], '.1f')})")
    if row.get("lvl_forecast_rise", 0) > 0:
        parts.append(f"prakiraan 20 hari kerja {_id(row['forecast_rise'], '+.1%')}")
    if row.get("lvl_disparity_z", 0) > 0:
        parts.append(f"{_id(np.expm1(row['disparity']), '+.1%')} di atas rata-rata nasional "
                     f"(z={_id(row['disparity_z'], '.1f')})")
    if row.get("lvl_reference_gap", 0) > 0:
        parts.append(f"{_id(row['reference_gap'], '+.1%')} di atas harga acuan")
    return "; ".join(parts) if parts else "tidak ada sinyal di atas ambang"


def build_alerts(panel: pd.DataFrame, forecasts: pd.DataFrame | None, settings) -> pd.DataFrame:
    """Alert table for the latest date of every series in ``panel``."""
    e = settings["ews"]
    sig = compute_signals(panel, int(e["momentum_window"]), int(e["zscore_lookback"]), float(e.get("z_scale_floor", 0.01)))
    latest = sig.dropna(subset=["y"]).sort_values("ds").groupby("unique_id").tail(1)
    end = panel["ds"].max()
    latest = latest[latest["ds"] >= end - pd.offsets.BDay(5)]  # skip series that stopped reporting
    fs = forecast_signals(forecasts, int(e["spike"]["horizon"]))
    latest = latest.merge(fs, on="unique_id", how="left")
    latest["reference_gap"] = reference_gap(latest, e.get("reference_prices"))
    out = assign_levels(latest, e["thresholds"], e.get("momentum_min_change"))
    out["reasons"] = out.apply(_reasons, axis=1)
    out["region"] = out["region_id"].map(region_name)
    out["island_group"] = out["region_id"].map(lambda r: REGIONS[int(r)][1])
    out["item"] = out["item_id"].map(item_name)
    cols = ["ds", "unique_id", "region_id", "region", "island_group", "item_id", "item", "y", "level", "level_name",
            "r20", "momentum_z", "forecast_price", "forecast_rise", "forecast_rise_upper",
            "disparity", "disparity_z", "reference_gap", "reasons"]
    out = out.rename(columns={"y": "price"})
    cols = ["price" if c == "y" else c for c in cols]
    return out[cols].sort_values(["level", "momentum_z"], ascending=[False, False]).reset_index(drop=True)
