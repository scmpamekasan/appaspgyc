import json
import os
import re

from shared_helpers import DEFAULT_BRAND_NAMES

TEAM_NAMES_FILE = "master_nama_team.json"
TEAM_BRANDS_FILE = "master_team_brand.json"
BRANDS_FILE = "master_brand_rokok.json"
VEHICLES_FILE = "master_plat_kendaraan.json"
MASTER_SPG_FILE = "master_nama_spg.json"

DEFAULT_TEAM_BRANDS_FALLBACK = list(DEFAULT_BRAND_NAMES)

# Kata non-varian pada nama team yang diabaikan saat mencocokkan brand otomatis
TEAM_KEYWORD_STOPWORDS = {
    "team",
    "tim",
    "spg",
    "event",
    "venue",
    "yc1",
    "yc2",
    "yc3",
    "yc4",
    "yc5",
    "kretek",
    "16",
    "20",
    "12",
    "k12",
    "Lights 16",
    "Ice 16",
    "Ice Purple Boost 16",
    "Purple Boost 16",
    "Mangoboost 16",
    "siro",
    "kuro",
    "royal",
    "djarum",
}


def normalize_team_label(value) -> str:
    return " ".join(str(value or "").strip().split()).casefold()


def _is_event_team(team_name: str, team_names_map: dict) -> bool:
    normalized_name = normalize_team_label(team_name)
    if "event" in normalized_name or "venue" in normalized_name:
        return True
    if not isinstance(team_names_map, dict):
        return False
    return any(
        (
            "event" in normalize_team_label(team_label)
            or "venue" in normalize_team_label(team_label)
        )
        and normalized_name
        in {
            normalize_team_label(slot_key),
            normalize_team_label(team_label),
        }
        for slot_key, team_label in team_names_map.items()
    )


def _read_json_safe(path: str, fallback):
    if not os.path.exists(path):
        return fallback
    try:
        with open(path, "r", encoding="utf-8") as file:
            return json.load(file)
    except Exception:
        return fallback


def _write_json_atomic(path: str, payload) -> bool:
    tmp_path = f"{path}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
        return True
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False


def load_active_brands(brands_file: str = BRANDS_FILE, fallback: list[str] | None = None) -> list[str]:
    base = list(fallback) if fallback else list(DEFAULT_TEAM_BRANDS_FALLBACK)
    raw = _read_json_safe(brands_file, base)
    if not isinstance(raw, list):
        return base
    cleaned = []
    seen = set()
    for item in raw:
        label = str(item or "").strip()
        if label and label.casefold() not in seen:
            seen.add(label.casefold())
            cleaned.append(label)
    return cleaned or base


def extract_team_brand_keywords(team_name: str) -> list[str]:
    raw_tokens = re.split(r"[\s\-_./|]+", str(team_name or "").strip())
    keywords = []
    seen = set()
    for token in raw_tokens:
        cleaned = re.sub(r"[^a-zA-Z0-9]", "", token).casefold()
        if len(cleaned) < 3 or cleaned.isdigit() or cleaned in TEAM_KEYWORD_STOPWORDS:
            continue
        if cleaned not in seen:
            seen.add(cleaned)
            keywords.append(cleaned)
    return keywords


def _brands_for_event_team(team_name: str, brands_pool: list[str]) -> list[str]:
    """Memilih semua brand yang memenuhi seluruh kata kunci team Event/Venue."""
    normalized_team = normalize_team_label(team_name)
    if not ("event" in normalized_team or "venue" in normalized_team):
        return []

    keywords = extract_team_brand_keywords(team_name)
    if not keywords:
        return []

    return [
        brand
        for brand in brands_pool
        if all(keyword in brand.casefold() for keyword in keywords)
    ]


def match_brands_by_team_name(team_name: str, all_brands: list[str]) -> list[str]:
    clean_brands = [str(b).strip() for b in all_brands if str(b).strip()]
    if not clean_brands:
        return []

    keywords = extract_team_brand_keywords(team_name)
    if not keywords:
        return clean_brands

    matched = [
        brand
        for brand in clean_brands
        if any(kw in brand.casefold() for kw in keywords)
    ]
    return matched if matched else clean_brands


def _team_brand_family(team_name: str) -> str | None:
    normalized_name = normalize_team_label(team_name)
    if re.search(r"\bmatcha\b", normalized_name):
        return "matcha"
    if re.search(r"\bapel\b", normalized_name):
        return "apel"
    if re.search(r"\bsuper\b", normalized_name):
        return "super"
    if re.search(r"\bla\s+family\b", normalized_name):
        return "la_family"
    if re.search(r"\bbold\b", normalized_name):
        return "bold"
    return None


