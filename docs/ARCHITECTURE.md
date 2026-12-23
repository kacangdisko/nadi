# Architecture

NADI (Nationwide Alerts & Daily Indicators) is a Python package (`src/nadi`) with a command-line interface, a Streamlit
dashboard (`app/`), Colab notebooks (`notebooks/`) and two GitHub Actions workflows. Every
part reads the same configuration (`configs/settings.yaml`) and the same Parquet store.

## Overview

```mermaid
flowchart LR
    subgraph M2["Data"]
        PIHPS[("PIHPS Nasional<br/>public JSON endpoints")] --> CLIENT["ingest/pihps.py<br/>client, retries, rate limit"]
        CLIENT --> RAW[("data/raw<br/>gzip JSON per request")]
        CLIENT --> PARSE["ingest/parse.py<br/>grid → tidy rows"]
        PARSE --> STORE[("data/processed<br/>Parquet by price type × year")]
        STORE --> REV[("revisions.parquet")]
        STORE --> QC["quality/checks.py<br/>11 checks → PASS / WARN / FAIL"]
    end
    subgraph M1["Analytics"]
        STORE --> CLEAN["pipeline.clean_prices<br/>bounds + spike-and-revert"]
        CLEAN --> PANEL["features/panel.py<br/>business-day panel"]
        PANEL --> MODELS["models/<br/>naive · ETS · ARIMA · LightGBM<br/>Chronos · TimesFM · Moirai"]
        MODELS --> BT["backtest.py + metrics.py<br/>rolling origin, DM test"]
        MODELS --> FC[("outputs/forecasts.parquet")]
        PANEL --> EWS["ews/signals.py + alerts.py"]
        FC --> EWS
        EWS --> AL[("outputs/alerts.parquet")]
        PANEL --> SP["ews/spillover.py<br/>VAR → GFEVD → Diebold–Yilmaz"]
    end
    subgraph M3["Experience"]
        DB["db.py<br/>DuckDB views"] --> APP["Streamlit dashboard<br/>8 pages"]
        DB --> TANYA["assistant/<br/>Tanya Data (Gemini → guarded SQL)"]
        TANYA --> APP
    end
    STORE --> DB
    FC --> DB
    AL --> DB
    SP --> DB
    QC -->|"FAIL blocks publishing"| BUNDLE["pipeline.bundle<br/>dist/ + manifest"]
    AL --> BUNDLE
    BUNDLE --> REL[("GitHub Release<br/>data-latest")]
    REL -->|"nadi fetch"| APP
```

## Layers

### 1. Ingestion (`ingest/`)

| Module | Role |
|---|---|
| `pihps.py` | `PihpsClient`: reference lists and `GetGridDataDaerah`. Retries with backoff, a pause after each request, a neutral User-Agent, a timeout. `grid_cached()` stores every response as gzip JSON (with the request parameters and fetch time) under `data/raw/<kind>/…`, so a re-run never downloads the same chunk twice. |
| `parse.py` | Turns a grid (rows = items, columns = `dd/mm/yyyy`) into tidy rows `date, price_type_id, region_id, item_id, level, price`. `"-"` and values ≤ 0 become missing. |
| `jobs.py` | `backfill()`: one request per price type × region × calendar year (resumable through the cache). `update()`: one request per price type × region for the last `update_lookback_days` (45) calendar days, always re-downloaded, so late entries and corrections are picked up. Both run with a small thread pool (3 workers). |

### 2. Storage (`storage.py`, `db.py`)

* `PriceStore` keeps one Parquet file per price type and year: `prices/pt=<id>/<year>.parquet`.
  The key is `(date, price_type_id, region_id, item_id)`.
* `upsert()` inserts new keys and replaces changed prices. Every change to an already-stored
  value is appended to `revisions.parquet` with the old value, the new value and when it was
  detected. A value that disappears (turns into `"-"`) is *not* deleted.
* `db.connect()` opens an in-memory DuckDB with readable views: `harga`, `prakiraan`,
  `peringatan`, `revisi`, `spillover` (column names in Indonesian, documented in
  `db.COLUMN_DOCS` and in [DATA.md](DATA.md)). `connect(safe=True)` copies them into
  in-memory tables, then switches off file and network access and locks the configuration.
  Tanya Data and the dashboard's SQL tab only ever use the safe connection.

### 3. Data quality (`quality/checks.py`)

