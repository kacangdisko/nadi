# NADI (Nationwide Alerts & Daily Indicators): Project Plan

> **NADI (Nationwide Alerts & Daily Indicators)**: an automated data platform and early-warning system for Indonesian
> strategic food prices, built on public PIHPS Nasional data.
>
> Personal portfolio project linked to an internship at the Departemen Inovasi dan
> Digitalisasi Data (DIDD), Bank Indonesia. **It is not an official Bank Indonesia
> product.** It uses only public data, and no internal BI data.

---

## 1. Why this project

Volatile food prices (cabai, bawang merah, beras and others) cause most of the
short-term swings in Indonesian inflation. Bank Indonesia helps keep them under
control through TPIP/TPID and GNPIP. The data already exists: PIHPS Nasional
publishes daily prices for every province. Turning that data into early,
reliable signals takes the kind of work DIDD does: automated collection,
quality control, analytics and tools that people can actually use.

### Mapping to the DIDD mission

| DIDD mission | What NADI delivers |
|---|---|
| **Misi 1**: data-based innovation for business processes, decision-making and digital innovation | Forecasts 1–4 weeks ahead for every province × commodity; an early-warning system with alert levels; a map of how price shocks spread between regions |
| **Misi 2**: complete, accurate, current and whole data, delivered automatically | A scheduled ingestion pipeline with an audit trail of raw responses; automated data-quality checks; tracking of revisions to published values; one tidy, documented dataset |
| **Misi 3**: data-processing tools that put the user experience first | An interactive dashboard (map, explorer, forecasts, alerts, data quality) and **Tanya Data**, a natural-language question box that answers from the data and shows the SQL it ran |

---

## 2. Objectives and success criteria

| # | Objective | Success criterion (measurable) |
|---|---|---|
| O1 | Build a complete, reproducible PIHPS dataset | All 34 provinces plus the national series, 21 commodities, traditional-market and wholesale prices, Jan 2017 to today. Schema and uniqueness checks pass. |
| O2 | Keep it current automatically | A daily job updates the data with no manual step. The data is never more than 2 business days old when the job succeeds. |
| O3 | Make data quality visible | Every run produces a data-quality report (PASS/WARN/FAIL per check), plus a log of revised values |
| O4 | Forecast prices accurately | On the rolling-origin backtest, the best model beats the naive forecast on MASE at every horizon of 5, 10, 15 and 20 business days |
| O5 | Warn early about price spikes | Event-based evaluation of the alerts reports precision, recall and median lead time in days for spikes (a rise of more than 10% within 20 business days) |
| O6 | Explain how shocks spread | Diebold–Yilmaz spillover tables (total, to, from, net) across island regions, plus a rolling total-spillover index |
| O7 | Make it usable | A Streamlit dashboard with 8 pages, deployable for free. Tanya Data answers questions with a visible SQL query and safety guardrails. |
| O8 | Make it reproducible and reviewable | Tests pass in CI, Colab notebooks run from top to bottom, and the docs cover how to run every part |

---

## 3. Data source: verified findings

The PIHPS "Tabel Harga" page loads its data from JSON endpoints. These were
tested on 2026-12-07:

| Endpoint (`https://www.bi.go.id/hargapangan/WebSite/TabelHarga/…`) | Returns |
|---|---|
| `GetRefPriceType` | 1 Pasar Tradisional, 2 Pasar Modern, 3 Pedagang Besar, 4 Produsen |
| `GetRefProvince` | 34 provinces (PIHPS ids 1–34) |
| `GetRefCommodityAndCategory` | 10 categories (`cat_1`…`cat_10`) and 21 commodities (`com_1`…`com_21`) |
| `GetGridDataDaerah` | A price grid with one row per category/commodity and one column per date (`dd/mm/yyyy`) |

`GetGridDataDaerah` takes these parameters: `price_type_id`, `comcat_id` (comma-separated, e.g.
`com_1,com_2`), `province_id` (empty = national), `regency_id`, `market_id`,
`tipe_laporan` (1 = daily), `start_date`, `end_date` (`yyyy-mm-dd`).

What the tests showed:
- **One request covers one province.** Asking for several provinces at once returns *one combined* series, not one per province, so the pipeline loops over provinces.
- **History starts in January 2017.** Requests for dates in 2016 return nothing.
- **Only business days.** Weekends never appear. Some public holidays do have values.
- **Missing values** appear as `"-"`. Prices are strings with thousands separators (`"63,750"`).
- **Response times:** a 1-year request for one province with all 21 commodities takes about 50 s; a 3-month request takes about 25 s. **One-year chunks** are the most efficient.
- **Produsen** (type 4) does not exist for every province (none for DKI Jakarta). Pasar Modern data is sparse in many regions.
- **Category rows** (`level` 1) are summaries of their commodities. They are kept, but flagged with `level = 1`.

**Data volume:** 35 regions (34 provinces + national) × 31 items × 2 price types × ~2,500 business days ≈ 5.4 M rows.
That is roughly 20–30 MB as Parquet.

**Polite access:** at most 3 parallel requests, a delay between requests, a neutral
User-Agent, a cached raw response for every request, and no re-downloading of anything already cached.

