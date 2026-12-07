# NADI: Nationwide Alerts & Daily Indicators

[![ci](https://github.com/kacangdisko/nadi/actions/workflows/ci.yml/badge.svg)](https://github.com/kacangdisko/nadi/actions/workflows/ci.yml)
[![daily](https://github.com/kacangdisko/nadi/actions/workflows/daily.yml/badge.svg)](https://github.com/kacangdisko/nadi/actions/workflows/daily.yml)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
![license](https://img.shields.io/badge/license-MIT-green)

**An automated data platform and early-warning system for Indonesian strategic food prices,
built on public PIHPS Nasional data.** It collects daily prices for 34 provinces, checks
their quality, forecasts the next four weeks, flags unusual price rises, shows how shocks
spread between regions, and answers questions in plain Indonesian.

**Live dashboard: [nadi-prediction.streamlit.app](https://nadi-prediction.streamlit.app/)**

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

> **Disclaimer.** NADI is an independent learning project. It is not affiliated with or
> endorsed by any institution, including the data provider, and its forecasts and alerts
> are not official statements or advice. It uses only public data from
> [PIHPS Nasional](https://www.bi.go.id/hargapangan).

## What it does

| | |
|---|---|
| **Data** | Polite, resumable collection from the PIHPS endpoints, with every raw response cached for audit. A tidy Parquet store with a **revision log** of values PIHPS changes later, and **11 automated quality checks**: a FAIL stops publishing. |
| **Analytics** | Probabilistic forecasts 1–20 business days ahead from **ten models**: baselines, AutoETS, AutoARIMA, global LightGBM and pretrained Chronos, TimesFM and Moirai. Scored on a 24-cutoff rolling-origin backtest with Diebold–Mariano tests. An **early-warning system** (Normal / Waspada / Siaga / Awas) evaluated against real price spikes, and **Diebold–Yilmaz spillovers** between island groups. |
| **Experience** | An Indonesian-language **Streamlit dashboard** (8 pages, light and dark, a table behind every chart) and **Tanya Data**: ask a question, and an AI model (Google Gemini) writes SQL that runs on a locked-down, read-only copy of the data. The SQL is always shown. |
| **Automation** | GitHub Actions: CI on every push, and a daily job that updates the data and publishes a checksummed bundle to a GitHub Release. Colab notebooks for the research and GPU models. |

## Results

From one full run on 2026-12-07: the four focus commodities, 35 regions, March 2017 to
4 December 2026, 1.34 million prices. Forecasts are scored at 24 monthly cutoffs × 137
series.

| | 5 business days ahead | 20 business days ahead |
|---|---|---|
| Best model | LightGBM | Chronos-2 (zero-shot) |
| MAE relative to naive | 0.919 | 0.943 |
| Weighted quantile loss relative to naive | 0.902 | 0.901 |
| q10–q90 coverage (nominal 80 %) | 76.9 % | 78.8 % |
| Significantly better than naive (Diebold–Mariano, 5 %) | yes, p = 0.009 | no model |

* **Forecasting.**
  * Every model beats naive only by a few percent. That is normal for daily food prices.
  * LightGBM wins the short horizon.
  * The pretrained models (Chronos-2, Moirai 2.0, TimesFM 3.0 and 2.5) win the monthly
    horizon without training on PIHPS data.
  * LightGBM's intervals are too narrow at a month (69 % coverage).
* **Early warning.**
  * The forecast signal works. When a model forecasts a rise of at least 10 %, a real one
    follows 51 % of the time for LightGBM and 70 % for Chronos-2, against a base rate of
    23.5 %.
  * The momentum signal does not: after a sharp rise, prices more often fall back. The
    dashboard shows this evaluation next to the alerts.
* **Spillover.**
  * Java is the net transmitter of price shocks for all four commodities.
  * Shallots and chillies are highly connected (53–63 % total spillover). Rice is not
    (28 %, and falling).
* **Tanya AI.** Gemini 4 Hydrogen answers 15 of the 20 reference questions correctly
  (75 % execution accuracy), each with its SQL shown.

Full details, including what did **not** work, are in
[docs/METHODOLOGY.md § 6](docs/METHODOLOGY.md#6-results-on-real-data).

## Quick start

```bash
git clone https://github.com/kacangdisko/nadi.git && cd nadi
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[models,app,llm,dev]"       # macOS: brew install libomp first
pytest                                        # 54 tests, synthetic data, no network

nadi fetch --url https://github.com/kacangdisko/nadi/releases/download/data-latest
# …or collect it yourself (about an hour): nadi backfill --items focus
nadi app                               # http://localhost:8501
```

Or skip all of that and open the [live dashboard](https://nadi-prediction.streamlit.app/).
The full path from zero to a deployed dashboard, with the daily automation and the Colab
notebooks, is in the **[RUNBOOK](docs/RUNBOOK.md)**.

## How it fits together

```mermaid
flowchart LR
    P[("PIHPS Nasional")] --> I["ingest<br/>cached, polite"] --> S[("Parquet store<br/>+ revision log")]
    S --> Q["11 quality checks"]
    S --> M["forecast models<br/>+ backtest"] --> E["early warning"]
    S --> X["spillover"]
    Q -->|"no FAIL"| B["bundle → GitHub Release"]
    E --> B
    X --> B
    B --> D["Streamlit dashboard<br/>+ Tanya Data (Gemini)"]
```

| Command | What it does |
|---|---|
| `nadi backfill` / `update` | collect history / the last 45 days |
| `nadi quality` | run the 11 checks |
| `nadi backtest` / `evaluate` | score models on 24 rolling cutoffs |
| `nadi forecast` / `alerts` / `ews-eval` | production forecasts, alerts, alert evaluation |
| `nadi spillover` | Diebold–Yilmaz and the Granger network |
| `nadi daily` | the whole daily chain, ending in a publishable bundle |
| `nadi ask "…"` | Tanya Data from the terminal |

## Notebooks (Google Colab)

| | Notebook | Runtime |
|---|---|---|
| 00 | [Setup and data](notebooks/00_setup_and_data.ipynb) | CPU |
| 01 | [Exploratory analysis](notebooks/01_eda.ipynb) | CPU |
| 02 | [Classical models and LightGBM backtest](notebooks/02_backtest_classical_lightgbm.ipynb) | CPU |
| 03 | [Chronos-2 and Chronos-Bolt](notebooks/03_chronos.ipynb) | GPU |
| 04 | [TimesFM 3.0 and 2.5](notebooks/04_timesfm.ipynb) | GPU |
| 05 | [Moirai 2.0](notebooks/05_moirai.ipynb) | GPU |
| 06 | [Model comparison](notebooks/06_model_comparison.ipynb) | CPU |
| 07 | [Early warning and spillover](notebooks/07_ews_and_spillover.ipynb) | CPU |
| 08 | [Tanya Data evaluation](notebooks/08_tanya_data_eval.ipynb) | CPU |

## Documentation

* [PLAN](docs/PLAN.md): goals, scope, design decisions, risks
* [ARCHITECTURE](docs/ARCHITECTURE.md): modules, data flow, dashboard, automation
* [DATA](docs/DATA.md): source, coverage, data dictionary, known data issues, licences
* [METHODOLOGY](docs/METHODOLOGY.md): quality checks, models, backtest, early warning,
  spillover, Tanya Data, results, limitations
* [RUNBOOK](docs/RUNBOOK.md): step-by-step setup, deployment, operation, troubleshooting

## Data and licence

Price data: [PIHPS Nasional](https://www.bi.go.id/hargapangan), published by Bank Indonesia (public),
processed by this project. Code: MIT
([LICENSE](LICENSE)). Pretrained forecasting models keep their own licences. Moirai 2.0 is
non-commercial (CC-BY-NC-4.0); see [DATA.md](docs/DATA.md#licences-of-third-party-models).
