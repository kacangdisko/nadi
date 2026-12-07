"""Shared helpers for the NADI dashboard: data access, colours and chart styling.

Colour rules (validated reference palette, light and dark):

* categorical slots in a fixed order, never cycled; a series keeps its colour when the
  selection changes (``color_map``);
* one-hue blue ramp for magnitude (maps, heatmaps), blue↔red with a gray midpoint for polarity;
* status colours are reserved for alert levels and always come with an icon and a label;
* text uses the text inks, never a series colour; every chart has a table view.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from nadi import __version__, viz
from nadi.config import load_settings
from nadi.db import connect
from nadi.pipeline import BUNDLE_MARKER, fetch
from nadi.reference import REGIONS
from nadi.viz import (  # noqa: F401 - re-exported for the views
    CATEGORICAL,
    CHROME,
    MAX_SERIES,
    PLOT_CONFIG,
    POLARITY,
    STATUS_COLORS,
    STATUS_GLYPHS,
    STATUS_NAMES,
    rgba,
    status_label,
)

log = logging.getLogger("nadi.app")

# ----------------------------------------------------------------------------- palette (shared with notebooks)
STATUS_ICONS = {0: ":material/check_circle:", 1: ":material/visibility:", 2: ":material/warning:",
                3: ":material/report:"}
QUALITY_LEVEL = {"PASS": 0, "WARN": 1, "FAIL": 3}


def mode() -> str:
    """'light' or 'dark', following the viewer's Streamlit theme."""
    try:
        kind = st.context.theme.type
    except Exception:  # noqa: BLE001 - older Streamlit or no context
        kind = None
    return "dark" if kind == "dark" else "light"


def status_chip(label: str, level: int) -> str:
    """Inline HTML chip: coloured glyph + label in the normal text colour."""
    color = STATUS_COLORS[int(level)]
    glyph = STATUS_GLYPHS[int(level)]
    return (f"<span style='display:inline-flex;align-items:center;gap:6px;padding:2px 10px;border-radius:999px;"
            f"border:1px solid {color};font-weight:600'><span style='color:{color}'>{glyph}</span>"
            f"<span>{label}</span></span>")


def legend_chip(label: str, color: str, glyph: str = "■") -> str:
    """Inline HTML legend key for a non-status colour (e.g. the two poles of a diverging encoding)."""
    return (f"<span style='display:inline-flex;align-items:center;gap:6px'><span style='color:{color}'>{glyph}</span>"
            f"<span>{label}</span></span>")


# ----------------------------------------------------------------------------- formatting
def rupiah(x) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "–"
    return "Rp" + f"{float(x):,.0f}".replace(",", ".")


def pct(x, digits: int = 1, sign: bool = True) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "–"
    s = f"{100 * float(x):+.{digits}f}" if sign else f"{100 * float(x):.{digits}f}"
    return s.replace(".", ",") + "%"


def tanggal(x) -> str:
    if x is None or pd.isna(x):
        return "–"
    bulan = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
    t = pd.Timestamp(x)
    return f"{t.day} {bulan[t.month - 1]} {t.year}"


def item_sort_key(item_id: str) -> tuple:
    kind, _, num = str(item_id).partition("_")
    return (kind != "com", int(num) if num.isdigit() else 0)


# ----------------------------------------------------------------------------- settings & secrets
@st.cache_resource(show_spinner=False)
def settings():
    s = load_settings()
    s.ensure_dirs()
    return s


SECRET_KEYS = ("GEMINI_API_KEY", "NADI_DATA_URL", "NADI_LLM_MODEL")


def load_secrets() -> None:
    """Copy Streamlit secrets (Streamlit Cloud) into environment variables, if any."""
    for key in SECRET_KEYS:
        if os.environ.get(key):
            continue
        try:
            value = st.secrets.get(key)
        except Exception:  # noqa: BLE001 - no secrets.toml is fine
            return
        if value:
            os.environ[key] = str(value)


