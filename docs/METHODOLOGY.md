# Methodology

This document explains how each analytical part works, why it was designed that way, and what
the results on real PIHPS data show, including the parts that did not work as hoped. All
settings mentioned are in `configs/settings.yaml`.

## 1. Data quality

Every run of `nadi quality` (and every daily job) runs eleven checks. A FAIL blocks
publishing; a WARN is reported but does not block.

| # | Check | FAIL when | WARN when |
|---|---|---|---|
| 1 | schema | columns, types or nulls break the contract | |
| 2 | uniqueness | a key appears twice | |
| 3 | bounds | recent out-of-range values exceed max(5, 1 % of recent rows) | isolated out-of-range values |
| 4 | freshness | latest date more than 10 business days old | more than `freshness_max_business_days` (2) old |
| 5 | coverage | | an expected region × commodity is missing |
| 6 | completeness | median series completeness over the last 90 days < 50 % | any series below 90 % |
| 7 | staleness | | the same price for ≥ 60 business days |
| 8 | spikes | | a spike-and-revert in the last 90 days |
| 9 | hierarchy | | a category value outside its commodities' range (complete categories only) |
| 10 | national | | the national value outside the range of ≥ 10 reporting provinces |
| 11 | revisions | | a revision moved a price by more than 50 % |

**Spike-and-revert.** For each series, daily log changes `r` are compared with a robust
scale `σ = max(1.4826·MAD(r), 0.005)`. Day *t* is flagged when its change is larger than
`k·σ` (`spike_k` = 8), the next day's change has the opposite sign, and it undoes at least
80 % of the jump. That pattern (one day far off, then back) is almost always a data-entry
error, not a real price move. A real shock persists.

**Cleaning for modelling.** `clean_prices` removes out-of-bounds values and spike-and-revert
days before building the panels used by the models, the alerts and the spillover analysis.
The stored data, the quality report and the dashboard's raw views keep them, so nothing is
hidden.

## 2. Forecasting

### Set-up

* **Series:** the four focus commodities in Pasar Tradisional for 35 regions (up to 140
  series).
* **Target:** the price 1–20 business days ahead, as quantiles q10, q50 (point forecast) and
  q90. The q10–q90 band is a nominal 80 % interval.
* **Panel:** business days; gaps of up to 5 business days are forward-filled; series with
  fewer than 250 observations before a cutoff are skipped.

### Models

| Model | Idea | Notes |
|---|---|---|
| Naive | tomorrow = today, for every horizon | the benchmark everything must beat; intervals from past h-day changes |
| Seasonal naive | value 5 business days earlier | weekly pattern check |
| AutoETS, AutoARIMA | `statsforecast`, fitted on log prices per series | last 750 business days; 80 % intervals mapped back to quantiles |
| LightGBM (global, quantile) | one model per horizon knot (1, 5, 10, 15, 20) and quantile, trained on all series at once; target = log change | features: momentum 1–250 days, volatility, distance from moving averages, retail–wholesale gap, region–national gap, holiday distances (Idul Fitri, Ramadan, Idul Adha, Natal), item/region/island; horizons between knots are interpolated |
| Chronos-2, Chronos-Bolt | pretrained, zero-shot | notebook 03 (GPU, or CPU at this scale) |
| TimesFM 3.0, TimesFM 2.5 | pretrained, zero-shot | notebook 04 (GPU or CPU) |
| Moirai 2.0 | pretrained, zero-shot | notebook 05 (GPU or CPU; non-commercial licence) |

The foundation models get the last 1,024 prices of each series and return quantiles directly.

### Backtest

Rolling origin: 24 cutoffs, 20 business days apart (about two years). At each cutoff every
model is refitted using only data up to that date (the wholesale panel is cut too), then
forecasts 20 business days ahead. Two unit tests guard against leakage: one records the
last training date every model fit sees and checks it equals the cutoff, the other changes
future prices and checks that LightGBM's features up to that day stay the same. The cutoff
dates are saved and reused, so
models run in different notebooks (CPU and GPU) are scored on exactly the same dates.

