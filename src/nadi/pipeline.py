"""High-level steps used by the CLI, the notebooks and the daily job.

Outputs (``data/outputs``):

* forecasts.parquet: production forecasts, h = 1..H for every focus series
* alerts.parquet: latest alert per focus series; alerts_history.parquet: one row per series per run date
* spillover_directional / spillover_pairs / spillover_rolling / granger_edges .parquet

Reports (``reports/``):

* quality/latest.{json,md}
* backtest/preds_<model>.parquet, summary.csv, summary_by_item.csv, dm_test.csv, leaderboard.md
* ews/day_level.csv, ews/episode_summary.csv, ews/forecast_signal.csv
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from . import __version__
from .backtest import add_series_labels, load_predictions, make_cutoffs, run_backtest, save_predictions
from .ews.alerts import build_alerts
from .ews.evaluate import evaluate_ews, forecast_signal_metrics
from .ews.spillover import spillover_analysis
from .features.panel import to_panel
from .metrics import dm_table, relative_to, summarize
from .models import make_model
from .quality import FAIL, find_spikes, run_quality, within_bounds
from .reference import item_name, region_name
from .storage import PriceStore, jakarta_now

log = logging.getLogger(__name__)

OUTPUT_FILES = ["forecasts.parquet", "alerts.parquet", "alerts_history.parquet", "spillover_directional.parquet",
                "spillover_pairs.parquet", "spillover_rolling.parquet", "granger_edges.parquet"]
DIM_FILES = ["regions.parquet", "items.parquet", "price_types.parquet", "revisions.parquet"]
BUNDLE_MARKER = "bundle_manifest.json"
REPORT_FILES = {"quality/latest.json": "quality_report.json", "quality/latest.md": "quality_report.md",
                "backtest/summary.csv": "backtest_summary.csv", "backtest/summary_by_item.csv": "backtest_summary_by_item.csv",
                "backtest/dm_test.csv": "backtest_dm_test.csv", "backtest/leaderboard.md": "backtest_leaderboard.md",
                "ews/day_level.csv": "ews_day_level.csv", "ews/episode_summary.csv": "ews_episode_summary.csv",
                "ews/forecast_signal.csv": "ews_forecast_signal.csv"}


# ----------------------------------------------------------------------------- data access
def load_prices(settings, **filters) -> pd.DataFrame:
    return PriceStore(settings.processed_dir).read(**filters)


def clean_prices(settings, prices: pd.DataFrame, despike: bool = True) -> pd.DataFrame:
    """Prices fit for modelling. The store keeps every value as published; this drops

    * implausible prices (outside ``quality.price_bounds``), and
    * one-day spike-and-revert values (a jump of more than ``quality.spike_k`` robust sigmas
      that reverses the next day), which are almost always data-entry errors.

    Both are listed in the quality report."""
    q = settings["quality"]
    ok = within_bounds(prices, q.get("price_bounds", {}))
    if (~ok).any():
        log.info("Excluding %d implausible prices from the panels", int((~ok).sum()))
    prices = prices[ok]
    if despike and len(prices):
        spikes = find_spikes(prices, float(q.get("spike_k", 8.0)))
        if len(spikes):
            key = ["price_type_id", "region_id", "item_id", "date"]
            mark = spikes[key].assign(_spike=True)
            prices = prices.merge(mark, on=key, how="left")
            is_spike = prices["_spike"].eq(True)
            prices = prices[~is_spike].drop(columns="_spike")
            log.info("Excluding %d spike-and-revert values from the panels", int(is_spike.sum()))
    return prices


def focus_panels(settings, prices: pd.DataFrame | None = None, end=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(retail panel, wholesale panel) for the focus commodities."""
    f = settings["focus"]
    items = f["commodities"]
    pts = [int(f["price_type_id"]), int(f["wholesale_price_type_id"])]
    if prices is None:
        prices = load_prices(settings, price_type_ids=pts, item_ids=items, level=2)
    prices = clean_prices(settings, prices)
    max_ffill = int(settings["forecast"]["max_ffill"])
    end = end or prices.loc[prices["price_type_id"] == pts[0], "date"].max()
    panel = to_panel(prices, pts[0], items, max_ffill=max_ffill, end=end)
    wholesale = to_panel(prices, pts[1], items, max_ffill=max_ffill, end=end)
    return panel, wholesale


