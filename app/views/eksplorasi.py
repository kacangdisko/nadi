"""Eksplorasi harga: trends, regional comparison, retail vs wholesale and the Lebaran pattern."""

from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st

import ui
from nadi.features.calendar import IDUL_FITRI
from nadi.pipeline import clean_prices
from nadi.reference import REGIONS

RANGES = {"3 bulan": 92, "6 bulan": 183, "1 tahun": 365, "3 tahun": 3 * 365, "Semua": None}


def _region_names() -> list[str]:
    return [REGIONS[r][0] for r in sorted(REGIONS)]


def _filters():
    items = ui.items_available()
    pts = ui.query("SELECT DISTINCT jenis_pasar_id, jenis_pasar FROM harga ORDER BY 1")
    focus = ui.settings()["focus"]["commodities"]
    default_item = next((i for i, it in enumerate(items["item_id"]) if it in focus), 0)
    c1, c2, c3 = st.columns([2.2, 1.8, 3])
    with c1:
        item = st.selectbox("Komoditas", items["item_id"], index=default_item,
                            format_func=lambda i: items.set_index("item_id").at[i, "komoditas"], key="ex_item")
    with c2:
        pt = st.selectbox("Jenis pasar", pts["jenis_pasar_id"], format_func=lambda i: pts.set_index("jenis_pasar_id").at[i, "jenis_pasar"],
                          key="ex_pt")
    with c3:
        rng = st.segmented_control("Rentang", list(RANGES), default="1 tahun", key="ex_range") or "1 tahun"
    names = _region_names()
    default = [n for n in ["Nasional", "DKI Jakarta", "Jawa Timur", "Papua"] if n in names]
    regions = st.multiselect("Wilayah (maks. 8)", names, default=default, max_selections=ui.MAX_SERIES, key="ex_regions")
    return items.set_index("item_id").at[item, "komoditas"], item, int(pt), regions, RANGES[rng]


def _trend(item: str, item_name: str, pt: int, regions: list[str], days) -> None:
    if not regions:
        st.info("Pilih minimal satu wilayah.")
        return
    sql = """SELECT tanggal, provinsi, harga FROM harga
             WHERE item_id = ? AND jenis_pasar_id = ? AND level = 2 AND list_contains(?, provinsi)"""
    params = [item, pt, regions]
    if days:
        sql += " AND tanggal >= (SELECT max(tanggal) FROM harga) - to_days(CAST(? AS INTEGER))"
        params.append(days)
    df = ui.query(sql + " ORDER BY tanggal", *params)
    if df.empty:
        st.info("Tidak ada data untuk pilihan ini.")
        return
    order = [r for r in regions if r in set(df["provinsi"])]
    df["provinsi"] = pd.Categorical(df["provinsi"], categories=order, ordered=True)
    df = df.sort_values(["provinsi", "tanggal"])
    colors = ui.color_map("ex_regions", order)
    fig = ui.line_chart(df, "tanggal", "harga", "provinsi", key="ex_regions", colors=colors,
                        title=f"{item_name}, harga harian (Rp/kg)")
    ui.show(fig, key="ex_trend")
    wide = df.pivot_table(index="tanggal", columns="provinsi", values="harga", observed=True).reset_index()
    ui.table_view(wide, f"harga_{item}_pt{pt}")


def _latest_by_province(item: str, pt: int) -> pd.DataFrame:
    return ui.query(
        """WITH latest AS (
               SELECT region_id, max(tanggal) AS tanggal FROM harga
               WHERE item_id = ? AND jenis_pasar_id = ? AND level = 2 GROUP BY region_id)
           SELECT h.region_id, h.provinsi, h.pulau, h.tanggal, h.harga
           FROM harga h JOIN latest l USING (region_id, tanggal)
           WHERE h.item_id = ? AND h.jenis_pasar_id = ? AND h.level = 2
             AND h.tanggal >= (SELECT max(tanggal) FROM harga) - INTERVAL 14 DAY""", item, pt, item, pt)


def _regional(item: str, item_name: str, pt: int) -> None:
    df = _latest_by_province(item, pt)
    if df.empty:
        st.info("Tidak ada data terbaru untuk pilihan ini.")
        return
    nat = df.loc[df["region_id"] == 0, "harga"]
    prov = df[df["region_id"] != 0].copy()
    prov["hover"] = "tanggal " + prov["tanggal"].map(ui.tanggal)
    left, right = st.columns([3, 2], gap="large")
    with left:
        ui.show(ui.value_map(prov, "harga", title=f"{item_name}: harga terbaru per provinsi", hover_extra="hover"),
                key="ex_map")
    with right:
        fig = ui.dot_chart(prov, "provinsi", "harga", title="Peringkat provinsi (Rp/kg)",
                           ref_x=float(nat.iloc[0]) if len(nat) else None, ref_label="Nasional",
                           height=max(420, 20 * len(prov) + 90))
        ui.show(fig, key="ex_rank")
    if len(nat):
        spread = prov["harga"].max() / prov["harga"].min() - 1
        st.caption(f"Rata-rata nasional {ui.rupiah(nat.iloc[0])}/kg. Provinsi termahal "
                   f"{ui.pct(spread, sign=False)} lebih mahal daripada yang termurah. Nilai per provinsi memakai "
                   "tanggal terbaru masing-masing (maksimal 14 hari ke belakang).")
    ui.table_view(df.sort_values("harga", ascending=False), f"harga_terbaru_{item}_pt{pt}")


