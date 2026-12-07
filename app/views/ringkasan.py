"""Ringkasan: national prices of the focus commodities and the current early-warning picture."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import ui
from nadi.reference import item_name


def _price_tiles(focus: list[str], pt: int) -> None:
    df = ui.query(
        """SELECT item_id, tanggal, harga FROM harga
           WHERE jenis_pasar_id = ? AND region_id = 0 AND level = 2 AND list_contains(?, item_id)
             AND tanggal >= (SELECT max(tanggal) FROM harga) - INTERVAL 220 DAY
           ORDER BY item_id, tanggal""", pt, focus)
    if df.empty:
        st.info("Seri nasional belum tersedia (set `source.include_national: true` lalu jalankan backfill).")
        return
    cols = st.columns(len(focus))
    for col, item in zip(cols, focus, strict=False):
        g = df[df["item_id"] == item]
        with col:
            if g.empty:
                st.metric(item_name(item), "–", border=True)
                continue
            last = g["harga"].iloc[-1]
            prev = g["harga"].iloc[-21] if len(g) > 20 else None
            delta = ui.pct(last / prev - 1) if prev else None
            st.metric(item_name(item), ui.rupiah(last), delta=delta, delta_color="inverse", border=True,
                      chart_data=g["harga"].tail(120).round().tolist(), chart_type="line",
                      help=f"Rata-rata nasional, Rp/kg, {ui.tanggal(g['tanggal'].iloc[-1])}. Perubahan dibanding "
                           "20 hari kerja sebelumnya; garis kecil: 120 hari kerja terakhir.")
    st.caption("Persentase: perubahan dibanding 20 hari kerja sebelumnya (merah = naik). Garis: 120 hari kerja terakhir.")


def _alert_tiles(alerts: pd.DataFrame) -> None:
    counts = alerts["level"].value_counts()
    cols = st.columns(4)
    for lvl, col in zip([3, 2, 1, 0], cols, strict=False):
        with col:
            st.metric(ui.STATUS_NAMES[lvl], int(counts.get(lvl, 0)), icon=ui.STATUS_ICONS[lvl], border=True,
                      help=f"Jumlah seri provinsi × komoditas berstatus {ui.STATUS_NAMES[lvl]}.")


def render() -> None:
    ui.require_data()
    s = ui.settings()
    focus = list(s["focus"]["commodities"])
    pt = int(s["focus"]["price_type_id"])

    st.title("NADI")
    st.caption("Nationwide Alerts & Daily Indicators")
    st.markdown("Pemantauan dan peringatan dini harga pangan strategis dari data publik "
                f"**PIHPS Nasional**, data hingga **{ui.tanggal(ui.data_as_of())}**.")

    st.subheader("Harga nasional komoditas fokus")
    _price_tiles(focus, pt)

    if "peringatan" not in ui.relations():
        st.info("Peringatan dini belum dihitung. Jalankan `nadi forecast` lalu `nadi alerts`.")
        return
    alerts = ui.query("SELECT * FROM peringatan")
    st.subheader(f"Status peringatan dini, {ui.tanggal(alerts['tanggal'].max())}")
    st.caption(f"{len(alerts)} seri dipantau ({alerts['komoditas'].nunique()} komoditas × "
               f"{alerts['provinsi'].nunique()} wilayah, pasar tradisional).")
    _alert_tiles(alerts)

    left, right = st.columns([3, 2], gap="large")
    with left:
        prov = alerts[alerts["region_id"] != 0].copy()
        worst = prov.sort_values("level", ascending=False).groupby("region_id", as_index=False).first()
        flagged = (prov[prov["level"] > 0].groupby("region_id")
                   .apply(lambda g: ", ".join(f"{k} ({ui.STATUS_NAMES[int(v)]})" for k, v in zip(g["komoditas"], g["level"], strict=False)),
                          include_groups=False)
                   .rename("detail"))
        worst = worst.merge(flagged, on="region_id", how="left")
        worst["hover"] = "<b>" + worst["provinsi"] + "</b><br>" + worst["detail"].fillna("Semua komoditas fokus normal")
        ui.show(ui.status_map(worst, hover="hover", title="Status tertinggi per provinsi (semua komoditas fokus)"),
                key="ringkasan_map")
        ui.table_view(worst[["provinsi", "status", "detail"]].rename(columns={"detail": "komoditas berstatus"}),
                      "status_provinsi")
    with right:
        st.markdown("**Seri dengan status tertinggi**")
        top = alerts[alerts["level"] > 0].sort_values(["level", "z_momentum"], ascending=[False, False]).head(15)
        if top.empty:
            st.success("Tidak ada seri berstatus Waspada atau lebih tinggi.", icon=ui.STATUS_ICONS[0])
        else:
            view = pd.DataFrame({
                "Status": top["level"].map(ui.status_label),
                "Wilayah": top["provinsi"], "Komoditas": top["komoditas"],
                "Harga": top["harga"], "20 hari": 100 * top["perubahan_20_hari"], "Alasan": top["alasan"],
            })
            st.dataframe(view, hide_index=True, height=min(520, 35 * (len(view) + 1) + 3), column_config={
                "Harga": st.column_config.NumberColumn(format="localized"),
                "20 hari": st.column_config.NumberColumn("Perubahan 20 hari (%)", format="%+.1f"),
                "Alasan": st.column_config.TextColumn(width="large"),
            })
    st.caption("Status: ● Normal · ▲ Waspada · ◆ Siaga · ✖ Awas. Lihat halaman *Peringatan dini* untuk cara "
               "penentuan status dan detail per seri.")