# ----------------------------------------------------------------------------- backtests
def backtest_cutoffs(settings, panel: pd.DataFrame, out_dir: Path, n_cutoffs: int | None = None,
                     step: int | None = None, horizon: int | None = None, new: bool = False) -> list[pd.Timestamp]:
    """Cutoffs shared by every backtest run.

    The first run saves them to ``<out_dir>/cutoffs.json``; later runs (other models, other
    notebooks, a later day with more data) reuse them, so all models are scored on the same
    dates. Pass ``new=True`` (CLI ``--new-cutoffs``) to start a fresh evaluation design;
    remove the old ``preds_*.parquet`` files at the same time.
    """
    fc = settings["forecast"]
    h = int(horizon or fc["horizon"])
    path = Path(out_dir) / "cutoffs.json"
    if path.exists() and not new:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if int(saved.get("horizon", h)) == h:
            return [pd.Timestamp(c) for c in saved["cutoffs"]]
        log.warning("Saved cutoffs use horizon %s, not %s; making new ones", saved.get("horizon"), h)
    cutoffs = make_cutoffs(panel, int(n_cutoffs or fc["backtest"]["n_cutoffs"]), int(step or fc["backtest"]["step"]), h)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"horizon": h, "cutoffs": [c.strftime("%Y-%m-%d") for c in cutoffs],
                                "created_at": jakarta_now().strftime("%Y-%m-%dT%H:%M:%S")}, indent=2), encoding="utf-8")
    return cutoffs


def run_backtests(settings, models, n_cutoffs: int | None = None, step: int | None = None,
                  horizon: int | None = None, panel=None, wholesale=None, out_dir: Path | None = None,
                  new_cutoffs: bool = False) -> pd.DataFrame:
    fc = settings["forecast"]
    if panel is None:
        panel, wholesale = focus_panels(settings)
    h = int(horizon or fc["horizon"])
    out_dir = Path(out_dir or settings.reports_dir / "backtest")
    cutoffs = backtest_cutoffs(settings, panel, out_dir, n_cutoffs, step, h, new=new_cutoffs)
    frames = []
    for name in models:
        log.info("Backtest %s on %d cutoffs (%s .. %s)", name, len(cutoffs), cutoffs[0].date(), cutoffs[-1].date())
        preds = run_backtest(panel, lambda name=name: make_model(name, settings), cutoffs, h,
                             fc["quantiles"], wholesale=wholesale)
        if preds.empty:
            continue
        save_predictions(preds, out_dir / f"preds_{name}.parquet")
        frames.append(preds)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def summarize_backtests(settings, preds: pd.DataFrame | None = None, out_dir: Path | None = None,
                        baseline: str = "naive") -> dict[str, pd.DataFrame]:
    out_dir = Path(out_dir or settings.reports_dir / "backtest")
    if preds is None:
        preds = load_predictions(sorted(out_dir.glob("preds_*.parquet")))
    if preds.empty:
        raise FileNotFoundError(f"No backtest predictions in {out_dir}")
    fc = settings["forecast"]
    q = fc["quantiles"]
    hs = [int(x) for x in fc["eval_horizons"]]
    preds = add_series_labels(preds)
    # Compare models only on the (series, cutoff) pairs every model forecast.
    common = preds.groupby(["unique_id", "cutoff"])["model"].nunique()
    n_pairs = len(common)
    common = common[common == preds["model"].nunique()].index
    if len(common) == 0:
        raise ValueError(f"The models in {out_dir} share no (series, cutoff) pairs. After `--new-cutoffs`, delete the "
                         "old preds_*.parquet files or rerun every model, so all are scored on the same dates.")
    if len(common) < n_pairs:
        log.warning("Scoring on the %d of %d (series, cutoff) pairs that every model forecast", len(common), n_pairs)
    preds = preds.set_index(["unique_id", "cutoff"]).loc[common].reset_index()
    summary = summarize(preds[preds["h"].isin(hs)], ["model", "h"], q)
    if baseline in set(summary["model"]):
        summary = relative_to(summary, baseline, "MAE")
        summary = relative_to(summary, baseline, "WQL")
    by_item = summarize(preds[preds["h"].isin(hs)], ["model", "item_id", "h"], q)
    by_item["item"] = by_item["item_id"].map(item_name)
    dm = dm_table(preds, baseline, hs) if baseline in set(preds["model"]) else pd.DataFrame()
    out_dir.mkdir(parents=True, exist_ok=True)
    summary.to_csv(out_dir / "summary.csv", index=False)
    by_item.to_csv(out_dir / "summary_by_item.csv", index=False)
    dm.to_csv(out_dir / "dm_test.csv", index=False)
    (out_dir / "leaderboard.md").write_text(leaderboard_markdown(summary, dm, preds), encoding="utf-8")
    return {"summary": summary, "by_item": by_item, "dm": dm}


