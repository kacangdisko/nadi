"""Parquet storage for the tidy price table, with upserts and a revision log.

Layout under ``processed_dir``::

    prices/pt=<price_type_id>/<year>.parquet   fact rows (all columns kept in each file)
    revisions.parquet                          values that changed after first publication
    regions.parquet, items.parquet, price_types.parquet   dimension tables

The primary key is (date, price_type_id, region_id, item_id). An upsert inserts new keys,
replaces changed prices and logs each change as a revision. Keys missing from a new
download are kept as they were; a value turning into "-" is not treated as a deletion.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from .ingest.parse import PRICE_COLUMNS, coerce_prices, empty_prices
from .reference import items_frame, price_types_frame, regions_frame

log = logging.getLogger(__name__)

KEY = ["date", "price_type_id", "region_id", "item_id"]
REVISION_COLUMNS = KEY + ["old_price", "new_price", "detected_at"]


@dataclass
class UpsertResult:
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    revisions: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=REVISION_COLUMNS))

    def __add__(self, other: UpsertResult) -> UpsertResult:
        revs = [r for r in (self.revisions, other.revisions) if len(r)]
        return UpsertResult(
            self.inserted + other.inserted,
            self.updated + other.updated,
            self.unchanged + other.unchanged,
            pd.concat(revs, ignore_index=True) if revs else pd.DataFrame(columns=REVISION_COLUMNS),
        )

    def summary(self) -> str:
        return f"inserted={self.inserted:,} updated={self.updated:,} unchanged={self.unchanged:,}"


class PriceStore:
    def __init__(self, processed_dir: Path):
        self.root = Path(processed_dir)
        self.prices_dir = self.root / "prices"
        self.revisions_path = self.root / "revisions.parquet"

    # ------------------------------------------------------------------ paths
    def partition_path(self, price_type_id: int, year: int) -> Path:
        return self.prices_dir / f"pt={int(price_type_id)}" / f"{int(year)}.parquet"

    def partition_files(self) -> list[Path]:
        return sorted(self.prices_dir.glob("pt=*/*.parquet"))

    def exists(self) -> bool:
        return bool(self.partition_files())

    @property
    def glob(self) -> str:
        return str(self.prices_dir / "pt=*" / "*.parquet")

    # ------------------------------------------------------------------ writes
    def write_dims(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        regions_frame().to_parquet(self.root / "regions.parquet", index=False)
        items_frame().to_parquet(self.root / "items.parquet", index=False)
        price_types_frame().to_parquet(self.root / "price_types.parquet", index=False)

    def upsert(self, new: pd.DataFrame, detected_at: pd.Timestamp | None = None,
               log_revisions: bool = True) -> UpsertResult:
        """Merge ``new`` rows into the store; return counts and the revisions found."""
        if new is None or new.empty:
            return UpsertResult()
        detected_at = jakarta_now() if detected_at is None else pd.Timestamp(detected_at)
        if detected_at.tzinfo is not None:
            detected_at = detected_at.tz_convert("Asia/Jakarta").tz_localize(None)
        new = coerce_prices(new[PRICE_COLUMNS]).drop_duplicates(KEY, keep="last")
        new = new[new["price"] > 0]  # missing values (NaN, or 0 as PIHPS sometimes shows) are not stored
        total = UpsertResult()
        for (pt, year), chunk in new.groupby([new["price_type_id"], new["date"].dt.year]):
            total = total + self._upsert_partition(int(pt), int(year), chunk, detected_at)
        if log_revisions and len(total.revisions):
            self._append_revisions(total.revisions)
        return total

    def _upsert_partition(self, pt: int, year: int, chunk: pd.DataFrame,
                          detected_at: pd.Timestamp) -> UpsertResult:
        path = self.partition_path(pt, year)
        old = coerce_prices(pd.read_parquet(path)) if path.exists() else empty_prices()
        merged = old.merge(chunk, on=KEY, how="outer", suffixes=("_old", "_new"), indicator=True)
        both = merged["_merge"] == "both"
        changed = both & ~np.isclose(merged["price_old"], merged["price_new"], rtol=0, atol=1e-6)
        result = UpsertResult(
            inserted=int((merged["_merge"] == "right_only").sum()),
            updated=int(changed.sum()),
            unchanged=int((both & ~changed).sum()),
        )
        if result.updated:
            rev = merged.loc[changed, KEY + ["price_old", "price_new"]].rename(
                columns={"price_old": "old_price", "price_new": "new_price"})
            rev["detected_at"] = detected_at
            result.revisions = rev.reset_index(drop=True)
        out = pd.DataFrame({k: merged[k] for k in KEY})
        out["level"] = merged["level_new"].fillna(merged["level_old"])
        out["price"] = merged["price_new"].where(merged["_merge"] != "left_only", merged["price_old"])
        out = coerce_prices(out[PRICE_COLUMNS]).sort_values(["region_id", "item_id", "date"])
        _atomic_parquet(out, path)
        return result

    def _append_revisions(self, revisions: pd.DataFrame) -> None:
        revisions = revisions[REVISION_COLUMNS].copy()
        if self.revisions_path.exists():
            revisions = pd.concat([pd.read_parquet(self.revisions_path), revisions], ignore_index=True)
        _atomic_parquet(revisions, self.revisions_path)

    def replace_all(self, prices: pd.DataFrame) -> None:
        """Rebuild every partition from one table (used by ``fetch`` to restore a bundle)."""
        prices = coerce_prices(prices[PRICE_COLUMNS])
        for old in self.partition_files():
            old.unlink()
        for (pt, year), chunk in prices.groupby([prices["price_type_id"], prices["date"].dt.year]):
            _atomic_parquet(chunk.sort_values(["region_id", "item_id", "date"]),
                            self.partition_path(int(pt), int(year)))

    # ------------------------------------------------------------------ reads
    def read(self, price_type_ids=None, item_ids=None, region_ids=None, start=None, end=None,
             level: int | None = None) -> pd.DataFrame:
        """Read prices with optional filters (pushed down to DuckDB)."""
        if not self.exists():
            return empty_prices()
        where, params = [], []
        if price_type_ids is not None:
            where.append(f"price_type_id IN ({','.join('?' * len(list(price_type_ids)))})")
            params += [int(x) for x in price_type_ids]
        if item_ids is not None:
            where.append(f"item_id IN ({','.join('?' * len(list(item_ids)))})")
            params += [str(x) for x in item_ids]
        if region_ids is not None:
            where.append(f"region_id IN ({','.join('?' * len(list(region_ids)))})")
            params += [int(x) for x in region_ids]
        if start is not None:
            where.append("date >= ?")
            params.append(pd.Timestamp(start).to_pydatetime())
        if end is not None:
            where.append("date <= ?")
            params.append(pd.Timestamp(end).to_pydatetime())
        if level is not None:
            where.append("level = ?")
            params.append(int(level))
        sql = f"SELECT {', '.join(PRICE_COLUMNS)} FROM read_parquet(?)"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY price_type_id, region_id, item_id, date"
        con = duckdb.connect()
        try:
            df = con.execute(sql, [self.glob, *params]).df()
        finally:
            con.close()
        return coerce_prices(df)

    def read_revisions(self) -> pd.DataFrame:
        if not self.revisions_path.exists():
            return pd.DataFrame(columns=REVISION_COLUMNS)
        return pd.read_parquet(self.revisions_path)

    def latest_date(self, price_type_id: int | None = None) -> pd.Timestamp | None:
        if not self.exists():
            return None
        con = duckdb.connect()
        try:
            sql = "SELECT max(date) FROM read_parquet(?)"
            params = [self.glob]
            if price_type_id is not None:
                sql += " WHERE price_type_id = ?"
                params.append(int(price_type_id))
            value = con.execute(sql, params).fetchone()[0]
        finally:
            con.close()
        return pd.Timestamp(value) if value is not None else None


def jakarta_now() -> pd.Timestamp:
    """Current wall-clock time in Asia/Jakarta, without timezone info."""
    return pd.Timestamp.now(tz="Asia/Jakarta").tz_localize(None)


def jakarta_today() -> pd.Timestamp:
    return jakarta_now().normalize()


def _atomic_parquet(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.parquet")
    df.to_parquet(tmp, index=False, compression="zstd")
    tmp.replace(path)
