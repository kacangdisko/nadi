"""Generate the Colab notebooks in notebooks/ (the starting version of each notebook).

    python scripts/build_notebooks.py            # write missing or never-run notebooks
    python scripts/build_notebooks.py --force    # overwrite everything, outputs included

Every notebook starts with the same setup cell (clone or update the repo, install the
package, keep data in Google Drive). Once a notebook has been run (it has outputs, e.g.
after saving it from Colab), it belongs to you: this script leaves it alone unless you pass
``--force``. CI checks the notebooks with scripts/check_notebooks.py instead.
"""

from __future__ import annotations

from pathlib import Path

import nbformat as nbf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "notebooks"
REPO_PLACEHOLDER = "https://github.com/kacangdisko/nadi.git"


def md(text: str):
    return nbf.v4.new_markdown_cell(text.strip("\n"))


def code(text: str):
    return nbf.v4.new_code_cell(text.strip("\n"))


def setup_cells(extras: str, gpu: bool = False, extra_install: str = "") -> list:
    gpu_note = ("**Runtime → Change runtime type → GPU (T4 is enough).** " if gpu else
                "A CPU runtime is enough. ")
    return [
        md(f"""
### 0 · Setup
{gpu_note}Run this cell first in every session. It clones (or updates) your copy of the repository,
installs NADI, and points the data folders to Google Drive so data, backtests and reports
survive between sessions. Change `REPO_URL` to your own repository after you push it to GitHub.
"""),
        code(f'''
import os, subprocess, sys
from pathlib import Path

REPO_URL = "{REPO_PLACEHOLDER}"  # ← your repository
EXTRAS = "{extras}"
USE_DRIVE = True   # keep data/ and reports/ in Google Drive (recommended)
QUICK = os.environ.get("NADI_NB_QUICK") == "1"  # small, fast runs (used to test the notebooks)

IN_COLAB = "google.colab" in sys.modules
if IN_COLAB:
    CODE = Path("/content/nadi")
    if not (CODE / ".git").exists():
        subprocess.run(["git", "clone", "--depth", "1", REPO_URL, str(CODE)], check=True)
    else:
        subprocess.run(["git", "-C", str(CODE), "pull", "--ff-only"], check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-e", f"{{CODE}}[{{EXTRAS}}]"], check=True)
{extra_install}    DATA = CODE
    if USE_DRIVE:
        from google.colab import drive
        drive.mount("/content/drive")
        DATA = Path("/content/drive/MyDrive/nadi")
    override = CODE / "configs" / "colab.yaml"
    override.write_text("paths:\\n" + "".join(
        f"  {{k}}: {{DATA / v}}\\n" for k, v in {{"raw_dir": "data/raw", "processed_dir": "data/processed",
                                              "outputs_dir": "data/outputs", "reports_dir": "reports",
                                              "dist_dir": "dist"}}.items()))
    os.environ["NADI_HOME"] = str(CODE)
    os.environ["NADI_CONFIG"] = str(override)
    os.chdir(CODE)
else:  # running from a local checkout (the notebooks/ folder)
    CODE = Path.cwd() if (Path.cwd() / "configs").exists() else Path.cwd().parent
    os.environ.setdefault("NADI_HOME", str(CODE))
if str(CODE / "src") not in sys.path:
    sys.path.insert(0, str(CODE / "src"))  # import without restarting the kernel after `pip install -e`

import logging
import pandas as pd
from IPython.display import Markdown, display

from nadi import viz
from nadi.config import load_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", force=True)
pd.set_option("display.width", 160, "display.max_columns", 30)
settings = load_settings()
settings.ensure_dirs()
print("Project:", settings.root)
print("Data:   ", settings.processed_dir)
'''),
    ]


def show_fig():
    return "fig.show(config=viz.PLOT_CONFIG)"