def _brands_for_team_family(team_name: str, brands_pool: list[str]) -> list[str] | None:
    family = _team_brand_family(team_name)
    if family is None:
        return None

    if family == "apel":
        return [brand for brand in brands_pool if re.search(r"\bapel\b", brand, re.IGNORECASE)]
    if family == "super":
        return [
            brand
            for brand in brands_pool
            if re.search(r"\bsuper\b", brand, re.IGNORECASE)
        ]
    if family == "matcha":
        return [
            brand
            for brand in brands_pool
            if "black matcha" in normalize_team_label(brand)
        ]
    if family == "la_family":
        return [
            brand
            for brand in brands_pool
            if normalize_team_label(brand).startswith(("la lights", "la ice"))
        ]
    return [
        brand
        for brand in brands_pool
        if normalize_team_label(brand).startswith("la bold")
        and "venue" not in normalize_team_label(brand)
    ]


def _resolve_allocated_brands(
    team_name: str,
    brands_pool: list[str],
    allocations: dict,
    names_dict: dict,
) -> tuple[bool, list[str], bool]:
    """
    Mengambil brand yang dialokasikan manual untuk sebuah team dari
    master_team_brand.json, dengan mempertimbangkan alias di master_nama_team.json.
    """
    if not isinstance(allocations, dict) or not allocations:
        return False, [], False

    norm_target = normalize_team_label(team_name)
    allowed_lookup = {b.casefold(): b for b in brands_pool}

    def resolve_entry(candidate_key: str) -> tuple[bool, list[str]]:
        for raw_key, assigned_list in allocations.items():
            if (
                normalize_team_label(raw_key) != candidate_key
                or not isinstance(assigned_list, list)
            ):
                continue
            resolved_brands = []
            for brand in assigned_list:
                resolved = allowed_lookup.get(str(brand).strip().casefold())
                if resolved and resolved not in resolved_brands:
                    resolved_brands.append(resolved)
            return True, resolved_brands
        return False, []

    found, allocated_brands = resolve_entry(norm_target)
    if found:
        return True, allocated_brands, True

    if isinstance(names_dict, dict):
        for slot_key, alias_val in names_dict.items():
            if normalize_team_label(alias_val) == norm_target:
                found, allocated_brands = resolve_entry(
                    normalize_team_label(slot_key)
                )
                if found:
                    return True, allocated_brands, False
            elif (
                normalize_team_label(slot_key) == norm_target
                and str(alias_val or "").strip()
            ):
                found, allocated_brands = resolve_entry(
                    normalize_team_label(alias_val)
                )
                if found:
                    return True, allocated_brands, False

    return False, [], False


def resolve_team_allowed_brands(
    team_name: str,
    all_brands: list[str] | None = None,
    team_brands_map: dict | None = None,
    team_names_map: dict | None = None,
    prefer_keyword_match: bool = True,
) -> list[str]:
    """
    Menentukan daftar brand yang boleh dibawa oleh sebuah team.

    Aturan:
    - Alokasi manual yang tersimpan untuk nama team menjadi pilihan utama.
    - Alokasi slot lama yang berisi seluruh katalog dianggap sebagai default
      otomatis; pilihan default kemudian mengikuti nama team.
    - Team tanpa alokasi memakai pencocokan Event/Venue atau keluarga brand.
    """
    brands_pool = load_active_brands() if all_brands is None else [
        str(b).strip() for b in all_brands if str(b).strip()
    ]
    if not brands_pool:
        return []

    names_dict = (
        team_names_map
        if isinstance(team_names_map, dict)
        else _read_json_safe(TEAM_NAMES_FILE, {})
    )

    allocations = (
        _read_json_safe(TEAM_BRANDS_FILE, {})
        if team_brands_map is None
        else team_brands_map
    )

    has_allocation, allocated_brands, exact_allocation = _resolve_allocated_brands(
        team_name=team_name,
        brands_pool=brands_pool,
        allocations=allocations,
        names_dict=names_dict,
    )
    default_brand_keys = {name.casefold() for name in DEFAULT_BRAND_NAMES}
    active_default_brands = {
        brand.casefold() for brand in brands_pool
    } & default_brand_keys
    is_legacy_all_brands_slot = (
        has_allocation
        and not exact_allocation
        and len(active_default_brands) >= 5
        and {brand.casefold() for brand in allocated_brands} == active_default_brands
    )
    if has_allocation and not is_legacy_all_brands_slot:
        return allocated_brands

    # Team event/venue: cocokkan semua kata kunci nama team terhadap nama brand.
    # Contoh: "bold" + "shamrock" hanya mengembalikan varian Bold Shamrock.
    if _is_event_team(team_name, names_dict):
        return _brands_for_event_team(team_name, brands_pool)

    # Team dengan keluarga brand dikenal.
    family_brands = _brands_for_team_family(team_name, brands_pool)
    if family_brands is not None:
        return family_brands

    # Team umum: cocokkan kata kunci, lalu gunakan fallback nama team.
    keywords = extract_team_brand_keywords(team_name)
    keyword_matched = []
    if prefer_keyword_match and keywords:
        keyword_matched = [
            brand
            for brand in brands_pool
            if any(kw in brand.casefold() for kw in keywords)
        ]

    if keyword_matched:
        return keyword_matched

    return match_brands_by_team_name(team_name, brands_pool)


