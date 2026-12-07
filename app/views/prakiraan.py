"""Prakiraan: 20-business-day forecasts with intervals, plus the backtest leaderboard."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import ui
from nadi.models import MODEL_NAMES

MODEL_LABELS = {
    "naive": "Naive (harga terakhir)", "snaive": "Seasonal naive (5 hari)", "autoets": "AutoETS", "autoarima": "AutoARIMA",
    "lightgbm": "LightGBM kuantil (global)", "chronos2": "Chronos-2", "chronos_bolt": "Chronos-Bolt",
    "timesfm": "TimesFM 3.0", "timesfm25": "TimesFM 2.5", "moirai2": "Moirai 2.0",
}

MODEL_SHORT = {"naive": "Naive", "snaive": "S-naive", "autoets": "AutoETS", "autoarima": "AutoARIMA", "lightgbm": "LightGBM",
               "chronos2": "Chronos-2", "chronos_bolt": "Chronos-Bolt", "timesfm": "TimesFM 3", "timesfm25": "TimesFM 2.5",
               "moirai2": "Moirai 2"}


def _forecast_section(s) -> None:
    if "prakiraan" not in ui.relations():
        st.info("Belum ada prakiraan. Jalankan `nadi forecast` (atau notebook 02).")
        return
    fc = ui.query("SELECT * FROM prakiraan ORDER BY item_id, region_id, tanggal")
    items = fc[["item_id", "komoditas"]].drop_duplicates().sort_values("item_id", key=lambda x: x.map(ui.item_sort_key))
    c1, c2, _ = st.columns([2, 2, 3])
    with c1:
        item = st.selectbox("Komoditas", items["item_id"], format_func=dict(zip(items["item_id"], items["komoditas"], strict=False)).get,
                            key="fc_item")
    regions = fc[fc["item_id"] == item][["region_id", "provinsi"]].drop_duplicates().sort_values("region_id")
    with c2:
        region = st.selectbox("Wilayah", regions["region_id"], format_func=dict(zip(regions["region_id"], regions["provinsi"], strict=False)).get,
                              key="fc_region")
    f = fc[(fc["item_id"] == item) & (fc["region_id"] == region)].sort_values("tanggal")
    if f.empty:
        st.info("Tidak ada prakiraan untuk pilihan ini.")
        return
    pt = int(s["focus"]["price_type_id"])
    hist = ui.query("""SELECT tanggal, harga FROM harga WHERE item_id = ? AND region_id = ? AND jenis_pasar_id = ? AND level = 2
                       AND tanggal >= CAST(? AS DATE) - INTERVAL 270 DAY AND tanggal <= CAST(? AS DATE) ORDER BY tanggal""",
                    item, int(region), pt, f["tanggal_dasar"].iloc[0], f["tanggal_dasar"].iloc[0])
    if hist.empty:
        st.info("Riwayat harga untuk seri ini tidak ditemukan.")
        return
    name, prov, model = f["komoditas"].iloc[0], f["provinsi"].iloc[0], f["model"].iloc[0]
    last = f["harga_terakhir"].iloc[0]
    end = f.iloc[-1]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Harga terakhir", ui.rupiah(last), help=f"Pasar tradisional, {ui.tanggal(f['tanggal_dasar'].iloc[0])}", border=True)
    m2.metric(f"Median {int(end['langkah_hari_kerja'])} hari kerja", ui.rupiah(end["median"]),
              delta=ui.pct(end["median"] / last - 1), delta_color="inverse", border=True,
              help=f"Perkiraan untuk {ui.tanggal(end['tanggal'])}")
    m3.metric("Interval 10–90%", f"{ui.pct(end['batas_bawah'] / last - 1)} / {ui.pct(end['batas_atas'] / last - 1)}",
              border=True, help=f"{ui.rupiah(end['batas_bawah'])} – {ui.rupiah(end['batas_atas'])}: rentang yang memuat "
                                "harga sebenarnya dengan peluang sekitar 80% (lihat cakupan di backtest).")
    m4.metric("Model", MODEL_SHORT.get(model, model), border=True, help=MODEL_LABELS.get(model, model))
    ui.show(ui.forecast_chart(hist, f, title=f"{name}, {prov}: prakiraan {len(f)} hari kerja ke depan"), key="fc_chart")
    ui.table_view(f[["tanggal", "langkah_hari_kerja", "batas_bawah", "median", "batas_atas"]], f"prakiraan_{item}_{region}")


def _backtest_section() -> None:
    st.subheader("Akurasi model (backtest)")
    summary = ui.read_report("backtest/summary.csv")
    if summary is None or summary.empty:
        st.info("Belum ada hasil backtest. Jalankan `nadi backtest` lalu `nadi evaluate` (atau notebook 02–06).")
        return
    # Naive is 1 by definition (the reference line); seasonal naive equals it at the scored horizons
    # (multiples of the 5-day season). Leaving both out keeps the chart within 8 distinct hues.
    present = set(summary["model"])
    order = [m for m in MODEL_NAMES if m in present and m not in ("naive", "snaive")]
    order += sorted(present - set(MODEL_NAMES))
    shown = order[:ui.MAX_SERIES]
    colors = ui.fixed_colors(shown)
    st.markdown(
        "Prakiraan diuji dengan *rolling-origin backtest*: model dilatih hanya dengan data sebelum tiap tanggal "
        "potong, lalu dibandingkan dengan harga yang kemudian terjadi. **MAE relatif < 1** berarti lebih akurat "
        "daripada naive (harga terakhir dianggap tetap).")
    if "rel_MAE" in summary and shown:
        d = summary[summary["model"].isin(shown)].copy()
        d["model"] = pd.Categorical(d["model"], categories=shown, ordered=True)
        d = d.sort_values(["model", "h"])
        d["model_label"] = d["model"].map(lambda m: MODEL_LABELS.get(m, m)).astype(str)
        label_colors = {MODEL_LABELS.get(m, m): col for m, col in colors.items()}
        fig = ui.line_chart(d, "h", "rel_MAE", "model_label", key="bt_models", colors=label_colors,
                            title="MAE relatif terhadap naive per horizon", y_title="MAE relatif (naive = 1)",
                            hover_fmt=".3f", ref_y=1.0, direct_labels=len(shown) <= 4, height=400)
        fig.update_traces(mode="lines+markers", marker=dict(size=8), selector=dict(mode="lines"))
        fig.update_xaxes(title_text="Horizon (hari kerja)", tickmode="array", tickvals=sorted(d["h"].unique()))
        if len(shown) > 4:  # a multi-row legend above the plot would run into the title: one column on the right
            fig.update_layout(legend=dict(orientation="v", yanchor="top", y=1, xanchor="left", x=1.02))
        ui.show(fig, key="bt_chart")
        note = ("Naive tidak digambar karena bernilai 1 menurut definisi (garis acuan); seasonal naive sama dengan "
                "naive pada horizon kelipatan 5 hari kerja.")
        if len(order) > len(shown):
            note += f" Hanya {ui.MAX_SERIES} model pertama yang digambar."
        st.caption(note + " Semua model ada di tabel di bawah.")
    hs = sorted(summary["h"].unique())
    h = st.segmented_control("Horizon (hari kerja)", hs, default=hs[-1], key="bt_h") or hs[-1]
    t = summary[summary["h"] == h].sort_values("MAE")
    cols = [c for c in ["model", "MAE", "rel_MAE", "MAPE", "MASE", "WQL", "rel_WQL", "coverage", "width_pct", "n"] if c in t]
    view = t[cols].assign(model=t["model"].map(lambda m: MODEL_LABELS.get(m, m)), MAE=t["MAE"].round(0))
    if "coverage" in view:
        view["coverage"] = 100 * view["coverage"]
    st.dataframe(view, hide_index=True, column_config={
        "model": "Model", "MAE": st.column_config.NumberColumn("MAE (Rp)", format="localized"),
        "rel_MAE": st.column_config.NumberColumn("MAE relatif", format="%.3f"),
        "MAPE": st.column_config.NumberColumn("MAPE (%)", format="%.2f"),
        "MASE": st.column_config.NumberColumn(format="%.2f"), "WQL": st.column_config.NumberColumn(format="%.4f"),
        "rel_WQL": st.column_config.NumberColumn("WQL relatif", format="%.3f"),
        "coverage": st.column_config.NumberColumn("Cakupan 10–90% (%)", format="%.0f",
                                                  help="Idealnya sekitar 80%."),
        "width_pct": st.column_config.NumberColumn("Lebar interval (% harga)", format="%.1f"),
        "n": st.column_config.NumberColumn("Jumlah prakiraan", format="localized"),
    })
    dm = ui.read_report("backtest/dm_test.csv")
    if dm is not None and len(dm):
        d = dm[dm["h"] == h].sort_values("dm_stat")
        with st.expander("Uji Diebold–Mariano terhadap naive", icon=":material/functions:"):
            st.caption("Statistik negatif = galat lebih kecil daripada naive. *p* < 0,05 dan statistik negatif = "
                       "lebih baik secara signifikan. Uji memakai rata-rata galat per tanggal potong (koreksi HLN).")
            st.dataframe(d.assign(model=d["model"].map(lambda m: MODEL_LABELS.get(m, m))), hide_index=True,
                         column_config={"dm_stat": st.column_config.NumberColumn("Statistik DM", format="%.2f"),
                                        "p_value": st.column_config.NumberColumn("p-value", format="%.3f"),
                                        "better_than_baseline": st.column_config.CheckboxColumn("Lebih baik")})
    by_item = ui.read_report("backtest/summary_by_item.csv")
    if by_item is not None and len(by_item):
        with st.expander("Per komoditas", icon=":material/category:"):
            b = by_item[by_item["h"] == h].pivot_table(index="item", columns="model", values="MAPE").round(2)
            st.caption(f"MAPE (%) per komoditas, horizon {h} hari kerja.")
            st.dataframe(b[[m for m in order if m in b.columns]])


def render() -> None:
    ui.require_data()
    st.title("Prakiraan harga")
    _forecast_section(ui.settings())
    st.divider()
    _backtest_section()