### Metrics

* **Point** (on q50): MAE (IDR), MAPE (%), MASE, and **relative MAE**, i.e. MAE divided by
  the naive MAE at the same horizon. Below 1 means better than naive.
* **Probabilistic:** weighted quantile loss (WQL, also relative to naive), **coverage** of
  the q10–q90 band (should be close to 80 %) and its average width.
* **Diebold–Mariano** test against naive on absolute errors. Errors are averaged across
  series within each cutoff, giving one loss difference per cutoff. Series hit by the same
  shock are not independent, and treating 140 series as 140 independent tests would overstate
  significance. Cutoffs are 20 business days apart, so the h ≤ 20 forecasts do not overlap.
  The Harvey–Leybourne–Newbold small-sample correction is applied.

## 3. Early-warning system

### Signals

Each signal uses only information available on the day it is computed.

1. **Momentum:** `r20 = log p[t] − log p[t−20]`, turned into a robust z-score against the
   series' own previous 750 business days: `z = (r20 − median) / max(1.4826·MAD, 0.01)`.
   The 0.01 floor matters for rice, whose price often does not move for weeks. Its MAD is
   near zero, and without a floor a 1 % move gave z in the hundreds. With the floor, z can
   never exceed the move in percent. The momentum signal also only counts when the 20-day
   rise is at least 2 % (`momentum_min_change`).
2. **Forecast:** the production model's median change over the next 20 business days.
3. **Disparity:** `log(regional / national)` as a robust z-score against its own history. It
   flags a region pulling away from the rest of the country.
4. **Reference gap:** the price against an optional reference or ceiling price per commodity
   (empty by default).

### Levels

| Level | Momentum z | Forecast rise | Disparity z | Above reference |
|---|---|---|---|---|
| Waspada | ≥ 1.5 | ≥ 5 % | ≥ 2.0 | ≥ 0 % |
| Siaga | ≥ 2.0 | ≥ 10 % | ≥ 2.5 | ≥ 5 % |
| Awas | ≥ 3.0 | ≥ 15 % | ≥ 3.0 | ≥ 10 % |

A series takes the highest level any signal reaches, and the dashboard lists the reasons
(e.g. *"naik +4,4% dalam 20 hari kerja (z=4,3)"*). Status is never shown by colour alone:
every level also has an icon and a name.

### Evaluation

A **spike** is a rise of at least 10 % over the next 20 business days.

* **Momentum and disparity** are replayed day by day over history. *Precision* = share of
  alert days followed by a spike; *recall* = share of pre-spike days that had an alert;
  *lift* = precision ÷ base rate (> 1 means the alert carries information about the
  future). An **episode** is a run of consecutive spike days. It counts as caught if an
  alert fired between 20 days before it started and the day the +10 % was reached. *Lead
  time* runs from the first alert to that day.
* **The forecast signal** needs a fresh model fit for every date, so it is scored on the
  backtest cutoffs instead: "median forecast rise ≥ threshold" against the realized change.

## 4. Spillover analysis

* **Data:** weekly (Friday) log changes of the average price in each of the six island
  groups, per commodity.
* **Diebold–Yilmaz (2012):** a VAR (lag order by BIC, up to 4) and the *generalized*
  forecast-error variance decomposition (Pesaran–Shin) at a 10-week horizon. Unlike the
  Cholesky version, it does not depend on the order of the variables. Rows are normalized
  to sum to 1. From that table:
  * total spillover index = share of forecast-error variance that comes from other regions;
  * "to others", "from others" and **net** = to − from per region (positive = net
    transmitter of shocks);
  * a **rolling index** over 104-week windows, every 4 weeks, which shows when regional
    markets became more or less connected.
