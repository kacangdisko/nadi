"""Backfill and incremental update jobs.

* ``backfill``: one request per (price type, region, calendar year), cached as raw gzip JSON,
  so an interrupted backfill resumes where it stopped.
* ``update``: re-downloads the last ``update_lookback_days`` for every (price type, region),
  inserts new days and logs values that changed (revisions).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, timedelta

import pandas as pd

from ..reference import COMMODITY_IDS, NATIONAL_REGION_ID, REGIONS
from ..storage import PriceStore, UpsertResult, jakarta_now, jakarta_today
from .parse import parse_grid
from .pihps import GridRequest, PihpsClient, PihpsError

log = logging.getLogger(__name__)


@dataclass
class JobReport:
    requested: int = 0
    succeeded: int = 0
    failed: list[tuple[GridRequest, str]] = field(default_factory=list)
    upsert: UpsertResult = field(default_factory=UpsertResult)
    rows_parsed: int = 0

    def summary(self) -> str:
        return (f"requests {self.succeeded}/{self.requested} ok, {len(self.failed)} failed; "
                f"rows parsed {self.rows_parsed:,}; {self.upsert.summary()}; "
                f"revisions {len(self.upsert.revisions):,}")


def default_regions(settings) -> list[int]:
    provinces = [r for r in REGIONS if r != NATIONAL_REGION_ID]
    if settings["source"].get("include_national", True):
        return [NATIONAL_REGION_ID, *provinces]
    return provinces


def yearly_chunks(start: date, end: date) -> list[tuple[date, date]]:
    chunks = []
    for year in range(start.year, end.year + 1):
        lo = max(start, date(year, 1, 1))
        hi = min(end, date(year, 12, 31))
        if lo <= hi:
            chunks.append((lo, hi))
    return chunks


def plan_backfill(start: date, end: date, price_types: Iterable[int], regions: Iterable[int],
                  comcat_ids: Iterable[str] | None = None) -> list[GridRequest]:
    ids = tuple(comcat_ids) if comcat_ids else tuple(COMMODITY_IDS)
    return [
        GridRequest(int(pt), int(rid), lo, hi, ids)
        for pt in price_types
        for rid in regions
        for lo, hi in yearly_chunks(start, end)
    ]


def _run(client: PihpsClient, store: PriceStore, requests: list[GridRequest], raw_dir, kind: str,
         refresh_fn, workers: int, log_revisions: bool, batch_size: int = 25) -> JobReport:
    report = JobReport(requested=len(requests))
    pending: list[pd.DataFrame] = []
    detected_at = jakarta_now()

    def flush():
        if pending:
            report.upsert = report.upsert + store.upsert(pd.concat(pending, ignore_index=True),
                                                         detected_at=detected_at, log_revisions=log_revisions)
            pending.clear()

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {
            pool.submit(client.grid_cached, r, raw_dir, kind, refresh_fn(r)): r for r in requests
        }
        for i, fut in enumerate(as_completed(futures), start=1):
            req = futures[fut]
            try:
                payload = fut.result()
            except (PihpsError, OSError, ValueError) as err:
                report.failed.append((req, str(err)))
                log.error("Failed %s: %s", req, err)
                continue
            df = parse_grid(payload, req.price_type_id, req.region_id)
            report.rows_parsed += len(df)
            report.succeeded += 1
            if len(df):
                pending.append(df)
            if len(pending) >= batch_size:
                flush()
            if i % 10 == 0 or i == len(futures):
                log.info("%d/%d requests done (%d failed)", i, len(futures), len(report.failed))
    flush()
    return report


def backfill(settings, start: date | None = None, end: date | None = None,
             price_types: Iterable[int] | None = None, regions: Iterable[int] | None = None,
             workers: int | None = None, refresh_current_year: bool = True,
             client: PihpsClient | None = None, comcat_ids: Iterable[str] | None = None) -> JobReport:
    """Download history in yearly chunks (cached) and load it into the store."""
    src = settings["source"]
    start = start or date.fromisoformat(src["start_date"])
    end = end or jakarta_today().date()
    price_types = list(price_types or src["price_types"])
    regions = list(regions if regions is not None else default_regions(settings))
    client = client or PihpsClient.from_settings(settings)
    store = PriceStore(settings.processed_dir)
    store.write_dims()
    requests = plan_backfill(start, end, price_types, regions, comcat_ids)
    today = jakarta_today().date()
    log.info("Backfill: %d requests (%s..%s, price types %s, %d regions)",
             len(requests), start, end, price_types, len(regions))
    # A chunk that ends today or later is incomplete; re-download it unless told otherwise.
    refresh_fn = (lambda r: r.end >= today) if refresh_current_year else (lambda r: False)
    return _run(client, store, requests, settings.raw_dir, "backfill", refresh_fn,
                workers or src.get("max_workers", 3), log_revisions=True)


def stored_commodities(store: PriceStore) -> tuple[str, ...]:
    """Commodity ids already in the store, in reference order (empty if the store is empty).

    ``update`` maintains what was backfilled. Fetching every commodity would add a few weeks of
    data for commodities that have no history, and those short series fail the completeness check.
    """
    files = store.partition_files()
    if not files:
        return ()
    present = set(pd.concat([pd.read_parquet(f, columns=["item_id"]) for f in files])["item_id"].unique())
    return tuple(c for c in COMMODITY_IDS if c in present)


def update(settings, lookback_days: int | None = None, end: date | None = None,
           price_types: Iterable[int] | None = None, regions: Iterable[int] | None = None,
           workers: int | None = None, client: PihpsClient | None = None,
           comcat_ids: Iterable[str] | None = None) -> JobReport:
    """Re-download the recent window, insert new days, log revisions.

    Without ``comcat_ids`` it fetches the commodities already in the store (all of them if empty).
    """
    src = settings["source"]
    end = end or jakarta_today().date()
    lookback = int(lookback_days or src.get("update_lookback_days", 45))
    start = end - timedelta(days=lookback)
    price_types = list(price_types or src["price_types"])
    regions = list(regions if regions is not None else default_regions(settings))
    client = client or PihpsClient.from_settings(settings)
    store = PriceStore(settings.processed_dir)
    store.write_dims()
    kind = f"updates/{end:%Y%m%d}"
    ids = tuple(comcat_ids) if comcat_ids else stored_commodities(store) or tuple(COMMODITY_IDS)
    requests = [GridRequest(int(pt), int(rid), start, end, ids) for pt in price_types for rid in regions]
    log.info("Update: %d requests (%s..%s, %d commodities)", len(requests), start, end, len(ids))
    return _run(client, store, requests, settings.raw_dir, kind, lambda r: True,
                workers or src.get("max_workers", 3), log_revisions=True)