def leaderboard_markdown(summary: pd.DataFrame, dm: pd.DataFrame, preds: pd.DataFrame) -> str:
    lines = ["# Backtest leaderboard", "",
             f"- Series: {preds['unique_id'].nunique()}, cutoffs: {preds['cutoff'].nunique()} "
             f"({pd.Timestamp(preds['cutoff'].min()).date()} … {pd.Timestamp(preds['cutoff'].max()).date()})",
             "- Point metric: median forecast; rel_MAE < 1 beats the naive forecast. "
             "Coverage is for the q10–q90 interval (nominal 80%).", ""]
    for h, g in summary.groupby("h"):
        lines += [f"## Horizon {h} business days", "",
                  "| Model | MAE | MAPE % | MASE | rel MAE | WQL | rel WQL | Coverage |", "|---|---|---|---|---|---|---|---|"]
        for r in g.sort_values("MAE").itertuples():
            lines.append(f"| {r.model} | {r.MAE:,.0f} | {r.MAPE:.2f} | {r.MASE:.2f} | {getattr(r, 'rel_MAE', np.nan):.3f} | "
                         f"{r.WQL:.4f} | {getattr(r, 'rel_WQL', np.nan):.3f} | {r.coverage:.0%} |")
        lines.append("")
    if len(dm):
        lines += ["## Diebold–Mariano test vs naive (absolute error, per-cutoff means)", "",
                  "| Model | h | DM stat | p-value | Significantly better |", "|---|---|---|---|---|"]
        for r in dm.sort_values(["h", "dm_stat"]).itertuples():
            lines.append(f"| {r.model} | {r.h} | {r.dm_stat:.2f} | {r.p_value:.3f} | {'yes' if r.better_than_baseline else 'no'} |")
    return "\n".join(lines) + "\n"


def best_model(settings, metric: str = "MAE", horizon: int | None = None) -> str | None:
    path = settings.reports_dir / "backtest" / "summary.csv"
    if not path.exists():
        return None
    s = pd.read_csv(path)
    h = horizon or int(settings["forecast"]["horizon"])
    s = s[s["h"] == h]
    return None if s.empty else str(s.sort_values(metric).iloc[0]["model"])


# ----------------------------------------------------------------------------- production
def make_forecasts(settings, model: str | None = None, panel=None, wholesale=None) -> pd.DataFrame:
    fc = settings["forecast"]
    name = model or fc["production_model"]
    if panel is None:
        panel, wholesale = focus_panels(settings)
    m = make_model(name, settings).fit(panel, wholesale=wholesale)
    out = m.forecast(int(fc["horizon"]), fc["quantiles"])
    out = add_series_labels(out)
    out["region"] = out["region_id"].map(region_name)
    out["item"] = out["item_id"].map(item_name)
    out["cutoff"] = panel["ds"].max()
    out["generated_at"] = jakarta_now()
    path = settings.outputs_dir / "forecasts.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(path, index=False)
    log.info("Forecasts (%s): %d series × %d steps -> %s", name, out["unique_id"].nunique(), int(fc["horizon"]), path)
    return out