# --------------------------------------------------------------------------------------------- 00
def nb00():
    return [
        md("""
# 00 · Setup and data
Gets the price data into place. Two ways:

* **A. Download the published bundle** (seconds): if you or the daily GitHub Action already published
  a data release, set `DATA_URL` below.
* **B. Collect from PIHPS** (slow, polite): downloads the public PIHPS Nasional tables province by
  province. The focus commodities from 2017 take about an hour; all 21 commodities take several hours.
  The raw responses are cached, so if the session stops, run the cell again and it continues where it
  stopped.

Then the data-quality report runs. Source: PIHPS Nasional (https://www.bi.go.id/hargapangan), public data.
NADI is a personal learning project and **not an official Bank Indonesia product**.
"""),
        *setup_cells("models,app,dev"),
        md("### A · Download the published bundle (optional)"),
        code('''
DATA_URL = os.environ.get("NADI_DATA_URL", "https://github.com/kacangdisko/nadi/releases/download/data-latest")
if DATA_URL:
    from nadi.pipeline import fetch
    manifest = fetch(settings, DATA_URL)
    print("Restored bundle, data as of", manifest["data_as_of"], "-", manifest["rows"], "rows")
else:
    print("No DATA_URL set: skip to B.")
'''),
        md("""
### B · Collect from PIHPS
`ITEMS = "focus"` collects the four focus commodities (rice, shallot, two chillies) for both market types
used by the models; `"all"` collects all 21. Keep `WORKERS` small (3) to be polite to the server.
"""),
        code('''
from datetime import date
from nadi.ingest.jobs import backfill

ITEMS = "focus"        # "focus" or "all"
START = "2017-01-01"
WORKERS = 3
RUN_BACKFILL = not DATA_URL

if RUN_BACKFILL:
    comcat = settings["focus"]["commodities"] if ITEMS == "focus" else None
    start = "2025-06-01" if QUICK else START
    regions = [0, 13] if QUICK else None
    report = backfill(settings, start=date.fromisoformat(start), comcat_ids=comcat, workers=WORKERS, regions=regions)
    print(report.summary())
'''),
        md("### Data quality"),
        code('''
from nadi.quality import run_quality

report = run_quality(settings)
paths = report.write(settings.reports_dir)
display(Markdown(report.to_markdown()))
'''),
        md("### What is in the store"),
        code('''
from nadi.db import connect

con = connect(settings)
con.execute("""
    SELECT jenis_pasar, count(DISTINCT region_id) AS regions, count(DISTINCT item_id) AS items,
           min(tanggal) AS first, max(tanggal) AS last, count(*) AS rows
    FROM harga GROUP BY ALL ORDER BY 1""").df()
'''),
        md("""
### C · Build a bundle to publish (optional)
Packs the data and the latest outputs into `dist/` with a checksummed `manifest.json`, and (on Colab)
downloads them as one zip. Unzip it and upload **the individual files** to a GitHub Release with the tag
`data-latest` (see `docs/RUNBOOK.md`, part 5). After that the dashboard and the daily GitHub Action start
from this data. Run notebooks 02 and 07 first if you want forecasts, alerts and reports in the bundle too.
"""),
        code('''
import shutil
from nadi.pipeline import bundle

MAKE_BUNDLE = False   # set to True when you want to publish
if MAKE_BUNDLE:
    dist = bundle(settings)
    archive = shutil.make_archive(str(Path("/content") / "nadi_bundle" if IN_COLAB else dist), "zip", dist)
    print("Bundle:", sorted(p.name for p in dist.iterdir()))
    if IN_COLAB:
        from google.colab import files
        files.download(archive)
'''),
        md("""
Next: **01 · EDA**. To keep the data current every day without Colab, set up the GitHub Action described in
`docs/RUNBOOK.md`.
"""),
    ]