# ----------------------------------------------------------------------------- data sync
REFRESH_SECONDS = 6 * 3600
_FETCH_LOCK = threading.Lock()


def has_local_prices() -> bool:
    return any((settings().processed_dir / "prices").glob("pt=*/*.parquet"))


def _marker() -> Path:
    return settings().processed_dir / BUNDLE_MARKER


def _fresh_bundle() -> bool:
    m = _marker()
    return has_local_prices() and m.exists() and time.time() - m.stat().st_mtime < REFRESH_SECONDS


def sync_data() -> dict:
    """Make sure there is data to show.

    * Data built on this machine (no bundle marker) is used as is and never overwritten.
    * Otherwise, when a data URL is set (``publish.data_url`` or ``NADI_DATA_URL``),
      the published bundle is downloaded, and downloaded again after six hours.
    """
    s = settings()
    url = s.data_url
    if has_local_prices() and not _marker().exists():
        return {"source": "local"}
    if not url:
        return {"source": "local" if has_local_prices() else "none"}
    if _fresh_bundle():
        return {"source": "bundle", "manifest": json.loads(_marker().read_text(encoding="utf-8"))}
    with _FETCH_LOCK:
        if _fresh_bundle():  # another session fetched while this one waited
            return {"source": "bundle", "manifest": json.loads(_marker().read_text(encoding="utf-8"))}
        try:
            with st.spinner("Mengunduh data terbaru dari rilis publik …"):
                manifest = fetch(s, url)
            st.cache_data.clear()
            return {"source": "bundle", "manifest": manifest}
        except Exception as err:  # noqa: BLE001 - show the problem, keep any older copy
            log.warning("Fetching the data bundle failed: %s", err)
            return {"source": "bundle" if has_local_prices() else "none", "error": str(err)}


_SIG = {"t": 0.0, "v": ""}


def data_signature() -> str:
    """Hash of file names, sizes and mtimes; changes whenever the data on disk changes."""
    now = time.monotonic()
    if now - _SIG["t"] < 3 and _SIG["v"]:
        return _SIG["v"]
    s = settings()
    parts = []
    for folder, pattern in [(s.processed_dir, "**/*.parquet"), (s.outputs_dir, "*.parquet"), (s.reports_dir, "**/*")]:
        for p in sorted(folder.glob(pattern)):
            if p.is_file():
                stat = p.stat()
                parts.append(f"{p}|{stat.st_size}|{stat.st_mtime_ns}")
    _SIG.update(t=now, v=hashlib.sha1("\n".join(parts).encode()).hexdigest())
    return _SIG["v"]


# ----------------------------------------------------------------------------- queries
@st.cache_resource(show_spinner=False, max_entries=4)
def _connection(sig: str, safe: bool):
    return connect(settings(), safe=safe)


def cursor(safe: bool = False):
    """A cursor on the shared in-memory database (``safe=True``: locked down, for Tanya Data)."""
    return _connection(data_signature(), safe).cursor()


@st.cache_data(show_spinner=False, max_entries=512)
def _query(sql: str, params: tuple, sig: str) -> pd.DataFrame:
    return _connection(sig, False).cursor().execute(sql, list(params)).df()


def query(sql: str, *params) -> pd.DataFrame:
    return _query(sql, tuple(params), data_signature())


def relations() -> set[str]:
    return set(query("SELECT table_name FROM information_schema.tables")["table_name"])


@st.cache_data(show_spinner=False, max_entries=64)
def _read_file(path: str, mtime_ns: int, kind: str):
    if kind == "parquet":
        return pd.read_parquet(path)
    if kind == "csv":
        return pd.read_csv(path)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read(path: Path, kind: str):
    if not path.exists():
        return None
    return _read_file(str(path), path.stat().st_mtime_ns, kind)


def read_output(name: str) -> pd.DataFrame | None:
    return _read(settings().outputs_dir / name, "parquet")


