"""Spillover antarwilayah: Diebold–Yilmaz connectedness between island groups and a Granger network."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import ui
from nadi.reference import ISLAND_GROUPS, item_name


def render() -> None:
    ui.require_data()
    st.title("Spillover harga antarwilayah")
    st.markdown(
        "Seberapa besar guncangan harga di satu kelompok pulau merambat ke kelompok lain? Dihitung dari perubahan "
        "harga mingguan dengan model VAR dan *generalized forecast-error variance decomposition* "
        "(Diebold–Yilmaz). Angka *ke wilayah lain* = persentase variasi harga wilayah lain yang dijelaskan oleh "
        "guncangan di wilayah ini.")
    d = ui.read_output("spillover_directional.parquet")
    if d is None or d.empty:
        st.info("Belum dihitung. Jalankan `nadi spillover` (atau notebook 07).")
        return
    pairs = ui.read_output("spillover_pairs.parquet")
    rolling = ui.read_output("spillover_rolling.parquet")
    edges = ui.read_output("granger_edges.parquet")

    items = sorted(d["item_id"].unique(), key=ui.item_sort_key)
    item = st.segmented_control("Komoditas", items, default=items[0], format_func=item_name, key="sp_item") or items[0]
    di = d[d["item_id"] == item]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Indeks spillover total", f"{di['total_spillover'].iloc[0]:.1f}%".replace(".", ","), border=True,
              help="Rata-rata bagian variasi harga tiap wilayah yang berasal dari wilayah lain.")
    m2.metric("Lag VAR (minggu)", int(di["var_lags"].iloc[0]), border=True, help="Dipilih dengan BIC.")
    m3.metric("Jumlah minggu", int(di["weeks"].iloc[0]), border=True)
    m4.metric("Dihitung", ui.tanggal(di["computed_at"].iloc[0]), border=True)

    left, right = st.columns(2, gap="large")
    with left:
        pol = ui.POLARITY[ui.mode()]
        dd = di.sort_values("net")
        colors = [pol["pos"] if v >= 0 else pol["neg"] for v in dd["net"]]
        fig = ui.bar_chart(dd, "region", "net", title="Spillover bersih (ke − dari), poin persen", colors=colors,
                           fmt="+.1f", ref_x=0, height=330)
        ui.show(fig, key="sp_net")
        st.markdown(ui.legend_chip("Pemancar (bersih > 0)", pol["pos"]) + " &nbsp; "
                    + ui.legend_chip("Penerima (bersih < 0)", pol["neg"]), unsafe_allow_html=True)
        ui.table_view(di[["region", "to_others", "from_others", "net"]].rename(columns={
            "region": "wilayah", "to_others": "ke_wilayah_lain", "from_others": "dari_wilayah_lain", "net": "bersih"}).round(2),
            f"spillover_arah_{item}")
    with right:
        if pairs is not None and len(pairs):
            p = pairs[pairs["item_id"] == item].pivot_table(index="receiver", columns="source", values="share_pct")
            names = [g for g in ISLAND_GROUPS if g in p.index]
            p = p.reindex(index=names, columns=[g for g in ISLAND_GROUPS if g in p.columns])
            for n in names:
                if n in p.columns:
                    p.loc[n, n] = float("nan")
            ui.show(ui.heatmap(p, title="Bagian variasi penerima (baris) dari sumber (kolom), %", colorbar_title="%",
                               height=330, hover="%{y} ← %{x}"), key="sp_heat")
            st.caption("Diagonal (pengaruh wilayah terhadap dirinya sendiri) dikosongkan agar perambatan antarwilayah terlihat.")
            ui.table_view(p.round(2).reset_index().rename(columns={"receiver": "penerima"}), f"spillover_pasangan_{item}")

    if rolling is not None and len(rolling):
        r = rolling[rolling["item_id"] == item].rename(columns={"week": "minggu", "total_spillover": "indeks"})
        if len(r):
            ui.show(ui.line_chart(r, "minggu", "indeks", key="sp_roll", y_title="%", hover_fmt=".1f", height=320,
                                  title="Indeks spillover total, jendela bergulir 2 tahun"), key="sp_roll_fig")
            st.caption("Indeks yang naik berarti harga antarwilayah makin saling terkait (guncangan cepat menyebar).")
            ui.table_view(r[["minggu", "indeks"]].round(2), f"spillover_bergulir_{item}")

    if edges is not None and len(edges):
        e = edges[edges["item_id"] == item]
        sig = e[e["significant"]]
        st.subheader("Jaringan Granger antarprovinsi")
        n_all, n_sig = f"{len(e):,}".replace(",", "."), f"{len(sig):,}".replace(",", ".")
        st.markdown(
            f"Dari {n_all} pasangan provinsi, **{n_sig}** menunjukkan bahwa perubahan harga di provinsi "
            "sumber membantu memprediksi provinsi tujuan (uji Granger, 5 tahun terakhir, koreksi FDR 5%). "
            "Ini hubungan prediktif, bukan bukti sebab-akibat.")
        if len(sig):
            out_deg = sig.groupby("source").size().rename("tujuan").reset_index().sort_values("tujuan", ascending=False).head(12)
            left, right = st.columns(2, gap="large")
            with left:
                ui.show(ui.bar_chart(out_deg, "source", "tujuan", title="Provinsi sumber dengan tujuan terbanyak",
                                     fmt="d", x_title="jumlah provinsi tujuan"), key="sp_outdeg")
            with right:
                st.dataframe(sig[["source", "target", "lag_weeks", "q_value"]].rename(columns={
                    "source": "Sumber", "target": "Tujuan", "lag_weeks": "Lag (minggu)", "q_value": "q-value"}),
                    hide_index=True, height=420,
                    column_config={"q-value": st.column_config.NumberColumn(format="%.4f")})
            ui.table_view(pd.DataFrame(out_deg), f"granger_sumber_{item}")
