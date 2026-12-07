import numpy as np
import pandas as pd

from nadi.ingest.parse import parse_grid, parse_price
from nadi.ingest.pihps import GridRequest


def test_parse_price_formats():
    assert parse_price("63,750") == 63750.0
    assert parse_price(12500) == 12500.0
    for missing in ["-", "", None, "n/a", "0", 0, -5]:
        assert np.isnan(parse_price(missing))


def test_parse_grid_rows_and_missing():
    payload = {"data": [
        {"no": 1, "name": "Beras", "level": 1, "01/12/2026": "15,100", "02/12/2026": "-"},
        {"no": 2, "name": "Beras Kualitas Medium I", "level": 2, "01/12/2026": "15,950", "02/12/2026": "16,000"},
        {"no": 3, "name": "Sesuatu Yang Tidak Dikenal", "level": 2, "01/12/2026": "1,000"},
    ]}
    df = parse_grid(payload, price_type_id=1, region_id=13)
    assert set(df["item_id"]) == {"cat_1", "com_3"}
    assert len(df) == 3  # the "-" cell is dropped, the unknown row ignored
    row = df[(df["item_id"] == "com_3") & (df["date"] == pd.Timestamp("2026-12-02"))].iloc[0]
    assert row["price"] == 16000.0 and row["region_id"] == 13 and row["price_type_id"] == 1


def test_grid_request_cache_path_differs_for_commodity_subsets(tmp_path):
    full = GridRequest(1, 13, pd.Timestamp("2025-01-01").date(), pd.Timestamp("2025-12-31").date())
    focus = GridRequest(1, 13, full.start, full.end, comcat_ids=("com_3", "com_16"))
    assert full.cache_path(tmp_path, "backfill") != focus.cache_path(tmp_path, "backfill")
    params = focus.params()
    assert params["comcat_id"] == "com_3,com_16" and params["province_id"] == "13"


def test_update_fetches_only_commodities_already_stored(project, store, monkeypatch):
    from nadi.ingest import jobs

    seen = []

    def fake_run(client, st, requests, *a, **k):
        seen.extend(requests)
        return jobs.JobReport()

    monkeypatch.setattr(jobs, "_run", fake_run)
    jobs.update(project, client=object(), regions=[0], price_types=[1])
    stored = jobs.stored_commodities(store)
    assert stored and set(stored) < set(jobs.COMMODITY_IDS)
    assert seen and all(r.comcat_ids == stored for r in seen)
