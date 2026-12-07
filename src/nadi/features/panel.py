"""Build the modelling panel: one row per (series, business day).

A *series* is one (region, item) pair for one price type. Its id is ``"<region_id>|<item_id>"``,
e.g. ``"13|com_14"`` = Cabai Merah Keriting in DKI Jakarta.
"""

from __future__ import annotations

import pandas as pd

PANEL_COLUMNS = ["unique_id", "region_id", "item_id", "ds", "y", "imputed"]


def make_uid(region_id, item_id) -> str:
    return f"{int(region_id)}|{item_id}"


def split_uid(uid: str) -> tuple[int, str]:
    region, item = uid.split("|", 1)
    return int(region), item


def to_panel(prices: pd.DataFrame, price_type_id: int, item_ids=None, region_ids=None,
             max_ffill: int = 5, end=None) -> pd.DataFrame:
    """Return a business-day panel with gaps of up to ``max_ffill`` days carried forward.

    Columns: unique_id, region_id, item_id, ds, y, imputed (True where y was carried forward).
    Each series starts at its first observation and runs to ``end`` (default: last date in
    the data). Longer gaps stay NaN.
    """
    df = prices[prices["price_type_id"] == price_type_id]
    if item_ids is not None:
        df = df[df["item_id"].isin(list(item_ids))]
    if region_ids is not None:
        df = df[df["region_id"].isin(list(region_ids))]
    if df.empty:
        return pd.DataFrame(columns=PANEL_COLUMNS)
    end = pd.Timestamp(end) if end is not None else df["date"].max()
    frames = []
    for (rid, iid), g in df.groupby(["region_id", "item_id"], sort=True):
        s = g.set_index("date")["price"].sort_index()
        s = s[s.index <= end]
        if s.empty:
            continue
        idx = pd.bdate_range(s.index.min(), end)
        s = s[~s.index.duplicated(keep="last")]
        # Prices on weekends (rare) are dropped; the panel is Monday–Friday.
        raw = s.reindex(idx)
        filled = raw.ffill(limit=max_ffill)
        frames.append(pd.DataFrame({
            "unique_id": make_uid(rid, iid),
            "region_id": int(rid),
            "item_id": str(iid),
            "ds": idx,
            "y": filled.to_numpy(),
            "imputed": (raw.isna() & filled.notna()).to_numpy(),
        }))
    panel = pd.concat(frames, ignore_index=True)
    panel["region_id"] = panel["region_id"].astype("int16")
    return panel[PANEL_COLUMNS]


def last_values(panel: pd.DataFrame) -> pd.DataFrame:
    """Last date and last non-missing value per series."""
    obs = panel.dropna(subset=["y"]).sort_values("ds")
    last = obs.groupby("unique_id").tail(1)[["unique_id", "ds", "y"]]
    return last.rename(columns={"ds": "last_ds", "y": "last_y"}).reset_index(drop=True)


def future_dates(last_ds: pd.Timestamp, h: int) -> pd.DatetimeIndex:
    return pd.bdate_range(pd.Timestamp(last_ds) + pd.offsets.BDay(1), periods=h)