Eleven checks, each returning PASS, WARN or FAIL with a message, metrics and an optional table
of offending rows: schema, uniqueness, bounds, freshness, coverage, completeness, staleness,
spike-and-revert, category hierarchy, national vs provinces, and revisions. `run_quality()`
writes `reports/quality/latest.json` and `latest.md`. **A FAIL stops the daily job before it
publishes anything.** Details: [METHODOLOGY.md § 1](METHODOLOGY.md#1-data-quality).

### 4. Modelling (`features/`, `models/`, `backtest.py`, `metrics.py`)

* `pipeline.clean_prices()` drops implausible values and one-day spike-and-revert errors
  before any modelling (the stored data is not changed).
* `features/panel.py` builds the business-day panel, one series per `region|item`, with
  missing days forward-filled for at most 5 business days.
* `features/calendar.py` holds the Indonesian holiday calendar (Idul Fitri, Ramadan,
  Idul Adha, Natal, Tahun Baru).
* `models/` share one interface, `Forecaster.fit(panel, wholesale).predict(h)`, which returns
  quantiles q10, q50, q90 for every series and step:

  | Name | Module | Extra |
  |---|---|---|
  | `naive`, `snaive` | `baselines.py` | none |
  | `autoets`, `autoarima` | `statistical.py` | `models` |
  | `lightgbm` | `lgbm.py` | `models` |
  | `chronos2`, `chronos_bolt` | `foundation.py` | `chronos` (GPU notebook 03) |
  | `timesfm`, `timesfm25` | `foundation.py` | `timesfm` (GPU notebook 04) |
  | `moirai2` | `foundation.py` | installed in notebook 05 |

* `backtest.py` runs the rolling-origin backtest. Cutoffs are saved in
  `reports/backtest/cutoffs.json` and reused, so every model (and every notebook, CPU or GPU)
  is scored on exactly the same dates. Predictions go to `reports/backtest/preds_<model>.parquet`.
* `metrics.py` computes MAE, RMSE, MAPE, sMAPE, MASE, weighted quantile loss, interval
  coverage and width, and the Diebold–Mariano test against `naive`.

### 5. Early warning and spillover (`ews/`)

* `signals.py`: momentum z-score, forecast rise, regional disparity z-score, reference gap.
* `alerts.py`: levels 0–3 (Normal, Waspada, Siaga, Awas). A series takes the highest level
  any signal reaches, with a short reason in Indonesian.
* `evaluate.py`: replays the momentum and disparity rules on history, and scores the
  forecast signal on the backtest predictions.
* `spillover.py`: Diebold–Yilmaz connectedness between six island groups, a rolling index,
  and a Granger lead–lag network between provinces.

### 6. Tanya Data (`assistant/`)

```mermaid
sequenceDiagram
    participant U as User
    participant T as TanyaData
    participant C as Gemini API
    participant G as guard.py
    participant D as DuckDB (safe)
    U->>T: question (Indonesian or English)
    T->>C: schema + question (structured output)
    C-->>T: {sql, explanation, chart, answerable}
    T->>G: validate_sql(sql)
    G-->>T: one SELECT only, no DDL / settings / file functions
    T->>D: run with row cap and timeout
    D-->>T: result or error
    alt error
        T->>C: same request + error message (one retry)
    end
    T-->>U: answer, SQL, table, chart
```

`templates.py` holds ready-made questions that build SQL without the API (they still pass the
guard), so the dashboard is useful with no key. `evaluate.py` measures execution accuracy on
20 reference questions (`eval_questions.yaml`).

### 7. Orchestration (`pipeline.py`, `cli.py`)

`pipeline.py` wires the layers together (`focus_panels`, `run_backtests`, `make_forecasts`,
`make_alerts`, `evaluate_alerts`, `make_spillover`, `bundle`, `fetch`, `daily`). `cli.py`
exposes them as `nadi <command>`:

| Command | Does |
|---|---|
| `refs` | download the live reference lists and compare them with `reference.py` |
| `backfill` | download history in yearly chunks (resumable) |
| `update` | re-download the recent window and log revisions |
| `quality` | run the 11 checks, write `reports/quality/` |
| `backtest` | rolling-origin backtest for one or more models (`--new-cutoffs` to reset dates) |
| `evaluate` | summarize all saved backtest predictions, DM tests, leaderboard |
| `forecast` | production forecasts (`forecast.production_model`) |
| `alerts` | early-warning table for the latest date |
| `ews-eval` | evaluate the alert rules against historical spikes |
| `spillover` | Diebold–Yilmaz tables, rolling index, Granger edges |
| `bundle` | copy publishable files to `dist/` with a checksummed `manifest.json` |
| `fetch` | download a published bundle into `data/` |
| `daily` | update → quality gate → forecast → alerts → spillover (Fridays) → bundle |
| `ask` | one Tanya Data question from the terminal |
| `app` | start the dashboard |

## Dashboard (`app/`)

`streamlit_app.py` builds the navigation (`st.navigation`) and calls `ui.sync_data()` before
any page runs:

* If the project already has data built locally, it is used as it is and never overwritten.
* Otherwise, if `NADI_DATA_URL` is set, the published bundle is downloaded. Every hour the
  app reads the release's small `manifest.json` and downloads the bundle again only when a
  newer one has been published.

`ui.py` holds the cached DuckDB connection (keyed by a signature of the data files, so new data
is picked up without a restart), formatting helpers (Rupiah, Indonesian dates) and chart
wrappers. All charts come from `nadi/viz.py`, which the notebooks use too. It defines a
fixed categorical palette, one sequential ramp, status colours that always come with an icon
and a label, light and dark variants, and a table view under every chart.

| Page | Content |
|---|---|
| Ringkasan | latest national prices, alert counts, status map, top alerts |
| Eksplorasi | trends by province, price map and ranking, retail vs wholesale margin, Lebaran pattern |
| Prakiraan | 20-day forecast with 10–90 % interval, backtest leaderboard, DM tests |
| Peringatan | alert map and table, signal history per series, evaluation of the rules |
| Spillover | net transmitters, pairwise table, rolling index, Granger network |
| Kualitas data | the quality report, completeness heatmap, revisions |
| Tanya Data | Tanya AI chat (Gemini), ready-made questions, a SQL editor (read-only) |
| Tentang | sources, method, limitations, disclaimer |

## Automation

| Workflow | Trigger | Steps |
|---|---|---|
| `.github/workflows/ci.yml` | push to `main`, pull requests | ruff, pytest (Python 3.11 and 3.12), check that every notebook is valid and its code parses (`scripts/check_notebooks.py`) |
| `.github/workflows/daily.yml` | 18:23 and 21:23 WIB on working days, or by hand | `fetch` the last bundle → `daily` → upload `dist/*` to the `data-latest` release |

The data never goes into git. The `data-latest` release holds the latest bundle, the dashboard
and the notebooks download it from there, and the daily job replaces it.

## Notebooks

`scripts/build_notebooks.py` generates the starting version of all nine notebooks. Once a
notebook has been run and saved with its outputs (for example from Colab), it is kept as it
is: the script only overwrites it with `--force`. Each notebook starts with the same setup cell: it clones the repository,
installs the right extras, mounts Google Drive (`MyDrive/nadi`) as the data folder and
points the settings at it, so results survive a Colab restart and are shared between
notebooks.

| Notebook | Runtime | Content |
|---|---|---|
| 00 setup and data | CPU | fetch the bundle, or backfill from PIHPS; quality report |
| 01 EDA | CPU | trends, volatility, regional dispersion, Lebaran profile, retail margin, correlation |
| 02 classical + LightGBM | CPU | backtest of five models, leaderboard, feature importance, forecasts, alerts |
| 03 Chronos | GPU | Chronos-2 and Chronos-Bolt on the shared cutoffs |
| 04 TimesFM | GPU | TimesFM 3.0 and 2.5 |
| 05 Moirai | GPU | Moirai 2.0 (isolated install) |
| 06 comparison | CPU | all models together, coverage, DM tests, choice of the production model |
| 07 EWS and spillover | CPU | alerts, evaluation, spillover |
| 08 Tanya Data eval | CPU | execution accuracy on the 20 reference questions (uses API credits) |

## Repository layout

```
nadi/
├── app/                    Streamlit dashboard (streamlit_app.py, ui.py, views/)
├── configs/settings.yaml   every tunable setting, with comments
├── docs/                   HOW_IT_WORKS, PLAN, ARCHITECTURE, DATA, METHODOLOGY, RUNBOOK
├── notebooks/              generated Colab notebooks 00–08
├── reports/                quality, backtest and EWS reports (small files, kept in git)
├── scripts/                build_notebooks.py
├── src/nadi/        the package
├── tests/                  pytest suite on synthetic data (no network)
├── .github/workflows/      ci.yml, daily.yml
├── pyproject.toml          package, extras, ruff and pytest settings
└── requirements.txt        dashboard dependencies for Streamlit Community Cloud
```