# --------------------------------------------------------------------------------------------- 01
def nb01():
    return [
        md("""
# 01 · Exploratory data analysis
How the focus commodities behave: trends, volatility, regional dispersion, the Lebaran pattern, and the gap
between retail and wholesale prices. Charts are interactive (hover for values); each has a table below it.
"""),
        *setup_cells("models,app,dev"),
        code('''
import numpy as np
from nadi.features.calendar import IDUL_FITRI
from nadi.pipeline import clean_prices, load_prices
from nadi.reference import REGIONS, item_name

f = settings["focus"]
ITEMS = f["commodities"]
prices = load_prices(settings, item_ids=ITEMS, level=2)
prices = clean_prices(settings, prices)
prices["item"] = prices["item_id"].map(item_name)
prices["region"] = prices["region_id"].map(lambda r: REGIONS[int(r)][0])
retail = prices[prices["price_type_id"] == int(f["price_type_id"])]
print(f"{len(prices):,} rows, {prices['date'].min().date()} .. {prices['date'].max().date()}")
'''),
        md("## National trend (index, first month = 100)\nPrices differ in level (rice ≈ Rp15,000, chilli ≈ Rp60,000), so they share one axis as an index."),
        code('''
nat = retail[retail["region_id"] == 0].sort_values("date")
base = nat.groupby("item")["price"].transform(lambda s: s.iloc[:20].mean())
nat = nat.assign(index=100 * nat["price"] / base)
fig = viz.line_chart(nat, "date", "index", "item", y_title="Index (start = 100)", hover_fmt=".0f",
                     title="National retail prices, indexed", ref_y=100, ref_label="start")
fig.show(config=viz.PLOT_CONFIG)
nat.pivot_table(index="date", columns="item", values="price").resample("YE").mean().round(0)
'''),
        md("## Volatility\nStandard deviation of daily log changes over a rolling 60 business days, national series."),
        code('''
vol = (nat.assign(r=nat.groupby("item")["price"].transform(lambda s: np.log(s).diff()))
          .groupby("item")["r"].rolling(60).std().reset_index(level=0).join(nat[["date"]]))
vol["vol_pct"] = 100 * vol["r"]
fig = viz.line_chart(vol.dropna(), "date", "vol_pct", "item", y_title="% per day", hover_fmt=".2f",
                     title="Rolling 60-day volatility of daily changes")
fig.show(config=viz.PLOT_CONFIG)
vol.groupby("item")["vol_pct"].describe().round(2)
'''),
        md("## Regional dispersion\nCoefficient of variation across provinces each day (higher = prices differ more between provinces)."),
        code('''
prov = retail[retail["region_id"] != 0]
cv = prov.groupby(["item", "date"])["price"].agg(lambda s: s.std() / s.mean() * 100 if len(s) >= 10 else np.nan)
cv = cv.rename("cv").reset_index().dropna()
cv["cv_ma"] = cv.groupby("item")["cv"].transform(lambda s: s.rolling(20, min_periods=5).mean())
fig = viz.line_chart(cv, "date", "cv_ma", "item", y_title="CV across provinces (%)", hover_fmt=".1f",
                     title="Dispersion of prices between provinces (20-day mean)")
fig.show(config=viz.PLOT_CONFIG)
cv.groupby("item")["cv"].median().round(1).rename("median CV %").to_frame()
'''),
        md("## Lebaran pattern\nMedian over years of the national price around Idul Fitri, indexed to 60 days before."),
        code('''
rows = []
for item, g in nat.groupby("item"):
    s = g.set_index("date")["price"]
    for eid in map(pd.Timestamp, IDUL_FITRI):
        w = s[(s.index >= eid - pd.Timedelta(60, unit="D")) & (s.index <= eid + pd.Timedelta(30, unit="D"))]
        if len(w) < 40 or w.index.min() > eid - pd.Timedelta(50, unit="D"):
            continue
        rows.append(pd.DataFrame({"item": item, "year": eid.year, "day": (w.index - eid).days, "index": 100 * w.values / w.iloc[0]}))
eid = pd.concat(rows)
prof = eid.groupby(["item", "day"])["index"].median().reset_index()
fig = viz.line_chart(prof, "day", "index", "item", y_title="Index (day −60 = 100)", hover_fmt=".1f", ref_y=100,
                     ref_label="day −60", title="Median price path around Idul Fitri (0 = Eid)")
fig.update_xaxes(title_text="Days relative to Idul Fitri")
fig.show(config=viz.PLOT_CONFIG)
prof.pivot_table(index="day", columns="item", values="index").loc[[-60, -30, -14, -7, -1, 0, 7, 14, 30]].round(1)
'''),
        md("## Retail vs wholesale\nRetail price over the wholesale (pedagang besar) price, national, as a percentage margin."),
        code('''
ws = prices[(prices["region_id"] == 0)].pivot_table(index=["item", "date"], columns="price_type_id", values="price").dropna()
if {1, 3} <= set(ws.columns):
    ws["margin"] = 100 * (ws[1] / ws[3] - 1)
    m = ws.reset_index()
    m["margin_ma"] = m.groupby("item")["margin"].transform(lambda s: s.rolling(20, min_periods=5).mean())
    fig = viz.line_chart(m, "date", "margin_ma", "item", y_title="% above wholesale", hover_fmt=".1f",
                         title="Retail margin over wholesale (20-day mean)", ref_y=0, ref_label="0%")
    fig.show(config=viz.PLOT_CONFIG)
    display(m.groupby("item")["margin"].describe().round(1))
else:
    print("Wholesale prices (price type 3) are not loaded.")
'''),
        md("## Co-movement between provinces\nCorrelation of weekly log changes of Cabai Rawit Merah across provinces (last 3 years)."),
        code('''
chili = prov[prov["item_id"] == ITEMS[-1]].pivot_table(index="date", columns="region", values="price")
chili = chili[chili.index >= chili.index.max() - pd.Timedelta(3 * 365, unit="D")]
wk = np.log(chili.resample("W-FRI").last()).diff().dropna(how="all")
corr = wk.corr(min_periods=50).round(2)
fig = viz.heatmap(corr, title=f"{item_name(ITEMS[-1])}: correlation of weekly changes", colorbar_title="ρ",
                  fmt=".2f", zmin=0, zmax=1, height=760)
fig.show(config=viz.PLOT_CONFIG)
corr.where(np.triu(np.ones(corr.shape, dtype=bool), 1)).stack().sort_values().tail(10).rename("ρ").to_frame()
'''),
        md("""
**Take-aways to check on your data:** chillies are several times more volatile than rice; dispersion between
provinces is largest for chillies; the Lebaran run-up shows in the weeks before Eid; the retail margin over
wholesale moves over time. These motivate the global model with calendar and wholesale features (notebook 02).
"""),
    ]