* **Lead–lag network:** pairwise Granger-causality tests between provinces (lag ≤ 2) on
  weekly changes, with Benjamini–Hochberg control of the false-discovery rate at 5 %. An
  edge A → B means A's past moves help predict B's. It is about prediction, not proof of
  trade flows.

## 5. Tanya Data

* The AI model (Gemini 4 Hydrogen through the Gemini API, thinking level *medium*) receives the schema (table and column descriptions with example values) and the
  question. It returns structured JSON: `sql`, `explanation`, `chart` and `answerable`.
* **Guardrails:**
  1. a parser check allows exactly one `SELECT`/`WITH` statement, with no DDL or DML,
     settings, extensions, or file or table functions;
  2. the database is an in-memory copy with external access off and the configuration
     locked;
  3. results are capped at 5,000 rows, with a query timeout.
* If the SQL fails, the model gets one more attempt with the error message.
* **Evaluation:** execution accuracy on 20 reference questions. The reference SQL and
  the model's SQL are run on the same data and their results compared as multisets of rows,
  ignoring column names and order. Running it costs API credits (notebook 08).

## 6. Results on real data

First full run on 2026-12-07 with data to Friday 2026-12-04 (§ 6.2 is from that run). The
same evening the data was updated to Monday 2026-12-07 and §§ 6.3–6.5 were rerun on it. The
backtest figures did not change, because their last target date is 2026-12-04. Every number
below can be reproduced with the commands in RUNBOOK Parts 2–3 and is in `reports/` and the
published bundle (`backtest_*.csv`, `ews_*.csv`, `quality_report.json`).

### 6.1 Data

| Price type | Regions | Commodities | First date | Last date | Rows |
|---|---|---|---|---|---|
| Pasar Tradisional (retail) | 35 | 4 | 2017-03-27 | 2026-12-07 | 662,628 |
| Pedagang Besar (wholesale) | 35 | 4 | 2017-06-08 | 2026-12-07 | 673,090 |

The four focus commodities with their categories: 1,335,718 rows. The backfill loaded
1,335,177 of them from 700 requests in 61 minutes; the daily update added the rest.

### 6.2 Quality

Overall **WARN**, with no FAIL, so publishing goes ahead.

* schema, uniqueness, freshness, national consistency and revisions: PASS
* 11 out-of-bounds prices and 35 spike-and-revert days in the last 400 days (11 in the last
  90). These are excluded from the models.
* 2 expected series missing (99.3 % coverage) and 4 series below 90 % completeness over
  90 days
* 12 series unchanged for at least 60 business days, almost all rice
* 9 of 19,920 category values (0.05 %) outside their commodities' range

### 6.3 Forecast accuracy

* **Sample:** 137 series × 24 cutoffs (2025-01-31 … 2026-11-06), so 3,288 forecasts per
  model and horizon. All ten models are scored on exactly the same (series, cutoff) pairs.
* **Columns:**
  * Rel. MAE and Rel. WQL are divided by naive's at the same horizon (< 1 is better).
  * Coverage is the share of actual prices inside q10–q90 (nominal 80 %).
  * Width is the average q10–q90 width as a share of the actual price.

**5 business days ahead (one week)**

| Model | Rel. MAE | MAPE % | Rel. WQL | Coverage | Width % |
|---|---|---|---|---|---|
| **LightGBM** | **0.919** | **5.31** | **0.902** | 76.9 % | 15.8 |
| Chronos-2 | 0.976 | 5.62 | 0.946 | 79.8 % | 17.5 |
| TimesFM 2.5 | 0.976 | 5.60 | 0.955 | 83.3 % | 19.6 |
| Moirai 2.0 | 0.980 | 5.67 | 0.955 | 73.9 % | 17.6 |
| TimesFM 3.0 | 0.987 | 5.67 | 0.961 | 79.3 % | 17.6 |
| Chronos-Bolt | 0.999 | 5.76 | 0.968 | 81.0 % | 18.3 |
| AutoETS | 0.990 | 5.80 | 0.993 | 85.8 % | 21.1 |
| AutoARIMA | 1.006 | 5.84 | 1.000 | 85.7 % | 21.0 |
| Naive (= seasonal naive) | 1.000 | 5.88 | 1.000 | 82.8 % | 20.0 |

