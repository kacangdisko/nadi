# Data

## Source and attribution

All prices come from **PIHPS Nasional** (Pusat Informasi Harga Pangan Strategis Nasional),
published by Bank Indonesia at <https://www.bi.go.id/hargapangan>. PIHPS collects prices from
traditional markets, modern markets, wholesalers and producers across Indonesia.

* Only the public "Tabel Harga" data is used. **No internal or non-public Bank Indonesia data
  is used anywhere in this project.**
* NADI is a personal portfolio project. **It is not an official Bank Indonesia product**,
  and its forecasts and alerts are not Bank Indonesia statements or policy views.
* When you show results, cite the source, for example: *"Sumber data: PIHPS Nasional, Bank
  Indonesia (diolah)."*
* The downloader is deliberately polite: at most 3 parallel requests, a pause after each one,
  a neutral User-Agent (`nadi/0.1 (public-data research project)`), a raw cache so
  nothing is downloaded twice, and a 45-day window for the daily update.

## Coverage

| Dimension | Values |
|---|---|
| Dates | business days from January 2017 (PIHPS has no earlier data; weekends never appear) |
| Regions | `0` = national (Nasional) and `1`–`34` = provinces (PIHPS uses the 34-province list), grouped into six island groups |
| Items | 21 commodities (`com_1`–`com_21`, `level = 2`) in 10 categories (`cat_1`–`cat_10`, `level = 1`) |
| Market types | `1` Pasar Tradisional (default), `2` Pasar Modern, `3` Pedagang Besar (wholesale), `4` Produsen. The pipeline downloads 1 and 3 by default (`source.price_types`). |
| Unit | Rupiah per kg (per litre for cooking oil, as published) |

Focus series (forecasts and alerts): Beras Kualitas Medium I (`com_3`), Bawang Merah Ukuran
Sedang (`com_11`), Cabai Merah Keriting (`com_14`) and Cabai Rawit Merah (`com_16`), in
Pasar Tradisional, for all 35 regions. Change `focus.commodities` to add more.

### Island groups

| Group | Provinces (PIHPS ids) |
|---|---|
| Sumatera | 1–10 |
| Jawa | 11–16 |
| Bali-Nusa Tenggara | 17–19 |
| Kalimantan | 20–24 |
| Sulawesi | 25–30 |
| Maluku-Papua | 31–34 |

## Files

| Path | Content |
|---|---|
| `data/raw/<kind>/…/*.json.gz` | every API response as received, with the request parameters and fetch time (audit trail) |
| `data/processed/prices/pt=<id>/<year>.parquet` | tidy prices (see below) |
| `data/processed/revisions.parquet` | published values that later changed |
| `data/processed/{regions,items,price_types}.parquet` | dimension tables |
| `data/outputs/forecasts.parquet` | production forecasts, 20 business days, q10/q50/q90 |
| `data/outputs/alerts.parquet`, `alerts_history.parquet` | latest alert per focus series, and the history of daily runs |
| `data/outputs/spillover_*.parquet`, `granger_edges.parquet` | spillover tables and the lead–lag network |
| `reports/quality/latest.{json,md}` | the latest data-quality report |
| `reports/backtest/` | cutoffs, predictions per model (Parquet, not in git), summaries, DM tests, leaderboard |
| `reports/ews/` | evaluation of the alert rules |
| `dist/` | the publishable bundle with `manifest.json` (sizes and SHA-256 per file) |

### Tidy price table

| Column | Type | Meaning |
|---|---|---|
| `date` | datetime | price date |
| `price_type_id` | int8 | market type (1–4) |
| `region_id` | int8 | 0 = national, 1–34 = province |
| `item_id` | string | `com_*` commodity or `cat_*` category |
| `level` | int8 | 1 = category summary, 2 = commodity |
| `price` | float | IDR; missing values are not stored |

Key: `(date, price_type_id, region_id, item_id)`.

### Revision log

