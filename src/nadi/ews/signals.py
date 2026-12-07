from __future__ import annotations

import numpy as np
import pandas as pd

from ..reference import NATIONAL_REGION_ID


def _robust_z(x: pd.Series, groups: pd.Series, lookback: int, min_periods: int = 120,
              floor: float = 0.01) -> pd.Series:
    def per_series(s: pd.Series) -> pd.Series:
        past = s.shift(1)
        med = past.rolling(lookback, min_periods=min_periods).median()
        mad = (past - med).abs().rolling(lookback, min_periods=min_periods).median()
        scale = (1.4826 * mad).clip(lower=floor)
        return (s - med) / scale

    return x.groupby(groups, sort=False).transform(per_series)


def compute_signals(panel: pd.DataFrame, window: int = 20, lookback: int = 750, scale_floor: float = 0.01) -> pd.DataFrame:
    df = panel.sort_values(["unique_id", "ds"]).reset_index(drop=True).copy()
    df["ly"] = np.log(df["y"])
    df["r20"] = df["ly"] - df.groupby("unique_id", sort=False)["ly"].shift(window)
    df["momentum_z"] = _robust_z(df["r20"], df["unique_id"], lookback, floor=scale_floor)
    nat = df.loc[df["region_id"] == NATIONAL_REGION_ID, ["item_id", "ds", "ly"]].rename(columns={"ly": "nat_ly"})
    df = df.merge(nat, on=["item_id", "ds"], how="left")
    df["disparity"] = df["ly"] - df["nat_ly"]
    df.loc[df["region_id"] == NATIONAL_REGION_ID, "disparity"] = np.nan
    df["disparity_z"] = _robust_z(df["disparity"], df["unique_id"], lookback, floor=scale_floor)
    df = df.sort_values(["unique_id", "ds"]).reset_index(drop=True)
    return df[["unique_id", "region_id", "item_id", "ds", "y", "r20", "momentum_z", "disparity", "disparity_z"]]


def forecast_signals(forecasts: pd.DataFrame, horizon: int = 20) -> pd.DataFrame:
    if forecasts is None or forecasts.empty:
        return pd.DataFrame(columns=["unique_id", "forecast_rise", "forecast_rise_upper", "forecast_price"])
    f = forecasts[forecasts["h"] == min(horizon, int(forecasts["h"].max()))]
    qcols = sorted([c for c in f.columns if c.startswith("q") and c[1:].replace(".", "").isdigit()],
                   key=lambda c: float(c[1:]))
    upper = qcols[-1]
    base = f["last_y"] if "last_y" in f else np.nan
    out = pd.DataFrame({
        "unique_id": f["unique_id"].to_numpy(),
        "forecast_price": f["q50"].to_numpy(),
        "forecast_rise": (f["q50"] / base - 1).to_numpy(),
        "forecast_rise_upper": (f[upper] / base - 1).to_numpy(),
    })
    return out


def reference_gap(df: pd.DataFrame, reference_prices: dict | None) -> pd.Series:
    if not reference_prices:
        return pd.Series(np.nan, index=df.index)
    ref = df["item_id"].map({str(k): float(v) for k, v in reference_prices.items()})
    return df["y"] / ref - 1
