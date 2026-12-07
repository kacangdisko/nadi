"""Shared fixtures: a temporary project with a small synthetic price store (no network)."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nadi.config import load_settings
from nadi.storage import PriceStore

ROOT = Path(__file__).resolve().parents[1]
FOCUS = ["com_3", "com_11", "com_14", "com_16"]
REGIONS_SMALL = [0, 11, 12, 13, 31, 33]
BASE_PRICE = {"com_3": 15000.0, "com_11": 40000.0, "com_14": 50000.0, "com_16": 60000.0}
VOL = {"com_3": 0.002, "com_11": 0.015, "com_14": 0.025, "com_16": 0.03}


def synthetic_prices(n_days: int = 520, regions=REGIONS_SMALL, items=FOCUS, price_types=(1, 3),
                     end: str = "2026-11-27", seed: int = 0) -> pd.DataFrame:
    """Random-walk prices on business days; national = mean of provinces; wholesale ≈ 85% of retail."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(end=end, periods=n_days)
    rows = []
    for item in items:
        prov = [r for r in regions if r != 0]
        paths = {}
        for r in prov:
            level = BASE_PRICE[item] * (1 + 0.1 * rng.standard_normal())
            paths[r] = level * np.exp(np.cumsum(rng.normal(0, VOL[item], n_days)))
        paths_all = dict(paths)
        if 0 in regions:
            paths_all[0] = np.mean(np.vstack(list(paths.values())), axis=0)
        for pt in price_types:
            factor = 1.0 if pt == 1 else 0.85
            for r, p in paths_all.items():
                rows.append(pd.DataFrame({"date": dates, "price_type_id": pt, "region_id": r, "item_id": item,
                                          "level": 2, "price": np.round(p * factor, -1)}))
    return pd.concat(rows, ignore_index=True)


@pytest.fixture
def project(tmp_path: Path, monkeypatch):
    """A throw-away project root with the real settings and lighter model settings."""
    for var in ("NADI_CONFIG", "NADI_HOME", "NADI_DATA_URL"):
        monkeypatch.delenv(var, raising=False)
    (tmp_path / "configs").mkdir()
    shutil.copy(ROOT / "configs" / "settings.yaml", tmp_path / "configs" / "settings.yaml")
    overrides = {
        "forecast": {
            "min_history": 120,
            "backtest": {"n_cutoffs": 2, "step": 20},
            "lightgbm": {"horizons": [1, 5, 10, 15, 20], "num_boost_round": 25, "train_window": 400},
        },
        "ews": {"zscore_lookback": 250},
    }
    s = load_settings(root=tmp_path, overrides=overrides)
    s.ensure_dirs()
    return s


@pytest.fixture
def store(project):
    st = PriceStore(project.processed_dir)
    st.write_dims()
    st.upsert(synthetic_prices(), log_revisions=False)
    return st
