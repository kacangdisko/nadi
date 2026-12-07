"""NADI dashboard.

Run with ``nadi app`` or ``streamlit run app/streamlit_app.py`` from the project root.
On Streamlit Community Cloud, set the main file to ``app/streamlit_app.py`` and add the
secrets ``NADI_DATA_URL`` (and optionally ``GEMINI_API_KEY``); see docs/RUNBOOK.md.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
try:
    import nadi  # noqa: F401
except ImportError:  # running from a checkout without `pip install -e .`
    sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("NADI_HOME", str(ROOT))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="NADI · Nationwide Alerts & Daily Indicators", page_icon=":material/monitoring:", layout="wide")

import ui  # noqa: E402
from views import eksplorasi, kualitas, peringatan, prakiraan, ringkasan, spillover, tanya, tentang  # noqa: E402

ui.load_secrets()
status = ui.sync_data()

pages = {
    "Pantau": [
        st.Page(ringkasan.render, title="Ringkasan", icon=":material/dashboard:", url_path="ringkasan", default=True),
        st.Page(eksplorasi.render, title="Eksplorasi harga", icon=":material/query_stats:", url_path="eksplorasi"),
        st.Page(prakiraan.render, title="Prakiraan", icon=":material/timeline:", url_path="prakiraan"),
        st.Page(peringatan.render, title="Peringatan dini", icon=":material/notifications_active:", url_path="peringatan"),
        st.Page(spillover.render, title="Spillover antarwilayah", icon=":material/hub:", url_path="spillover"),
    ],
    "Data": [
        st.Page(kualitas.render, title="Kualitas data", icon=":material/fact_check:", url_path="kualitas"),
        st.Page(tanya.render, title="Tanya Data", icon=":material/chat:", url_path="tanya"),
    ],
    "Info": [
        st.Page(tentang.render, title="Tentang", icon=":material/info:", url_path="tentang"),
    ],
}

nav = st.navigation(pages)
ui.sidebar(status)
nav.run()
