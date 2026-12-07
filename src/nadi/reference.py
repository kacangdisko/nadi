"""Static reference data: price types, regions and items.

Ids match the PIHPS endpoints (checked on 2026-12-07). ``nadi refs`` re-downloads the
live lists into ``data/reference`` and the loader warns if they differ from this copy.
Region coordinates are approximate positions of provincial capitals, used only to place
markers on the dashboard map.
"""

from __future__ import annotations

import pandas as pd

NATIONAL_REGION_ID = 0

PRICE_TYPES = {
    1: "Pasar Tradisional",
    2: "Pasar Modern",
    3: "Pedagang Besar",
    4: "Produsen",
}

# region_id: (name, island group, latitude, longitude)
REGIONS: dict[int, tuple[str, str, float, float]] = {
    0: ("Nasional", "Nasional", -2.5, 118.0),
    1: ("Aceh", "Sumatera", 5.55, 95.32),
    2: ("Sumatera Utara", "Sumatera", 3.59, 98.67),
    3: ("Sumatera Barat", "Sumatera", -0.95, 100.35),
    4: ("Riau", "Sumatera", 0.51, 101.45),
    5: ("Kepulauan Riau", "Sumatera", 0.92, 104.45),
    6: ("Jambi", "Sumatera", -1.61, 103.61),
    7: ("Bengkulu", "Sumatera", -3.80, 102.27),
    8: ("Sumatera Selatan", "Sumatera", -2.99, 104.76),
    9: ("Kepulauan Bangka Belitung", "Sumatera", -2.13, 106.11),
    10: ("Lampung", "Sumatera", -5.43, 105.26),
    11: ("Banten", "Jawa", -6.12, 106.15),
    12: ("Jawa Barat", "Jawa", -6.92, 107.61),
    13: ("DKI Jakarta", "Jawa", -6.21, 106.85),
    14: ("Jawa Tengah", "Jawa", -6.97, 110.42),
    15: ("DI Yogyakarta", "Jawa", -7.80, 110.36),
    16: ("Jawa Timur", "Jawa", -7.25, 112.75),
    17: ("Bali", "Bali-Nusa Tenggara", -8.65, 115.22),
    18: ("Nusa Tenggara Barat", "Bali-Nusa Tenggara", -8.58, 116.12),
    19: ("Nusa Tenggara Timur", "Bali-Nusa Tenggara", -10.18, 123.61),
    20: ("Kalimantan Barat", "Kalimantan", -0.03, 109.33),
    21: ("Kalimantan Selatan", "Kalimantan", -3.32, 114.59),
    22: ("Kalimantan Tengah", "Kalimantan", -2.21, 113.92),
    23: ("Kalimantan Timur", "Kalimantan", -0.50, 117.15),
    24: ("Kalimantan Utara", "Kalimantan", 2.84, 117.37),
    25: ("Gorontalo", "Sulawesi", 0.54, 123.06),
    26: ("Sulawesi Selatan", "Sulawesi", -5.15, 119.43),
    27: ("Sulawesi Tenggara", "Sulawesi", -3.97, 122.51),
    28: ("Sulawesi Tengah", "Sulawesi", -0.90, 119.87),
    29: ("Sulawesi Utara", "Sulawesi", 1.47, 124.84),
    30: ("Sulawesi Barat", "Sulawesi", -2.68, 118.89),
    31: ("Maluku", "Maluku-Papua", -3.70, 128.18),
    32: ("Maluku Utara", "Maluku-Papua", 0.79, 127.38),
    33: ("Papua", "Maluku-Papua", -2.53, 140.72),
    34: ("Papua Barat", "Maluku-Papua", -0.86, 134.06),
}

ISLAND_GROUPS = ["Sumatera", "Jawa", "Bali-Nusa Tenggara", "Kalimantan", "Sulawesi", "Maluku-Papua"]

