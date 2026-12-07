"""Turn PIHPS grid responses into tidy rows.

A grid response looks like::

    {"data": [{"no": "I", "name": "Cabai Merah", "level": 1, "01/12/2026": "67,000", ...},
              {"no": 1, "name": "Cabai Merah Besar", "level": 2, "01/12/2026": "65,550", ...}]}

Each row is matched to an item id by (level, name). Prices are strings with a thousands
separator; ``"-"`` means no data that day.
"""

from __future__ import annotations

import logging
import re

import numpy as np
import pandas as pd

from ..reference import item_lookup, normalize_name

log = logging.getLogger(__name__)

PRICE_COLUMNS = ["date", "price_type_id", "region_id", "item_id", "level", "price"]
_DATE_KEY = re.compile(r"^\d{2}/\d{2}/\d{4}$")


def parse_price(value) -> float:
    """``"63,750"`` -> 63750.0; ``"-"``, empty, junk, zero or negative -> NaN.

    PIHPS occasionally shows 0 where no price was collected; a price is never zero.
    """
    if value is None:
        return np.nan
    if isinstance(value, (int, float)):
        out = float(value)
    else:
        text = str(value).strip().replace(",", "")
        if not text or text == "-":
            return np.nan
        try:
            out = float(text)
        except ValueError:
            return np.nan
    return out if out > 0 else np.nan


def parse_grid(payload: dict, price_type_id: int, region_id: int,
               drop_missing: bool = True) -> pd.DataFrame:
    """Parse one grid payload into tidy rows (see ``PRICE_COLUMNS``)."""
    rows = payload.get("data") or []
    lookup = item_lookup()
    records = []
    unknown = set()
    for row in rows:
        level = int(row.get("level", 2))
        item_id = lookup.get((level, normalize_name(row.get("name", ""))))
        if item_id is None:
            unknown.add((level, row.get("name")))
            continue
        for key, value in row.items():
            if _DATE_KEY.match(str(key)):
                records.append((key, item_id, level, parse_price(value)))
    if unknown:
        log.warning("Unknown grid rows ignored (update reference.ITEMS?): %s", sorted(unknown))
    if not records:
        return empty_prices()
    df = pd.DataFrame(records, columns=["date", "item_id", "level", "price"])
    df["date"] = pd.to_datetime(df["date"], format="%d/%m/%Y")
    df["price_type_id"] = price_type_id
    df["region_id"] = region_id
    if drop_missing:
        df = df.dropna(subset=["price"])
    return coerce_prices(df[PRICE_COLUMNS])


def empty_prices() -> pd.DataFrame:
    return coerce_prices(pd.DataFrame({c: [] for c in PRICE_COLUMNS}))


def coerce_prices(df: pd.DataFrame) -> pd.DataFrame:
    """Apply the canonical dtypes of the prices table."""
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"]).astype("datetime64[ns]")
    out["price_type_id"] = out["price_type_id"].astype("int8")
    out["region_id"] = out["region_id"].astype("int16")
    out["item_id"] = out["item_id"].astype("string")
    out["level"] = out["level"].astype("int8")
    out["price"] = out["price"].astype("float64")
    return out.reset_index(drop=True)