# --------------------------------------------------------------------------------------------- 02
def nb02():
    return [
        md("""
# 02 · Backtest: baselines, statistical models, LightGBM
Rolling-origin backtest on the focus series (4 commodities × 35 regions): at each cutoff a model sees only
data up to that date and forecasts 20 business days ahead. The cutoffs are saved in
`reports/backtest/cutoffs.json`, so notebooks 03–05 score their models on exactly the same dates.

CPU runtime. AutoARIMA is the slowest step (about 10–20 minutes on Colab for 24 cutoffs).
"""),
        *setup_cells("models,app,dev"),
        code('''
from nadi.pipeline import focus_panels, run_backtests, summarize_backtests

panel, wholesale = focus_panels(settings)
print(panel["unique_id"].nunique(), "series,", panel["ds"].min().date(), "..", panel["ds"].max().date())
MODELS = ["naive", "snaive", "autoets", "autoarima", "lightgbm"]
N_CUTOFFS = 3 if QUICK else None  # None = configs/settings.yaml (24)
preds = run_backtests(settings, MODELS, n_cutoffs=N_CUTOFFS, panel=panel, wholesale=wholesale)
preds.groupby("model").size()
'''),
        md("## Leaderboard"),
        code('''
res = summarize_backtests(settings)
display(Markdown((settings.reports_dir / "backtest" / "leaderboard.md").read_text()))
'''),
        code('''
s = res["summary"].copy()
fig = viz.line_chart(s, "h", "rel_MAE", "model", y_title="MAE relative to naive", hover_fmt=".3f", ref_y=1,
                     ref_label="naive", title="Relative MAE by horizon (below 1 beats naive)", height=380)
fig.update_traces(mode="lines+markers", marker=dict(size=8), selector=dict(mode="lines"))
fig.update_xaxes(title_text="Horizon (business days)")
fig.show(config=viz.PLOT_CONFIG)
'''),
        md("## Per commodity (MAPE %, horizon 20)"),
        code('''
bi = res["by_item"]
bi[bi["h"] == bi["h"].max()].pivot_table(index="item", columns="model", values="MAPE").round(2)
'''),
        md("## What drives LightGBM\nGain importance of the median (q50) model for the 20-day horizon."),
        code('''
from nadi.models import make_model

lgbm = make_model("lightgbm", settings).fit(panel, wholesale=wholesale)
imp = lgbm.feature_importance()
top = imp.head(20)
fig = viz.bar_chart(top, "feature", "gain", title="LightGBM: top 20 features by gain", x_title="gain", fmt=",.0f")
fig.show(config=viz.PLOT_CONFIG)
top
'''),
        md("## Production forecasts and alerts\nForecast the next 20 business days with the production model (`forecast.production_model`)."),
        code('''
from nadi.pipeline import make_alerts, make_forecasts

fc = make_forecasts(settings, panel=panel, wholesale=wholesale)
alerts = make_alerts(settings, forecasts=fc, panel=panel)
example = fc[(fc["region_id"] == 0) & (fc["item_id"] == settings["focus"]["commodities"][-1])]
hist = panel[panel["unique_id"] == example["unique_id"].iloc[0]].tail(160)
fig = viz.forecast_chart(hist.rename(columns={"ds": "tanggal", "y": "harga"}),
                         example.rename(columns={"ds": "tanggal", "q10": "batas_bawah", "q50": "median", "q90": "batas_atas"}),
                         title=f"{example['item'].iloc[0]}, Nasional: next 20 business days")
fig.show(config=viz.PLOT_CONFIG)
alerts["level_name"].value_counts()
'''),
        md("Next: the foundation models (03 Chronos, 04 TimesFM, 05 Moirai, GPU runtime), then **06 · Model comparison**."),
    ]


