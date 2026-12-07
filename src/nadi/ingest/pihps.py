"""HTTP client for the public PIHPS Nasional price tables.

Endpoints (base ``https://www.bi.go.id/hargapangan/WebSite/TabelHarga``):

* ``GetRefPriceType``, ``GetRefProvince``, ``GetRefCommodityAndCategory``: reference lists
* ``GetGridDataDaerah``: price grid (rows = category/commodity, columns = dates)

One grid request covers one region: asking for several provinces returns one combined
series, so callers loop over regions. ``province_id=""`` gives the national series.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import random
import threading
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import requests

from ..reference import COMMODITY_IDS, NATIONAL_REGION_ID

log = logging.getLogger(__name__)


class PihpsError(RuntimeError):
    """Raised when PIHPS keeps failing after all retries."""


@dataclass(frozen=True)
class GridRequest:
    """One grid request: a price type, a region (0 = national) and a date range."""

    price_type_id: int
    region_id: int
    start: date
    end: date
    comcat_ids: tuple[str, ...] = tuple(COMMODITY_IDS)

    def params(self) -> dict[str, str]:
        return {
            "price_type_id": str(self.price_type_id),
            "comcat_id": ",".join(self.comcat_ids),
            "province_id": "" if self.region_id == NATIONAL_REGION_ID else str(self.region_id),
            "regency_id": "",
            "market_id": "",
            "tipe_laporan": "1",  # daily report
            "start_date": self.start.isoformat(),
            "end_date": self.end.isoformat(),
        }

    def cache_path(self, raw_dir: Path, kind: str = "backfill") -> Path:
        name = f"{self.start:%Y%m%d}_{self.end:%Y%m%d}"
        if tuple(sorted(self.comcat_ids)) != tuple(sorted(COMMODITY_IDS)):
            # A subset of commodities gets its own cache file, so it is never mistaken for a full download.
            digest = hashlib.sha1(",".join(sorted(self.comcat_ids)).encode()).hexdigest()[:8]
            name += f"_c{digest}"
        name += ".json.gz"
        return raw_dir / kind / f"pt={self.price_type_id}" / f"region={self.region_id}" / name


class PihpsClient:
    """Small, polite client: retries with backoff, a per-thread delay and a neutral User-Agent."""

    def __init__(self, base_url: str, timeout: float = 240, max_retries: int = 4,
                 min_delay: float = 1.0, user_agent: str = "nadi/0.1",
                 session: requests.Session | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.min_delay = min_delay
        self.user_agent = user_agent
        self._session = session
        self._local = threading.local()

    @classmethod
    def from_settings(cls, settings) -> PihpsClient:
        src = settings["source"]
        return cls(
            base_url=src["base_url"],
            timeout=src.get("timeout_seconds", 240),
            max_retries=src.get("max_retries", 4),
            min_delay=src.get("min_delay_seconds", 1.0),
            user_agent=src.get("user_agent", "nadi/0.1"),
        )

    # requests.Session is not guaranteed thread-safe, so each worker thread gets its own.
    def _sess(self) -> requests.Session:
        if self._session is not None:
            return self._session
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update({
                "User-Agent": self.user_agent,
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json, text/javascript, */*; q=0.01",
            })
            self._local.session = sess
        return sess

    def get_json(self, endpoint: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}/{endpoint}"
        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self._sess().get(url, params=params or {}, timeout=self.timeout)
                if resp.status_code >= 500 or resp.status_code == 429:
                    raise PihpsError(f"HTTP {resp.status_code}")
                resp.raise_for_status()
                payload = resp.json()
                if not isinstance(payload, dict) or "data" not in payload:
                    raise PihpsError(f"Unexpected payload shape from {endpoint}")
                return payload
            except (requests.RequestException, ValueError, PihpsError) as err:
                last_err = err
                wait = min(60.0, 2.0 ** attempt) + random.uniform(0, 1)
                log.warning("PIHPS %s failed (attempt %d/%d): %s; retrying in %.1fs",
                            endpoint, attempt, self.max_retries, err, wait)
                time.sleep(wait)
            finally:
                if self.min_delay:
                    time.sleep(self.min_delay)
        raise PihpsError(f"{endpoint} failed after {self.max_retries} attempts: {last_err}")

    # Reference lists -------------------------------------------------------------------
    def price_types(self) -> list[dict]:
        return self.get_json("GetRefPriceType")["data"]

    def provinces(self) -> list[dict]:
        return self.get_json("GetRefProvince")["data"]

    def commodities(self) -> list[dict]:
        return self.get_json("GetRefCommodityAndCategory")["data"]

    # Prices ----------------------------------------------------------------------------
    def grid(self, req: GridRequest) -> dict[str, Any]:
        return self.get_json("GetGridDataDaerah", req.params())

    def grid_cached(self, req: GridRequest, raw_dir: Path, kind: str = "backfill",
                    refresh: bool = False) -> dict[str, Any]:
        """Return the grid for ``req``, reading/writing a gzip JSON cache under ``raw_dir``."""
        path = req.cache_path(raw_dir, kind)
        if path.exists() and not refresh:
            return read_raw(path)
        payload = self.grid(req)
        write_raw(path, payload, req)
        return payload


def write_raw(path: Path, payload: dict, req: GridRequest | None = None) -> None:
    """Write a raw response (plus request metadata) atomically as gzip JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "payload": payload}
    if req is not None:
        record["request"] = {**req.params(), "region_id": req.region_id}
    tmp = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(record, fh, ensure_ascii=False)
    tmp.replace(path)


def read_raw(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        record = json.load(fh)
    return record["payload"] if "payload" in record else record
