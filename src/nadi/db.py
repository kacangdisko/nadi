"""DuckDB query layer shared by the dashboard and Tanya Data.

``connect()`` returns an in-memory DuckDB connection with these relations:

| name        | content                                                               |
|-------------|-----------------------------------------------------------------------|
| harga       | every price with readable names (one row per date × market type × region × item) |
| prakiraan   | production forecasts (median and 10–90 % interval)                    |
| peringatan  | latest early-warning alert per focus series                           |
| revisi      | log of published values that later changed                           |
| spillover   | Diebold–Yilmaz directional spillovers per island group                |

With ``safe=True`` the relations are copied into in-memory tables, and then file and network
access is switched off and the configuration locked. A query cannot read any other file,
call out to the internet or change the settings back.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

HARGA_SQL = """
SELECT p.date::DATE AS tanggal, p.price_type_id AS jenis_pasar_id, t.price_type AS jenis_pasar,
       p.region_id, r.region AS provinsi, r.island_group AS pulau,
       p.item_id, i.item AS komoditas, i.category AS kategori, p.level, p.price AS harga
FROM read_parquet('{prices}') p
JOIN read_parquet('{regions}') r USING (region_id)
JOIN read_parquet('{items}') i USING (item_id)
JOIN read_parquet('{price_types}') t USING (price_type_id)
WHERE p.price > 0
"""

PRAKIRAAN_SQL = """
SELECT cutoff::DATE AS tanggal_dasar, ds::DATE AS tanggal, h AS langkah_hari_kerja, region_id, region AS provinsi,
       item_id, item AS komoditas, last_y AS harga_terakhir, q10 AS batas_bawah, q50 AS median, q90 AS batas_atas,
       model
FROM read_parquet('{path}')
"""

PERINGATAN_SQL = """
SELECT ds::DATE AS tanggal, region_id, region AS provinsi, island_group AS pulau, item_id, item AS komoditas,
       price AS harga, level, level_name AS status, r20 AS perubahan_20_hari, momentum_z AS z_momentum,
       forecast_rise AS prakiraan_perubahan_20_hari, disparity AS selisih_log_nasional, disparity_z AS z_disparitas,
       reasons AS alasan
FROM read_parquet('{path}')
"""

REVISI_SQL = """
SELECT v.date::DATE AS tanggal, t.price_type AS jenis_pasar, r.region AS provinsi, i.item AS komoditas,
       v.old_price AS harga_lama, v.new_price AS harga_baru, v.detected_at AS terdeteksi
FROM read_parquet('{path}') v
JOIN read_parquet('{regions}') r USING (region_id)
JOIN read_parquet('{items}') i USING (item_id)
JOIN read_parquet('{price_types}') t USING (price_type_id)
"""

SPILLOVER_SQL = """
SELECT s.item_id, i.item AS komoditas, s.region AS wilayah, s.to_others AS ke_wilayah_lain,
       s.from_others AS dari_wilayah_lain, s.net, s.total_spillover AS indeks_total, s.computed_at::DATE AS dihitung