**20 business days ahead (about a month)**

| Model | Rel. MAE | MAPE % | Rel. WQL | Coverage | Width % |
|---|---|---|---|---|---|
| **Chronos-2** | **0.943** | **12.16** | **0.901** | 78.8 % | 39.9 |
| Moirai 2.0 | 0.958 | 12.47 | 0.911 | 78.9 % | 40.6 |
| TimesFM 3.0 | 0.960 | 12.45 | 0.912 | 80.3 % | 41.3 |
| TimesFM 2.5 | 0.964 | 12.42 | 0.917 | 81.4 % | 41.8 |
| Chronos-Bolt | 0.987 | 12.83 | 0.946 | 78.3 % | 39.4 |
| LightGBM | 0.969 | 12.86 | 0.955 | 69.2 % | 31.9 |
| AutoARIMA | 1.006 | 13.34 | 0.981 | 84.2 % | 47.5 |
| Naive (= seasonal naive) | 1.000 | 13.54 | 1.000 | 83.4 % | 50.5 |
| AutoETS | 1.013 | 13.71 | 1.005 | 85.0 % | 50.3 |

**What this shows**

1. **Short horizon: LightGBM.** It is best at h = 5 on every point and probabilistic metric,
   and it is the only model whose advantage over naive is statistically significant:
   Diebold–Mariano statistic −2.86, p = 0.009.
2. **One month: the pretrained models.**
   * Chronos-2, Moirai 2.0 and both TimesFM versions beat LightGBM at h = 20 without any
     training on PIHPS data.
   * At h = 20 no model is significantly better than naive. The smallest p-value is
     Chronos-2's, 0.27.
   * With 24 cutoffs the test has little power, and a month of food-price moves is
     dominated by shocks that no price-only model sees coming.
3. **LightGBM's intervals are too narrow.** Coverage falls from 77 % at h = 5 to 69 % at
   h = 20 against a nominal 80 %.
   * Chronos-2 and TimesFM stay within about 2 points of 80 %.
   * The statistical models over-cover (84–86 %) with much wider bands.
   * Fixing this is future work: conformal calibration of LightGBM's quantiles on the
     backtest residuals.
4. **Seasonal naive adds nothing.** The scored horizons (5, 10, 15, 20) are all multiples of
   the 5-day season. There, seasonal naive repeats the last price, so it equals naive by
   construction; the weekly pattern in PIHPS prices is negligible.
5. **By commodity** (relative MAE at h = 20):

   | Commodity | Best model | Rel. MAE | Comment |
   |---|---|---|---|
   | Bawang merah | LightGBM | 0.872 | every learned model beats naive (Chronos-2 0.900) |
   | Cabai rawit merah | Chronos-2 | 0.930 | TimesFM 3.0 0.945, LightGBM 0.949 |
   | Cabai merah keriting | Chronos-2 | 0.986 | hardly better than naive |
   | Beras medium I | Moirai 2.0 | 0.994 | MAPE under 1 %; naive is hard to beat; LightGBM 1.127 |

**Production model.**

* LightGBM stays the production model (`forecast.production_model`). It is best at short
  horizons, it is the only significant result, and it needs no deep-learning libraries on
  the free GitHub runner.
* The 20-day forecast that drives the forecast alert would be better from **Chronos-2**.
  * It produced the live 20-day forecast for all 137 series in 5.6 seconds on a laptop CPU
    (Apple M4), so switching is practical.
  * To switch, set `production_model: chronos2` and change the install line in
    `.github/workflows/daily.yml` to `pip install -e ".[models,chronos]"`. This adds
    PyTorch, about 1 GB.
  * That workflow change has not been tested on GitHub.

**Run time on CPU** (Apple M4, 24 cutoffs × 137 series):

