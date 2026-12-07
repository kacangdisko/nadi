"""Ready-made questions that work without an API key.

Each template has a label, the parameters it needs (komoditas / provinsi) and a function
that builds the SQL. Parameters are escaped, and the SQL still passes through the guard.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


def _q(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


@dataclass(frozen=True)
class Template:
    key: str
    label: str
    params: tuple[str, ...]
    build: Callable[..., str]
    chart: dict
    needs: str = "harga"


TEMPLATES = [
    Template(
        "latest_by_province", "Harga terbaru suatu komoditas di semua provinsi", ("komoditas",),
        lambda komoditas: f"""
WITH latest AS (SELECT provinsi, max(tanggal) AS tanggal FROM harga
                WHERE jenis_pasar_id = 1 AND level = 2 AND komoditas = {_q(komoditas)} GROUP BY provinsi)
SELECT h.provinsi, h.tanggal, round(h.harga) AS harga
FROM harga h JOIN latest l USING (provinsi, tanggal)
WHERE h.jenis_pasar_id = 1 AND h.level = 2 AND h.komoditas = {_q(komoditas)} AND h.provinsi <> 'Nasional'
ORDER BY harga DESC""",
        {"kind": "map", "x": "provinsi", "y": "harga", "color": ""},
    ),
    Template(
        "national_trend", "Tren harga nasional satu tahun terakhir", ("komoditas",),
        lambda komoditas: f"""
SELECT tanggal, round(harga) AS harga FROM harga
WHERE jenis_pasar_id = 1 AND level = 2 AND provinsi = 'Nasional' AND komoditas = {_q(komoditas)}
  AND tanggal >= (SELECT max(tanggal) FROM harga) - INTERVAL 365 DAY
ORDER BY tanggal""",
        {"kind": "line", "x": "tanggal", "y": "harga", "color": ""},
    ),
    Template(
        "top_risers", "10 provinsi dengan kenaikan 20 hari kerja tertinggi", ("komoditas",),
        lambda komoditas: f"""
WITH s AS (
  SELECT provinsi, tanggal, harga,
         lag(harga, 20) OVER (PARTITION BY provinsi ORDER BY tanggal) AS harga_20_hari_lalu
  FROM harga WHERE jenis_pasar_id = 1 AND level = 2 AND komoditas = {_q(komoditas)} AND provinsi <> 'Nasional')
SELECT provinsi, tanggal, round(harga) AS harga, round(harga_20_hari_lalu) AS harga_20_hari_lalu,
       round(100 * (harga / harga_20_hari_lalu - 1), 1) AS perubahan_persen
FROM s WHERE tanggal = (SELECT max(tanggal) FROM s) AND harga_20_hari_lalu IS NOT NULL
ORDER BY perubahan_persen DESC LIMIT 10""",
        {"kind": "bar", "x": "provinsi", "y": "perubahan_persen", "color": ""},
    ),
    Template(
        "active_alerts", "Peringatan dini aktif (Waspada, Siaga, Awas)", (),
        lambda: """
SELECT status, provinsi, komoditas, round(harga) AS harga,
       round(100 * perubahan_20_hari, 1) AS perubahan_20_hari_persen, alasan
FROM peringatan WHERE level > 0 ORDER BY level DESC, z_momentum DESC""",
        {"kind": "table", "x": "", "y": "", "color": ""}, needs="peringatan",
    ),
    Template(
        "retail_vs_wholesale", "Harga eceran vs pedagang besar (1 tahun)", ("komoditas", "provinsi"),
        lambda komoditas, provinsi: f"""
SELECT tanggal, jenis_pasar, round(harga) AS harga FROM harga
WHERE jenis_pasar_id IN (1, 3) AND level = 2 AND komoditas = {_q(komoditas)} AND provinsi = {_q(provinsi)}
  AND tanggal >= (SELECT max(tanggal) FROM harga) - INTERVAL 365 DAY
ORDER BY tanggal, jenis_pasar""",
        {"kind": "line", "x": "tanggal", "y": "harga", "color": "jenis_pasar"},
    ),
    Template(
        "forecast", "Prakiraan 4 minggu ke depan", ("komoditas", "provinsi"),
        lambda komoditas, provinsi: f"""
SELECT tanggal, round(batas_bawah) AS batas_bawah, round(median) AS median, round(batas_atas) AS batas_atas, model
FROM prakiraan WHERE komoditas = {_q(komoditas)} AND provinsi = {_q(provinsi)} ORDER BY tanggal""",
        {"kind": "line", "x": "tanggal", "y": "median", "color": ""}, needs="prakiraan",
    ),
    Template(
        "recent_revisions", "Revisi data terbaru", (),
        lambda: """
SELECT terdeteksi, tanggal, jenis_pasar, provinsi, komoditas, harga_lama, harga_baru,
       round(100 * (harga_baru / harga_lama - 1), 1) AS perubahan_persen
FROM revisi ORDER BY terdeteksi DESC, tanggal DESC LIMIT 100""",
        {"kind": "table", "x": "", "y": "", "color": ""}, needs="revisi",
    ),
]

BY_KEY = {t.key: t for t in TEMPLATES}
