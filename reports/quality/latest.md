# Data quality report

- Generated: 2026-12-07 10:17 (Asia/Jakarta)
- Data as of: 2026-12-07
- Overall status: **WARN**

| Check | Status | Result |
|---|---|---|
| schema | ✅ PASS | 1,335,551 rows match the data contract |
| uniqueness | ✅ PASS | primary key is unique |
| bounds | ⚠️ WARN | 11 prices outside plausible bounds (excluded from models) |
| freshness | ✅ PASS | latest date 2026-12-07; oldest price type is 0 business day(s) behind (limit 2) |
| coverage | ⚠️ WARN | 99.3% of expected series present (2 missing) |
| completeness | ⚠️ WARN | median series completeness 100.0% over 90 days; 4 series below 90% |
| staleness | ⚠️ WARN | 12 series unchanged for ≥ 60 business days at the latest date |
| spikes | ⚠️ WARN | 35 likely data-entry spikes since 2025-11-03, 11 in the last 90 days (excluded from models) |
| hierarchy | ⚠️ WARN | 9 of 19,967 category values (0.05%) fall outside their commodities' range |
| national | ✅ PASS | 0 of 2,288 national values fall outside the provincial range |
| revisions | ✅ PASS | no revisions logged yet |

## bounds: first rows

| date | price_type_id | region_id | item_id | level | price |
|---|---|---|---|---|---|
| 2017-06-27 | 3 | 5 | cat_1 | 1 | 750 |
| 2017-06-27 | 3 | 5 | com_3 | 2 | 500 |
| 2017-06-23 | 3 | 5 | cat_1 | 1 | 750 |
| 2017-06-23 | 3 | 5 | com_3 | 2 | 500 |
| 2017-06-22 | 3 | 5 | cat_1 | 1 | 750 |
| 2017-06-22 | 3 | 5 | com_3 | 2 | 500 |
| 2017-06-21 | 3 | 5 | cat_1 | 1 | 750 |
| 2017-06-21 | 3 | 5 | com_3 | 2 | 500 |
| 2017-06-20 | 3 | 5 | cat_1 | 1 | 750 |
| 2017-06-20 | 3 | 5 | com_3 | 2 | 500 |
| 2017-06-08 | 1 | 7 | cat_1 | 1 | 100 |

## coverage: first rows

| price_type_id | region_id | item_id |
|---|---|---|
| 3 | 3 | com_16 |
| 3 | 6 | com_16 |

## completeness: first rows

| price_type_id | region_id | item_id | completeness |
|---|---|---|---|
| 1 | 5 | com_16 | 0.7846 |
| 1 | 5 | com_11 | 0.8 |
| 1 | 5 | com_14 | 0.8 |
| 1 | 5 | com_3 | 0.8 |

## staleness: first rows

| price_type_id | region_id | item_id | unchanged_for | price | since |
|---|---|---|---|---|---|
| 1 | 13 | com_3 | 89 | 17,050 | 2026-08-04 |
| 1 | 15 | com_3 | 65 | 15,400 | 2026-09-07 |
| 1 | 31 | com_3 | 72 | 17,500 | 2026-08-27 |
| 1 | 32 | com_3 | 180 | 18,000 | 2026-03-30 |
| 3 | 10 | com_3 | 64 | 15,400 | 2026-09-09 |
| 3 | 11 | com_3 | 113 | 15,000 | 2026-07-02 |
| 3 | 15 | com_3 | 88 | 14,800 | 2026-08-06 |
| 3 | 18 | com_3 | 286 | 11,200 | 2025-11-03 |
| 3 | 19 | com_3 | 73 | 14,500 | 2026-08-27 |
| 3 | 22 | com_3 | 63 | 17,850 | 2026-09-10 |
| 3 | 29 | com_3 | 63 | 17,450 | 2026-09-10 |
| 3 | 30 | com_3 | 93 | 14,200 | 2026-07-30 |

## spikes: first rows

| price_type_id | region_id | item_id | date | price_before | price | price_after | jump_sigma |
|---|---|---|---|---|---|---|---|
| 3 | 32 | com_14 | 2026-12-03 | 71,500 | 66,500 | 120,000 | 14.5 |
| 1 | 32 | com_16 | 2026-11-12 | 200,000 | 190,000 | 200,000 | 10.26 |
| 1 | 27 | com_11 | 2026-11-11 | 40,000 | 38,150 | 40,000 | 9.471 |
| 1 | 21 | com_3 | 2026-11-05 | 20,450 | 21,700 | 20,450 | 11.87 |
| 1 | 23 | com_14 | 2026-11-03 | 80,000 | 93,750 | 80,000 | 8.943 |
| 1 | 23 | com_14 | 2026-11-02 | 94,150 | 80,000 | 93,750 | 9.183 |
| 1 | 9 | com_11 | 2026-10-12 | 37,750 | 39,500 | 37,900 | 9.063 |
| 1 | 5 | com_11 | 2026-10-09 | 39,100 | 43,500 | 39,350 | 21.33 |
| 1 | 13 | com_14 | 2026-09-25 | 59,150 | 56,650 | 60,050 | 8.637 |
| 1 | 28 | com_11 | 2026-09-23 | 41,750 | 38,500 | 41,750 | 16.21 |
| 1 | 22 | com_14 | 2026-09-18 | 94,400 | 101,250 | 92,500 | 14.01 |
| 1 | 28 | com_11 | 2026-09-04 | 41,750 | 38,500 | 43,000 | 16.21 |
| 1 | 24 | com_11 | 2026-08-27 | 43,600 | 39,850 | 43,600 | 17.99 |
| 1 | 12 | com_11 | 2026-08-25 | 34,050 | 30,250 | 34,150 | 15.58 |
| 1 | 8 | com_11 | 2026-08-24 | 33,250 | 35,500 | 33,250 | 13.1 |

## hierarchy: first rows

| date | price_type_id | region_id | item_id | price | min | max |
|---|---|---|---|---|---|---|
| 2026-07-20 | 1 | 5 | cat_5 | 37,350 | 37,850 | 37,850 |
| 2026-07-17 | 1 | 7 | cat_5 | 50,000 | 45,000 | 45,000 |
| 2026-10-12 | 1 | 9 | cat_5 | 38,400 | 39,500 | 39,500 |
| 2026-07-20 | 1 | 12 | cat_5 | 38,900 | 41,450 | 41,450 |
| 2026-07-17 | 1 | 14 | cat_5 | 36,650 | 37,250 | 37,250 |
| 2026-07-20 | 1 | 23 | cat_5 | 47,250 | 45,600 | 45,600 |
| 2026-07-22 | 1 | 23 | cat_5 | 47,250 | 45,400 | 45,400 |
| 2026-07-24 | 1 | 23 | cat_5 | 43,250 | 43,900 | 43,900 |
| 2026-07-17 | 3 | 2 | cat_5 | 26,650 | 26,950 | 26,950 |