* naive, AutoETS, AutoARIMA and LightGBM: 31 minutes together, of which LightGBM was 18.5
* Chronos-Bolt: 2.2 minutes
* Chronos-2: 1.3 minutes
* TimesFM 2.5: 6.5 minutes (it reloads its weights at every cutoff)
* TimesFM 3.0: 2.3 minutes
* Moirai 2.0: 0.6 minutes

At this scale a GPU is optional. Notebooks 03–05 run on a CPU runtime too, just slower.

### 6.4 Early-warning system

**Status levels replayed day by day** (momentum and disparity, March 2017 – November 2026;
23.9 % of days are followed by a rise of at least 10 %):

| Alert | Alert days | Precision | Recall | Lift |
|---|---|---|---|---|
| ≥ Waspada | 31,864 | 20.2 % | 8.0 % | 0.85 |
| ≥ Siaga | 18,401 | 15.3 % | 3.5 % | 0.64 |
| Awas | 7,062 | 6.6 % | 0.6 % | 0.27 |

**The forecast signal on the backtest cutoffs** (3,288 cases; base rate 23.5 %; alert when
the median 20-day forecast rise is at least 10 %):

| Model | Alerts | Precision | Recall | Lift |
|---|---|---|---|---|
| Chronos-2 | 104 | 70.2 % | 9.4 % | 2.99 |
| Moirai 2.0 | 100 | 65.0 % | 8.4 % | 2.77 |
| Chronos-Bolt | 206 | 59.7 % | 15.9 % | 2.54 |
| TimesFM 2.5 | 124 | 59.7 % | 9.6 % | 2.54 |
| TimesFM 3.0 | 172 | 57.0 % | 12.7 % | 2.42 |
| AutoARIMA | 130 | 53.8 % | 9.1 % | 2.29 |
| LightGBM (production) | 382 | 51.3 % | 25.4 % | 2.18 |
| AutoETS | 73 | 32.9 % | 3.1 % | 1.40 |

**What this shows**