def make_alerts(settings, forecasts: pd.DataFrame | None = None, panel=None) -> pd.DataFrame:
    if panel is None:
        panel, _ = focus_panels(settings)
    if forecasts is None:
        p = settings.outputs_dir / "forecasts.parquet"
        forecasts = pd.read_parquet(p) if p.exists() else None
    alerts = build_alerts(panel, forecasts, settings)
    alerts["generated_at"] = jakarta_now()
    out = settings.outputs_dir
    out.mkdir(parents=True, exist_ok=True)
    alerts.to_parquet(out / "alerts.parquet", index=False)
    hist_path = out / "alerts_history.parquet"
    hist = pd.read_parquet(hist_path) if hist_path.exists() else pd.DataFrame()
    hist = pd.concat([hist, alerts], ignore_index=True).drop_duplicates(["ds", "unique_id"], keep="last")
    hist.to_parquet(hist_path, index=False)
    log.info("Alerts: %s", alerts["level_name"].value_counts().to_dict())
    return alerts


def evaluate_alerts(settings, panel=None, start=None) -> dict[str, pd.DataFrame]:
    if panel is None:
        panel, _ = focus_panels(settings)
    res = evaluate_ews(panel, settings, start=start)
    out = settings.reports_dir / "ews"
    out.mkdir(parents=True, exist_ok=True)
    res["day_level"].to_csv(out / "day_level.csv", index=False)
    res["episode_summary"].to_csv(out / "episode_summary.csv", index=False)
    res["episodes"].to_csv(out / "episodes.csv", index=False)
    preds = load_predictions(sorted((settings.reports_dir / "backtest").glob("preds_*.parquet")))
    if len(preds) and "last_y" in preds:
        e = settings["ews"]["spike"]
        fs = forecast_signal_metrics(preds, int(e["horizon"]), float(e["rise"]))
        fs.to_csv(out / "forecast_signal.csv", index=False)
        res["forecast_signal"] = fs
    return res


def make_spillover(settings, panel=None) -> dict[str, pd.DataFrame]:
    if panel is None:
        prices = load_prices(settings, price_type_ids=[int(settings["focus"]["price_type_id"])],
                             item_ids=settings["spillover"]["commodities"], level=2)
        prices = clean_prices(settings, prices)
        panel = to_panel(prices, int(settings["focus"]["price_type_id"]), settings["spillover"]["commodities"],
                         max_ffill=int(settings["forecast"]["max_ffill"]))
    directional, pairs, rolling, edges = [], [], [], []
    now = jakarta_now()
    for item in settings["spillover"]["commodities"]:
        res = spillover_analysis(panel, item, settings)
        if "table" not in res:
            continue
        d = res["directional"].assign(item_id=item, total_spillover=res["total"], var_lags=res["var_lags"],
                                      weeks=res["weeks"], computed_at=now)
        directional.append(d)
        names = [c for c in res["table"].columns if c != "FROM others"]
        t = res["table"].loc[names, names]
        long = t.reset_index().melt(id_vars="index", var_name="source", value_name="share_pct")
        pairs.append(long.rename(columns={"index": "receiver"}).assign(item_id=item))
        if len(res["rolling"]):
            rolling.append(res["rolling"].assign(item_id=item))
        if "granger" in res and len(res["granger"]):
            edges.append(res["granger"].assign(item_id=item))
    out = settings.outputs_dir
    out.mkdir(parents=True, exist_ok=True)
    result = {}
    for name, frames in [("spillover_directional", directional), ("spillover_pairs", pairs),
                         ("spillover_rolling", rolling), ("granger_edges", edges)]:
        df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        df.to_parquet(out / f"{name}.parquet", index=False)
        result[name] = df
    return result