def fm_notebook(title: str, intro: str, extras: str, models: list[str], extra_install: str = "") -> list:
    return [
        md(f"# {title}\n{intro}"),
        *setup_cells(extras, gpu=True, extra_install=extra_install),
        code('''
import torch
print("CUDA:", torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else "")
from nadi.pipeline import focus_panels, run_backtests, summarize_backtests

panel, wholesale = focus_panels(settings)
cut = settings.reports_dir / "backtest" / "cutoffs.json"
print("Re-using the cutoffs from notebook 02." if cut.exists() else "No saved cutoffs: run notebook 02 first for a fair comparison.")
'''),
        code(f'''
MODELS = {models!r}
N_CUTOFFS = 3 if QUICK else None
preds = run_backtests(settings, MODELS, n_cutoffs=N_CUTOFFS, panel=panel, wholesale=wholesale)
preds.groupby("model").size()
'''),
        md("## Leaderboard with every model run so far"),
        code('''
res = summarize_backtests(settings)
display(Markdown((settings.reports_dir / "backtest" / "leaderboard.md").read_text()))
'''),
    ]


def nb03():
    return fm_notebook(
        "03 · Chronos-2 and Chronos-Bolt (GPU)",
        """Zero-shot forecasts with Amazon's pretrained time-series models: **Chronos-2** (`amazon/chronos-2`) and
**Chronos-Bolt** (`amazon/chronos-bolt-base`). No training on PIHPS data: the model reads the last 1,024 business
days of each series and outputs quantiles. Licence: Apache-2.0.""",
        "models,chronos,app,dev", ["chronos2", "chronos_bolt"])


def nb04():
    return fm_notebook(
        "04 · TimesFM (GPU)",
        """Zero-shot forecasts with Google's **TimesFM 3.0** (`google/timesfm-3.0-pytorch`) and **TimesFM 2.5**
(`google/timesfm-2.5-200m-pytorch`, Apache-2.0). Remove one from `MODELS` to save time. Check the TimesFM 3.0 model
card for the licence of its weights before using the forecasts outside this project.""",
        "models,timesfm,app,dev", ["timesfm", "timesfm25"])


def nb05():
    install = '''    # uni2ts pins old torch/numpy versions; install it without its pins and add what Moirai 2 needs.
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", "uni2ts==2.0.0"], check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "einops", "jaxtyping", "gluonts>=0.15",
                    "hydra-core", "lightning", "huggingface_hub", "safetensors"], check=True)
'''
    return fm_notebook(
        "05 · Moirai 2.0 (GPU)",
        """Zero-shot forecasts with Salesforce's **Moirai 2.0** (`Salesforce/moirai-2.0-R-small`).
The weights are licensed **CC-BY-NC-4.0 (non-commercial)**: fine for this learning project, not for commercial use.""",
        "models,app,dev", ["moirai2"], extra_install=install)


