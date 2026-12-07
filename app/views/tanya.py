"""Tanya Data: questions in plain language → guarded SQL → table and chart.

Three ways in: Tanya AI (Gemini; needs GEMINI_API_KEY), ready-made questions (no API), or write SQL.
All three run on the locked-down copy of the database (no file or network access).
"""

from __future__ import annotations

import os

import pandas as pd
import streamlit as st

import ui
from nadi.assistant import BY_KEY, TEMPLATES, TanyaData, UnsafeSQLError, run_sql
from nadi.assistant.llm import has_api_key

EXAMPLES = [
    "Berapa harga cabai rawit merah terbaru di DKI Jakarta?",
    "10 provinsi dengan bawang merah termahal pada tanggal terakhir",
    "Tren harga nasional beras kualitas medium I selama 2025",
    "Which provinces are at Siaga or Awas right now, and why?",
    "Bandingkan harga eceran dan pedagang besar cabai merah keriting nasional tahun ini",
]


def _bot() -> TanyaData:
    a = ui.settings().get("assistant", {}) or {}
    return TanyaData(ui.cursor(safe=True), model=os.environ.get("NADI_LLM_MODEL") or a.get("model"),
                     max_rows=int(a.get("max_rows", 5000)), max_attempts=int(a.get("max_attempts", 2)),
                     thinking_level=a.get("thinking_level"))


def _show_answer(entry: dict, key: str) -> None:
    if entry.get("explanation"):
        st.markdown(entry["explanation"])
    if entry.get("error"):
        st.error(entry["error"], icon=":material/error:")
    elif not entry.get("answerable", True):
        st.info("Pertanyaan ini tidak bisa dijawab dengan data yang tersedia.")
    data = entry.get("data")
    if isinstance(data, pd.DataFrame) and not entry.get("error") and entry.get("answerable", True):
        ui.auto_chart(data, entry.get("chart"), key=key)
        st.download_button("Unduh CSV", data.to_csv(index=False).encode("utf-8"), file_name="tanya_data.csv",
                           mime="text/csv", icon=":material/download:", key=f"{key}_dl")
    if entry.get("sql"):
        with st.expander("SQL yang dijalankan", icon=":material/code:"):
            st.code(entry["sql"], language="sql")
            if entry.get("attempts", 1) > 1:
                st.caption(f"Butuh {entry['attempts']} percobaan (SQL pertama gagal dan diperbaiki).")


def _ai_tab() -> None:
    st.caption("Pertanyaan Anda dan deskripsi tabel dikirim ke model AI (Google Gemini API) untuk disusun menjadi "
               "SQL. Baris data tidak dikirim; kueri dijalankan di sini pada salinan data yang dikunci (hanya SELECT).")
    if not has_api_key():
        st.info("Belum ada `GEMINI_API_KEY`. Di Streamlit Cloud tambahkan sebagai *secret*; di komputer sendiri "
                "set sebagai variabel lingkungan. Tanpa kunci API, gunakan tab **Pertanyaan siap pakai**.",
                icon=":material/key:")
    history = st.session_state.setdefault("tanya_history", [])
    top = st.columns([6, 1])
    with top[1]:
        if history and st.button("Mulai ulang", icon=":material/restart_alt:", key="tanya_reset"):
            history.clear()
            st.rerun()
    example = st.pills("Contoh pertanyaan", EXAMPLES, key="tanya_example")
    for i, entry in enumerate(history):
        with st.chat_message("user"):
            st.markdown(entry["question"])
        with st.chat_message("assistant"):
            _show_answer(entry, key=f"tanya_{i}")
    question = st.chat_input("Tanyakan sesuatu tentang harga pangan …", key="tanya_input")
    if not question and example and st.session_state.get("_tanya_last_example") != example:
        question = example
    st.session_state["_tanya_last_example"] = example
    if not question:
        return
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.spinner("Menyusun dan menjalankan kueri …"):
            try:
                bot = _bot()
                ans = bot.ask(question, history=[(h["question"], h["sql"]) for h in history if h.get("sql")])
                entry = {"question": question, "sql": ans.sql, "explanation": ans.explanation, "chart": ans.chart,
                         "answerable": ans.answerable, "data": ans.data, "error": ans.error, "attempts": ans.attempts}
            except Exception as err:  # noqa: BLE001 - e.g. google-genai not installed
                entry = {"question": question, "error": f"{type(err).__name__}: {err}"}
        _show_answer(entry, key=f"tanya_{len(history)}")
    history.append(entry)