1. **The momentum status does not predict further rises.**
   * Its lift is below 1. A series flagged for a sharp 20-day rise is *less* likely than
     average to rise another 10 % in the next 20 days, and the stronger the alert, the lower
     the lift.
   * PIHPS food prices, chillies above all, tend to revert after a spike, so a large past
     rise is more often followed by a fall.
   * The momentum level is therefore useful as a description ("prices have already jumped
     here") but not as a forecast.
   * Episode view:
     * 1,933 of the 7,213 rise episodes (26.8 %) had an alert in the window.
     * The median lead time was 24 days, and 85 % of caught episodes had at least 5 days
       of warning.
     * The first alert is in March 2018, once the z-score has enough history. Counting
       only episodes from 2019 on, 30.9 % were caught.
     * Catching an episode is easy for an alert that fires often, so the day-level lift
       above is the better guide.
2. **The forecast signal does carry information.**
   * Every learned model has a lift between 2 and 3.
   * At a 15 % threshold Chronos-2 is right 83 % of the time (46 alerts), a lift of 3.5.
   * LightGBM trades precision for recall: it raises the most alerts and catches a quarter
     of the coming spikes.
3. **What to do with it.**
   * The dashboard's Peringatan page shows these two tables side by side, with a note when
     the status lift is below 1.
   * A next step would be to let the forecast signal (and its interval) drive the level,
     and keep momentum as context.
   * Re-tuning the thresholds on this same history would overstate their skill (see § 7).

**Current alerts** (data as of 2026-12-07; LightGBM forecasts): 20 Awas, 19 Siaga, 17 Waspada,
82 Normal.

* **Bawang merah:** 31 of 35 regions in alert, 13 at Awas. The median forecast rise over 20
  business days is +13.4 %, up to +27.0 % in Nusa Tenggara Timur.
* **Cabai rawit merah:** 21 of 33 regions in alert.
* **Cabai merah keriting:** 2 regions in alert.
* **Beras:** 2 regions in alert.

The backtest above says to read the shallot alerts as "more likely than not, but far from
certain". LightGBM's intervals are also too narrow.

### 6.5 Spillover

Weekly log changes by island group, 2017–2026.

| Commodity | Total spillover | Rolling range (104-week windows) | Latest | Net transmitter | Largest net receiver | Granger edges (q < 5 %) |
|---|---|---|---|---|---|---|
| Bawang merah | 63.3 % | 56.7 % (Jun 2019) – 72.1 % (May 2024) | 64.5 % | Jawa +53.3 | Maluku-Papua −54.7 | 677 of 1,122 |
| Cabai rawit merah | 61.8 % | 55.1 % (Sep 2020) – 68.8 % (Aug 2022) | 64.7 % | Jawa +35.4 | Maluku-Papua −37.1 | 463 of 930 |
| Cabai merah keriting | 53.4 % | 49.2 % (Nov 2021) – 63.3 % (Jan 2020) | 52.8 % | Jawa +23.3 | Bali-Nusa Tenggara −16.9 | 476 of 1,122 |
| Beras medium I | 27.9 % | 10.3 % (Apr 2020) – 51.3 % (Jun 2019) | 13.7 % | Jawa +25.1 | Sulawesi −10.6 | 343 of 1,122 |

* **Jawa is the net transmitter for all four commodities.** That fits its role as the main
  producer and trading hub. Maluku-Papua, at the end of the longest supply chains, is the
  largest net receiver for shallots and bird's-eye chillies.
* **Rice is the least connected market.**
  * Its connectedness has fallen from about 51 % in mid-2019 to about 14 % in recent
    windows.
  * That is consistent with rice prices being steered by policy (reference prices, stock
    releases) rather than passed along between regions, but the data cannot prove the
    cause.
* **Shallots and chillies are highly connected:** more than half of each region's
  forecast-error variance comes from shocks elsewhere. Monitoring Java gives an early read
  on the rest of the country.
* **Granger tests:**
  * The number of tests is the number of ordered pairs of provinces that report the
    commodity: 34 × 33 = 1,122, or 31 × 30 for cabai rawit merah.
  * An edge means "helps predict", not "trade flows from".

### 6.6 Tanya Data

Notebook 08 on Colab, 2026-12-07, with data to 2026-12-07 and Gemini 4 Hydrogen at thinking
level *medium*.

* **Execution accuracy: 75 % (15 of 20).** Every question was answered on the first attempt,
  with no API or SQL errors.
* **Correct:** latest retail and wholesale prices, a yearly average, highest and lowest
  prices, the date of an all-time high, top and bottom provinces, the retail–wholesale gap, a
  daily series, counts of reporting provinces and days, the number of Awas alerts and the
  median forecast.
* **Marked wrong:**
  * q03: the most expensive province on the latest date;
  * q10: monthly national averages for 2025;
  * q11: the island group with the highest average price;
  * q14: the year with the highest average national price;
  * q20: the lowest price in a year and its date.
* **Why, not yet checked.** The comparison needs the same number of rows and the same values,
  so a correct top row inside a longer ranking, or months written as `2025-01` instead of
  1–12, also counts as wrong. The model's SQL for each question is in
  `reports/assistant/eval_results.csv`; reading it shows which of the five are real errors.

## 7. Limitations

* PIHPS prices are averages of market surveys. They are not transaction prices, and
  coverage and quality differ by province.
* The model sees prices, the wholesale price and the calendar only. It has no weather,
  harvest, stock, policy or import data. Shocks driven by those factors are only seen once
  prices move.
* Holiday dates for future years are estimates and may be off by a day.
* The alert thresholds were set by judgement, not optimized. Tuning them on the same
  history used to evaluate them would overstate their skill.
* The spillover results describe statistical co-movement of weekly changes, not causal
  trade flows.
* The results above come from one run on the four focus commodities. They describe that
  sample, not every commodity or every period.
