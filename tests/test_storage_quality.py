import numpy as np
import pandas as pd

from nadi.quality import FAIL, PASS, WARN, find_spikes, run_quality, within_bounds
from nadi.quality.checks import check_bounds, check_hierarchy, check_uniqueness
from nadi.storage import PriceStore


def _rows(prices, date="2026-12-01", pt=1, region=13, item="com_3"):
    return pd.DataFrame({"date": pd.Timestamp(date), "price_type_id": pt, "region_id": region, "item_id": item,
                         "level": 2, "price": prices})


def test_upsert_insert_update_and_revision_log(project):
    st = PriceStore(project.processed_dir)
    r1 = st.upsert(_rows([15000.0]))
    assert (r1.inserted, r1.updated) == (1, 0)
    r2 = st.upsert(_rows([15000.0]))
    assert (r2.inserted, r2.updated, r2.unchanged) == (0, 0, 1)
    r3 = st.upsert(_rows([15500.0]))
    assert r3.updated == 1
    rev = st.read_revisions()
    assert len(rev) == 1 and rev.iloc[0]["old_price"] == 15000.0 and rev.iloc[0]["new_price"] == 15500.0
    assert st.read()["price"].tolist() == [15500.0]


def test_upsert_drops_missing_and_zero_prices(project):
    st = PriceStore(project.processed_dir)
    res = st.upsert(pd.concat([_rows([0.0]), _rows([np.nan], item="com_11"), _rows([16000.0], item="com_14")]))
    assert res.inserted == 1
    assert st.read()["item_id"].tolist() == ["com_14"]


def test_bounds_warn_for_isolated_values_fail_for_many_recent():
    old = _rows([100.0], date="2017-06-08")
    recent = pd.concat([_rows([20000.0], date=d) for d in pd.bdate_range("2026-11-01", periods=20)])
    df = pd.concat([old, recent], ignore_index=True)
    res = check_bounds(df, {"default": [1000, 1_000_000]}, recent_since=pd.Timestamp("2026-10-20"))
    assert res.status == WARN
    bad_recent = recent.assign(price=50.0)
    res = check_bounds(pd.concat([df, bad_recent.assign(item_id="com_11")]), {"default": [1000, 1_000_000]},
                       recent_since=pd.Timestamp("2026-10-20"))
    assert res.status == FAIL
    assert within_bounds(old, {"default": [1000, 1_000_000]}).tolist() == [False]


def test_uniqueness_detects_duplicates():
    df = pd.concat([_rows([1.0]), _rows([2.0])])
    assert check_uniqueness(df).status == FAIL


def test_find_spikes_spots_one_day_entry_error():
    dates = pd.bdate_range("2026-01-01", periods=60)
    price = np.full(60, 11750.0)
    price[30] = 9250.0  # one-day typo that reverts the next day
    df = pd.DataFrame({"date": dates, "price_type_id": 1, "region_id": 0, "item_id": "com_3", "level": 2, "price": price})
    spikes = find_spikes(df, k=8.0)
    assert len(spikes) == 1 and spikes.iloc[0]["date"] == dates[30]


def test_hierarchy_skips_incomplete_categories():
    # cat_1 (rice) has 6 commodities; with only com_3 loaded the check must not compare.
    df = pd.concat([_rows([15000.0]), _rows([12000.0]).assign(item_id="cat_1", level=1)])
    assert check_hierarchy(df).status == PASS


def test_run_quality_on_clean_store(project, store):
    report = run_quality(project, today=pd.Timestamp("2026-11-30"))
    by_name = {r.name: r.status for r in report.results}
    assert by_name["schema"] == PASS and by_name["uniqueness"] == PASS and by_name["bounds"] == PASS
    assert by_name["freshness"] == PASS
    assert report.status in (PASS, WARN)
    json_path, md_path = report.write(project.reports_dir)
    assert json_path.exists() and "Data quality report" in md_path.read_text()
