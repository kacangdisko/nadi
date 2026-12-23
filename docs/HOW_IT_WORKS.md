# How NADI works

This document follows one price on its way through NADI: from the PIHPS website, through
cleaning and storage, into the forecasts and alerts, and finally onto the dashboard. Each
step says what happens, why, and where the code lives. For the formulas and results, see
[METHODOLOGY.md](METHODOLOGY.md). For the column-by-column data dictionary, see
[DATA.md](DATA.md).

> NADI is an independent project built on public PIHPS data. It is **not an official Bank
> Indonesia product**.

## The big picture

```mermaid
flowchart LR
    A["1 · Gather<br/>PIHPS JSON"] --> B["2 · Parse<br/>grid → tidy rows"]
    B --> C["3 · Store<br/>Parquet + revisions"]
    C --> D{"4 · Quality gate<br/>11 checks"}
    D -->|FAIL| X["stop:<br/>nothing published"]
    D -->|PASS / WARN| E["5 · Preprocess<br/>clean + business-day panel"]
    E --> F["6 · Forecast<br/>20 business days"]
    E --> G["7 · Early warning<br/>4 signals → 4 levels"]
    F --> G
    E --> H["8 · Spillover<br/>weekly, island groups"]
    G --> I["9 · Publish<br/>bundle → GitHub Release"]
    F --> I
    H --> I
    I --> J["10 · Dashboard<br/>+ Tanya Data"]
```

Every weekday a GitHub Action runs steps 1–9. The dashboard (step 10) downloads what was
published. Nothing in this chain needs a server or a database you have to keep running: the
data lives in Parquet files, and the published copy is a GitHub Release.

| Step | Code | Output |
|---|---|---|
| 1 Gather | `src/nadi/ingest/pihps.py`, `ingest/jobs.py` | `data/raw/**/*.json.gz` |
| 2 Parse | `ingest/parse.py` | tidy rows in memory |
| 3 Store | `storage.py` | `data/processed/prices/`, `revisions.parquet` |
| 4 Quality | `quality/checks.py` | `reports/quality/latest.{json,md}` |
| 5 Preprocess | `pipeline.clean_prices`, `features/panel.py` | modelling panels in memory |
| 6 Forecast | `models/`, `backtest.py`, `metrics.py` | `data/outputs/forecasts.parquet`, `reports/backtest/` |
| 7 Early warning | `ews/signals.py`, `ews/alerts.py` | `data/outputs/alerts.parquet` |
| 8 Spillover | `ews/spillover.py` | `data/outputs/spillover_*.parquet` |
| 9 Publish | `pipeline.bundle` | `dist/` + `manifest.json` → release `data-latest` |
| 10 Show | `app/`, `db.py`, `assistant/` | the Streamlit dashboard |

---

## 1. Gathering the data

### Where the prices come from

