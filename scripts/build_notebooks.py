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
    return [
        md("### 0 · Setup (GPU runtime, T4)" if gpu else "### 0 · Setup"),
        code(f'''
import os, subprocess, sys
from pathlib import Path

REPO_URL = "{REPO_PLACEHOLDER}"  # ← your repository
EXTRAS = "{extras}"
USE_DRIVE = True
QUICK = os.environ.get("NADI_NB_QUICK") == "1"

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
else:
    CODE = Path.cwd() if (Path.cwd() / "configs").exists() else Path.cwd().parent
    os.environ.setdefault("NADI_HOME", str(CODE))
if str(CODE / "src") not in sys.path:
    sys.path.insert(0, str(CODE / "src"))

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


def nb00():
    return [
        md("# 00 · Setup and data\nSource: PIHPS Nasional (public data). Not an official Bank Indonesia product."),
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
        md("### B · Collect from PIHPS"),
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
        md("### C · Build a bundle to publish (optional)"),
        code('''
import shutil
from nadi.pipeline import bundle

MAKE_BUNDLE = False
if MAKE_BUNDLE:
    dist = bundle(settings)
    archive = shutil.make_archive(str(Path("/content") / "nadi_bundle" if IN_COLAB else dist), "zip", dist)
    print("Bundle:", sorted(p.name for p in dist.iterdir()))
    if IN_COLAB:
        from google.colab import files
        files.download(archive)
'''),
    ]


def nb01():
    return [
        md("# 01 · Exploratory data analysis"),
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
        md("## National trend (index, first month = 100)"),
        code('''
nat = retail[retail["region_id"] == 0].sort_values("date")
base = nat.groupby("item")["price"].transform(lambda s: s.iloc[:20].mean())
nat = nat.assign(index=100 * nat["price"] / base)
fig = viz.line_chart(nat, "date", "index", "item", y_title="Index (start = 100)", hover_fmt=".0f",
                     title="National retail prices, indexed", ref_y=100, ref_label="start")
fig.show(config=viz.PLOT_CONFIG)
nat.pivot_table(index="date", columns="item", values="price").resample("YE").mean().round(0)
'''),
        md("## Volatility"),
        code('''
vol = (nat.assign(r=nat.groupby("item")["price"].transform(lambda s: np.log(s).diff()))
          .groupby("item")["r"].rolling(60).std().reset_index(level=0).join(nat[["date"]]))
vol["vol_pct"] = 100 * vol["r"]
fig = viz.line_chart(vol.dropna(), "date", "vol_pct", "item", y_title="% per day", hover_fmt=".2f",
                     title="Rolling 60-day volatility of daily changes")
fig.show(config=viz.PLOT_CONFIG)
vol.groupby("item")["vol_pct"].describe().round(2)
'''),
        md("## Regional dispersion"),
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
        md("## Lebaran pattern"),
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
        md("## Retail vs wholesale"),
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
        md("## Co-movement between provinces"),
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
    ]


def nb02():
    return [
        md("# 02 · Backtest: baselines, statistical models, LightGBM"),
        *setup_cells("models,app,dev"),
        code('''
from nadi.pipeline import focus_panels, run_backtests, summarize_backtests

panel, wholesale = focus_panels(settings)
print(panel["unique_id"].nunique(), "series,", panel["ds"].min().date(), "..", panel["ds"].max().date())
MODELS = ["naive", "snaive", "autoets", "autoarima", "lightgbm"]
N_CUTOFFS = 3 if QUICK else None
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
        md("## What drives LightGBM"),
        code('''
from nadi.models import make_model

lgbm = make_model("lightgbm", settings).fit(panel, wholesale=wholesale)
imp = lgbm.feature_importance()
top = imp.head(20)
fig = viz.bar_chart(top, "feature", "gain", title="LightGBM: top 20 features by gain", x_title="gain", fmt=",.0f")
fig.show(config=viz.PLOT_CONFIG)
top
'''),
        md("## Production forecasts and alerts"),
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
    ]


def fm_notebook(title: str, extras: str, models: list[str], intro: str = "", extra_install: str = "") -> list:
    return [
        md(f"# {title}\n{intro}".strip()),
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
        "03 · Chronos-2 and Chronos-Bolt (GPU)", "models,chronos,app,dev", ["chronos2", "chronos_bolt"])


def nb04():
    return fm_notebook(
        "04 · TimesFM (GPU)", "models,timesfm,app,dev", ["timesfm", "timesfm25"],
        intro="Check the TimesFM 3.0 weights licence before using its forecasts outside this project.")


def nb05():
    install = '''    # uni2ts pins old torch/numpy: install it without deps
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", "uni2ts==2.0.0"], check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "einops", "jaxtyping", "gluonts>=0.15",
                    "hydra-core", "lightning", "huggingface_hub", "safetensors"], check=True)
'''
    return fm_notebook(
        "05 · Moirai 2.0 (GPU)", "models,app,dev", ["moirai2"],
        intro="Weights: CC-BY-NC-4.0 (non-commercial).", extra_install=install)


def nb06():
    return [
        md("# 06 · Model comparison"),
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
        md("## Interval calibration"),
        code('''
cov = s.assign(coverage_pct=100 * s["coverage"])
fig = viz.line_chart(cov, "h", "coverage_pct", "model", colors=colors, y_title="% inside 10–90%", hover_fmt=".1f",
                     ref_y=80, ref_label="target 80%", title="Interval coverage", height=340, direct_labels=len(order) <= 4)
fig.update_traces(mode="lines+markers", marker=dict(size=8), selector=dict(mode="lines"))
fig.show(config=viz.PLOT_CONFIG)
'''),
        md("## Diebold–Mariano test vs naive"),
        code('res["dm"].sort_values(["h", "dm_stat"])'),
        md("## Accuracy by commodity and by region type"),
        code('''
bi = res["by_item"]
display(bi[bi["h"] == 20].pivot_table(index="item", columns="model", values="MAPE")[order].round(2))
e = add_errors(preds[preds["h"] == 20], settings["forecast"]["quantiles"])
e["region_type"] = e["unique_id"].str.split("|").str[0].map(lambda r: "national" if r == "0" else "province")
e.groupby(["region_type", "model"])["ape"].mean().unstack()[order].round(2)
'''),
        md("## Production model"),
        code('''
print("Best at h=20 by MAE:", best_model(settings, "MAE"))
print("Best at h=20 by WQL:", best_model(settings, "WQL"))
print("Current production model:", settings["forecast"]["production_model"])
'''),
    ]


def nb07():
    return [
        md("# 07 · Early warning and spillover"),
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
        md("## Back-testing the alert rules\nSpike = a rise of at least 10% within 20 business days."),
        code('''
ev = evaluate_alerts(settings, panel=panel, start=None if not QUICK else "2025-01-01")
display(ev["day_level"].round(3))
display(ev["episode_summary"].round(3))
ev.get("forecast_signal", pd.DataFrame()).round(3)
'''),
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


def nb08():
    return [
        md("# 08 · Tanya Data: evaluation\nNeeds the Colab secret `GEMINI_API_KEY`."),
        *setup_cells("models,app,llm,dev"),
        code('''
if IN_COLAB and not os.environ.get("GEMINI_API_KEY"):
    from google.colab import userdata
    try:
        os.environ["GEMINI_API_KEY"] = userdata.get("GEMINI_API_KEY")
    except Exception as err:
        print("No GEMINI_API_KEY secret:", err)
HAS_KEY = bool(os.environ.get("GEMINI_API_KEY"))
print("API key available:", HAS_KEY)
'''),
        md("## Without the API: ready-made questions"),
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
        for i, cell in enumerate(nb.cells):  # stable ids: rebuilds are byte-identical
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