# --------------------------------------------------------------------------------------------- 06
def nb06():
    return [
        md("""
# 06 · Model comparison
All saved backtests side by side, scored only on the (series, cutoff) pairs every model forecast. Point accuracy
(MAE, MAPE, MASE), probabilistic accuracy (weighted quantile loss, WQL), interval coverage (nominal 80%), and the
Diebold–Mariano test against the naive forecast. CPU runtime.
"""),
        *setup_cells("models,app,dev"),
        code('''
from nadi.backtest import load_predictions
from nadi.metrics import add_errors
from nadi.models import MODEL_NAMES
from nadi.pipeline import best_model, summarize_backtests

res = summarize_backtests(settings)
preds = load_predictions(sorted((settings.reports_dir / "backtest").glob("preds_*.parquet")))
order = [m for m in MODEL_NAMES if m in set(res["summary"]["model"])]
print("Models:", order)
display(Markdown((settings.reports_dir / "backtest" / "leaderboard.md").read_text()))
'''),
        code('''
s = res["summary"]
colors = viz.fixed_colors(order)
for metric, title in [("rel_MAE", "MAE relative to naive"), ("rel_WQL", "WQL relative to naive")]:
    fig = viz.line_chart(s, "h", metric, "model", colors=colors, y_title=title, hover_fmt=".3f", ref_y=1,
                         ref_label="naive", title=f"{title} by horizon", height=360, direct_labels=len(order) <= 4)
    fig.update_traces(mode="lines+markers", marker=dict(size=8), selector=dict(mode="lines"))
    fig.update_xaxes(title_text="Horizon (business days)")
    fig.show(config=viz.PLOT_CONFIG)
s.pivot_table(index="model", columns="h", values=["rel_MAE", "coverage"]).round(3)
'''),
        md("## Interval calibration\nShare of actual prices inside the 10–90% interval (target 80%) by horizon."),
        code('''
cov = s.assign(coverage_pct=100 * s["coverage"])
fig = viz.line_chart(cov, "h", "coverage_pct", "model", colors=colors, y_title="% inside 10–90%", hover_fmt=".1f",
                     ref_y=80, ref_label="target 80%", title="Interval coverage", height=340, direct_labels=len(order) <= 4)
fig.update_traces(mode="lines+markers", marker=dict(size=8), selector=dict(mode="lines"))
fig.show(config=viz.PLOT_CONFIG)
'''),
        md("## Diebold–Mariano test vs naive\nNegative statistic = smaller errors than naive; `better_than_baseline` needs p < 0.05."),
        code('res["dm"].sort_values(["h", "dm_stat"])'),
        md("## Accuracy by commodity and by region type"),
        code('''
bi = res["by_item"]
display(bi[bi["h"] == 20].pivot_table(index="item", columns="model", values="MAPE")[order].round(2))
e = add_errors(preds[preds["h"] == 20], settings["forecast"]["quantiles"])
e["region_type"] = e["unique_id"].str.split("|").str[0].map(lambda r: "national" if r == "0" else "province")
e.groupby(["region_type", "model"])["ape"].mean().unstack()[order].round(2)
'''),
        md("""
## Choosing the production model
The production model must run every day on a GitHub Actions CPU runner. LightGBM, AutoETS and the baselines do;
Chronos-Bolt also runs acceptably on CPU. If a foundation model wins clearly (lower MAE **and** WQL, DM test
significant), set `forecast.production_model` in `configs/settings.yaml` and add its extra to the install step of
`.github/workflows/daily.yml`.
"""),
        code('''
print("Best at h=20 by MAE:", best_model(settings, "MAE"))
print("Best at h=20 by WQL:", best_model(settings, "WQL"))
print("Current production model:", settings["forecast"]["production_model"])
'''),
    ]


