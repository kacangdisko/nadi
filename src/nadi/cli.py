from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from datetime import date
from pathlib import Path

from .config import load_settings
from .reference import COMMODITY_IDS, ITEMS, PRICE_TYPES, REGIONS


def _date(s: str) -> date:
    return date.fromisoformat(s)


def _items(arg, settings) -> list[str] | None:
    if not arg or arg == ["all"]:
        return None
    if arg == ["focus"]:
        return list(settings["focus"]["commodities"])
    bad = [a for a in arg if a not in COMMODITY_IDS]
    if bad:
        raise SystemExit(f"Unknown commodity ids: {bad}. Use com_1..com_21, 'focus' or 'all'.")
    return arg


def cmd_refs(args, s):
    from .ingest.pihps import PihpsClient

    client = PihpsClient.from_settings(s)
    out = s.root / "data" / "reference"
    out.mkdir(parents=True, exist_ok=True)
    live = {"price_types": client.price_types(), "provinces": client.provinces(), "commodities": client.commodities()}
    for k, v in live.items():
        (out / f"{k}.json").write_text(json.dumps(v, indent=2, ensure_ascii=False), encoding="utf-8")
    problems = []
    for p in live["price_types"]:
        if PRICE_TYPES.get(p["id"]) != p["name"]:
            problems.append(f"price type {p}")
    for p in live["provinces"]:
        if REGIONS.get(p["id"], ("",))[0] != p["name"]:
            problems.append(f"province {p}")
    for c in live["commodities"]:
        if " ".join(ITEMS.get(c["id"], ("",))[0].split()) != " ".join(c["name"].split()):
            problems.append(f"item {c['id']} {c['name']}")
    print(f"Saved live reference lists to {out}")
    print("Reference lists match reference.py" if not problems else "Differences:\n  " + "\n  ".join(problems))
    return 0 if not problems else 1


def cmd_backfill(args, s):
    from .ingest.jobs import backfill

    rep = backfill(s, start=args.start, end=args.end, price_types=args.price_types, regions=args.regions,
                   workers=args.workers, comcat_ids=_items(args.items, s))
    print(rep.summary())
    for req, err in rep.failed[:20]:
        print("FAILED:", req, err)
    return 0 if not rep.failed else 1


def cmd_update(args, s):
    from .ingest.jobs import update

    rep = update(s, lookback_days=args.days, end=args.end, price_types=args.price_types,
                 workers=args.workers, comcat_ids=_items(args.items, s))
    print(rep.summary())
    return 0 if not rep.failed else 1


def cmd_quality(args, s):
    import pandas as pd

    from .quality import FAIL, run_quality

    rep = run_quality(s, today=pd.Timestamp(args.today) if args.today else None)
    j, m = rep.write(s.reports_dir)
    print(rep.to_markdown().split("\n## ")[0])
    print(f"Written: {j} and {m}")
    return 1 if rep.status == FAIL else 0


def cmd_backtest(args, s):
    from .pipeline import run_backtests, summarize_backtests

    preds = run_backtests(s, args.models, n_cutoffs=args.cutoffs, step=args.step, new_cutoffs=args.new_cutoffs)
    if preds.empty:
        print("No predictions produced.")
        return 1
    res = summarize_backtests(s)
    print((s.reports_dir / "backtest" / "leaderboard.md").read_text())
    return 0 if len(res["summary"]) else 1


def cmd_evaluate(args, s):
    from .pipeline import summarize_backtests

    summarize_backtests(s)
    print((s.reports_dir / "backtest" / "leaderboard.md").read_text())
    return 0


def cmd_forecast(args, s):
    from .pipeline import make_forecasts

    out = make_forecasts(s, model=args.model)
    print(f"{out['unique_id'].nunique()} series forecast with {out['model'].iloc[0]}")
    return 0


def cmd_alerts(args, s):
    from .pipeline import make_alerts

    a = make_alerts(s)
    cols = ["region", "item", "price", "level_name", "reasons"]
    print(a[a["level"] > 0][cols].head(30).to_string(index=False) if (a["level"] > 0).any() else "No alerts.")
    return 0


def cmd_ews_eval(args, s):
    from .pipeline import evaluate_alerts

    res = evaluate_alerts(s, start=args.start)
    print(res["day_level"].to_string(index=False))
    print(res["episode_summary"].to_string(index=False))
    return 0


def cmd_spillover(args, s):
    from .pipeline import make_spillover

    res = make_spillover(s)
    d = res["spillover_directional"]
    if d.empty:
        print("Not enough data for spillover analysis.")
        return 1
    print(d.groupby("item_id")["total_spillover"].first().round(1).to_string())
    return 0


def cmd_bundle(args, s):
    from .pipeline import bundle

    print(bundle(s))
    return 0


def cmd_fetch(args, s):
    from .pipeline import fetch

    m = fetch(s, url=args.url, repair=args.repair)
    print(f"Fetched bundle generated {m['generated_at']}, data as of {m['data_as_of']} ({m['rows']:,} rows)")
    return 0