| Column | Meaning |
|---|---|
| key columns | which price changed |
| `old_price`, `new_price` | value before and after |
| `detected_at` | when the update job saw the change (WIB) |

## Query layer (DuckDB)

The dashboard, the SQL tab and Tanya Data see these relations (`nadi/db.py`):

### `harga`

| Column | Meaning |
|---|---|
| `tanggal` | price date (business days only) |
| `jenis_pasar_id`, `jenis_pasar` | market type id and name |
| `region_id`, `provinsi` | region id and name (`Nasional` for 0) |
| `pulau` | island group |
| `item_id`, `komoditas`, `kategori` | item id, commodity name, category name |
| `level` | 1 = category summary, 2 = commodity |
| `harga` | price in IDR |

### `prakiraan`

`tanggal_dasar` (last observed date), `tanggal` (forecast date), `langkah_hari_kerja` (steps
ahead, 1–20), `region_id`, `provinsi`, `item_id`, `komoditas`, `harga_terakhir`,
`batas_bawah` (q10), `median` (q50), `batas_atas` (q90), `model`.

### `peringatan`

`tanggal`, `region_id`, `provinsi`, `pulau`, `item_id`, `komoditas`, `harga`, `level` (0–3),
`status` (Normal/Waspada/Siaga/Awas), `perubahan_20_hari` (log change over 20 business
days), `z_momentum`, `prakiraan_perubahan_20_hari`, `selisih_log_nasional`, `z_disparitas`,
`alasan` (reasons in Indonesian).

### `revisi`

`tanggal`, `jenis_pasar`, `provinsi`, `komoditas`, `harga_lama`, `harga_baru`, `terdeteksi`.

### `spillover`

`item_id`, `komoditas`, `wilayah` (island group), `ke_wilayah_lain` (to others, %),
`dari_wilayah_lain` (from others, %), `net`, `indeks_total` (total spillover index, %),
`dihitung` (date computed).

## Known data issues and how they are handled

| Issue | What it looks like | Handling |
|---|---|---|
| Missing days | `"-"` in the grid | Not stored. Gaps of up to 5 business days are forward-filled in the modelling panel only; the completeness check reports the rest. |
| Zero prices | `0` instead of `"-"` on some days | Treated as missing by the parser, the store and the `harga` view. Stores built before this fix are cleaned with one call (see RUNBOOK troubleshooting). |
| Spike-and-revert entries | one day far off the series, back to normal the next day (often a typing error around holidays) | Flagged by the `spikes` check (robust z ≥ 8 against both neighbours); excluded from modelling and EWS by `clean_prices`. The stored data keeps them. |
| Implausible values | far outside the commodity's range | `bounds` check: WARN for a few isolated values, FAIL only if recent bad values exceed max(5, 1 % of recent rows). Excluded from modelling. |
| Late entries and corrections | yesterday's value appears or changes days later | The daily update re-downloads 45 days; every change is logged in `revisions`. |
| Stale prices | the same value for weeks | `staleness` check (WARN at 60 business days). Rice in particular moves rarely. |
| Category rows | `level = 1` rows summarise their commodities | Kept but marked; the `hierarchy` check compares them with their commodities. Analyses use `level = 2`. |
| Provinces created after 2022 | Papua Selatan, Papua Tengah, Papua Pegunungan, Papua Barat Daya | Not in PIHPS's province list, so not in the data. |
| Holiday dates | Idul Fitri and Idul Adha dates for future years | Government (SKB) dates where known; astronomical estimates after that, possibly one day off. |

## Licences of third-party models

The code is MIT-licensed. Pretrained models used in notebooks 03–05 have their own terms:

| Model | Licence |
|---|---|
| Chronos-2, Chronos-Bolt (Amazon) | Apache-2.0 |
| TimesFM 2.5 (Google) | Apache-2.0 |
| TimesFM 3.0 (Google) | see the model card on Hugging Face |
| Moirai 2.0 (Salesforce) | **CC-BY-NC-4.0: non-commercial use only** |

Check the model cards before using any of them outside research and education.