def _templates_tab() -> None:
    st.caption("Pertanyaan umum dengan SQL yang sudah disiapkan; tidak memakai API.")
    rels = ui.relations()
    usable = [t for t in TEMPLATES if t.needs in rels]
    key = st.selectbox("Pertanyaan", [t.key for t in usable], format_func=lambda k: BY_KEY[k].label, key="tpl_key")
    t = BY_KEY[key]
    params = {}
    cols = st.columns(max(1, len(t.params)))
    if "komoditas" in t.params:
        items = ui.items_available(1)
        focus = ui.settings()["focus"]["commodities"]
        names = list(items["komoditas"])
        default = next((i for i, it in enumerate(items["item_id"]) if it in focus), 0)
        params["komoditas"] = cols[0].selectbox("Komoditas", names, index=default, key="tpl_item")
    if "provinsi" in t.params:
        provs = list(ui.query("SELECT DISTINCT region_id, provinsi FROM harga ORDER BY region_id")["provinsi"])
        params["provinsi"] = cols[-1].selectbox("Wilayah", provs, key="tpl_region")
    sql = t.build(**params).strip()
    try:
        df = run_sql(ui.cursor(safe=True), sql)
        ui.auto_chart(df, t.chart, key=f"tpl_{key}")
        st.download_button("Unduh CSV", df.to_csv(index=False).encode("utf-8"), file_name=f"{key}.csv", mime="text/csv",
                           icon=":material/download:", key=f"tpl_dl_{key}")
    except (UnsafeSQLError, TimeoutError, Exception) as err:  # noqa: BLE001
        st.error(f"{type(err).__name__}: {err}")
    with st.expander("SQL", icon=":material/code:"):
        st.code(sql, language="sql")


def _sql_tab() -> None:
    st.caption("Untuk analis: tulis satu kueri SELECT (DuckDB). Akses file, jaringan dan perubahan data diblokir.")
    with st.expander("Tabel dan kolom", icon=":material/schema:"):
        from nadi.db import describe

        st.code(describe(ui.cursor(safe=True)), language="text")
    default = ("SELECT provinsi, round(avg(harga)) AS rata_rata\nFROM harga\n"
               "WHERE komoditas = 'Cabai Rawit Merah' AND jenis_pasar_id = 1 AND year(tanggal) = 2025\n"
               "GROUP BY provinsi ORDER BY rata_rata DESC")
    sql = st.text_area("SQL", default, height=160, key="sql_text")
    if st.button("Jalankan", type="primary", icon=":material/play_arrow:", key="sql_run"):
        try:
            df = run_sql(ui.cursor(safe=True), sql)
            st.caption(f"{len(df):,} baris".replace(",", "."))
            st.dataframe(df, hide_index=True)
            st.download_button("Unduh CSV", df.to_csv(index=False).encode("utf-8"), file_name="hasil.csv",
                               mime="text/csv", icon=":material/download:", key="sql_dl")
        except (UnsafeSQLError, TimeoutError, Exception) as err:  # noqa: BLE001
            st.error(f"{type(err).__name__}: {err}")


def render() -> None:
    ui.require_data()
    st.title("Tanya Data")
    st.markdown("Tanyakan data harga pangan dalam bahasa Indonesia atau Inggris. Jawaban berupa kueri SQL yang "
                "dijalankan pada data NADI, lengkap dengan tabel, grafik dan SQL-nya agar bisa diperiksa.")
    tab_ai, tab_tpl, tab_sql = st.tabs(["Tanya AI", "Pertanyaan siap pakai", "Tulis SQL"])
    with tab_ai:
        _ai_tab()
    with tab_tpl:
        _templates_tab()
    with tab_sql:
        _sql_tab()
