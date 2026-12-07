"""Tentang: what NADI is, where the data comes from, methods, limits and disclaimer."""

from __future__ import annotations

import streamlit as st

import ui
from nadi import __version__


def render() -> None:
    st.title("Tentang NADI")
    st.markdown(
        """
**NADI (Nationwide Alerts & Daily Indicators)** memantau harga pangan strategis Indonesia, memperkirakan harga 4 minggu ke depan dan memberi
peringatan dini bila harga suatu komoditas di suatu provinsi mulai bergerak tidak wajar. Semua data berasal dari
sumber publik.

> **Disclaimer.** Ini proyek pribadi untuk pembelajaran yang memakai data publik. NADI **bukan produk resmi
> Bank Indonesia** dan tidak mewakili pandangan atau kebijakan Bank Indonesia. Prakiraan dan status peringatan
> bersifat indikatif.

### Sumber data
- **PIHPS Nasional** (Pusat Informasi Harga Pangan Strategis Nasional), https://www.bi.go.id/hargapangan:
  harga harian 21 komoditas di 34 provinsi untuk pasar tradisional, pasar modern, pedagang besar dan produsen,
  sejak 2017. NADI mengambil tabel yang sama dengan yang ditampilkan situs tersebut, dengan jeda antar-
  permintaan agar tidak membebani server.
- Tanggal Idul Fitri dan Idul Adha untuk fitur kalender mengikuti kalender libur nasional; untuk tahun-tahun
  mendatang tanggalnya perkiraan dan perlu dicek ulang (`src/nadi/features/calendar.py`).

### Cara kerja
1. **Ingest**: unduh harga per provinsi, simpan mentah (JSON) dan rapi (Parquet). Pembaruan harian mengambil ulang
   45 hari terakhir untuk menangkap data susulan dan revisi; setiap revisi dicatat.
2. **Kualitas data**: 11 pemeriksaan otomatis (skema, duplikat, batas harga, kebaruan, cakupan, kelengkapan,
   harga macet, lonjakan ekstrem, konsistensi kategori, posisi nasional, revisi). Status FAIL menghentikan publikasi.
3. **Prakiraan**: beberapa model dibandingkan dengan backtest *rolling-origin* (baseline naive, AutoETS/AutoARIMA,
   LightGBM kuantil global, dan model fondasi deret waktu Chronos, TimesFM, Moirai di notebook Colab). Model
   produksi dipilih dari hasil backtest.
4. **Peringatan dini**: momentum harga, prakiraan kenaikan dan disparitas terhadap nasional digabung menjadi
   status Normal / Waspada / Siaga / Awas, lengkap dengan alasannya, dan diuji ulang pada riwayat data.
5. **Spillover**: model VAR dan dekomposisi varians (Diebold–Yilmaz) antar kelompok pulau, serta jaringan
   Granger antarprovinsi.
6. **Tanya Data**: pertanyaan bahasa sehari-hari diubah menjadi SQL oleh model AI (Google Gemini), lalu dijalankan pada salinan data
   yang dikunci.

### Keterbatasan
- Data PIHPS bisa terlambat atau direvisi; angka terbaru dapat berubah.
- Rata-rata provinsi menyembunyikan variasi antarkota dan antarpasar.
- Prakiraan statistik tidak tahu kebijakan baru, bencana atau gangguan pasokan yang belum terlihat di data.
- Status peringatan adalah sinyal untuk ditelaah, bukan kepastian.

### Dokumentasi
`README.md`, `docs/PLAN.md`, `docs/ARCHITECTURE.md`, `docs/DATA.md`, `docs/METHODOLOGY.md` dan `docs/RUNBOOK.md`
di repositori proyek.
"""
    )
    s = ui.settings()
    marker = s.processed_dir / "bundle_manifest.json"
    st.caption(f"NADI v{__version__} · data s.d. {ui.tanggal(ui.data_as_of())}"
               + (" · dari rilis data publik" if marker.exists() else " · data lokal"))