def cmd_daily(args, s):
    from .pipeline import daily

    return daily(s, end=args.end, skip_update=args.skip_update, spillover=args.spillover, allow_fail=args.allow_fail)


def cmd_ask(args, s):
    from .assistant import TanyaData

    bot = TanyaData.from_settings(s)
    ans = bot.ask(args.question)
    print("SQL:\n" + (ans.sql or "-"))
    print("\n" + (ans.explanation or ""))
    if ans.error:
        print("ERROR:", ans.error)
        return 1
    print(ans.data.head(args.rows).to_string(index=False))
    return 0


def cmd_app(args, s):
    app = Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py"
    if not app.exists():
        app = s.root / "app" / "streamlit_app.py"
    return subprocess.call([sys.executable, "-m", "streamlit", "run", str(app), *args.streamlit_args])


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="nadi", description="NADI (Nationwide Alerts & Daily Indicators): food price data platform and early warning.")
    p.add_argument("--config", help="extra YAML merged over configs/settings.yaml")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("refs", help="download live PIHPS reference lists and compare with reference.py").set_defaults(fn=cmd_refs)

    b = sub.add_parser("backfill", help="download history in yearly chunks (resumable)")
    b.add_argument("--start", type=_date)
    b.add_argument("--end", type=_date)
    b.add_argument("--price-types", type=int, nargs="+")
    b.add_argument("--regions", type=int, nargs="+", help="region ids (0 = national); default all")
    b.add_argument("--items", nargs="+", default=["all"], help="'all', 'focus' or commodity ids")
    b.add_argument("--workers", type=int)
    b.set_defaults(fn=cmd_backfill)

    u = sub.add_parser("update", help="re-download the recent window, insert new days, log revisions")
    u.add_argument("--days", type=int, help="look-back in calendar days")
    u.add_argument("--end", type=_date)
    u.add_argument("--price-types", type=int, nargs="+")
    u.add_argument("--items", nargs="+", default=["all"])
    u.add_argument("--workers", type=int)
    u.set_defaults(fn=cmd_update)

    q = sub.add_parser("quality", help="run data-quality checks and write reports/quality")
    q.add_argument("--today", help="evaluate as of this date (YYYY-MM-DD)")
    q.set_defaults(fn=cmd_quality)

    bt = sub.add_parser("backtest", help="rolling-origin backtest of one or more models")
    bt.add_argument("--models", nargs="+", default=["naive", "snaive", "autoets", "autoarima", "lightgbm"])
    bt.add_argument("--cutoffs", type=int)
    bt.add_argument("--step", type=int)
    bt.add_argument("--new-cutoffs", action="store_true",
                    help="ignore reports/backtest/cutoffs.json and pick new cutoffs (delete old preds_*.parquet too)")
    bt.set_defaults(fn=cmd_backtest)

    sub.add_parser("evaluate", help="summarize all saved backtest predictions").set_defaults(fn=cmd_evaluate)

    f = sub.add_parser("forecast", help="production forecasts for the focus series")
    f.add_argument("--model", help="default: forecast.production_model")
    f.set_defaults(fn=cmd_forecast)

    sub.add_parser("alerts", help="compute early-warning alerts").set_defaults(fn=cmd_alerts)

    e = sub.add_parser("ews-eval", help="evaluate alerts against historical price spikes")
    e.add_argument("--start", help="evaluate from this date")
    e.set_defaults(fn=cmd_ews_eval)

    sub.add_parser("spillover", help="Diebold–Yilmaz spillovers and Granger network").set_defaults(fn=cmd_spillover)
    sub.add_parser("bundle", help="collect publishable files into dist/").set_defaults(fn=cmd_bundle)

    fe = sub.add_parser("fetch", help="download a published bundle into data/")
    fe.add_argument("--url", help="bundle base URL (default publish.data_url / NADI_DATA_URL)")
    fe.add_argument("--repair", action="store_true", help="accept a release missing files that `nadi daily` rebuilds")
    fe.set_defaults(fn=cmd_fetch)

    d = sub.add_parser("daily", help="update → quality → forecast → alerts → spillover → bundle")
    d.add_argument("--end", type=_date)
    d.add_argument("--skip-update", action="store_true")
    d.add_argument("--spillover", choices=["auto", "always", "never"], default="auto")
    d.add_argument("--allow-fail", action="store_true", help="bundle even when a quality check FAILs")
    d.set_defaults(fn=cmd_daily)

    a = sub.add_parser("ask", help="Tanya Data: ask a question in Indonesian or English")
    a.add_argument("question")
    a.add_argument("--rows", type=int, default=20)
    a.set_defaults(fn=cmd_ask)

    ap = sub.add_parser("app", help="launch the Streamlit dashboard")
    ap.add_argument("streamlit_args", nargs=argparse.REMAINDER)
    ap.set_defaults(fn=cmd_app)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("urllib3", "matplotlib", "cmdstanpy", "httpx", "httpx2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    settings = load_settings(args.config)
    settings.ensure_dirs()
    return int(args.fn(args, settings) or 0)


if __name__ == "__main__":
    sys.exit(main())