# --------------------------------------------------------------------------------------------- 07
def nb07():
    return [
        md("""
# 07 · Early warning and spillover
1. Current alert levels and the reasons behind them.
2. How the alert rules would have performed on history (precision, recall, lead time).
3. Diebold–Yilmaz spillovers between island groups and a Granger network between provinces.
CPU runtime.
"""),
        *setup_cells("models,app,dev"),
        code('''
from nadi.pipeline import evaluate_alerts, focus_panels, make_alerts, make_spillover

panel, wholesale = focus_panels(settings)
alerts = make_alerts(settings, panel=panel)
display(alerts["level_name"].value_counts().to_frame("series"))
alerts[alerts["level"] > 0][["region", "item", "price", "level_name", "reasons"]].head(20)
'''),
        code('''
fig = viz.status_map(alerts.groupby("region_id", as_index=False)["level"].max(),
                     title="Highest alert level per province (focus commodities)")
fig.show(config=viz.PLOT_CONFIG)
'''),
        md("""
## Back-testing the alert rules
A **spike** is a rise of at least 10% within the next 20 business days. *Precision*: share of alert days followed
by a spike. *Recall*: share of pre-spike days that had an alert. *Lift*: precision divided by the base rate
(> 1 means alerts are informative about future spikes).
"""),
        code('''
ev = evaluate_alerts(settings, panel=panel, start=None if not QUICK else "2025-01-01")
display(ev["day_level"].round(3))
display(ev["episode_summary"].round(3))
ev.get("forecast_signal", pd.DataFrame()).round(3)
'''),
        md("""
**How to read it.** Momentum alerts flag a rise that is *already happening*. Food prices tend to revert after a
spike, so a momentum alert is often *less* likely than average to be followed by a further 10% rise (lift < 1).
That makes the status a monitoring tool for the current situation. Forward-looking skill comes from the forecast
signal (the table above, from the backtest predictions): compare its precision and recall with the momentum rows.
"""),
        md("## Spillover between island groups"),
        code('''
sp = make_spillover(settings)
d = sp["spillover_directional"]
display(d.groupby("item_id")["total_spillover"].first().round(1).rename("total spillover %").to_frame())
d.pivot_table(index="region", columns="item_id", values="net").round(1)
'''),
        code('''
from nadi.reference import item_name
r = sp["spillover_rolling"].assign(item=lambda x: x["item_id"].map(item_name))
fig = viz.line_chart(r, "week", "total_spillover", "item", y_title="%", hover_fmt=".1f",
                     title="Total spillover index, rolling 2-year window")
fig.show(config=viz.PLOT_CONFIG)
'''),
        md("## Granger network between provinces (significant edges after FDR control)"),
        code('''
g = sp["granger_edges"]
if len(g):
    sig = g[g["significant"]]
    display(sig.groupby("item_id").size().rename("significant edges").to_frame())
    display(sig.groupby(["item_id", "source"]).size().rename("targets").reset_index()
               .sort_values("targets", ascending=False).groupby("item_id").head(5))
'''),
    ]