def read_report(rel: str):
    kind = {".csv": "csv", ".json": "json", ".parquet": "parquet"}[Path(rel).suffix]
    return _read(settings().reports_dir / rel, kind)


def items_available(price_type_id: int | None = None) -> pd.DataFrame:
    sql = "SELECT DISTINCT item_id, komoditas, kategori FROM harga WHERE level = 2"
    df = query(sql + " AND jenis_pasar_id = ?", price_type_id) if price_type_id else query(sql)
    return df.sort_values("item_id", key=lambda s: s.map(item_sort_key)).reset_index(drop=True)


def data_as_of():
    if "harga" not in relations():
        return None
    return query("SELECT max(tanggal) AS t FROM harga")["t"].iloc[0]


def require_data() -> None:
    """Stop the page with set-up instructions when no price data is loaded."""
    if "harga" in relations():
        return
    st.title("NADI")
    st.warning("Belum ada data harga. / No price data loaded yet.", icon=":material/database:")
    st.markdown(
        """
Pilih salah satu cara untuk mengisi data:

1. **Unduh data yang sudah dipublikasikan**: isi `publish.data_url` di `configs/settings.yaml`, atau set
   variabel lingkungan / secret `NADI_DATA_URL`
   (contoh: `https://github.com/<akun>/<repo>/releases/download/data-latest`), lalu muat ulang halaman ini.
2. **Ambil langsung dari PIHPS** (butuh waktu, lihat `docs/RUNBOOK.md`):
```bash
nadi backfill --items focus
nadi quality && nadi forecast && nadi alerts && nadi spillover
```
"""
    )
    st.stop()


# ----------------------------------------------------------------------------- colours per entity
def color_map(key: str, entities: list) -> dict:
    """Stable colour per entity: a series keeps its slot when others are added or removed."""
    registry = st.session_state.setdefault("_color_slots", {}).setdefault(key, {})
    for e in list(registry):
        if e not in entities:
            del registry[e]
    free = [i for i in range(MAX_SERIES) if i not in registry.values()]
    for e in entities:
        if e not in registry and free:
            registry[e] = free.pop(0)
    pal = CATEGORICAL[mode()]
    return {e: pal[registry[e]] for e in entities if e in registry}


def fixed_colors(order: list) -> dict:
    """Colours by position in a canonical order (for fixed sets such as models or years)."""
    return viz.fixed_colors(order, mode())


def seq_scale() -> list:
    return viz.seq_scale(mode())


# ----------------------------------------------------------------------------- charts (nadi.viz in the viewer's mode)
def style(fig: go.Figure, **kw) -> go.Figure:
    return viz.style(fig, mode=mode(), **kw)


def show(fig: go.Figure, key: str) -> None:
    st.plotly_chart(fig, theme=None, key=key, config=PLOT_CONFIG)


def table_view(df: pd.DataFrame, name: str, *, label: str = "Lihat sebagai tabel", column_config: dict | None = None,
               expanded: bool = False) -> None:
    """Expandable table with a CSV download: the accessible twin of every chart."""
    with st.expander(label, expanded=expanded, icon=":material/table:"):
        st.dataframe(df, hide_index=True, column_config=column_config)
        st.download_button("Unduh CSV", df.to_csv(index=False).encode("utf-8"), file_name=f"{name}.csv",
                           mime="text/csv", icon=":material/download:", key=f"dl_{name}")


def line_chart(df: pd.DataFrame, x: str, y: str, series: str | None = None, *, key: str, colors: dict | None = None,
               **kw) -> go.Figure:
    """Line chart; without ``colors`` each series keeps a stable colour across reruns (``color_map``)."""
    if series is not None and colors is None:
        colors = color_map(key, list(pd.unique(df[series])))
    return viz.line_chart(df, x, y, series, colors=colors, mode=mode(), **kw)