def _retail_vs_wholesale(item: str, item_name: str, regions: list[str], days) -> None:
    pts = set(ui.query("SELECT DISTINCT jenis_pasar_id FROM harga")["jenis_pasar_id"])
    if not {1, 3} <= pts:
        st.info("Butuh data Pasar Tradisional (1) dan Pedagang Besar (3). Tambahkan 3 ke `source.price_types`.")
        return
    region = st.selectbox("Wilayah", regions or ["Nasional"], key="ex_rw_region")
    sql = """SELECT tanggal, jenis_pasar_id, jenis_pasar, harga FROM harga
             WHERE item_id = ? AND provinsi = ? AND level = 2 AND jenis_pasar_id IN (1, 3)"""
    params = [item, region]
    if days:
        sql += " AND tanggal >= (SELECT max(tanggal) FROM harga) - to_days(CAST(? AS INTEGER))"
        params.append(days)
    df = ui.query(sql + " ORDER BY tanggal", *params)
    if df["jenis_pasar_id"].nunique() < 2:
        st.info("Salah satu jenis pasar tidak punya data untuk pilihan ini.")
        return
    names = list(df.sort_values("jenis_pasar_id")["jenis_pasar"].drop_duplicates())
    colors = ui.fixed_colors(names)
    ui.show(ui.line_chart(df, "tanggal", "harga", "jenis_pasar", key="ex_rw", colors=colors,
                          title=f"{item_name}, {region}: eceran vs pedagang besar (Rp/kg)"), key="ex_rw_fig")
    wide = df.pivot_table(index="tanggal", columns="jenis_pasar_id", values="harga").dropna()
    if len(wide):
        margin = pd.DataFrame({"tanggal": wide.index.to_numpy(), "margin": (100 * (wide[1] / wide[3] - 1)).to_numpy()})
        ui.show(ui.line_chart(margin, "tanggal", "margin", key="ex_margin", title="Selisih eceran terhadap pedagang besar (%)",
                              y_title="%", hover_fmt=".1f", height=300, ref_y=0, ref_label="0%"), key="ex_margin_fig")
        st.caption(f"Rata-rata selisih pada periode ini: {ui.pct(margin['margin'].mean() / 100, sign=False)}. "
                   "Selisih yang melebar bisa menandakan tekanan di rantai distribusi.")
        ui.table_view(wide.rename(columns={1: "pasar_tradisional", 3: "pedagang_besar"}).reset_index(),
                      f"eceran_grosir_{item}")


def _lebaran(item: str, item_name: str, regions: list[str]) -> None:
    region = st.selectbox("Wilayah", regions or ["Nasional"], key="ex_eid_region")
    df = ui.query("""SELECT tanggal AS date, jenis_pasar_id AS price_type_id, region_id, item_id, level, harga AS price
                     FROM harga WHERE item_id = ? AND provinsi = ? AND jenis_pasar_id = 1 AND level = 2
                     ORDER BY tanggal""", item, region)
    if df.empty:
        st.info("Tidak ada data Pasar Tradisional untuk pilihan ini.")
        return
    df["date"] = pd.to_datetime(df["date"])
    df = clean_prices(ui.settings(), df)  # drop one-day data-entry spikes, common around holidays
    s = df.set_index("date")["price"]
    rows = []
    for eid in IDUL_FITRI:
        eid = pd.Timestamp(eid)
        win = s[(s.index >= eid - pd.Timedelta(60, unit="D")) & (s.index <= eid + pd.Timedelta(30, unit="D"))]
        if len(win) < 40 or win.index.min() > eid - pd.Timedelta(50, unit="D"):
            continue
        base = win.iloc[0]
        rows.append(pd.DataFrame({"hari": (win.index - eid).days, "indeks": 100 * win.values / base,
                                  "tahun": str(eid.year)}))
    if not rows:
        st.info("Riwayat belum cukup untuk melihat pola Lebaran.")
        return
    out = pd.concat(rows).reset_index(drop=True)
    years = sorted(out["tahun"].unique())[-ui.MAX_SERIES:]
    out = out[out["tahun"].isin(years)]
    colors = ui.fixed_colors(years)
    fig = ui.line_chart(out, "hari", "indeks", "tahun", key="ex_eid", colors=colors, y_title="Indeks (H-60 = 100)",
                        title=f"{item_name}, {region}: harga sekitar Idul Fitri", hover_fmt=".1f", ref_y=100,
                        ref_label="H-60", direct_labels=False)
    fig.update_xaxes(title_text="Hari relatif terhadap Idul Fitri (0 = hari raya)")
    fig.add_vline(x=0, line=dict(color=ui.CHROME[ui.mode()]["ink2"], width=1))
    fig.update_layout(hovermode="x unified")
    ui.show(fig, key="ex_eid_fig")
    peak = out.groupby("tahun").apply(lambda g: g.loc[g["indeks"].idxmax()], include_groups=False).reset_index()
    st.caption("Tiap garis satu tahun; harga dibagi harga sekitar 60 hari sebelum Idul Fitri. Lonjakan satu hari "
               "yang langsung kembali (salah input data, sering di sekitar hari libur) tidak digambar. "
               f"Median puncak: indeks {np.median(peak['indeks']):.0f} pada hari {int(np.median(peak['hari'])):+d}.")
    ui.table_view(out.pivot_table(index="hari", columns="tahun", values="indeks").round(1).reset_index(),
                  f"pola_lebaran_{item}")


def render() -> None:
    ui.require_data()
    st.title("Eksplorasi harga")
    item_name, item, pt, regions, days = _filters()
    tabs = st.tabs(["Tren", "Peta & peringkat", "Eceran vs pedagang besar", "Pola Lebaran"])
    with tabs[0]:
        _trend(item, item_name, pt, regions, days)
    with tabs[1]:
        _regional(item, item_name, pt)
    with tabs[2]:
        _retail_vs_wholesale(item, item_name, regions, days)
    with tabs[3]:
        _lebaran(item, item_name, regions)