# ----------------------------------------------------------------------------- publish
def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def bundle(settings) -> Path:
    """Collect everything the dashboard and notebooks need into ``dist/`` plus a manifest."""
    dist = settings.dist_dir
    if dist.exists():
        shutil.rmtree(dist)
    dist.mkdir(parents=True)
    store = PriceStore(settings.processed_dir)
    prices = store.read()
    prices.to_parquet(dist / "prices.parquet", index=False, compression="zstd")
    for name in DIM_FILES:
        src = settings.processed_dir / name
        if src.exists():
            shutil.copy2(src, dist / name)
    for name in OUTPUT_FILES:
        src = settings.outputs_dir / name
        if src.exists():
            shutil.copy2(src, dist / name)
    for rel, name in REPORT_FILES.items():
        src = settings.reports_dir / rel
        if src.exists():
            shutil.copy2(src, dist / name)
    files = sorted(p for p in dist.iterdir() if p.is_file())
    manifest = {
        "nadi_version": __version__,
        "generated_at": jakarta_now().strftime("%Y-%m-%dT%H:%M:%S"),
        "data_as_of": prices["date"].max().strftime("%Y-%m-%d") if len(prices) else None,
        "rows": int(len(prices)),
        "source": "PIHPS Nasional (https://www.bi.go.id/hargapangan), public data",
        "files": {p.name: {"bytes": p.stat().st_size, "sha256": _sha256(p)} for p in files},
    }
    (dist / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    log.info("Bundle: %d files, %s rows, data as of %s -> %s", len(files), f"{len(prices):,}",
             manifest["data_as_of"], dist)
    return dist


def fetch(settings, url: str | None = None, timeout: int = 300) -> dict:
    """Download a published bundle and restore it into the local data folders."""
    url = (url or settings.data_url).rstrip("/")
    if not url:
        raise ValueError("No data URL: pass --url or set publish.data_url / NADI_DATA_URL")
    tmp = settings.root / ".fetch_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    manifest = requests.get(f"{url}/manifest.json", timeout=timeout)
    manifest.raise_for_status()
    manifest = manifest.json()
    for name, meta in manifest["files"].items():
        dest = tmp / name
        with requests.get(f"{url}/{name}", stream=True, timeout=timeout) as r:
            r.raise_for_status()
            with open(dest, "wb") as fh:
                for chunk in r.iter_content(1 << 20):
                    fh.write(chunk)
        if _sha256(dest) != meta["sha256"]:
            raise ValueError(f"Checksum mismatch for {name}")
    restore_bundle(settings, tmp)
    shutil.rmtree(tmp, ignore_errors=True)
    # Marks the local data as a downloaded copy, so the dashboard may refresh it later
    # (data you built yourself has no marker and is never overwritten by the dashboard).
    (settings.processed_dir / BUNDLE_MARKER).write_text(json.dumps({**manifest, "url": url}, indent=2), encoding="utf-8")
    return manifest


def restore_bundle(settings, folder: Path) -> None:
    folder = Path(folder)
    settings.ensure_dirs()
    store = PriceStore(settings.processed_dir)
    if (folder / "prices.parquet").exists():
        store.replace_all(pd.read_parquet(folder / "prices.parquet"))
    for name in DIM_FILES:
        if (folder / name).exists():
            shutil.copy2(folder / name, settings.processed_dir / name)
    for name in OUTPUT_FILES:
        if (folder / name).exists():
            shutil.copy2(folder / name, settings.outputs_dir / name)
    for rel, name in REPORT_FILES.items():
        if (folder / name).exists():
            dest = settings.reports_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(folder / name, dest)


# ----------------------------------------------------------------------------- daily
def daily(settings, end: date | None = None, skip_update: bool = False, spillover: str = "auto",
          allow_fail: bool = False) -> int:
    """update → quality → forecast → alerts → spillover → bundle. Returns a process exit code."""
    from .ingest.jobs import update

    settings.ensure_dirs()
    if not skip_update:
        rep = update(settings, end=end)
        log.info("Update: %s", rep.summary())
        if rep.requested and len(rep.failed) > 0.2 * rep.requested:
            log.error("More than 20%% of requests failed; stopping before publishing.")
            return 2
    report = run_quality(settings)
    report.write(settings.reports_dir)
    log.info("Quality: %s", report.status)
    if report.status == FAIL and not allow_fail:
        log.error("Data quality FAIL; see reports/quality/latest.md. Nothing published.")
        return 3
    panel, wholesale = focus_panels(settings)
    forecasts = make_forecasts(settings, panel=panel, wholesale=wholesale)
    make_alerts(settings, forecasts=forecasts, panel=panel)
    weekly = jakarta_now().dayofweek == 4  # Friday
    if spillover == "always" or (spillover == "auto" and (weekly or not (settings.outputs_dir / "spillover_directional.parquet").exists())):
        make_spillover(settings)
    bundle(settings)
    return 0