def sync_masters_from_schedule_upload(
    uploaded_team_names: list[str],
    uploaded_vehicles: dict[str, str] | None = None,
    uploaded_spgs: list[str] | None = None,
    team_names_file: str = TEAM_NAMES_FILE,
    team_brands_file: str = TEAM_BRANDS_FILE,
    vehicles_file: str = VEHICLES_FILE,
    brands_file: str = BRANDS_FILE,
    spg_file: str = MASTER_SPG_FILE,
) -> tuple[bool, dict]:
    """
    Sinkronisasi otomatis saat admin mengunggah file Excel jadwal:
    - Mengisi master_nama_team.json berdasarkan urutan nama team aktif di Excel.
    - Menggabungkan plat kendaraan baru dari Excel ke master_plat_kendaraan.json.
    - Menggabungkan nama SPG 1 & SPG 2 baru dari Excel ke master_nama_spg.json.
    - Menghitung alokasi efektif tanpa menyimpan default otomatis sebagai override.
    """
    clean_teams = []
    seen_teams = set()
    for name in uploaded_team_names:
        label = str(name or "").strip()
        if label and label.casefold() not in seen_teams:
            seen_teams.add(label.casefold())
            clean_teams.append(label)

    if not clean_teams or len(clean_teams) > 20:
        return False, {"error": "Jumlah team aktif harus antara 1 sampai 20."}

    team_names_payload = {
        f"Team SPG {idx}": clean_teams[idx - 1] if idx <= len(clean_teams) else ""
        for idx in range(1, 21)
    }
    if not _write_json_atomic(team_names_file, team_names_payload):
        return False, {"error": f"Gagal menulis {team_names_file}"}

    # Sinkronisasi plat kendaraan dari jadwal Excel ke master_plat_kendaraan.json
    added_vehicles = []
    if uploaded_vehicles:
        existing_raw = _read_json_safe(vehicles_file, [])
        if isinstance(existing_raw, dict):
            existing_list = list(existing_raw.values())
        elif isinstance(existing_raw, list):
            existing_list = existing_raw
        else:
            existing_list = []

        merged_vehicles = []
        seen_vehicles = set()
        for item in existing_list:
            plate = str(item or "").strip().upper()
            if plate and plate.casefold() not in seen_vehicles:
                seen_vehicles.add(plate.casefold())
                merged_vehicles.append(plate)

        for raw_plate in uploaded_vehicles.values():
            plate = str(raw_plate or "").strip().upper()
            if plate and plate not in {"-", "NAN", "NONE"} and plate.casefold() not in seen_vehicles:
                seen_vehicles.add(plate.casefold())
                merged_vehicles.append(plate)
                added_vehicles.append(plate)

        if added_vehicles:
            _write_json_atomic(vehicles_file, merged_vehicles)

    # Sinkronisasi nama SPG 1 & SPG 2 dari jadwal Excel ke master_nama_spg.json
    added_spgs = []
    if uploaded_spgs:
        existing_spg_raw = _read_json_safe(spg_file, [])
        existing_spgs = existing_spg_raw if isinstance(existing_spg_raw, list) else []
        merged_spgs = []
        seen_spgs = set()
        for item in existing_spgs:
            spg_name = str(item or "").strip()
            if spg_name and spg_name.casefold() not in seen_spgs:
                seen_spgs.add(spg_name.casefold())
                merged_spgs.append(spg_name)

        for raw_spg in uploaded_spgs:
            spg_name = str(raw_spg or "").strip()
            if spg_name and spg_name.casefold() not in {"-", "nan", "none"} and spg_name.casefold() not in seen_spgs:
                seen_spgs.add(spg_name.casefold())
                merged_spgs.append(spg_name)
                added_spgs.append(spg_name)

        if added_spgs:
            _write_json_atomic(spg_file, sorted(merged_spgs, key=str.casefold))

    # Keep defaults rule-based; only the Master Data form writes manual overrides.
    all_brands = load_active_brands(brands_file)
    existing_allocations = _read_json_safe(team_brands_file, {})
    if not isinstance(existing_allocations, dict):
        existing_allocations = {}

    effective_team_brands = {}
    for team_label in clean_teams:
        effective_team_brands[team_label] = resolve_team_allowed_brands(
            team_name=team_label,
            all_brands=all_brands,
            team_brands_map=existing_allocations,
            team_names_map=team_names_payload,
        )

    return True, {
        "teams": clean_teams,
        "added_vehicles": added_vehicles,
        "added_spgs": added_spgs,
        "team_brands": effective_team_brands,
    }