FROM read_parquet('{path}') s JOIN read_parquet('{items}') i USING (item_id)
"""

COLUMN_DOCS = {
    "harga": {
        "tanggal": "price date (business days only)",
        "jenis_pasar_id": "market type id: 1 Pasar Tradisional (default), 2 Pasar Modern, 3 Pedagang Besar (wholesale), 4 Produsen",
        "jenis_pasar": "market type name",
        "region_id": "0 = national, 1..34 = province",
        "provinsi": "province name, or 'Nasional' for the national average",
        "pulau": "island group: Sumatera, Jawa, Bali-Nusa Tenggara, Kalimantan, Sulawesi, Maluku-Papua, Nasional",
        "item_id": "com_1..com_21 commodity, cat_1..cat_10 category summary",
        "komoditas": "commodity name, e.g. 'Cabai Rawit Merah' (or category name when level = 1)",
        "kategori": "category name, e.g. 'Cabai Rawit'",
        "level": "2 = commodity row, 1 = category summary row",
        "harga": "price in IDR per kg",
    },
    "prakiraan": {
        "tanggal_dasar": "last data date the forecast was made from",
        "tanggal": "forecast target date",
        "langkah_hari_kerja": "steps ahead in business days (1..20)",
        "harga_terakhir": "last observed price (IDR/kg)",
        "batas_bawah": "10% quantile", "median": "median forecast", "batas_atas": "90% quantile",
    },
    "peringatan": {
        "level": "0 Normal, 1 Waspada, 2 Siaga, 3 Awas", "status": "level name",
        "perubahan_20_hari": "log change over the last 20 business days (≈ % change)",
        "z_momentum": "robust z-score of that change vs the series' history",
        "prakiraan_perubahan_20_hari": "forecast change over the next 20 business days (fraction)",
        "selisih_log_nasional": "log(province price / national price)",
        "z_disparitas": "robust z-score of that gap", "alasan": "reasons in Indonesian",
    },
    "revisi": {"harga_lama": "value first published", "harga_baru": "revised value", "terdeteksi": "when the change was detected"},
    "spillover": {"wilayah": "island group", "ke_wilayah_lain": "% of other regions' forecast-error variance it explains",
                  "dari_wilayah_lain": "% of its variance explained by others", "net": "to − from (positive = transmitter)",
                  "indeks_total": "total spillover index (%)"},
}


def _p(path: Path) -> str:
    return str(path).replace("'", "''")


def available_relations(processed_dir: Path, outputs_dir: Path) -> dict[str, str]:
    processed_dir, outputs_dir = Path(processed_dir), Path(outputs_dir)
    prices = processed_dir / "prices" / "pt=*" / "*.parquet"
    dims = {k: _p(processed_dir / f"{k}.parquet") for k in ("regions", "items", "price_types")}
    rels = {}
    if list((processed_dir / "prices").glob("pt=*/*.parquet")) and all((processed_dir / f"{k}.parquet").exists() for k in dims):
        rels["harga"] = HARGA_SQL.format(prices=_p(prices), **dims)
        if (processed_dir / "revisions.parquet").exists():
            rels["revisi"] = REVISI_SQL.format(path=_p(processed_dir / "revisions.parquet"), **dims)
    if (outputs_dir / "forecasts.parquet").exists():
        rels["prakiraan"] = PRAKIRAAN_SQL.format(path=_p(outputs_dir / "forecasts.parquet"))
    if (outputs_dir / "alerts.parquet").exists():
        rels["peringatan"] = PERINGATAN_SQL.format(path=_p(outputs_dir / "alerts.parquet"))
    sp = outputs_dir / "spillover_directional.parquet"
    if sp.exists() and (processed_dir / "items.parquet").exists():
        try:
            with duckdb.connect() as tmp:
                rows = tmp.execute(f"SELECT count(*) FROM read_parquet('{_p(sp)}')").fetchone()[0]
            if rows > 0:
                rels["spillover"] = SPILLOVER_SQL.format(path=_p(sp), items=dims["items"])
        except duckdb.Error:
            pass
    return rels


def connect(settings=None, processed_dir: Path | None = None, outputs_dir: Path | None = None,
            safe: bool = False, threads: int | None = None) -> duckdb.DuckDBPyConnection:
    processed_dir = Path(processed_dir or settings.processed_dir)
    outputs_dir = Path(outputs_dir or settings.outputs_dir)
    con = duckdb.connect(":memory:")
    if threads:
        con.execute(f"SET threads = {int(threads)}")
    for name, sql in available_relations(processed_dir, outputs_dir).items():
        kind = "TABLE" if safe else "VIEW"
        con.execute(f"CREATE {kind} {name} AS {sql}")
    if safe:
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
    return con


def describe(con: duckdb.DuckDBPyConnection) -> str:
    """Schema description (tables, columns, types, notes) for prompts and the UI."""
    lines = []
    tables = [r[0] for r in con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY table_name").fetchall()]
    for t in tables:
        lines.append(f"TABLE {t}")
        for col, typ in con.execute(
                "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position",
                [t]).fetchall():
            note = COLUMN_DOCS.get(t, {}).get(col, "")
            lines.append(f"  {col} {typ}" + (f"  -- {note}" if note else ""))
    return "\n".join(lines)