# --------------------------------------------------------------------------------------------- 08
def nb08():
    return [
        md("""
# 08 · Tanya Data: evaluation
Tanya Data turns a question in Indonesian or English into one DuckDB `SELECT`, runs it on a locked-down copy of
the data and returns a table and a chart. This notebook asks a few questions and then scores the assistant on
the 20-question evaluation set (`src/nadi/assistant/eval_questions.yaml`) by **execution accuracy**: the
answer counts as correct when its rows match those of the reference query.

**Credentials.** Add your Gemini API key (from https://aistudio.google.com/apikey) as a Colab secret named
`GEMINI_API_KEY` (key icon in the left bar, then allow this notebook to read it). The model and thinking level
come from `assistant` in `configs/settings.yaml` (Gemini 4 Hydrogen, medium). Each question costs one or two API calls; the full evaluation is about 20–40
calls. Only the question and the table descriptions are sent to the API, not the data rows.
"""),
        *setup_cells("models,app,llm,dev"),
        code('''
if IN_COLAB and not os.environ.get("GEMINI_API_KEY"):
    from google.colab import userdata
    try:
        os.environ["GEMINI_API_KEY"] = userdata.get("GEMINI_API_KEY")
    except Exception as err:  # secret missing or access not granted
        print("No GEMINI_API_KEY secret:", err)
HAS_KEY = bool(os.environ.get("GEMINI_API_KEY"))
print("API key available:", HAS_KEY)
'''),
        md("## Without the API: ready-made questions\nThese run the same guard and locked-down database, with SQL written in advance."),
        code('''
from nadi.assistant import TEMPLATES, run_sql
from nadi.db import connect

safe = connect(settings, safe=True)
tables = {r[0] for r in safe.execute("SELECT table_name FROM information_schema.tables").fetchall()}
t = next(t for t in TEMPLATES if t.key == "latest_by_province")
item = settings["focus"]["commodities"][-1]
from nadi.reference import item_name
run_sql(safe, t.build(komoditas=item_name(item))).head(10)
'''),
        md("## Tanya AI (Gemini)"),
        code('''
from nadi.assistant import TanyaData

if HAS_KEY:
    bot = TanyaData.from_settings(settings)
    for q in ["Berapa harga cabai rawit merah terbaru di DKI Jakarta?",
              "Which 5 provinces had the most expensive Bawang Merah Ukuran Sedang on the latest date?"]:
        ans = bot.ask(q)
        display(Markdown(f"**{q}**\\n\\n{ans.explanation}\\n\\n```sql\\n{ans.sql}\\n```"))
        print(ans.error or "")
        display(ans.data.head(10))
else:
    print("Skipped: no API key.")
'''),
        md("## Execution accuracy on the evaluation set"),
        code('''
from nadi.assistant.evaluate import evaluate

if HAS_KEY:
    result = evaluate(bot, limit=5 if QUICK else None)
    print(f"Execution accuracy: {result.attrs['accuracy']:.0%} on {result['status'].isin(['correct', 'wrong']).sum()} questions")
    out = settings.reports_dir / "assistant"
    out.mkdir(parents=True, exist_ok=True)
    result.to_csv(out / "eval_results.csv", index=False)
    display(result[["id", "question", "status", "attempts", "error"]])
else:
    print("Skipped: no API key.")
'''),
        md("""
Look at the wrong answers: often the question is ambiguous (which market type? which date?). Improving the rules
in `src/nadi/assistant/llm.py` or the column descriptions in `src/nadi/db.py` and re-running this
notebook is the way to raise the score.
"""),
    ]


NOTEBOOKS = {
    "00_setup_and_data.ipynb": nb00,
    "01_eda.ipynb": nb01,
    "02_backtest_classical_lightgbm.ipynb": nb02,
    "03_chronos.ipynb": nb03,
    "04_timesfm.ipynb": nb04,
    "05_moirai.ipynb": nb05,
    "06_model_comparison.ipynb": nb06,
    "07_ews_and_spillover.ipynb": nb07,
    "08_tanya_data_eval.ipynb": nb08,
}


def _has_outputs(path: Path) -> bool:
    if not path.exists():
        return False
    nb = nbf.read(path, as_version=4)
    return any(c.get("outputs") for c in nb.cells if c.cell_type == "code")


def main(force: bool = False) -> None:
    OUT.mkdir(exist_ok=True)
    for name, build in NOTEBOOKS.items():
        if not force and _has_outputs(OUT / name):
            print("kept", OUT / name, "(it has outputs; use --force to overwrite)")
            continue
        nb = nbf.v4.new_notebook()
        nb.cells = build()
        for i, cell in enumerate(nb.cells):  # stable ids, so rebuilding gives byte-identical files
            cell["id"] = f"{name[:2]}-{i:03d}"
        gpu = name[:2] in {"03", "04", "05"}
        nb.metadata = {
            "kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"},
            "language_info": {"name": "python"},
            "colab": {"provenance": [], "toc_visible": True},
            **({"accelerator": "GPU", "colab": {"provenance": [], "gpuType": "T4", "toc_visible": True}} if gpu else {}),
        }
        nbf.validate(nb)
        nbf.write(nb, OUT / name)
        print("wrote", OUT / name)


if __name__ == "__main__":
    import sys

    main(force="--force" in sys.argv[1:])
