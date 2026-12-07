"""Peringatan dini: alert levels per province and commodity, the reasons, and how well the rules work."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from nadi.ews.signals import compute_signals
from nadi.features.panel import to_panel
from nadi.pipeline import clean_prices
from views.prakiraan import MODEL_SHORT

SIGNAL_TEXT = {
    "momentum_z": "Momentum: kenaikan 20 hari kerja dibanding riwayat seri itu sendiri (skor-z robust)",
    "forecast_rise": "Prakiraan: kenaikan median 20 hari kerja ke depan",
    "disparity_z": "Disparitas: selisih harga provinsi terhadap nasional dibanding riwayatnya (skor-z robust)",
    "reference_gap": "Harga acuan: selisih di atas harga acuan (jika diisi di pengaturan)",
}


def _thresholds_table(s) -> pd.DataFrame:
    th = s["ews"]["thresholds"]
    rows = []
    for key, text in SIGNAL_TEXT.items():
        row = {"Sinyal": text}
        for lvl, name in [("waspada", "▲ Waspada"), ("siaga", "◆ Siaga"), ("awas", "✖ Awas")]:
            v = th.get(lvl, {}).get(key)
            row[name] = "–" if v is None else (f"z ≥ {v}" if key.endswith("_z") else f"≥ {100 * v:.0f}%")
        rows.append(row)
    return pd.DataFrame(rows)


@st.cache_data(show_spinner=False, max_entries=64)
def _signal_history(item: str, region_id: int, pt: int, window: int, lookback: int, floor: float, max_ffill: int,
                    sig: str) -> pd.DataFrame:
    prices = ui.query("""SELECT tanggal AS date, jenis_pasar_id AS price_type_id, region_id, item_id, level, harga AS price
                         FROM harga WHERE item_id = ? AND jenis_pasar_id = ? AND level = 2 AND region_id IN (0, ?)""",
                      item, pt, region_id)
    if prices.empty:
        return pd.DataFrame()
    prices["date"] = pd.to_datetime(prices["date"])
    prices = clean_prices(ui.settings(), prices)
    panel = to_panel(prices, pt, [item], max_ffill=max_ffill)
    sig_df = compute_signals(panel, window, lookback, floor)
    return sig_df[sig_df["region_id"] == region_id]


def _detail(alerts: pd.DataFrame, item: str, s) -> None:
    st.subheader("Detail seri")
    opts = alerts.sort_values(["level", "z_momentum"], ascending=[False, False])
    region = st.selectbox("Wilayah", opts["region_id"],
                          format_func=lambda r: f"{opts.set_index('region_id').at[r, 'provinsi']} "
                                                f"({ui.status_label(opts.set_index('region_id').at[r, 'level'])})",
                          key="ews_region")
    row = opts.set_index("region_id").loc[region]
    st.markdown(ui.status_chip(f"{ui.STATUS_NAMES[int(row['level'])]}: {row['provinsi']}, {row['komoditas']}", int(row["level"])),
                unsafe_allow_html=True)
    st.markdown(f"**Alasan:** {row['alasan']}")
    e = s["ews"]
    hist = _signal_history(item, int(region), int(s["focus"]["price_type_id"]), int(e["momentum_window"]),
                           int(e["zscore_lookback"]), float(e.get("z_scale_floor", 0.01)), int(s["forecast"]["max_ffill"]),
                           ui.data_signature())
    if hist.empty:
        return
    hist = hist[hist["ds"] >= hist["ds"].max() - pd.Timedelta(730, unit="D")]
    c = ui.CHROME[ui.mode()]
    left, right = st.columns(2, gap="large")
    with left:
        ui.show(ui.line_chart(hist.rename(columns={"ds": "tanggal", "y": "harga"}), "tanggal", "harga",
                              key="ews_price", title="Harga, 2 tahun terakhir (Rp/kg)", height=340), key="ews_price_fig")
    with right:
        fig = go.Figure(go.Scatter(x=hist["ds"], y=hist["momentum_z"], mode="lines", name="skor-z momentum",
                                   line=dict(color=ui.CATEGORICAL[ui.mode()][0], width=2),
                                   hovertemplate="z = %{y:.2f}<extra></extra>"))
        th = e["thresholds"]
        for lvl, key in [(1, "waspada"), (2, "siaga"), (3, "awas")]:
            v = th.get(key, {}).get("momentum_z")
            if v is not None:
                fig.add_hline(y=v, line=dict(color=ui.STATUS_COLORS[lvl], width=1),
                              annotation=dict(text=f"{ui.status_label(lvl)} (z ≥ {v})", font=dict(color=c["ink2"], size=11)),
                              annotation_position="top left")
        ui.show(ui.style(fig, height=340, title="Skor-z momentum 20 hari kerja", y_title="z", legend=False),
                key="ews_z_fig")
    ui.table_view(hist[["ds", "y", "r20", "momentum_z", "disparity", "disparity_z"]].rename(columns={"ds": "tanggal", "y": "harga"}),
                  f"sinyal_{item}_{region}")


def _evaluation() -> None:
    st.subheader("Seberapa andal peringatan ini?")
    st.markdown(
        "Aturan peringatan diuji ulang pada riwayat data. **Lonjakan** = harga naik ≥ 10% dalam 20 hari kerja "
        "berikutnya. *Presisi* = bagian hari berstatus yang memang diikuti lonjakan; *recall* = bagian hari "
        "sebelum lonjakan yang sudah diberi status; *lead time* = berapa hari kerja peringatan pertama muncul "
        "sebelum lonjakan terjadi.")
    ep = ui.read_report("ews/episode_summary.csv")
    day = ui.read_report("ews/day_level.csv")
    fs = ui.read_report("ews/forecast_signal.csv")
    if ep is None and day is None:
        st.info("Belum dievaluasi. Jalankan `nadi ews-eval` (atau notebook 07).")
        return
    prod = _production_model()
    fs_prod = fs[fs["model"] == prod].sort_values("threshold") if fs is not None and prod else None
    lift = day.loc[day["threshold"] == "≥ Waspada", "lift"] if day is not None else pd.Series(dtype=float)
    if len(lift) and pd.notna(lift.iloc[0]):
        text = f"Lift status ≥ Waspada = {_num(lift.iloc[0])}. "
        if fs_prod is not None and len(fs_prod) and fs_prod["lift"].notna().any():
            best = fs_prod.loc[fs_prod["lift"].idxmax()]
            text_fc = (f"Sinyal prakiraan ({MODEL_SHORT.get(prod, prod)}, kenaikan ≥ {best['threshold']:.0%}) punya lift "
                       f"{_num(best['lift'])} pada backtest.")
        else:
            text_fc = "Untuk melihat ke depan, perhatikan sinyal prakiraan."
        if lift.iloc[0] < 1:
            st.info(text + "Status berbasis momentum menandai kenaikan yang **sedang** terjadi. Karena harga pangan "
                    "cenderung turun kembali setelah melonjak, hari berstatus justru lebih jarang diikuti lonjakan baru "
                    "daripada rata-rata hari lain. Gunakan status momentum untuk memantau kondisi saat ini. " + text_fc,
                    icon=":material/lightbulb:")
        else:
            st.success(text + "Hari berstatus lebih sering diikuti lonjakan daripada rata-rata hari lain. " + text_fc,
                       icon=":material/lightbulb:")
    rate_cols = {"precision": st.column_config.NumberColumn("Presisi", format="percent"),
                 "recall": st.column_config.NumberColumn("Recall", format="percent"),
                 "false_alarm_rate": st.column_config.NumberColumn("Alarm palsu", format="percent"),
                 "base_rate": st.column_config.NumberColumn("Base rate", format="percent",
                                                            help="Bagian semua kasus yang diikuti lonjakan."),
                 "lift": st.column_config.NumberColumn("Lift", format="%.2f",
                                                       help="Presisi ÷ base rate. > 1 berarti informatif.")}
    left, right = st.columns(2, gap="large")
    with left:
        st.markdown("**Status harian (momentum dan disparitas)**")
        if day is not None and len(day):
            st.caption(f"Diputar ulang hari demi hari pada riwayat, hanya dengan data masa lalu. Base rate: "
                       f"{ui.pct(day['base_rate'].iloc[0], sign=False)} hari diikuti lonjakan.")
            st.dataframe(day, hide_index=True, column_order=["threshold", "alert_days", "precision", "recall", "lift"],
                         column_config={"threshold": "Ambang",
                                        "alert_days": st.column_config.NumberColumn("Hari berstatus", format="localized"),
                                        **rate_cols})
    with right:
        st.markdown("**Sinyal prakiraan**")
        if fs is None or not len(fs):
            st.caption("Belum ada. Jalankan `nadi backtest` lalu `nadi ews-eval`.")
        else:
            st.caption("Prakiraan median naik ≥ ambang dalam 20 hari kerja, diuji pada tanggal potong backtest. "
                       f"Base rate: {ui.pct(fs['base_rate'].iloc[0], sign=False)} kasus diikuti lonjakan."
                       + (f" Model produksi: {MODEL_SHORT.get(prod, prod)}." if prod else ""))
            fs_cols = {"model": "Model", "threshold": st.column_config.NumberColumn("Ambang", format="percent"),
                       "alerts": st.column_config.NumberColumn("Peringatan", format="localized"),
                       "spikes": st.column_config.NumberColumn("Lonjakan", format="localized"),
                       "cases": st.column_config.NumberColumn("Kasus", format="localized"), **rate_cols}
            shown = fs_prod if fs_prod is not None and len(fs_prod) else fs
            st.dataframe(shown.assign(model=shown["model"].map(lambda m: MODEL_SHORT.get(m, m))), hide_index=True,
                         column_order=["model", "threshold", "alerts", "precision", "recall", "lift"],
                         column_config=fs_cols)
    if ep is not None and len(ep):
        st.markdown("**Per episode lonjakan (status harian)**")
        st.dataframe(ep, hide_index=True, column_config={
            "episodes": st.column_config.NumberColumn("Episode lonjakan", format="localized"),
            "caught": st.column_config.NumberColumn("Didahului status", format="localized"),
            "hit_rate": st.column_config.NumberColumn("Tertangkap", format="percent"),
            "median_lead_days": st.column_config.NumberColumn("Median lead (hari kerja)", format="%.0f"),
            "share_lead_ge_5": st.column_config.NumberColumn("Lead ≥ 5 hari", format="percent")})
    if fs is not None and len(fs):
        with st.expander("Sinyal prakiraan, semua model dan kolom", icon=":material/table:"):
            st.dataframe(fs.assign(model=fs["model"].map(lambda m: MODEL_SHORT.get(m, m))), hide_index=True,
                         column_config=fs_cols)
    if day is not None and len(day):
        with st.expander("Status harian, semua kolom", icon=":material/table:"):
            st.dataframe(day, hide_index=True, column_config={"threshold": "Ambang", **rate_cols})


def _production_model() -> str | None:
    if "prakiraan" not in ui.relations():
        return None
    m = ui.query("SELECT DISTINCT model FROM prakiraan")
    return str(m["model"].iloc[0]) if len(m) else None


def _num(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


def render() -> None:
    ui.require_data()
    s = ui.settings()
    st.title("Peringatan dini")
    if "peringatan" not in ui.relations():
        st.info("Belum ada peringatan. Jalankan `nadi forecast` lalu `nadi alerts`.")
        return
    alerts = ui.query("SELECT * FROM peringatan")
    items = alerts[["item_id", "komoditas"]].drop_duplicates().sort_values("item_id", key=lambda x: x.map(ui.item_sort_key))
    item = st.segmented_control("Komoditas", list(items["item_id"]), default=items["item_id"].iloc[0], key="ews_item",
                                format_func=dict(zip(items["item_id"], items["komoditas"], strict=False)).get) or items["item_id"].iloc[0]
    a = alerts[alerts["item_id"] == item].copy()
    st.caption(f"Status per {ui.tanggal(a['tanggal'].max())}, pasar tradisional.")
    counts = a["level"].value_counts()
    for lvl, col in zip([3, 2, 1, 0], st.columns(4), strict=False):
        col.metric(ui.STATUS_NAMES[lvl], int(counts.get(lvl, 0)), icon=ui.STATUS_ICONS[lvl], border=True)

    left, right = st.columns([3, 2], gap="large")
    with left:
        a["hover"] = ("<b>" + a["provinsi"] + "</b><br>" + a["harga"].map(ui.rupiah) + "/kg, 20 hari: "
                      + a["perubahan_20_hari"].map(lambda v: ui.pct(v)) + "<br>" + a["alasan"].str.slice(0, 160))
        ui.show(ui.status_map(a, hover="hover", title=f"{a['komoditas'].iloc[0]}: status per provinsi"), key="ews_map")
        nat = a[a["region_id"] == 0]
        if len(nat):
            st.markdown("Nasional: " + ui.status_chip(ui.STATUS_NAMES[int(nat["level"].iloc[0])], int(nat["level"].iloc[0]))
                        + f" &nbsp; {nat['alasan'].iloc[0]}", unsafe_allow_html=True)
    with right:
        view = a.sort_values(["level", "z_momentum"], ascending=[False, False])
        st.dataframe(pd.DataFrame({
            "Status": view["level"].map(ui.status_label), "Wilayah": view["provinsi"], "Harga": view["harga"],
            "20 hari (%)": 100 * view["perubahan_20_hari"], "z momentum": view["z_momentum"],
            "Prakiraan 20 hari (%)": 100 * view["prakiraan_perubahan_20_hari"], "Alasan": view["alasan"],
        }), hide_index=True, height=500, column_config={
            "Harga": st.column_config.NumberColumn(format="localized"),
            "20 hari (%)": st.column_config.NumberColumn(format="%+.1f"),
            "z momentum": st.column_config.NumberColumn(format="%.2f"),
            "Prakiraan 20 hari (%)": st.column_config.NumberColumn(format="%+.1f"),
        })
    with st.expander("Cara status ditentukan", icon=":material/rule:"):
        st.markdown("Setiap seri mendapat level tertinggi yang dicapai salah satu sinyal berikut "
                    "(ambang di `configs/settings.yaml`, bagian `ews.thresholds`):")
        st.dataframe(_thresholds_table(s), hide_index=True)
        st.caption("Skor-z robust memakai median dan MAD dari 750 hari kerja sebelumnya, sehingga tiap seri dinilai "
                   "terhadap perilakunya sendiri. Status bersifat indikatif, bukan prediksi pasti.")
    st.divider()
    _detail(a, item, s)
    st.divider()
    _evaluation()