---

## 4. Scope

### In scope
1. **Ingestion**: backfill from 2017 plus a daily update for price types 1 (Pasar Tradisional) and 3 (Pedagang Besar, used as a wholesale leading indicator). Types 2 and 4 can be switched on in the config.
2. **Storage**: tidy Parquet partitioned by price type and year, a DuckDB query layer, and a gzip cache of raw responses for auditing.
3. **Data quality**: 11 automated checks, a revision log, and JSON + Markdown reports.
4. **Forecasting** (focus series: 4 commodities × 35 regions = 140 series; configurable):
   - Beras Kualitas Medium I (`com_3`), Bawang Merah Ukuran Sedang (`com_11`), Cabai Merah Keriting (`com_14`), Cabai Rawit Merah (`com_16`)
   - Models: Naive, Seasonal Naive, AutoETS, AutoARIMA, global LightGBM (quantile), Chronos-2, Chronos-Bolt, TimesFM 3.0, TimesFM 2.5, Moirai 2.0
   - Rolling-origin backtest, horizons of 1–20 business days, point and probabilistic metrics, and a Diebold–Mariano test against the naive forecast
5. **Early warning**: four signals (momentum, forecast, regional disparity, reference price), alert levels Normal / Waspada / Siaga / Awas, and an event-based evaluation
6. **Spillover analysis**: Diebold–Yilmaz with a generalized FEVD across 6 island regions, plus a rolling-window index
7. **Dashboard**: Streamlit with 8 pages (Ringkasan, Eksplorasi, Prakiraan, Peringatan Dini, Spillover, Kualitas Data, Tanya Data, Tentang)
8. **Tanya Data**: an AI model (Gemini 4 Hydrogen) turns a question into DuckDB SQL behind guardrails (read-only, one SELECT, no file or network access), runs it and charts the result. Template questions still work without an API key.
9. **Automation**: GitHub Actions for CI (lint + tests) and a daily data job that publishes to a GitHub Release
10. **Colab notebooks**: setup/backfill, EDA, classical/ML backtest, three foundation-model notebooks, model comparison, EWS + spillover, and the assistant evaluation
11. **Documentation**: plan, architecture, data dictionary, methodology, step-by-step runbook

### Out of scope (deliberately)
- Data at regency or market level (possible later, since the endpoint supports `regency_id`/`market_id`)
- Any internal or non-public BI data
- Policy recommendations. The system gives signals, not advice.
- A production deployment on BI infrastructure

---

## 5. Architecture overview

```
              ┌────────────────────── Misi 2: data ─────────────────────┐
 PIHPS API ─► ingest (client, retries, raw cache) ─► parse ─► storage (Parquet + DuckDB)
                                                       │            │
                                                       ▼            ▼
                                             revision log     quality checks ─► reports/quality
              └──────────────────────────────────────────────────────────┘
              ┌────────────────────── Misi 1: analytics ────────────────┐
 storage ─► features (lags, calendar: Ramadan/Idul Fitri/Natal, wholesale ratio)
        ─► models (baselines, ETS/ARIMA, LightGBM, Chronos, TimesFM, Moirai)
        ─► backtest + metrics ─► model choice ─► production forecasts
        ─► EWS (signals → alert level) ─► EWS evaluation
        ─► spillover (VAR → GFEVD → Diebold–Yilmaz)
              └──────────────────────────────────────────────────────────┘
              ┌────────────────────── Misi 3: experience ───────────────┐
 outputs ─► Streamlit dashboard (8 pages) ◄─ Tanya Data (Gemini → guarded DuckDB SQL)
              └──────────────────────────────────────────────────────────┘
 Automation: GitHub Actions (CI + daily job) ─► GitHub Release "data-latest"
 Research:   Google Colab notebooks (GPU for foundation models)
```

See `docs/ARCHITECTURE.md` for module-level detail.

---

## 6. Work breakdown and milestones

Each phase has deliverables and an acceptance check.

| Phase | Deliverables | Acceptance check |
|---|---|---|
| **P0 Setup** | Repo skeleton, `pyproject.toml`, config, CLI entry point, CI | `pip install -e .[dev]` works and `pytest` runs |
| **P1 Ingestion** | `ingest/pihps.py` client, `ingest/parse.py`, `storage.py`, `backfill` and `update` CLI commands | Backfill of the sample (2 provinces × 1 year) matches the website values; re-running is idempotent |
| **P2 Data quality** | `quality/checks.py`, revision log, reports | Report generated, with every check producing a status; unit tests for each check |
| **P3 Features and baselines** | `features/`, `models/baselines.py`, `models/statistical.py`, `backtest.py`, `metrics.py` | Backtest runs leak-free (tests check that no data after the cutoff is used) |
| **P4 ML model** | `models/lgbm.py` (quantile, direct multi-horizon) | Beats the naive forecast on the backtest |
| **P5 Foundation models** | `models/foundation.py` + notebooks 03–05 | Each notebook writes predictions in the shared format; notebook 06 compares them all |
| **P6 Early warning** | `ews/signals.py`, `ews/alerts.py`, `ews/evaluate.py` | Alerts table + evaluation (precision, recall, lead time) |
| **P7 Spillover** | `ews/spillover.py` | GFEVD rows sum to 1; DY tables and rolling index produced |
| **P8 Dashboard** | `app/streamlit_app.py` + pages | All 8 pages render from the sample data with no errors |
| **P9 Tanya Data** | `assistant/` (guard, schema, Gemini client, templates) + eval set | Guard tests pass (blocks DDL, file access, multiple statements); the eval script runs |
| **P10 Automation** | `.github/workflows/ci.yml`, `daily.yml`, `bundle`/`fetch` CLI | Workflows are valid YAML; `nadi daily` works locally from start to finish |
| **P11 Docs** | README, ARCHITECTURE, DATA, METHODOLOGY, RUNBOOK | Someone new can follow the RUNBOOK from zero to dashboard |