def bar_chart(df: pd.DataFrame, category: str, value: str, **kw) -> go.Figure:
    return viz.bar_chart(df, category, value, mode=mode(), **kw)


def dot_chart(df: pd.DataFrame, category: str, value: str, **kw) -> go.Figure:
    return viz.dot_chart(df, category, value, mode=mode(), **kw)


def value_map(df: pd.DataFrame, value: str, **kw) -> go.Figure:
    return viz.value_map(df, value, mode=mode(), **kw)


def status_map(df: pd.DataFrame, **kw) -> go.Figure:
    return viz.status_map(df, mode=mode(), **kw)


def heatmap(pivot: pd.DataFrame, **kw) -> go.Figure:
    return viz.heatmap(pivot, mode=mode(), **kw)


def forecast_chart(hist: pd.DataFrame, fc: pd.DataFrame, **kw) -> go.Figure:
    return viz.forecast_chart(hist, fc, mode=mode(), **kw)


def auto_chart(df: pd.DataFrame, chart: dict | None, key: str) -> None:
    """Draw a Tanya Data / template result as suggested by its chart spec, or fall back to the table."""
    chart = chart or {}
    kind = chart.get("kind", "table")
    x, y, color = chart.get("x") or "", chart.get("y") or "", chart.get("color") or ""
    cols = set(df.columns)
    if df.empty:
        st.info("Kueri berhasil tetapi tidak ada baris yang cocok.")
        return
    try:
        if kind == "line" and {x, y} <= cols:
            d = df.copy()
            d[x] = pd.to_datetime(d[x], errors="ignore")
            series = color if color in cols else None
            if series and d[series].nunique() > MAX_SERIES:
                keep = list(d[series].drop_duplicates())[:MAX_SERIES]
                d = d[d[series].isin(keep)]
                st.caption(f"Hanya {MAX_SERIES} seri pertama yang digambar; semua ada di tabel.")
            show(line_chart(d, x, y, series, key=f"{key}_line", y_title=y), key=f"{key}_fig")
        elif kind == "bar" and {x, y} <= cols and pd.api.types.is_numeric_dtype(df[y]):
            d = df.head(40)
            show(bar_chart(d, x, y, x_title=y), key=f"{key}_fig")
        elif kind == "map" and "provinsi" in cols:
            num = y if y in cols and pd.api.types.is_numeric_dtype(df[y]) else next(
                (col for col in df.columns if pd.api.types.is_numeric_dtype(df[col]) and col != "region_id"), None)
            if num is None:
                raise ValueError("no numeric column")
            name_to_id = {v[0]: k for k, v in REGIONS.items()}
            d = df.assign(region_id=df["provinsi"].map(name_to_id)).dropna(subset=["region_id"])
            show(value_map(d, num, colorbar_title=num), key=f"{key}_fig")
    except Exception as err:  # noqa: BLE001 - a chart is optional; the table always shows
        log.info("chart skipped: %s", err)
    st.dataframe(df, hide_index=True)


# ----------------------------------------------------------------------------- sidebar
def sidebar(status: dict) -> None:
    with st.sidebar:
        as_of = data_as_of()
        st.markdown(f"**Data s.d.** {tanggal(as_of)}" if as_of is not None else "**Belum ada data**")
        if status.get("source") == "bundle" and status.get("manifest"):
            st.caption(f"Dari rilis data publik, dibuat {status['manifest'].get('generated_at', '?')} WIB.")
        elif status.get("source") == "local":
            st.caption("Data lokal (dibangun di mesin ini).")
        if status.get("error"):
            st.warning(f"Gagal mengunduh data terbaru: {status['error']}", icon=":material/cloud_off:")
        st.caption(
            "Sumber: PIHPS Nasional (bi.go.id/hargapangan), data publik. Proyek pribadi untuk pembelajaran; "
            f"**bukan produk resmi Bank Indonesia**. v{__version__}")
