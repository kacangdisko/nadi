# NADI: Nationwide Alerts & Daily Indicators

[![ci](https://github.com/kacangdisko/nadi/actions/workflows/ci.yml/badge.svg)](https://github.com/kacangdisko/nadi/actions/workflows/ci.yml)
[![daily](https://github.com/kacangdisko/nadi/actions/workflows/daily.yml/badge.svg)](https://github.com/kacangdisko/nadi/actions/workflows/daily.yml)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
![license](https://img.shields.io/badge/license-MIT-green)

**NADI watches the prices of Indonesia's key foods every day and answers three questions:
what do they cost now, where are they heading over the next four weeks, and where might a
price spike be coming?**

It is an automated data platform and early-warning system built on public
[PIHPS Nasional](https://www.bi.go.id/hargapangan) data for 34 provinces. Every working day
it collects new prices, checks their quality, forecasts, raises alerts and publishes the
results to a dashboard, where you can also ask questions in plain Indonesian.

**Live dashboard: [nadi-prediction.streamlit.app](https://nadi-prediction.streamlit.app/)**

> **Disclaimer.** NADI is an independent learning project. It is not affiliated with or
> endorsed by any institution, including the data provider, and its forecasts and alerts
> are not official statements or advice. It uses only public data from
> [PIHPS Nasional](https://www.bi.go.id/hargapangan).

## At a glance

| You want to know… | Where to look | How NADI does it |
|---|---|---|
| What does a commodity cost today, anywhere in Indonesia? | **Ringkasan**, **Eksplorasi harga** | Daily retail and wholesale prices, 34 provinces plus the national average, from March 2017, in a Parquet store queried with DuckDB |
| Where are prices heading? | **Prakiraan** | A forecast for each of the next 20 business days with a 10–90 % range. Ten models were compared on a rolling backtest; LightGBM runs in production |
| Is a spike coming? | **Peringatan dini** | An alert level per province and commodity, with the reasons spelled out, and a back-test of how well the alerts have worked since 2017 |
| Where do price shocks start, and where do they spread? | **Spillover antarwilayah** | Diebold–Yilmaz connectedness between six island groups, and a Granger network between provinces |
| Can I trust the numbers? | **Kualitas data** | 11 automated checks on every run (a FAIL stops publishing) and a log of every value PIHPS revises later |
| I just want to ask | **Tanya Data** | Google Gemini turns a question into one SQL query, run on a locked-down, read-only copy of the data. The query is always shown |

The alert levels, from mild to severe:

| Level | Meaning | Raised when, for example |
|---|---|---|
| Normal | nothing unusual | — |
| **Waspada** | watch | the forecast rise over 20 business days is ≥ 5 %, or the recent rise is unusual for that series (z ≥ 1.5) |
| **Siaga** | be ready | forecast rise ≥ 10 %, or z ≥ 2 |
| **Awas** | act | forecast rise ≥ 15 %, or z ≥ 3 |

A series takes the highest level that any signal reaches. The full rules, including the
regional-gap signal, are in [METHODOLOGY § 3](docs/METHODOLOGY.md#3-early-warning-system).

## How it works

Every working day at 18:23 WIB, and again at 21:23 WIB for late reports, a GitHub Action
runs the whole chain:

1. **Collect.** Download the last 45 days from PIHPS, slowly and politely, so late entries
   and corrections are caught. Every raw response is cached, and every changed value is
   written to a revision log.
2. **Check.** Run 11 quality checks: schema, duplicates, plausible ranges, freshness,
   coverage, completeness, stale values, one-day spikes, category and national consistency,
   revisions. **Any FAIL stops the run and nothing is published.**
3. **Forecast.** LightGBM forecasts 1–20 business days ahead for each of the 137 focus
   series, as quantiles (10 %, 50 %, 90 %).
4. **Warn.** Combine momentum, the forecast rise and the gap to other regions into one alert
   level per series.
5. **Trace spillovers.** On Fridays, re-estimate how shocks spread between island groups.
6. **Publish.** Pack everything into a checksummed bundle on the `data-latest` GitHub
   Release. The dashboard downloads it from there.

```mermaid
flowchart LR
    P[("PIHPS Nasional")] --> I["collect<br/>cached, polite"] --> S[("Parquet store<br/>+ revision log")]
    S --> Q["11 quality checks"]
    S --> M["forecast models<br/>+ backtest"] --> E["early warning"]
    S --> X["spillover"]
    Q -->|"no FAIL"| B["bundle → GitHub Release"]
    E --> B
    X --> B
    B --> D["Streamlit dashboard<br/>+ Tanya Data (Gemini)"]
```

The model comparison and other research live in the Colab notebooks below. Notebooks 03–05
run the pretrained models on a GPU.

## Results

Data: four focus commodities (Beras Medium I, Bawang Merah, Cabai Merah Keriting, Cabai
Rawit Merah), 34 provinces plus the national average, March 2017 to 7 December 2026,
1.34 million prices. Forecasts were scored at 24 cutoffs one month apart (January 2025 to
November 2026), on 137 series each time.

**How to read the table:** each model is compared with the simplest possible forecast,
*the price stays where it is today* ("naive"). A relative error of 0.919 means 8 % smaller
errors than that.

| | 1 week ahead (5 business days) | 1 month ahead (20 business days) |
|---|---|---|
| Best model | LightGBM | Chronos-2 (pretrained, no training on this data) |
| Error relative to naive (MAE) | **0.919** | **0.943** |
| Whole forecast range relative to naive (weighted quantile loss) | 0.902 | 0.901 |
| How often the 10–90 % range contains the actual price (target 80 %) | 76.9 % | 78.8 % |
| Significantly better than naive? (Diebold–Mariano test, 5 %) | yes, p = 0.009 | no model |

What this means:

* **Food prices are hard to forecast.** Even the best models beat "no change" by only 6–8 %.
  That is normal for daily food prices, and it is why the comparison with naive is shown
  everywhere.
* **Short term: LightGBM.** A global model trained on all series at once, with price
  history, wholesale prices and the holiday calendar. It is the only model significantly
  better than naive.
* **One month: pretrained models.** Chronos-2, Moirai 2.0 and TimesFM 3.0 and 2.5 beat
  LightGBM at a month without ever seeing PIHPS data. LightGBM's ranges are too narrow
  there: they contain the actual price only 69 % of the time instead of 80 %.
* **Forecast-based alerts work, momentum alerts don't.** When a model forecasts a rise of
  at least 10 %, a real one follows 51 % of the time for LightGBM and 70 % for Chronos-2,
  against 23.5 % for a random series and date. A sharp past rise does *not* predict a
  further one: prices usually fall back. So the momentum level describes what has happened,
  not what comes next, and the dashboard says so next to the alerts.
* **Java leads, rice stands apart.** Java is the net source of price shocks for all four
  commodities. Shallots and chillies are tightly connected across the country (53–63 % of
  forecast-error variance comes from other regions). Rice is not (28 %, and about 14 % in
  recent years).
* **Tanya AI.** Gemini 4 Hydrogen answers 15 of 20 reference questions correctly (75 %
  execution accuracy), each with its SQL shown.

Everything, including what did **not** work, is in
[METHODOLOGY § 6](docs/METHODOLOGY.md#6-results-on-real-data).

## Quick start

**Just look:** open the [live dashboard](https://nadi-prediction.streamlit.app/).

**Run it on your computer** (Python 3.11 or 3.12):

```bash
git clone https://github.com/kacangdisko/nadi.git && cd nadi
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[models,app,llm,dev]"       # macOS: brew install libomp first
pytest                                        # 60 tests, synthetic data, no network

nadi fetch --url https://github.com/kacangdisko/nadi/releases/download/data-latest
# …or collect it yourself (about an hour): nadi backfill --items focus
nadi app                                      # http://localhost:8501
```

**Go further:** the [RUNBOOK](docs/RUNBOOK.md) covers everything from zero to a deployed
dashboard, the daily automation, the Gemini key and the Colab notebooks.

### Commands

| Command | What it does |
|---|---|
| `nadi backfill` / `update` | collect the full history / the last 45 days |
| `nadi quality` | run the 11 checks |
| `nadi backtest` / `evaluate` | score models on 24 rolling cutoffs |
| `nadi forecast` / `alerts` / `ews-eval` | production forecasts, alerts, alert evaluation |
| `nadi spillover` | Diebold–Yilmaz and the Granger network |
| `nadi daily` | the whole daily chain, ending in a publishable bundle |
| `nadi ask "…"` | Tanya Data from the terminal |
| `nadi app` | the dashboard |

### Notebooks (Google Colab)

Run them in order. Each starts with the same setup cell and keeps its data in Google Drive.

| | Notebook | What you get | Runtime |
|---|---|---|---|
| 00 | [Setup and data](notebooks/00_setup_and_data.ipynb) | the data, downloaded or collected, plus the quality report | CPU |
| 01 | [Exploratory analysis](notebooks/01_eda.ipynb) | trends, volatility, regional gaps, the Lebaran pattern | CPU |
| 02 | [Classical models and LightGBM](notebooks/02_backtest_classical_lightgbm.ipynb) | backtests of naive, AutoETS, AutoARIMA, LightGBM | CPU |
| 03 | [Chronos-2 and Chronos-Bolt](notebooks/03_chronos.ipynb) | backtests of pretrained models | GPU |
| 04 | [TimesFM 3.0 and 2.5](notebooks/04_timesfm.ipynb) | backtests of pretrained models | GPU |
| 05 | [Moirai 2.0](notebooks/05_moirai.ipynb) | backtests of a pretrained model | GPU |
| 06 | [Model comparison](notebooks/06_model_comparison.ipynb) | all ten models side by side, with significance tests | CPU |
| 07 | [Early warning and spillover](notebooks/07_ews_and_spillover.ipynb) | current alerts, alert back-test, spillover | CPU |
| 08 | [Tanya Data evaluation](notebooks/08_tanya_data_eval.ipynb) | Gemini's accuracy on 20 reference questions | CPU |

## Inside the repository

```text
src/nadi/
├── ingest/       PIHPS client, parsing, backfill and update jobs
├── storage.py    Parquet store with upserts and the revision log
├── quality/      the 11 data-quality checks
├── features/     modelling panel and the Indonesian holiday calendar
├── models/       baselines, AutoETS/AutoARIMA, LightGBM, pretrained-model wrappers
├── backtest.py   rolling-origin backtest      metrics.py  MAE, WQL, Diebold–Mariano
├── ews/          alert signals, levels, evaluation, spillover
├── assistant/    Tanya Data: Gemini prompt, SQL guard, templates, evaluation
├── pipeline.py   the steps the CLI, notebooks and daily job share
└── cli.py        the `nadi` command
app/              Streamlit dashboard (8 pages)
notebooks/        Colab notebooks 00–08 (built by scripts/build_notebooks.py)
configs/          settings.yaml: every threshold and parameter in one place
.github/workflows CI on every push, daily data job
```

## Glossary

| Term | Meaning |
|---|---|
| PIHPS Nasional | Indonesia's national strategic food-price information system: daily market prices per province |
| Business day | Monday to Friday. A 20-business-day horizon is about one month |
| Naive forecast | "The price stays at today's level." The benchmark every model must beat |
| Backtest, cutoff | Pretend it is an earlier date (a cutoff), forecast from there, and compare with what really happened |
| MAE, MAPE | Average forecast error, in rupiah and in percent |
| WQL | Weighted quantile loss: scores the whole forecast range, not just the middle |
| Coverage | How often the actual price falls inside the forecast range |
| Diebold–Mariano test | Checks whether one model's errors are smaller than another's by more than chance |
| Spillover | The share of a region's price surprises that come from shocks in other regions |
| Granger network | Which provinces' price changes help predict which others' |
| Execution accuracy | A question counts as answered correctly when the AI's SQL returns the same rows as a reference query |

## Why I built this

NADI is a personal project. I built it to learn, end to end, how a real data product in
economic and price monitoring is made, not just one notebook. Food prices are a good
subject for that: the data is public, messy and updated every day, and price spikes
matter to millions of households. Building it end to end let me practise:

* **Data engineering:** collecting data politely and resumably from a public source,
  storing it with a revision history, and gating every publish on automated quality checks.
* **Time-series forecasting:** comparing classical, machine-learning and pretrained
  foundation models honestly, with a rolling-origin backtest and significance tests.
* **Early-warning design:** turning forecasts into alert levels, and measuring whether the
  alerts actually carry information.
* **Applied econometrics:** measuring how price shocks spread between regions (VAR-based
  spillover indices and Granger networks).
* **AI with guardrails:** letting an LLM write SQL from plain-language questions, inside a
  locked-down, read-only database.
* **Shipping:** CI, a daily automated pipeline, a public dashboard, and documentation that
  someone else can follow.

## Documentation

* [HOW IT WORKS](docs/HOW_IT_WORKS.md): the path of a price, from PIHPS through cleaning,
  storage, forecasts and alerts to the dashboard (start here)
* [PLAN](docs/PLAN.md): goals, scope, design decisions, risks
* [ARCHITECTURE](docs/ARCHITECTURE.md): modules, data flow, dashboard, automation
* [DATA](docs/DATA.md): source, coverage, data dictionary, known data issues, licences
* [METHODOLOGY](docs/METHODOLOGY.md): quality checks, models, backtest, early warning,
  spillover, Tanya Data, results, limitations
* [RUNBOOK](docs/RUNBOOK.md): step-by-step setup, deployment, operation, troubleshooting

## Data and licence

Price data: [PIHPS Nasional](https://www.bi.go.id/hargapangan), published by Bank Indonesia
(public), processed by this project. Code: MIT ([LICENSE](LICENSE)). Pretrained forecasting
models keep their own licences. Moirai 2.0 is non-commercial (CC-BY-NC-4.0); see
[DATA.md](docs/DATA.md#licences-of-third-party-models).