### Suggested internship timeline (8 weeks)

| Week | Focus |
|---|---|
| 1 | P0–P1: run the full backfill on Colab, publish the first dataset |
| 2 | P2 + EDA notebook: understand seasonality, Ramadan effects, data gaps |
| 3 | P3–P4: baselines and LightGBM backtest |
| 4 | P5: foundation models on a Colab GPU, model comparison |
| 5 | P6–P7: early warning + spillover; event evaluation |
| 6 | P8–P9: dashboard + Tanya Data; deploy to Streamlit Community Cloud |
| 7 | P10: switch on the daily automation; harden it, fix data issues |
| 8 | P11: write-up, results in the README, presentation to your mentor |

(The code for every phase is already in this repo. The timeline is for *running*,
understanding, tuning and presenting it.)

---

## 7. Key design decisions

| Decision | Choice | Why |
|---|---|---|
| Main price type | Pasar Tradisional (1) | Most complete coverage; closest to what consumers pay |
| Extra price type | Pedagang Besar (3) | Wholesale prices tend to *lead* retail, which makes them a useful forecasting feature |
| Time index | Business days (Mon–Fri) | Matches how PIHPS publishes |
| Horizons | 1–20 business days (≈ 1–4 weeks); headline results at 5, 10, 15, 20 | Matches what TPID needs to act on |
| Target transform | Log price; LightGBM predicts the log change | Food prices move multiplicatively, and this scales the same across commodities |
| ML strategy | Direct multi-horizon (one model per horizon and quantile) | No error build-up from feeding predictions back in; quantiles give intervals |
| Foundation models | Separate notebooks, one Colab runtime each | Their dependencies conflict (especially Moirai's `uni2ts`). Isolating them avoids broken environments. |
| Data publishing | GitHub Release asset `data-latest` | No repo growth from daily data commits; one stable download URL |
| Assistant safety | Read-only DuckDB with external access disabled, SELECT-only parser guard, row limit | The LLM can only *read* the price tables |
| Assistant model | `gemini-4-hydrogen`, thinking level `medium` | Chosen by the project owner; change with `assistant.model` / `assistant.thinking_level` or `NADI_LLM_MODEL` |

---

## 8. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| The PIHPS endpoint changes or blocks automated access | Medium | High | Raw cache + idempotent loader; parsing isolated in one module; polite rate limits; fallback of running the update from Colab or a laptop if GitHub runners get blocked |
| GitHub Actions runners (US IPs) can't reach bi.go.id | Medium | Medium | Same CLI runs anywhere; RUNBOOK covers the local/Colab fallback |
| The backfill is slow (~1 h with 3 workers) | High | Low | Resumable (cached per province-year); run once on Colab, then publish |
| Data gaps and late entries | High | Medium | Completeness and freshness checks; revision log; forward-fill limited to 5 business days and flagged |
| Foundation-model library APIs change | Medium | Medium | Pinned versions in each notebook; thin wrappers in `models/foundation.py` |
| Overfitting or leakage in the backtest | Medium | High | Features computed only from data up to the cutoff; unit tests for leakage; rolling origins |
| Confidentiality of internship material | Low | High | Only public PIHPS data; disclaimer in the README; ask your mentor before presenting results internally |
| LLM writes wrong SQL | Medium | Medium | SQL is always shown; eval set measures accuracy; template questions as a fallback |

---

## 9. Deliverables checklist

- [x] `docs/PLAN.md` (this document)
- [x] Python package `nadi` (ingest, storage, quality, features, models, backtest, ews, assistant, cli)
- [x] `configs/settings.yaml`
- [x] Tests (`tests/`, 53 tests on synthetic data) + CI workflow (`.github/workflows/ci.yml`)
- [x] Daily data workflow (`.github/workflows/daily.yml`)
- [x] Streamlit dashboard (`app/`, 8 pages, light and dark)
- [x] 9 Colab notebooks (`notebooks/00`–`08`, generated by `scripts/build_notebooks.py`)
- [x] Docs: `README.md`, `docs/ARCHITECTURE.md`, `docs/DATA.md`, `docs/METHODOLOGY.md`, `docs/RUNBOOK.md`
- [x] Sample run results under `reports/` (four focus commodities, real PIHPS data)

What was verified, and what is still open, is listed at the end of `docs/RUNBOOK.md`.
