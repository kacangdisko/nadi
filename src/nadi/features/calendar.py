"""Indonesian event calendar features.

Food demand peaks during Ramadan and before Idul Fitri, and again around Idul Adha,
Natal and Tahun Baru. Because the Islamic holidays move about 11 days earlier each year,
"days until Idul Fitri" captures their effect much better than the month does.

Dates are the government (SKB) dates where known and astronomical estimates for later
years. They may be one day off, which does not matter for these features. Edit the
lists if you need exact dates.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

IDUL_FITRI = pd.to_datetime([
    "2016-07-06", "2017-06-25", "2018-06-15", "2019-06-05", "2020-05-24", "2021-05-13",
    "2022-05-02", "2023-04-22", "2024-04-10", "2025-03-31", "2026-03-20", "2027-03-10",
    "2028-02-27", "2029-02-14", "2030-02-04",
])
IDUL_ADHA = pd.to_datetime([
    "2016-09-12", "2017-09-01", "2018-08-22", "2019-08-11", "2020-07-31", "2021-07-20",
    "2022-07-10", "2023-06-29", "2024-06-17", "2025-06-06", "2026-05-27", "2027-05-17",
    "2028-05-05", "2029-04-24", "2030-04-13",
])
RAMADAN_DAYS = 30


def _days_until(dates: pd.DatetimeIndex, events: pd.DatetimeIndex, cap: int = 365) -> np.ndarray:
    ev = events.sort_values().values
    d = dates.values
    idx = np.searchsorted(ev, d, side="left")
    out = np.full(len(d), cap, dtype=float)
    ok = idx < len(ev)
    out[ok] = (ev[idx[ok]] - d[ok]) / np.timedelta64(1, "D")
    return np.minimum(out, cap)


def _days_since(dates: pd.DatetimeIndex, events: pd.DatetimeIndex, cap: int = 365) -> np.ndarray:
    ev = events.sort_values().values
    d = dates.values
    idx = np.searchsorted(ev, d, side="right") - 1
    out = np.full(len(d), cap, dtype=float)
    ok = idx >= 0
    out[ok] = (d[ok] - ev[idx[ok]]) / np.timedelta64(1, "D")
    return np.minimum(out, cap)


def _days_until_christmas(dates: pd.DatetimeIndex) -> np.ndarray:
    this_year = pd.to_datetime(dates.year.astype(str) + "-12-25")
    next_year = pd.to_datetime((dates.year + 1).astype(str) + "-12-25")
    target = np.where(dates <= this_year, this_year, next_year)
    return ((pd.DatetimeIndex(target) - dates) / pd.Timedelta(1, unit="D")).to_numpy(dtype=float)


def calendar_features(dates, prefix: str = "") -> pd.DataFrame:
    """Calendar features for each date (index aligned with the input order)."""
    idx = pd.DatetimeIndex(pd.to_datetime(dates))
    to_eid = _days_until(idx, IDUL_FITRI)
    doy = idx.dayofyear.to_numpy()
    feats = {
        "dow": idx.dayofweek.to_numpy(),
        "month": idx.month.to_numpy(),
        "doy_sin": np.sin(2 * np.pi * doy / 365.25),
        "doy_cos": np.cos(2 * np.pi * doy / 365.25),
        "days_to_eid": to_eid,
        "days_since_eid": _days_since(idx, IDUL_FITRI),
        "ramadan": ((to_eid > 0) & (to_eid <= RAMADAN_DAYS)).astype(int),
        "days_to_adha": _days_until(idx, IDUL_ADHA),
        "days_to_christmas": _days_until_christmas(idx),
    }
    out = pd.DataFrame(feats)
    if prefix:
        out.columns = [f"{prefix}{c}" for c in out.columns]
    return out


def next_event(date, events: pd.DatetimeIndex = IDUL_FITRI) -> pd.Timestamp | None:
    date = pd.Timestamp(date)
    later = events[events >= date]
    return later.min() if len(later) else None
