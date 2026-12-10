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
    assert len(df) == 3
    row = df[(df["item_id"] == "com_3") & (df["date"] == pd.Timestamp("2026-12-02"))].iloc[0]
    assert row["price"] == 16000.0 and row["region_id"] == 13 and row["price_type_id"] == 1


def test_grid_request_cache_path_differs_for_commodity_subsets(tmp_path):
    full = GridRequest(1, 13, pd.Timestamp("2025-01-01").date(), pd.Timestamp("2025-12-31").date())
    focus = GridRequest(1, 13, full.start, full.end, comcat_ids=("com_3", "com_16"))
    assert full.cache_path(tmp_path, "backfill") != focus.cache_path(tmp_path, "backfill")
    params = focus.params()
    assert params["comcat_id"] == "com_3,com_16" and params["province_id"] == "13"


class Reachable:
    def unreachable(self, req):
        return None


def test_update_fetches_only_commodities_already_stored(project, store, monkeypatch):
    from nadi.ingest import jobs

    seen = []

    def fake_run(client, st, requests, *a, **k):
        seen.extend(requests)
        return jobs.JobReport()

    monkeypatch.setattr(jobs, "_run", fake_run)
    jobs.update(project, client=Reachable(), regions=[0], price_types=[1])
    stored = jobs.stored_commodities(store)
    assert stored and set(stored) < set(jobs.COMMODITY_IDS)
    assert seen and all(r.comcat_ids == stored for r in seen)


def test_update_stops_early_when_pihps_is_unreachable(project, store, monkeypatch):
    from nadi.ingest import jobs

    class Down:
        def unreachable(self, req):
            return "HTTP 503"

    def fail_run(*a, **k):
        raise AssertionError("no requests should be sent")

    monkeypatch.setattr(jobs, "_run", fail_run)
    rep = jobs.update(project, client=Down(), regions=[0, 13], price_types=[1, 3])
    assert rep.requested == 4 and rep.succeeded == 0 and len(rep.failed) == 4
    assert all("unreachable" in reason for _, reason in rep.failed)


def test_unreachable_tries_briefly_and_restores_settings(monkeypatch):
    from nadi.ingest import pihps

    class Resp:
        status_code = 503

    class Session:
        calls = 0

        def get(self, url, params=None, timeout=None):
            Session.calls += 1
            assert timeout == 60
            return Resp()

    monkeypatch.setattr(pihps.time, "sleep", lambda s: None)
    client = pihps.PihpsClient("https://example.invalid", timeout=240, max_retries=4, session=Session())
    req = GridRequest(1, 0, pd.Timestamp("2026-12-01").date(), pd.Timestamp("2026-12-08").date(), ("com_3",))
    assert "503" in client.unreachable(req)
    assert Session.calls == 2
    assert (client.max_retries, client.timeout) == (4, 240)
