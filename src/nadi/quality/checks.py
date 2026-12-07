"""Automated data-quality checks.

Each check returns a :class:`CheckResult` with status PASS, WARN or FAIL, a short message,
optional metrics and an optional table of offending rows. ``run_quality`` runs all of them
and writes ``reports/quality/latest.json`` and ``latest.md``. The daily job refuses to
publish data when any check FAILs.

| # | Check          | FAIL when                                    | WARN when                                  |
|---|----------------|----------------------------------------------|--------------------------------------------|
| 1 | schema         | columns/dtypes/nulls violate the contract    |                                            |
| 2 | uniqueness     | duplicate (date, price type, region, item)   |                                            |
| 3 | bounds         | price outside configured IDR/kg bounds       |                                            |
| 4 | freshness      | latest date > 10 business days old           | latest date > `freshness_max_business_days`|
| 5 | coverage       |                                              | an expected region × commodity is missing  |
| 6 | completeness   | median series completeness < 50 %            | any series below `completeness_min`        |
| 7 | staleness      |                                              | identical price for ≥ `stale_run_days`     |
| 8 | spikes         |                                              | spike-and-revert (likely typing error)     |
| 9 | hierarchy      |                                              | category row outside its commodities' range|
| 10| national       |                                              | national value outside the provinces' range|
| 11| revisions      |                                              | a revision moved a price by more than 50 % |
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import pandera.pandas as pa

from ..reference import COMMODITY_IDS, ITEMS, NATIONAL_REGION_ID, REGIONS
from ..storage import PriceStore, jakarta_now, jakarta_today

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
_ORDER = {PASS: 0, WARN: 1, FAIL: 2}


@dataclass
class CheckResult:
    name: str
    status: str
    message: str
    metrics: dict = field(default_factory=dict)
    details: pd.DataFrame | None = None

    def to_dict(self, max_rows: int = 50) -> dict:
        out = {k: v for k, v in asdict(self).items() if k != "details"}
        if self.details is not None and len(self.details):
            d = self.details.head(max_rows).copy()
            for col in d.columns:
                if pd.api.types.is_datetime64_any_dtype(d[col]):
                    d[col] = d[col].dt.strftime("%Y-%m-%d")
            out["details"] = json.loads(d.to_json(orient="records"))
            out["details_total"] = int(len(self.details))
        return out


@dataclass
class QualityReport:
    generated_at: str
    as_of: str
    results: list[CheckResult]

    @property
    def status(self) -> str:
        return max((r.status for r in self.results), key=_ORDER.get, default=PASS)

    def to_dict(self) -> dict:
        return {
            "generated_at": self.generated_at,
            "as_of": self.as_of,
            "status": self.status,
            "checks": [r.to_dict() for r in self.results],
        }

    def to_markdown(self) -> str:
        icon = {PASS: "✅", WARN: "⚠️", FAIL: "❌"}
        lines = [
            "# Data quality report",
            "",
            f"- Generated: {self.generated_at} (Asia/Jakarta)",
            f"- Data as of: {self.as_of}",
            f"- Overall status: **{self.status}**",
            "",
            "| Check | Status | Result |",
            "|---|---|---|",
        ]
        for r in self.results:
            lines.append(f"| {r.name} | {icon[r.status]} {r.status} | {r.message} |")
        for r in self.results:
            if r.details is not None and len(r.details) and r.status != PASS:
                lines += ["", f"## {r.name}: first rows", "", _md_table(r.details.head(15))]
        return "\n".join(lines) + "\n"

    def write(self, reports_dir: Path) -> tuple[Path, Path]:
        out = Path(reports_dir) / "quality"
        out.mkdir(parents=True, exist_ok=True)
        j, m = out / "latest.json", out / "latest.md"
        j.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        m.write_text(self.to_markdown(), encoding="utf-8")
        return j, m


def _fmt_num(x) -> str:
    if pd.isna(x):
        return ""
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:.4g}"


def _md_table(df: pd.DataFrame) -> str:
    d = df.copy()
    for col in d.columns:
        if pd.api.types.is_datetime64_any_dtype(d[col]):
            d[col] = d[col].dt.strftime("%Y-%m-%d")
        elif pd.api.types.is_float_dtype(d[col]):
            d[col] = d[col].map(_fmt_num)
    header = "| " + " | ".join(map(str, d.columns)) + " |"
    sep = "|" + "---|" * len(d.columns)
    rows = ["| " + " | ".join(map(str, r)) + " |" for r in d.itertuples(index=False)]
    return "\n".join([header, sep, *rows])


# ----------------------------------------------------------------------------- checks
PRICE_SCHEMA = pa.DataFrameSchema(
    {
        "date": pa.Column("datetime64[ns]", nullable=False),
        "price_type_id": pa.Column("int8", pa.Check.isin([1, 2, 3, 4]), nullable=False),
        "region_id": pa.Column("int16", pa.Check.isin(list(REGIONS)), nullable=False),
        "item_id": pa.Column("string", pa.Check.isin(list(ITEMS)), nullable=False),
        "level": pa.Column("int8", pa.Check.isin([1, 2]), nullable=False),
        "price": pa.Column("float64", pa.Check.gt(0), nullable=False),
    },
    strict=True,
    coerce=False,
)


def check_schema(df: pd.DataFrame) -> CheckResult:
    try:
        PRICE_SCHEMA.validate(df, lazy=True)
    except pa.errors.SchemaErrors as err:
        cases = err.failure_cases
        return CheckResult("schema", FAIL, f"{len(cases):,} schema violations",
                           {"violations": int(len(cases))},
                           cases[["column", "check", "failure_case"]].astype(str))
    return CheckResult("schema", PASS, f"{len(df):,} rows match the data contract", {"rows": int(len(df))})


def check_uniqueness(df: pd.DataFrame) -> CheckResult:
    key = ["date", "price_type_id", "region_id", "item_id"]
    dup = df[df.duplicated(key, keep=False)]
    if len(dup):
        return CheckResult("uniqueness", FAIL, f"{len(dup):,} rows share a primary key",
                           {"duplicates": int(len(dup))}, dup.sort_values(key))
    return CheckResult("uniqueness", PASS, "primary key is unique", {"duplicates": 0})


def within_bounds(df: pd.DataFrame, bounds: dict) -> pd.Series:
    """True where the price lies inside the plausible range for its item (``quality.price_bounds``)."""
    lo_default, hi_default = (bounds or {}).get("default", [1000, 1_000_000])
    lo = df["item_id"].map(lambda i: bounds.get(i, [lo_default, hi_default])[0]).astype(float)
    hi = df["item_id"].map(lambda i: bounds.get(i, [lo_default, hi_default])[1]).astype(float)
    return (df["price"] >= lo) & (df["price"] <= hi)


def check_bounds(df: pd.DataFrame, bounds: dict, recent_since: pd.Timestamp | None = None,
                 fail_share: float = 0.01) -> CheckResult:
    """Implausible prices. Isolated source typos (old or new) are a WARN: they stay in the store as
    published but are excluded from models. Many bad values in recent data point to a parsing or
    unit change, which is a FAIL."""
    lo_default, hi_default = (bounds or {}).get("default", [1000, 1_000_000])
    bad = df[~within_bounds(df, bounds or {})]
    if bad.empty:
        return CheckResult("bounds", PASS, f"all prices within bounds (default {lo_default:,}–{hi_default:,} IDR/kg)",
                           {"out_of_bounds": 0})
    metrics = {"out_of_bounds": int(len(bad))}
    if recent_since is not None:
        recent = df[df["date"] >= recent_since]
        recent_bad = int((bad["date"] >= recent_since).sum())
        metrics["recent_out_of_bounds"] = recent_bad
        if recent_bad > max(5, fail_share * len(recent)):
            return CheckResult("bounds", FAIL, f"{recent_bad:,} recent prices outside plausible bounds "
                               f"(since {recent_since.date()}): check parsing and units", metrics,
                               bad.sort_values("date", ascending=False))
    return CheckResult("bounds", WARN, f"{len(bad):,} prices outside plausible bounds (excluded from models)",
                       metrics, bad.sort_values("date", ascending=False))


def business_days_between(a: pd.Timestamp, b: pd.Timestamp) -> int:
    """Business days strictly after ``a`` up to and including ``b``."""
    if b <= a:
        return 0
    return int(np.busday_count((a + pd.Timedelta(1, unit="D")).date(), (b + pd.Timedelta(1, unit="D")).date()))


def check_freshness(df: pd.DataFrame, today: pd.Timestamp, max_bd: int) -> CheckResult:
    rows = []
    for pt, g in df.groupby("price_type_id"):
        latest = g["date"].max()
        rows.append({"price_type_id": int(pt), "latest_date": latest,
                     "business_days_old": business_days_between(latest, today)})
    detail = pd.DataFrame(rows)
    if detail.empty:
        return CheckResult("freshness", FAIL, "no data", {})
    worst = int(detail["business_days_old"].max())
    status = PASS if worst <= max_bd else (WARN if worst <= 10 else FAIL)
    latest = detail["latest_date"].max().strftime("%Y-%m-%d")
    return CheckResult("freshness", status,
                       f"latest date {latest}; oldest price type is {worst} business day(s) behind (limit {max_bd})",
                       {"max_business_days_old": worst}, detail)


def check_coverage(df: pd.DataFrame, price_types: list[int], items: list[str] | None = None) -> CheckResult:
    items = items or COMMODITY_IDS
    have = set(map(tuple, df.loc[df["level"] == 2, ["price_type_id", "region_id", "item_id"]]
                   .drop_duplicates().astype({"price_type_id": int, "region_id": int}).values.tolist()))
    expected = {(pt, rid, it) for pt in price_types for rid in REGIONS for it in items}
    # Producer prices (type 4) do not exist everywhere, so only types 1–3 are expected to be complete.
    expected = {e for e in expected if e[0] in (1, 2, 3)}
    missing = sorted(expected - have)
    detail = pd.DataFrame(missing, columns=["price_type_id", "region_id", "item_id"])
    pct = 100 * (1 - len(missing) / max(1, len(expected)))
    status = PASS if not missing else WARN
    return CheckResult("coverage", status, f"{pct:.1f}% of expected series present ({len(missing)} missing)",
                       {"expected": len(expected), "missing": len(missing)}, detail)


def check_completeness(df: pd.DataFrame, today: pd.Timestamp, window_days: int, min_ratio: float) -> CheckResult:
    start = today - pd.Timedelta(window_days, unit="D")
    bdays = pd.bdate_range(start, today)
    n = max(1, len(bdays))
    recent = df[(df["date"] >= start) & (df["level"] == 2)]
    if recent.empty:
        return CheckResult("completeness", FAIL, f"no commodity data in the last {window_days} days", {})
    ratio = (recent.groupby(["price_type_id", "region_id", "item_id"])["date"].nunique() / n).rename("completeness")
    ratio = ratio.reset_index()
    median = float(ratio["completeness"].median())
    low = ratio[ratio["completeness"] < min_ratio].sort_values("completeness")
    status = FAIL if median < 0.5 else (WARN if len(low) else PASS)
    return CheckResult("completeness", status,
                       f"median series completeness {median:.1%} over {window_days} days; "
                       f"{len(low)} series below {min_ratio:.0%}",
                       {"median_completeness": round(median, 4), "series_below_min": int(len(low))}, low)


def _run_lengths(values: np.ndarray) -> np.ndarray:
    """Length of the run of identical values ending at each position."""
    out = np.ones(len(values), dtype=int)
    for i in range(1, len(values)):
        out[i] = out[i - 1] + 1 if values[i] == values[i - 1] else 1
    return out


def check_staleness(df: pd.DataFrame, run_days: int) -> CheckResult:
    rows = []
    for key, g in df[df["level"] == 2].groupby(["price_type_id", "region_id", "item_id"]):
        g = g.sort_values("date")
        runs = _run_lengths(g["price"].to_numpy())
        if runs[-1] >= run_days:
            rows.append({"price_type_id": key[0], "region_id": key[1], "item_id": key[2],
                         "unchanged_for": int(runs[-1]), "price": float(g["price"].iloc[-1]),
                         "since": g["date"].iloc[-runs[-1]]})
    detail = pd.DataFrame(rows)
    status = WARN if len(detail) else PASS
    return CheckResult("staleness", status,
                       f"{len(detail)} series unchanged for ≥ {run_days} business days at the latest date",
                       {"stale_series": int(len(detail))}, detail)


def find_spikes(df: pd.DataFrame, k: float) -> pd.DataFrame:
    """Spike-and-revert: a jump of more than k robust sigmas that mostly reverses the next day."""
    out = []
    for key, g in df[df["level"] == 2].groupby(["price_type_id", "region_id", "item_id"]):
        g = g.sort_values("date")
        if len(g) < 30:
            continue
        lp = np.log(g["price"].to_numpy())
        r = np.diff(lp)
        mad = np.median(np.abs(r - np.median(r)))
        sigma = max(1.4826 * mad, 0.005)
        r_t, r_next = r[:-1], r[1:]
        hit = (np.abs(r_t) > k * sigma) & (np.sign(r_t) != np.sign(r_next)) & (np.abs(r_next) > 0.8 * np.abs(r_t))
        for i in np.flatnonzero(hit):
            out.append({"price_type_id": key[0], "region_id": key[1], "item_id": key[2],
                        "date": g["date"].iloc[i + 1], "price_before": float(g["price"].iloc[i]),
                        "price": float(g["price"].iloc[i + 1]), "price_after": float(g["price"].iloc[i + 2]),
                        "jump_sigma": float(abs(r_t[i]) / sigma)})
    return pd.DataFrame(out)


def check_spikes(df: pd.DataFrame, k: float, today: pd.Timestamp, recent_days: int = 90) -> CheckResult:
    spikes = find_spikes(df, k)
    if spikes.empty:
        return CheckResult("spikes", PASS, "no spike-and-revert patterns found", {"total": 0, "recent": 0})
    recent = spikes[spikes["date"] >= today - pd.Timedelta(recent_days, unit="D")]
    status = WARN if len(recent) else PASS
    return CheckResult("spikes", status,
                       f"{len(spikes):,} likely data-entry spikes since {df['date'].min():%Y-%m-%d}, "
                       f"{len(recent)} in the last {recent_days} days (excluded from models)",
                       {"total": int(len(spikes)), "recent": int(len(recent))},
                       spikes.sort_values("date", ascending=False))


def check_hierarchy(df: pd.DataFrame, tol: float = 0.01) -> CheckResult:
    cats = df[df["level"] == 1]
    coms = df[df["level"] == 2].copy()
    if cats.empty or coms.empty:
        return CheckResult("hierarchy", PASS, "no category rows to compare", {})
    coms["category_id"] = coms["item_id"].map(lambda i: ITEMS[i][2])
    rng = (coms.groupby(["date", "price_type_id", "region_id", "category_id"])["price"]
           .agg(["min", "max", "count"]).reset_index())
    # Only compare categories whose commodities are all loaded (a focus-only backfill has
    # e.g. one of the six rice qualities, so the category average can sit outside its range).
    n_members = pd.Series([v[2] for v in ITEMS.values() if v[1] == 2]).value_counts()
    rng = rng[rng["count"] >= rng["category_id"].map(n_members).fillna(np.inf)]
    if rng.empty:
        return CheckResult("hierarchy", PASS, "skipped: no category has all its commodities loaded", {})
    m = cats.merge(rng, left_on=["date", "price_type_id", "region_id", "item_id"],
                   right_on=["date", "price_type_id", "region_id", "category_id"], how="inner")
    bad = m[(m["price"] < m["min"] * (1 - tol)) | (m["price"] > m["max"] * (1 + tol))]
    share = len(bad) / max(1, len(m))
    status = WARN if len(bad) else PASS
    return CheckResult("hierarchy", status,
                       f"{len(bad):,} of {len(m):,} category values ({share:.2%}) fall outside their commodities' range",
                       {"violations": int(len(bad)), "compared": int(len(m))},
                       bad[["date", "price_type_id", "region_id", "item_id", "price", "min", "max"]])


def check_national(df: pd.DataFrame, tol: float = 0.01, min_provinces: int = 10) -> CheckResult:
    sub = df[df["level"] == 2]
    nat = sub[sub["region_id"] == NATIONAL_REGION_ID]
    prov = sub[sub["region_id"] != NATIONAL_REGION_ID]
    if nat.empty or prov.empty:
        return CheckResult("national", PASS, "national or provincial series not loaded", {})
    rng = prov.groupby(["date", "price_type_id", "item_id"])["price"].agg(["min", "max", "count"]).reset_index()
    # With only a few provinces loaded the national average can legitimately sit outside their range.
    rng = rng[rng["count"] >= min_provinces]
    if rng.empty:
        return CheckResult("national", PASS, f"skipped: fewer than {min_provinces} provinces loaded", {})
    m = nat.merge(rng, on=["date", "price_type_id", "item_id"], how="inner")
    bad = m[(m["price"] < m["min"] * (1 - tol)) | (m["price"] > m["max"] * (1 + tol))]
    status = WARN if len(bad) else PASS
    return CheckResult("national", status,
                       f"{len(bad):,} of {len(m):,} national values fall outside the provincial range",
                       {"violations": int(len(bad)), "compared": int(len(m))},
                       bad[["date", "price_type_id", "item_id", "price", "min", "max"]])


def check_revisions(revisions: pd.DataFrame, today: pd.Timestamp, recent_days: int = 30,
                    big: float = 0.5) -> CheckResult:
    if revisions is None or revisions.empty:
        return CheckResult("revisions", PASS, "no revisions logged yet", {"total": 0, "recent": 0})
    rev = revisions.copy()
    rev["detected_at"] = pd.to_datetime(rev["detected_at"])
    rev["change"] = rev["new_price"] / rev["old_price"] - 1
    recent = rev[rev["detected_at"] >= today - pd.Timedelta(recent_days, unit="D")]
    large = recent[recent["change"].abs() > big]
    status = WARN if len(large) else PASS
    return CheckResult("revisions", status,
                       f"{len(rev):,} revisions logged, {len(recent):,} in the last {recent_days} days, "
                       f"{len(large)} larger than {big:.0%}",
                       {"total": int(len(rev)), "recent": int(len(recent)), "large_recent": int(len(large))},
                       recent.sort_values("detected_at", ascending=False))


# ----------------------------------------------------------------------------- runner
def run_quality(settings, today: pd.Timestamp | None = None, store: PriceStore | None = None,
                df: pd.DataFrame | None = None) -> QualityReport:
    """Run every check on the stored data (or on ``df`` if given)."""
    q = settings["quality"]
    today = pd.Timestamp(today).normalize() if today is not None else jakarta_today()
    store = store or PriceStore(settings.processed_dir)
    df = store.read() if df is None else df
    revisions = store.read_revisions()
    price_types = sorted(int(x) for x in df["price_type_id"].unique()) if len(df) else []
    recent = df[df["date"] >= today - pd.Timedelta(400, unit="D")]
    results = [
        check_schema(df),
        check_uniqueness(df),
        check_bounds(df, q.get("price_bounds", {}),
                     recent_since=today - pd.Timedelta(int(settings["source"].get("update_lookback_days", 45)), unit="D")),
        check_freshness(df, today, int(q["freshness_max_business_days"])),
        check_coverage(df, price_types, _expected_items(df)),
        check_completeness(df, today, int(q["completeness_window_days"]), float(q["completeness_min"])),
        check_staleness(recent, int(q["stale_run_days"])),
        check_spikes(recent, float(q["spike_k"]), today),
        check_hierarchy(recent),
        check_national(recent),
        check_revisions(revisions, today),
    ]
    as_of = df["date"].max().strftime("%Y-%m-%d") if len(df) else "n/a"
    return QualityReport(generated_at=jakarta_now().strftime("%Y-%m-%d %H:%M"), as_of=as_of, results=results)


def _expected_items(df: pd.DataFrame) -> list[str]:
    """Commodities expected everywhere: those that appear in the data at all (so a focus-only
    backfill is not reported as missing 17 commodities)."""
    present = sorted(set(df.loc[df["level"] == 2, "item_id"].astype(str)))
    return present or COMMODITY_IDS