# item_id: (name, level, category_id). Level 1 = category (summary row), 2 = commodity.
ITEMS: dict[str, tuple[str, int, str]] = {
    "cat_1": ("Beras", 1, "cat_1"),
    "cat_2": ("Daging Ayam", 1, "cat_2"),
    "cat_3": ("Daging Sapi", 1, "cat_3"),
    "cat_4": ("Telur Ayam", 1, "cat_4"),
    "cat_5": ("Bawang Merah", 1, "cat_5"),
    "cat_6": ("Bawang Putih", 1, "cat_6"),
    "cat_7": ("Cabai Merah", 1, "cat_7"),
    "cat_8": ("Cabai Rawit", 1, "cat_8"),
    "cat_9": ("Minyak Goreng", 1, "cat_9"),
    "cat_10": ("Gula Pasir", 1, "cat_10"),
    "com_1": ("Beras Kualitas Bawah I", 2, "cat_1"),
    "com_2": ("Beras Kualitas Bawah II", 2, "cat_1"),
    "com_3": ("Beras Kualitas Medium I", 2, "cat_1"),
    "com_4": ("Beras Kualitas Medium II", 2, "cat_1"),
    "com_5": ("Beras Kualitas Super I", 2, "cat_1"),
    "com_6": ("Beras Kualitas Super II", 2, "cat_1"),
    "com_7": ("Daging Ayam Ras Segar", 2, "cat_2"),
    "com_8": ("Daging Sapi Kualitas 1", 2, "cat_3"),
    "com_9": ("Daging Sapi Kualitas 2", 2, "cat_3"),
    "com_10": ("Telur Ayam Ras Segar", 2, "cat_4"),
    "com_11": ("Bawang Merah Ukuran Sedang", 2, "cat_5"),
    "com_12": ("Bawang Putih Ukuran Sedang", 2, "cat_6"),
    "com_13": ("Cabai Merah Besar", 2, "cat_7"),
    "com_14": ("Cabai Merah Keriting", 2, "cat_7"),
    "com_15": ("Cabai Rawit Hijau", 2, "cat_8"),
    "com_16": ("Cabai Rawit Merah", 2, "cat_8"),
    "com_17": ("Minyak Goreng Curah", 2, "cat_9"),
    "com_18": ("Minyak Goreng Kemasan Bermerk 1", 2, "cat_9"),
    "com_19": ("Minyak Goreng Kemasan Bermerk 2", 2, "cat_9"),
    "com_20": ("Gula Pasir Kualitas Premium", 2, "cat_10"),
    "com_21": ("Gula Pasir Lokal", 2, "cat_10"),
}

COMMODITY_IDS = [k for k, v in ITEMS.items() if v[1] == 2]


def normalize_name(name: str) -> str:
    """Lower-case, single-spaced name used to match grid rows to item ids."""
    return " ".join(str(name).split()).casefold()


def item_lookup() -> dict[tuple[int, str], str]:
    """Map (level, normalized name) to item_id."""
    return {(lvl, normalize_name(name)): item_id for item_id, (name, lvl, _) in ITEMS.items()}


def regions_frame() -> pd.DataFrame:
    rows = [
        {"region_id": rid, "region": name, "island_group": group, "lat": lat, "lon": lon}
        for rid, (name, group, lat, lon) in REGIONS.items()
    ]
    return pd.DataFrame(rows).astype({"region_id": "int16"})


def items_frame() -> pd.DataFrame:
    rows = []
    for item_id, (name, level, cat_id) in ITEMS.items():
        rows.append({
            "item_id": item_id,
            "item": name,
            "level": level,
            "category_id": cat_id,
            "category": ITEMS[cat_id][0],
            "unit": "kg",
        })
    return pd.DataFrame(rows).astype({"level": "int8"})


def price_types_frame() -> pd.DataFrame:
    return pd.DataFrame(
        [{"price_type_id": k, "price_type": v} for k, v in PRICE_TYPES.items()]
    ).astype({"price_type_id": "int8"})


def region_name(region_id: int) -> str:
    return REGIONS[int(region_id)][0]


def item_name(item_id: str) -> str:
    return ITEMS[item_id][0]