PIHPS Nasional (<https://www.bi.go.id/hargapangan>) publishes daily food prices collected
from markets across Indonesia. Its public "Tabel Harga" page fills its table from a few JSON
endpoints. NADI calls the same endpoints a browser would:

| Endpoint | Returns |
|---|---|
| `GetRefPriceType`, `GetRefProvince`, `GetRefCommodityAndCategory` | the reference lists (market types, provinces, commodities) |
| `GetGridDataDaerah` | the price table itself: one row per item, one column per date |

One call to `GetGridDataDaerah` asks for **one market type × one region × one date range ×
a list of commodities** (`GridRequest` in `pihps.py`). "Region" is either a province
(`1`–`34`) or the national average (`0`).

NADI downloads two market types by default (`source.price_types: [1, 3]`):

* `1` Pasar Tradisional, the retail price that is forecast;
* `3` Pedagang Besar, the wholesale price, used as an extra input to the model.

### Two ways of downloading

| Job | Command | What it asks for | When |
|---|---|---|---|
| **Backfill** | `nadi backfill --items focus` | one request per market type × region × **calendar year**, from 2017 to today | once, to build the history |
| **Update** | `nadi update` (inside `nadi daily`) | one request per market type × region for the **last 45 calendar days** | every weekday |

For the focus set this is 2 market types × 35 regions × 10 years = **700 requests** for the
backfill (about an hour), and 2 × 35 = **70 requests** for each update.

The update re-downloads 45 days, not just yesterday, on purpose. PIHPS fills in late
reports and corrects earlier values for days or weeks afterwards. Re-reading the recent
window picks those up, and step 3 records every change.

### Being a polite client

* At most 3 requests at a time, with a 1-second pause after each one.
* A neutral User-Agent, `nadi/0.1 (public-data research project)`.
* Every response is saved, gzip-compressed, under `data/raw/<job>/pt=<type>/region=<id>/`,
  together with the request parameters and the time it was fetched. A backfill that is
  interrupted resumes from the cache, and nothing is downloaded twice. The raw files are
  also the audit trail: any stored price can be traced back to the response it came from.

### When PIHPS misbehaves

* **A single request fails** (timeout, HTTP 5xx or 429, or a page that isn't JSON): it is
  tried up to 4 times, waiting about 2, 4 and 8 seconds between attempts.
* **PIHPS is down altogether:** before the 70 update requests, one small test request is
  sent (national price of one commodity, last 7 days, 2 attempts). If it fails, the update
  stops within seconds instead of retrying every request for up to an hour.
* **More than 20 % of the requests fail:** the daily run stops with exit code 2 and
  publishes nothing. The dashboard keeps the last good data, and the next successful run
  fills the gap, because it re-reads the last 45 days anyway.

---

## 2. Parsing: from a grid to tidy rows

PIHPS returns the table as it appears on screen: items as rows, dates as columns, prices as
text with thousands separators.

```json
{"data": [
  {"no": 1, "name": "Beras",                   "level": 1, "01/12/2026": "15,100", "02/12/2026": "-"},
  {"no": 2, "name": "Beras Kualitas Medium I", "level": 2, "01/12/2026": "15,950", "02/12/2026": "16,000"}
]}
```

`parse_grid` (`ingest/parse.py`) turns this into one row per price:

| date | price_type_id | region_id | item_id | level | price |
|---|---|---|---|---|---|
| 2026-12-01 | 1 | 13 | cat_1 | 1 | 15100 |
| 2026-12-01 | 1 | 13 | com_3 | 2 | 15950 |
| 2026-12-02 | 1 | 13 | com_3 | 2 | 16000 |

What happens on the way:

* **Names become stable ids.** "Beras Kualitas Medium I" becomes `com_3` through the lookup
  in `reference.py`. Names are normalized first (extra spaces and capitalisation are
  ignored). An unknown name is skipped with a warning; `nadi refs` compares the live
  reference lists with `reference.py` when PIHPS renames something.
* **Prices become numbers.** `"15,950"` → `15950.0`.
* **Missing stays missing.** `"-"`, empty cells and `0` (PIHPS sometimes shows 0 for "no
  data") become missing and are not stored at all. A missing price is never written as 0.
* **Levels are kept apart.** `level = 1` rows are category averages (e.g. "Beras"),
  `level = 2` rows are commodities. Analyses use level 2; the category rows are only used
  in a quality check.

---

## 3. Storing the data

### Layout

`PriceStore` (`storage.py`) keeps one Parquet file per market type and year:

```
data/processed/
├── prices/
│   ├── pt=1/2017.parquet … 2026.parquet
│   └── pt=3/2017.parquet … 2026.parquet
├── revisions.parquet
└── regions.parquet, items.parquet, price_types.parquet
```

Each price is identified by its **key** `(date, price_type_id, region_id, item_id)`. Parquet
keeps the files small, and DuckDB can query the folder directly. Files are written to a
temporary path and then renamed, so a crash never leaves a half-written file.

### Upsert and revisions

New rows are merged into the store with an **upsert**, comparing on the key:

| Situation | Result |
|---|---|
| key not stored yet | inserted |
| key stored, same price | unchanged |
| key stored, different price | price replaced, **and** the old and new value written to `revisions.parquet` with the time it was detected |
| key stored, missing in the new download | kept as it was (a value that turns into `"-"` is not deleted) |

The revision log shows how often, and by how much, PIHPS changes prices after first
publishing them. It is visible on the dashboard's *Kualitas data* page and in the `revisi`
view.

---

## 4. Checking the quality

Before anything is modelled or published, `nadi quality` runs eleven checks on the store and
writes a report to `reports/quality/latest.md`. Each check returns PASS, WARN or FAIL.

| Group | Checks | Typical WARN |
|---|---|---|
| Structure | schema, uniqueness | — (these only PASS or FAIL) |
| Values | bounds, spikes, staleness, revisions | a one-day typo; rice unchanged for 60 business days |
| Timeliness | freshness | latest date more than 2 business days old |
| Completeness | coverage, completeness | a province missing a commodity; a series under 90 % filled |
| Consistency | hierarchy, national | a category average outside its commodities' range |

**A FAIL stops the daily run** (exit code 3) and nothing is published. WARNs are reported
but don't block, because real data always has a few. The thresholds are in the `quality`
section of `configs/settings.yaml`, and each check is described in
[METHODOLOGY.md § 1](METHODOLOGY.md#1-data-quality).

---

## 5. Preprocessing for the models

The store keeps the data exactly as published. Before modelling, a cleaned copy is made in
memory. The stored data is never changed by this step, so the quality report and the
dashboard's raw views still show everything.

### 5.1 Selecting

`focus_panels` (`pipeline.py`) reads only what the models need:

* the four focus commodities (`focus.commodities`): Beras Medium I, Bawang Merah, Cabai
  Merah Keriting and Cabai Rawit Merah;
* level 2 (commodities, not categories);
* retail (`price_type_id = 1`) and wholesale (`3`), for all 35 regions.

### 5.2 Cleaning

`clean_prices` removes two kinds of bad values:

1. **Implausible prices:** outside `quality.price_bounds` (IDR 1,000 – 1,000,000 per kg).
2. **Spike-and-revert days:** one day far away from both neighbours, then straight back.
   For each series the daily log change is compared with a robust scale
   (1.4826 × the median absolute deviation). A day is removed when its jump is more than
   8 of those units, the next day moves the other way, and that move undoes at least 80 %
   of the jump. This pattern is almost always a typing error (an extra zero, a misplaced
   digit). A real price shock doesn't revert the next day, so it is kept.

The first full quality report found 11 out-of-bounds prices and 35 spike-and-revert days
in the last 400 days; all of them are left out of the models.

### 5.3 Building the panel

`to_panel` (`features/panel.py`) turns the rows into a **panel**: one time series per
region × commodity, called a `unique_id` such as `13|com_11` (Jawa Tengah, Bawang Merah).

* **Business days only.** Each series is put on a Monday–Friday calendar from its first
  date to the last date in the data. PIHPS has no weekend prices, so this is the natural
  time step, and every series lines up on the same dates.
* **Short gaps are filled, long gaps are not.** A missing day is filled with the last known
  price for at most 5 business days (`forecast.max_ffill`). Longer gaps stay missing, so a
  province that stopped reporting doesn't look like a flat price. Every filled value is
  marked `imputed = True`, and the models never learn from an imputed target.
* **Two panels.** The retail panel is what gets forecast. The wholesale panel, built the
  same way, is an input to LightGBM (the retail–wholesale gap often moves first).

### 5.4 Model-specific transforms

| Model | Transform |
|---|---|
| AutoETS, AutoARIMA | fitted on log prices; last 750 business days per series |
| LightGBM | features and targets are **log changes**, so a Rp 2,000 rise means the same for rice (Rp 15,000) and chillies (Rp 60,000) |
| Pretrained models | the last 1,024 prices of each series, unchanged; they scale internally |

Series with fewer than 250 observations before a forecast date are skipped
(`forecast.min_history`).

---

## 6. Forecasting

### What is forecast

For every series, the retail price **1 to 20 business days ahead** (about one month), as
three quantiles:

* **q50**, the median: the point forecast;
* **q10** and **q90**: the lower and upper bound. The price should fall between them about
  80 % of the time.

### The models

All models share one interface, `fit(panel, wholesale).predict(h)`, so they can be swapped
and compared fairly.

| Family | Models | How they work |
|---|---|---|
| Baselines | naive, seasonal naive | "the price stays where it is"; the yardstick every other model must beat |
| Statistical | AutoETS, AutoARIMA | one model per series, fitted on its own history |
| Machine learning | **LightGBM** (production) | one global model for all series, trained on hand-made features |
| Pretrained ("foundation") | Chronos-2, Chronos-Bolt, TimesFM 3.0 and 2.5, Moirai 2.0 | large models trained on millions of other time series, used without any training on PIHPS data |

### How LightGBM sees a series

For every series and every day, `models/lgbm.py` builds a row of features that only uses
information known on that day:

| Feature group | Examples |
|---|---|
| Momentum | log change over 1, 2, 3, 5, 10, 20, 40, 60, 120 and 250 days |
| Volatility | standard deviation of daily changes over 5, 20 and 60 days |
| Position | distance from the 20-, 60- and 250-day moving average; where the price sits in its 60-day range |
| Regional context | gap to the national price; the national 20-day change |
| Wholesale | retail–wholesale gap; wholesale change over 5 and 20 days |
| Calendar | day of week, month, season; days to and since Idul Fitri; Ramadan; days to Idul Adha and Natal (for both today and the target date) |
| Identity | commodity, province, island group |

It trains one model per **horizon knot** (1, 5, 10, 15 and 20 days) and per quantile, each
predicting the log change to that horizon. Forecasts for the days between knots are
interpolated. Training uses the last 1,500 business days of all 137 series together, which
is why one model can learn patterns, such as the Lebaran run-up, that a single series has
seen only a few times.

### Testing the models fairly

`backtest.py` replays the past: at **24 cutoff dates**, 20 business days apart (about two
years), every model is refitted using only data up to the cutoff and asked for the next 20
business days. The forecasts are then compared with what actually happened.

* The cutoff dates are saved in `reports/backtest/cutoffs.json` and reused, so models run
  in different notebooks, on CPU or GPU, are scored on exactly the same dates and series.
* Two unit tests guard against "seeing the future": one checks the last date every model is
  trained on equals the cutoff, the other changes future prices and checks today's features
  don't move.
* Scores (`metrics.py`): MAE and MAPE for the median; weighted quantile loss and interval
  coverage for the bands; and a Diebold–Mariano test of whether a model is *significantly*
  better than naive.

**Result in one line:** LightGBM is best a week ahead and the only significant improvement
on naive; the pretrained models (Chronos-2 first) are best a month ahead. LightGBM is the
production model because it is the best short-term model and runs on the free GitHub
runner without deep-learning libraries. Full tables are in
[METHODOLOGY.md § 6.3](METHODOLOGY.md#63-forecast-accuracy).

---

## 7. Early warning

`ews/` turns prices and forecasts into a status for each of the 137 series on the latest
date.

### Four signals

| Signal | Question it answers | How it is measured |
|---|---|---|
| Momentum | Has the price risen unusually fast? | 20-day log change, as a robust z-score against the series' own last 750 business days (counts only when the rise is at least 2 %) |
| Forecast | Is the price expected to rise? | the production model's median change over the next 20 business days |
| Disparity | Is this region pulling away from the rest of the country? | log(regional ÷ national price), as a robust z-score against its own history |
| Reference gap | Is the price above a ceiling price? | price vs. an optional reference price per commodity (none set by default) |

### Four levels

Each signal is compared with three thresholds, and **the series takes the highest level any
signal reaches**:

| Level | Momentum z | Forecast rise | Disparity z | Above reference |
|---|---|---|---|---|
| 🟢 Normal | below all thresholds | | | |
| 🟡 Waspada | ≥ 1.5 | ≥ 5 % | ≥ 2.0 | ≥ 0 % |
| 🟠 Siaga | ≥ 2.0 | ≥ 10 % | ≥ 2.5 | ≥ 5 % |
| 🔴 Awas | ≥ 3.0 | ≥ 15 % | ≥ 3.0 | ≥ 10 % |

An illustrative example: shallots in a province went from Rp 40,000 to Rp 46,000 in 20
business days, a log change of 0.14. If that series usually moves about 0 ± 0.04 in 20 days,
the momentum z is about 3.5, so the series is **Awas**, and the dashboard shows the reason
in Indonesian, for example *"naik +15,0% dalam 20 hari kerja (z=3,5)"*.

### What the evaluation found

* **Momentum describes, it doesn't predict.** Replayed over 2017–2026, a series flagged for
  a sharp rise is *less* likely than average to rise another 10 % next month: food prices
  tend to fall back after a spike.
* **The forecast signal does predict.** When a model expects a rise of 10 % or more, a rise
  of at least 10 % follows 2–3 times more often than the base rate.

So the dashboard shows the two side by side and explains the difference. Details and tables:
[METHODOLOGY.md § 6.4](METHODOLOGY.md#64-early-warning-system).

---

## 8. Spillover between regions

`ews/spillover.py` asks: when a price shock hits one part of Indonesia, how much of it shows
up elsewhere?

1. Prices are averaged per **island group** (Sumatera, Jawa, Bali-Nusa Tenggara,
   Kalimantan, Sulawesi, Maluku-Papua) and turned into **weekly** (Friday) log changes.
2. A VAR model is fitted to the six series, and the **Diebold–Yilmaz** method splits each
   region's forecast uncertainty into the part caused by its own shocks and the part caused
   by shocks elsewhere.
3. This gives a total connectedness index, a **net** score per region (positive = it sends
   more shocks than it receives) and a rolling index over 104-week windows.
4. Separately, pairwise **Granger tests** between provinces build a lead–lag network: an
   edge A → B means A's past price moves help predict B's.

Main finding: Jawa is the net transmitter for all four commodities; shallot and chilli
markets are tightly connected, rice much less so. It is recomputed on Fridays only, because
it uses weekly data.

---

## 9. Publishing

`nadi bundle` collects everything the dashboard needs into `dist/`:

* `prices.parquet` (the full store in one file), the dimension tables;
* forecasts, alerts, spillover tables;
* the quality report and the backtest and EWS summaries;
* `manifest.json`: when the bundle was made, the latest data date, the row count, and the
  size and SHA-256 checksum of every file.

The daily Action uploads `dist/` to a GitHub Release called **`data-latest`**, replacing the
previous files. A failed upload is retried up to 5 times, and `manifest.json` goes last so
dashboards only refresh once the other files are up. The data never goes into git: the repository stays small, and the release
always holds exactly one current copy.

### The daily run, end to end

`.github/workflows/daily.yml` runs at 18:23 and again at 21:23 WIB, Monday to Friday (GitHub
often starts scheduled runs late), or by hand from the Actions tab.

```mermaid
sequenceDiagram
    participant GH as GitHub Action
    participant R as Release data-latest
    participant P as PIHPS
    GH->>R: nadi fetch --repair: download the last bundle (checksums verified)
    GH->>P: test request: is PIHPS up?
    GH->>P: 70 requests: last 45 days
    Note over GH: upsert + revisions
    Note over GH: quality gate (FAIL → stop)
    Note over GH: clean → panel → forecast → alerts
    Note over GH: spillover (Fridays)
    GH->>R: upload the new bundle
```

The runner starts empty every time, so it first downloads the last published bundle and
continues from there. That is how the history survives between runs without a database.

| Exit code | Meaning | Published? |
|---|---|---|
| 0 | everything ran | yes |
| 2 | PIHPS unreachable, or more than 20 % of requests failed | no |
| 3 | data-quality FAIL | no |

In both failure cases the dashboard keeps showing the last good data.

---

## 10. The dashboard and Tanya Data

### Getting the data

On start-up, `app/ui.py` decides where the data comes from:

1. If data was built locally (by `nadi backfill` and `nadi daily`), it is used and never
   overwritten.
2. Otherwise it downloads the published bundle from `NADI_DATA_URL`. Once an hour it reads
   the release's small `manifest.json` and downloads the bundle again only if a newer one
   has been published.

### Querying it

`db.py` opens an in-memory **DuckDB** database over the Parquet files, with views whose
names and columns are in Indonesian: `harga`, `prakiraan`, `peringatan`, `revisi` and
`spillover`. Every page and every chart reads from these views.

| Page | Shows |
|---|---|
| Ringkasan | latest national prices, alert counts, status map |
| Eksplorasi | trends, province map and ranking, retail vs wholesale, Lebaran pattern |
| Prakiraan | 20-day forecast with its band, backtest leaderboard |
| Peringatan | alert map and table, signal history, how well the rules work |
| Spillover | net transmitters, rolling index, lead–lag network |
| Kualitas data | quality report, completeness, revisions |
| Tanya Data | questions in plain language, ready-made questions, a read-only SQL editor |
| Tentang | sources, method, limitations, disclaimer |

### Tanya Data

Tanya Data answers questions such as *"Provinsi mana yang harga cabai rawitnya paling mahal
minggu ini?"* by writing SQL, not by guessing an answer:

1. The question and a description of the views go to Gemini, which returns SQL, a short
   explanation and a chart suggestion.
2. `assistant/guard.py` accepts exactly one read-only `SELECT` (or `WITH … SELECT`)
   statement; anything else is rejected.
3. The SQL runs on a locked copy of the data (no file or network access, at most 5,000
   rows, stopped after 30 seconds). If it fails, Gemini gets one retry with the error message.
4. The dashboard shows the answer, the SQL that produced it, the table and the chart, so
   every answer can be checked.

Without an API key the ready-made questions and the SQL editor still work. On 20 reference
questions it scored 75 % execution accuracy
([METHODOLOGY.md § 6.6](METHODOLOGY.md#66-tanya-data)).

---

## Where to go next

| If you want to… | Read |
|---|---|
| run it yourself, deploy it, or fix a failed run | [RUNBOOK.md](RUNBOOK.md) |
| know every module and command | [ARCHITECTURE.md](ARCHITECTURE.md) |
| look up a column, a file or a known data issue | [DATA.md](DATA.md) |
| see the formulas, the results and the limitations | [METHODOLOGY.md](METHODOLOGY.md) |
| change a threshold, a commodity or the production model | `configs/settings.yaml` |
