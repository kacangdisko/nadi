"""Kualitas data: the latest quality report, completeness per province and the revision log."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui

CHECK_TEXT = {
    "schema": "Skema dan tipe kolom", "uniqueness": "Tidak ada baris ganda", "bounds": "Harga dalam batas wajar",
    "freshness": "Kebaruan data", "coverage": "Cakupan wilayah × komoditas", "completeness": "Kelengkapan 90 hari",
    "staleness": "Harga tidak macet", "spikes": "Lonjakan ekstrem harian", "hierarchy": "Konsistensi kategori",
    "national": "Nasional di antara provinsi", "revisions": "Revisi data",
}


def _report() -> None:
    rep = ui.read_report("quality/latest.json")
    if rep is None:
        st.info("Belum ada laporan kualitas. Jalankan `nadi quality`.")
        return
    lvl = ui.QUALITY_LEVEL.get(rep["status"], 1)
    st.markdown(f"Status keseluruhan: {ui.status_chip(rep['status'], lvl)} &nbsp; data per {ui.tanggal(rep['as_of'])}, "
                f"diperiksa {rep['generated_at']} WIB", unsafe_allow_html=True)
    rows = pd.DataFrame([{
        "Status": f"{ui.STATUS_GLYPHS[ui.QUALITY_LEVEL.get(c['status'], 1)]} {c['status']}",
        "Pemeriksaan": CHECK_TEXT.get(c["name"], c["name"]), "Kode": c["name"], "Hasil": c["message"],
    } for c in rep["checks"]])
    st.dataframe(rows, hide_index=True, height=35 * (len(rows) + 1) + 3,
                 column_config={"Hasil": st.column_config.TextColumn(width="large")})
    st.caption("✖ FAIL menghentikan publikasi data harian; ▲ WARN dicatat untuk ditinjau. "
               "Ambang ada di `configs/settings.yaml`, bagian `quality`.")
    for c in rep["checks"]:
        if c.get("details") and c["status"] != "PASS":
            with st.expander(f"{CHECK_TEXT.get(c['name'], c['name'])}: {c.get('details_total', len(c['details']))} baris",
                             icon=":material/search:"):
                st.dataframe(pd.DataFrame(c["details"]), hide_index=True)


def _completeness(s) -> None:
    pt = int(s["focus"]["price_type_id"])
    window = int(s["quality"].get("completeness_window_days", 90))
    df = ui.query(
        """WITH d AS (SELECT DISTINCT tanggal FROM harga
                      WHERE jenis_pasar_id = ? AND tanggal > (SELECT max(tanggal) FROM harga) - to_days(CAST(? AS INTEGER)))
           SELECT provinsi, region_id, komoditas, item_id,
                  count(DISTINCT h.tanggal)::DOUBLE / (SELECT count(*) FROM d) AS lengkap
           FROM harga h JOIN d USING (tanggal)
           WHERE h.jenis_pasar_id = ? AND h.level = 2 AND list_contains(?, h.item_id)
           GROUP BY ALL""", pt, window, pt, list(s["focus"]["commodities"]))
    if df.empty:
        return
    pivot = df.pivot_table(index=["region_id", "provinsi"], columns="komoditas", values="lengkap").sort_index()
    pivot.index = pivot.index.get_level_values("provinsi")
    pivot = (100 * pivot).round(1)
    st.subheader(f"Kelengkapan {window} hari terakhir (komoditas fokus)")
    st.caption("Persentase hari kerja yang punya data di tiap provinsi. Sel kosong = tidak ada data sama sekali.")
    ui.show(ui.heatmap(pivot, colorbar_title="%", zmin=0, zmax=100, fmt=".1f"), key="q_heat")
    ui.table_view(pivot.reset_index(), "kelengkapan")


def _revisions() -> None:
    if "revisi" not in ui.relations():
        st.caption("Belum ada revisi yang tercatat.")
        return
    rev = ui.query("SELECT * FROM revisi ORDER BY terdeteksi DESC, tanggal DESC")
    st.subheader("Revisi data")
    st.markdown(f"PIHPS kadang memperbarui angka yang sudah terbit. Setiap perubahan tercatat: **{len(rev):,}** "
                "revisi sejauh ini.".replace(",", "."))
    if rev.empty:
        return
    rev["perubahan (%)"] = 100 * (rev["harga_baru"] / rev["harga_lama"] - 1)
    by_month = (rev.assign(bulan=pd.to_datetime(rev["tanggal"]).dt.to_period("M").astype(str))
                .groupby("bulan").size().rename("revisi").reset_index())
    bm = by_month.tail(24)
    fig = go.Figure(go.Bar(x=bm["bulan"], y=bm["revisi"], marker=dict(color=ui.CATEGORICAL[ui.mode()][0], line=dict(width=0)),
                           hovertemplate="%{x}: %{y:,d} revisi<extra></extra>"))
    ui.style(fig, height=300, title="Jumlah revisi per bulan data (24 bulan terakhir)", y_title="revisi",
             hovermode="closest", legend=False)
    fig.update_layout(bargap=0.25)
    ui.show(fig, key="q_rev")
    ui.table_view(by_month, "revisi_per_bulan")
    st.dataframe(rev.head(500), hide_index=True, column_config={
        "harga_lama": st.column_config.NumberColumn(format="localized"),
        "harga_baru": st.column_config.NumberColumn(format="localized"),
        "perubahan (%)": st.column_config.NumberColumn(format="%+.1f"),
    })


def render() -> None:
    ui.require_data()
    s = ui.settings()
    st.title("Kualitas data")
    _report()
    fresh = ui.query("SELECT jenis_pasar, max(tanggal) AS terakhir, count(DISTINCT region_id) AS wilayah, "
                     "count(DISTINCT item_id) AS komoditas, count(*) AS baris FROM harga GROUP BY ALL ORDER BY 1")
    st.subheader("Ringkasan isi data")
    st.dataframe(fresh, hide_index=True, column_config={"baris": st.column_config.NumberColumn(format="localized")})
    st.divider()
    _completeness(s)
    st.divider()
    _revisions()