HARGA_KONSUMEN_FILE = "master_harga_konsumen.json"

DEFAULT_HARGA_KONSUMEN_FALLBACK = {
    "D.Super 12": 25000,
    "D.Super Kretek 12": 18000,
    "MLD Fresh Cola 16": 32000,
    "D.76 Apel 12": 16000,
    "D.76 Apel Royal 12": 17000,
    "Djarum 76 Aksara 12": 15000,
    "Black Matcha K12": 17000,
    "Black Matcha Siro 16": 35000,
    "Black Matcha Kuro 16": 35000,
    "Forte Fuji Apple 20": 30000,
    "Forte Hokkaido Melon 20": 30000,
    "LA Lights 16": 36000,
    "LA Ice 16": 36000,
    "LA Ice Purple Boost 16": 36000,
    "LA Ice Mangoboost 16": 36000,
    "LA Bold 20": 40000,
    "LA Bold 16": 31000,
    "LA Bold 16 - Venue Shamrock": 31000,
    "LA Bold 20 - Venue Shamrock": 40000,
}


def normalize_brand_label(brand: str) -> str:
    return "".join(str(brand or "").casefold().split())


def load_consumer_prices(harga_file: str = HARGA_KONSUMEN_FILE) -> dict[str, int]:
    raw = _read_json_safe(harga_file, DEFAULT_HARGA_KONSUMEN_FALLBACK)
    if not isinstance(raw, dict):
        return dict(DEFAULT_HARGA_KONSUMEN_FALLBACK)
    cleaned: dict[str, int] = {}
    for k, v in raw.items():
        label = str(k or "").strip()
        if not label:
            continue
        try:
            cleaned[label] = max(0, int(float(v)))
        except (ValueError, TypeError):
            cleaned[label] = 0
    return cleaned if cleaned else dict(DEFAULT_HARGA_KONSUMEN_FALLBACK)


def save_consumer_prices(harga_map: dict, harga_file: str = HARGA_KONSUMEN_FILE) -> bool:
    cleaned: dict[str, int] = {}
    for k, v in (harga_map or {}).items():
        label = str(k or "").strip()
        if not label:
            continue
        try:
            cleaned[label] = max(0, int(float(v)))
        except (ValueError, TypeError):
            cleaned[label] = 0
    return _write_json_atomic(harga_file, cleaned)


def get_consumer_price_for_brand(brand: str, harga_map: dict | None = None) -> int:
    hmap = load_consumer_prices() if harga_map is None else harga_map
    b_norm = normalize_brand_label(brand)
    if not b_norm:
        return 0
    for k, v in hmap.items():
        if normalize_brand_label(k) == b_norm:
            try:
                return max(0, int(float(v)))
            except (ValueError, TypeError):
                return 0
    return 0


def sync_brand_price_entry(
    brand_name: str,
    price_per_pack: int,
    brands_file: str = BRANDS_FILE,
    harga_file: str = HARGA_KONSUMEN_FILE,
) -> tuple[bool, dict]:
    """Menyimpan merk baru (jika belum ada di daftar merk) dan memperbarui harga konsumen per bungkus."""
    b_clean = str(brand_name or "").strip()
    if not b_clean:
        return False, {"error": "Nama merk tidak boleh kosong."}

    try:
        price_val = max(0, int(float(price_per_pack)))
    except (ValueError, TypeError):
        price_val = 0

    brands = load_active_brands(brands_file)
    if not any(normalize_brand_label(b) == normalize_brand_label(b_clean) for b in brands):
        brands.append(b_clean)
        if not _write_json_atomic(brands_file, brands):
            return False, {"error": f"Gagal memperbarui {brands_file}"}

    harga_map = load_consumer_prices(harga_file)
    replaced_key = None
    for existing_k in list(harga_map.keys()):
        if normalize_brand_label(existing_k) == normalize_brand_label(b_clean):
            replaced_key = existing_k
            break
    if replaced_key and replaced_key != b_clean:
        del harga_map[replaced_key]
    harga_map[b_clean] = price_val

    if not save_consumer_prices(harga_map, harga_file):
        return False, {"error": f"Gagal memperbarui {harga_file}"}

    return True, {
        "brand": b_clean,
        "price": price_val,
        "brands": brands,
        "prices": harga_map,
    }
