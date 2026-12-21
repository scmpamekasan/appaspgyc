import hashlib
import fcntl
import tempfile
from contextlib import contextmanager
import hmac
import json
import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from typing import Callable

import openpyxl
import pandas as pd
import streamlit as st

from shared_helpers import (
    DEFAULT_BRAND_NAMES,
    file_mtime as _file_mtime,
    format_date_for_display,
    hash_pin as _hash_pin,
    is_same_team_reference as _is_same_team_reference,
    location_columns as _location_columns,
    named_column as _named_column,
    normalize_text,
    parsed_schedule_date as _parsed_schedule_date,
    write_atomically as _write_atomically,
    write_dataframe_atomic,
    write_json_atomic,
)
from team_brand_sync import resolve_team_allowed_brands, sync_masters_from_schedule_upload

# Source: config/constants.py
WEB_APP_URL = "https://script.google.com/macros/s/AKfycbxQiaMNN_tc7YvgO8J0jyFVwIh84TNQ35-oZpJoTTmP5YCfHlbmJN0vKr4P7VLVTIk38g/exec"

DB_FILE = "rekap_laporan_spg.csv"
DB_SUPERVISI_KONTAK_FILE = "rekap_kontak_supervisi.csv"
SUPABASE_ENTRY_QUEUE_FILE = "supabase_entry_sync_queue.json"
MASTER_BRAND_FILE = "master_brand_rokok.json"
MASTER_TARGET_FILE = "master_target_brand.json"
MASTER_HARGA_FILE = "master_harga_konsumen.json"
STOK_SUPERVISI_FILE = "stok_rokok_supervisi.json"
MASTER_AKSES_FILE = "master_akses_user.json"
MASTER_LOKASI_FILE = "WarkopLKK_Sudah_Validasi_Geotag.xlsx"
MASTER_SPG_FILE = "master_nama_spg.json"
MASTER_SUPERVISI_FILE = "master_nama_supervisi.json"
MASTER_TEAM_BRAND_FILE = "master_team_brand.json"
MASTER_PLAT_FILE = "master_plat_kendaraan.json"
MASTER_TEAM_NAME_FILE = "master_nama_team.json"
JADWAL_SPG_FILE = "Jadwal SPG AA.xlsx"
LOCKED_LKK_POINT_FILE = "titik_lkk_aktif_team.json"
WARKOP_VISIT_STATUS_FILE = "status_warkop_kunjungan.json"
GEOJSON_INDEX_FILE = os.path.join("geojson_by_kecamatan", "_index.json")

DEFAULT_SUPERVISI_PIN = "1122"
DEFAULT_SPG_PIN = "2233"

DEFAULT_HARGA_KONSUMEN = {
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
    "LA Bold 20 - Venue Shamrock": 40000,
    "LA Bold 16 - Venue Shamrock": 31000,
    
    
}

EXPECTED_COLUMNS = [
    "Waktu",
    "Promotor",
    "Plat_Mobil",
    "Nama_SPG",
    "Kota_Kab",
    "Kecamatan",
    "Warkop_LKK",
    "Alamat_Warkop",
    "Brand_Rokok",
    "Nama_Konsumen",
    "Gender",
    "Range_Umur",
    "No_HP",
    "Instagram",
    "Jumlah_Bungkus",
    "Rokok_Asal_BUMO",
    "Latitude",
    "Longitude",
]

EXPECTED_SUPERVISI_COLUMNS = [
    "Waktu",
    "Promotor",
    "Plat_Mobil",
    "Kota_Kab",
    "Kecamatan",
    "Warkop_LKK",
    "Alamat_Warkop",
    "Jumlah_Kontak_Manual",
]

VISIT_STATUS_WAJIB = "Wajib Kunjung"
VISIT_STATUS_TIDAK_WAJIB = "Opsional"
VISIT_STATUS_OPTIONS = [VISIT_STATUS_WAJIB, VISIT_STATUS_TIDAK_WAJIB]

KECAMATAN_BY_KOTA = {
    "Surabaya": [
        "Asemrowo", "Benowo", "Bubutan", "Dukuh Pakis", "Genteng",
        "Karang Pilang", "Krembangan", "Lakarsantri", "Pabean Cantian",
        "Pakal", "Sambikerep", "Sawahan", "Sukomanunggal", "Tandes",
        "Tegalsari", "Wiyung",
    ],
    "Gresik": [
        "Balongpanggang", "Benjeng", "Bungah", "Cerme", "Driyorejo",
        "Duduksampeyan", "Dukun", "Gresik", "Kebomas", "Kedamean",
        "Manyar", "Menganti", "Panceng", "Sangkapura", "Sidayu",
        "Tambak", "Ujungpangkah", "Wringinanom",
    ],
}

DEFAULT_BRANDS = list(DEFAULT_BRAND_NAMES)
DEFAULT_SPGS = ["Nanda"]
DEFAULT_PLATS = ["-"]

DEFAULT_TARGET_RULES = {
    "D.Super 12": {"target_spg": 40, "target_team": 80, "group": "D_Super"},
    "D.Super Kretek 12": {"target_spg": 40, "target_team": 80, "group": "D_Super"},
    "MLD Fresh Cola 16": {"target_spg": 40, "target_team": 80},
    "D.76 Apel Royal 12": {"target_spg": 50, "target_team": 100, "group": "D_76_Apel"},
    "D.76 Apel 12": {"target_spg": 50, "target_team": 100, "group": "D_76_Apel"},
    "Djarum 76 Aksara 12": {"target_spg": 50, "target_team": 100},
    "Black Matcha K12": {"target_spg": 40, "target_team": 80, "group": "Black_Matcha"},
    "Black Matcha Siro 16": {"target_spg": 40, "target_team": 80, "group": "Black_Matcha"},
    "Black Matcha Kuro 16": {"target_spg": 40, "target_team": 80, "group": "Black_Matcha"},
    "Forte Fuji Apple 20": {"target_spg": 30, "target_team": 60, "group": "Forte"},
    "Forte Hokkaido Melon 20": {"target_spg": 30, "target_team": 60, "group": "Forte"},
    "LA Lights 16": {"target_spg": 40, "target_team": 80},
    "LA Ice 16": {"target_spg": 40, "target_team": 80, "group": "LA_Family"},
    "LA Ice Purple Boost 16": {"target_spg": 40, "target_team": 80, "group": "LA_Family"},
    "LA Ice Mangoboost 16": {"target_spg": 40, "target_team": 80, "group": "LA_Family"},
    "LA Bold 16": {"target_spg": 40, "target_team": 80, "group": "Bold_Family"},
    "LA Bold 20": {"target_spg": 40, "target_team": 80, "group": "Bold_Family"},
    "LA Bold 16 - Venue Shamrock": {"target_spg": 25, "target_team": 50, "group": "Venue_Shamrock"},
    "LA Bold 20 - Venue Shamrock": {"target_spg": 25, "target_team": 50, "group": "Venue_Shamrock"},

    
    
}

TARGET_GROUP_LABELS = {
    "D_Super": "D. Super (Gabungan)",
    "D_76_Apel": "D.76 Apel & Apel Royal (Gabungan)",
    "Black_Matcha": "Black Matcha (Gabungan)",
    "Forte": "Forte (Gabungan)",
    "LA_Family": "LA Ice (Gabungan)",
    "Bold_Family": "Bold (Gabungan)",
    "Venue_Shamrock": "Venue_Shamrock (Gabungan)",
    
}
TARGET_GROUP_OPTIONS = {
    "": "Tidak digabungkan",
    "D_Super": TARGET_GROUP_LABELS["D_Super"],
    "D_76_Apel": TARGET_GROUP_LABELS["D_76_Apel"],
    "Black_Matcha": TARGET_GROUP_LABELS["Black_Matcha"],
    "Forte": TARGET_GROUP_LABELS["Forte"],
    "LA_Family": TARGET_GROUP_LABELS["LA_Family"],
    "Bold_Family": TARGET_GROUP_LABELS["Bold_Family"],
    "Venue_Shamrock": TARGET_GROUP_LABELS["Venue_Shamrock"],
}

@st.cache_data(show_spinner=False)
def _cached_read_csv(path: str, mtime: int) -> pd.DataFrame:
    return pd.read_csv(path)


@st.cache_data(show_spinner=False)
def _cached_read_excel(path: str, mtime: int) -> pd.DataFrame:
    df = pd.read_excel(path)
    df.columns = [str(column).strip() for column in df.columns]
    return df


@st.cache_data(show_spinner=False)
def _cached_read_json(path: str, mtime: int):
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as file:
            raw_text = file.read().strip()
        if not raw_text:
            return None
        return json.loads(raw_text)
    except (OSError, json.JSONDecodeError):
        return None


def _read_json_safe(path: str) -> dict | list | None:
    return _cached_read_json(path, _file_mtime(path))


_LOCATION_MASTER_ALIASES = {
    "Kota": ("KOTA",),
    "Kecamatan": ("Sektor", "SEKTOR", "Wilayah"),
    "Nama Warkop / LKK": (
        "Nama LKK (Rapih)",
        "Nama LKK",
        "Nama Warkop",
        "Nama Warkop/LKK",
    ),
    "Alamat Warkop / LKK": (
        "Alamat LKK (Rapih)",
        "Alamat LKK",
        "Alamat Warkop",
        "Alamat Warkop/LKK",
    ),
}

_LOCATION_MASTER_STORAGE_COLUMNS = {
    "Kecamatan": "Sektor",
    "Nama Warkop / LKK": "Nama LKK (Rapih)",
    "Alamat Warkop / LKK": "Alamat LKK (Rapih)",
}


def normalize_location_master_columns(frame: pd.DataFrame) -> pd.DataFrame:
    normalized = frame.copy()
    normalized.columns = [str(column).strip() for column in normalized.columns]

    for canonical, aliases in _LOCATION_MASTER_ALIASES.items():
        candidates = {
            alias.casefold()
            for alias in (canonical, *aliases)
        }
        matching = [
            column
            for column in normalized.columns
            if str(column).strip().casefold() in candidates
        ]
        if not matching:
            normalized[canonical] = ""
            continue

        source = next(
            (column for column in matching if str(column).strip() == canonical),
            matching[0],
        )
        if source != canonical:
            normalized = normalized.rename(columns={source: canonical})

        for duplicate in matching:
            if duplicate in normalized.columns and duplicate != canonical:
                normalized[canonical] = normalized[canonical].combine_first(
                    normalized[duplicate]
                )
                normalized = normalized.drop(columns=[duplicate])

    return normalized


def location_master_for_storage(frame: pd.DataFrame) -> pd.DataFrame:
    normalized = normalize_location_master_columns(frame)
    return normalized.rename(
        columns={
            canonical: stored
            for canonical, stored in _LOCATION_MASTER_STORAGE_COLUMNS.items()
            if canonical in normalized.columns
        }
    )


def load_master_akses() -> dict:
    """Load PIN/access settings by role and person."""
    data = _read_json_safe(MASTER_AKSES_FILE)
    base = {
        "supervisi_default_pin": DEFAULT_SUPERVISI_PIN,
        "spg_default_pin": DEFAULT_SPG_PIN,
        "require_spg_pin": False,
        "supervisi_pins": {},
        "spg_pins": {},
    }
    if isinstance(data, dict):
        base["supervisi_default_pin"] = str(data.get("supervisi_default_pin") or DEFAULT_SUPERVISI_PIN).strip()
        base["spg_default_pin"] = str(data.get("spg_default_pin") or DEFAULT_SPG_PIN).strip()
        base["require_spg_pin"] = bool(data.get("require_spg_pin", False))
        if isinstance(data.get("supervisi_pins"), dict):
            base["supervisi_pins"] = {
                str(key).strip(): str(value).strip()
                for key, value in data["supervisi_pins"].items()
                if str(key).strip() and str(value).strip()
            }
        if isinstance(data.get("spg_pins"), dict):
            base["spg_pins"] = {
                str(key).strip(): str(value).strip()
                for key, value in data["spg_pins"].items()
                if str(key).strip() and str(value).strip()
            }
    return base


def load_jadwal_spg():
    if os.path.exists(JADWAL_SPG_FILE):
        try:
            return _cached_read_excel(JADWAL_SPG_FILE, _file_mtime(JADWAL_SPG_FILE)).copy()
        except Exception as exc:
            st.error(f"Gagal membaca file Jadwal SPG {JADWAL_SPG_FILE}: {exc}")
            return pd.DataFrame()
    return pd.DataFrame()


def _today_wib():
    return (datetime.now(timezone.utc) + timedelta(hours=7)).date()


def get_schedule_team_names() -> list[str]:
    df_jadwal = load_jadwal_spg()
    if df_jadwal is None or df_jadwal.empty:
        return []

    date_column = _named_column(df_jadwal, "tanggal")
    team_column = _named_column(df_jadwal, "nama team", "nama tim", "team", "tim")
    if date_column and team_column:
        team_cells = df_jadwal[team_column].tolist()
    else:
        city_column, district_column = _location_columns(df_jadwal)
        if not city_column or not district_column:
            return []
        date_columns = [
            column
            for column in df_jadwal.columns
            if column not in {city_column, district_column}
            and _parsed_schedule_date(column) is not None
        ]
        team_cells = df_jadwal[date_columns].to_numpy().ravel().tolist()

    names = []
    seen = set()
    for cell in team_cells:
        name = normalize_text(cell)
        if not name or name.casefold() in {"nan", "none", "-"}:
            continue
        if name.casefold() not in seen:
            seen.add(name.casefold())
            names.append(name)
    return names


def get_scheduled_slots_for_date(target_date: date | None = None) -> list[dict]:
    """Get schedule assignments (date, team, city, district) from the schedule workbook."""
    df_jadwal = load_jadwal_spg()
    if df_jadwal is None or df_jadwal.empty:
        return []

    city_column, district_column = _location_columns(df_jadwal)
    if not city_column or not district_column:
        return []

    reference_date = target_date or _today_wib()
    flat_date_column = _named_column(df_jadwal, "tanggal")
    flat_team_column = _named_column(df_jadwal, "nama team", "nama tim", "team", "tim")
    if flat_date_column and flat_team_column:
        slots = []
        seen = set()
        for _, row in df_jadwal.iterrows():
            parsed_date = _parsed_schedule_date(row.get(flat_date_column))
            team_value = normalize_text(row.get(flat_team_column, ""))
            district_value = normalize_text(row.get(district_column, ""))
            if (
                parsed_date is None
                or (target_date is not None and parsed_date != reference_date)
                or not team_value
                or team_value.casefold() in {"nan", "none", "-"}
                or not district_value
            ):
                continue
            city_value = normalize_text(row.get(city_column, "")) or "Surabaya"
            key = (
                parsed_date.isoformat(),
                team_value.casefold(),
                city_value.casefold(),
                district_value.casefold(),
            )
            if key in seen:
                continue
            seen.add(key)
            slots.append({
                "tanggal": parsed_date,
                "tanggal_str": schedule_date_label(parsed_date),
                "team": team_value,
                "kota": city_value,
                "kecamatan": district_value,
            })
        slots.sort(key=lambda slot: (
            slot["tanggal"], slot["team"].casefold(), slot["kota"].casefold(), slot["kecamatan"].casefold()
        ))
        return slots

    date_columns = []
    for column in df_jadwal.columns:
        if column in {city_column, district_column}:
            continue
        parsed_date = _parsed_schedule_date(column)
        if parsed_date is not None:
            date_columns.append((column, parsed_date))

    if target_date is not None:
        date_columns = [(column, parsed_date) for column, parsed_date in date_columns if parsed_date == reference_date]

    slots = []
    seen = set()
    for _, row in df_jadwal.iterrows():
        city_value = normalize_text(row.get(city_column, "")) or "Surabaya"
        district_value = normalize_text(row.get(district_column, ""))
        if not district_value:
            continue
        for column, parsed_date in date_columns:
            team_value = normalize_text(row.get(column, ""))
            if not team_value or team_value.lower() in {"nan", "none", "-"}:
                continue
            key = (
                parsed_date.isoformat(),
                team_value.casefold(),
                city_value.casefold(),
                district_value.casefold(),
            )
            if key in seen:
                continue
            seen.add(key)
            slots.append({
                "tanggal": parsed_date,
                "tanggal_str": schedule_date_label(parsed_date),
                "team": team_value,
                "kota": city_value,
                "kecamatan": district_value,
            })

    slots.sort(key=lambda slot: (
        slot["tanggal"], slot["team"].casefold(), slot["kota"].casefold(), slot["kecamatan"].casefold()
    ))
    return slots

# Source: schedule_entry.py
SCHEDULE_FILE = JADWAL_SPG_FILE
SCHEDULE_DETAIL_FILE = "jadwal_spg_detail.json"
SCHEDULE_AUDIT_FILE = "jadwal_perubahan_log.json"
TEAM_NAMES_FILE = "master_nama_team.json"
TEAM_BRANDS_FILE = "master_team_brand.json"
BRANDS_FILE = "master_brand_rokok.json"
VEHICLES_FILE = "master_plat_kendaraan.json"
CITIES = ["Surabaya", "Gresik"]
DEFAULT_VEHICLES = ["L 1234 ABC"]
FLAT_SCHEDULE_REQUIRED_COLS = {
    "tanggal",
    "nama team",
    "nama spg 1",
    "nama spg 2",
    "nama supervisi",
    "kendaraan / plat nomor",
    "kota",
    "sektor",
}

_schedule_backup_callback: Callable[[str], object] | None = None


def set_schedule_backup_callback(
    callback: Callable[[str], object] | None,
) -> None:
    global _schedule_backup_callback
    _schedule_backup_callback = callback


def _backup_schedule_change(reason: str) -> None:
    if _schedule_backup_callback is not None:
        try:
            _schedule_backup_callback(reason)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            st.warning(f"Jadwal tersimpan, tetapi backup tertunda: {exc}")


@contextmanager
def _schedule_file_guard():
    lock_path = os.path.abspath(SCHEDULE_FILE) + ".integrity.lock"
    with open(lock_path, "a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _schedule_pair_store():
    from integrity import PairedScheduleStore
    return PairedScheduleStore(os.path.abspath(SCHEDULE_FILE) + ".pair.journal")


def recover_schedule_pair():
    with _schedule_file_guard():
        recovered = _schedule_pair_store().recover()
    if recovered:
        st.cache_data.clear()
    return recovered


def _commit_schedule_pair(frame, details):
    excel = BytesIO()
    frame.to_excel(excel, index=False, engine="openpyxl")
    payload = json.dumps(details, ensure_ascii=False, indent=2, default=str).encode("utf-8")
    with _schedule_file_guard():
        _schedule_pair_store().replace({SCHEDULE_FILE: excel.getvalue(), SCHEDULE_DETAIL_FILE: payload})
    st.cache_data.clear()


def schedule_last_updated_label() -> str:
    mtimes = []
    for path in (SCHEDULE_FILE, SCHEDULE_DETAIL_FILE):
        try:
            mtimes.append(os.path.getmtime(path))
        except FileNotFoundError:
            continue
    if not mtimes:
        return "Belum ada jadwal tersimpan."

    updated_at = datetime.fromtimestamp(max(mtimes), tz=timezone.utc)
    updated_at += timedelta(hours=7)
    return f"Terakhir diperbarui: {updated_at.strftime('%d-%m-%Y %H:%M WIB')}"


@st.cache_data(show_spinner=False, max_entries=16)
def _cached_read_excel_file(path: str, mtime: int) -> pd.DataFrame:
    frame = pd.read_excel(path)
    frame.columns = [str(column).strip() for column in frame.columns]
    return frame


def _read_schedule_workbook() -> pd.DataFrame:
    if not os.path.exists(SCHEDULE_FILE):
        return pd.DataFrame(columns=["Kota", "Kecamatan"])
    try:
        return _cached_read_excel_file(SCHEDULE_FILE, _file_mtime(SCHEDULE_FILE)).copy()
    except Exception as exc:
        st.error(f"Gagal membaca {SCHEDULE_FILE}: {exc}")
        return pd.DataFrame(columns=["Kota", "Kecamatan"])


@st.cache_data(show_spinner=False, max_entries=16)
def _cached_read_json_file(path: str, mtime: int):
    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def load_schedule():
    frame = _read_schedule_workbook()
    flat_schedule = _flat_schedule_as_matrix(frame)
    return flat_schedule[0] if flat_schedule else frame


def past_schedule_changes(frame, details) -> list[str]:
    """Tanggal lampau (sebelum hari ini WIB) yang akan berubah bila disimpan."""
    today = _today_wib()

    def past(schedule_frame, schedule_details):
        flat = _flat_schedule_as_matrix(schedule_frame)
        if flat:
            schedule_frame = flat[0]
        return {
            key: _schedule_assignment_signature(item)
            for key, item in schedule_assignments_snapshot(schedule_frame, schedule_details).items()
            if parse_schedule_date(item["tanggal"]) < today
        }

    current_details = load_details()
    before = past(load_schedule(), current_details)
    after = past(
        load_schedule() if frame is None else frame,
        current_details if details is None else details,
    )
    return sorted(
        schedule_date_label(key.split(" ")[0])
        for key in set(before) | set(after)
        if before.get(key) != after.get(key)
    )


def _past_schedule_is_safe(frame, details) -> bool:
    changed = past_schedule_changes(frame, details)
    if changed:
        st.error(
            "Jadwal yang sudah lewat terkunci dan tidak bisa diubah: "
            + ", ".join(dict.fromkeys(changed))
        )
        return False
    return True


def freeze_past_schedule_details() -> int:
    """Simpan detail (termasuk brand) jadwal lampau agar tidak ikut master yang berubah."""
    stored = read_json(SCHEDULE_DETAIL_FILE, {})
    if not isinstance(stored, dict):
        return 0
    today = _today_wib()
    missing = {}
    for key, record in load_details().items():
        if not isinstance(record, dict):
            continue
        work_date = parse_schedule_date(str(key).split("|")[0].split(" ")[0])
        if work_date and work_date < today and stored.get(key) != record:
            missing[key] = record
    if missing:
        write_json_atomic(SCHEDULE_DETAIL_FILE, {**stored, **missing})
        st.cache_data.clear()
    return len(missing)


def save_schedule(frame):
    if not _past_schedule_is_safe(frame, None):
        return False
    try:
        write_dataframe_atomic(frame, SCHEDULE_FILE)
    except Exception as exc:
        st.error(f"Gagal menyimpan {SCHEDULE_FILE}: {exc}")
        return False
    _backup_schedule_change("Jadwal SPG")
    return True


def read_json(path, fallback):
    if os.path.exists(path):
        try:
            data = _cached_read_json_file(path, _file_mtime(path))
            if data is not None:
                return data
        except (OSError, ValueError, TypeError):
            pass
    return fallback


def load_details():
    details = read_json(SCHEDULE_DETAIL_FILE, {})
    details = (
        {
            key: dict(value) if isinstance(value, dict) else value
            for key, value in details.items()
        }
        if isinstance(details, dict)
        else {}
    )
    raw_schedule = _read_schedule_workbook()
    flat_schedule = _flat_schedule_as_matrix(raw_schedule)
    if flat_schedule:
        for key, record in flat_schedule[1].items():
            saved = details.get(key)
            if not isinstance(saved, dict):
                details[key] = record
            else:
                # For flat workbooks the Excel row is authoritative, including
                # its date and personnel. Preserve non-Excel metadata such as brands.
                for field, value in record.items():
                    if field == "brands":
                        saved.setdefault(field, value)
                    else:
                        saved[field] = value
    return details


def save_details(details):
    if not _past_schedule_is_safe(None, details):
        return False
    try:
        write_json_atomic(SCHEDULE_DETAIL_FILE, details)
    except (OSError, TypeError, ValueError) as exc:
        st.error(f"Gagal menyimpan detail jadwal: {exc}")
        return False
    _backup_schedule_change("Detail Jadwal SPG")
    return True



def save_schedule_with_details(frame, details, *, allow_historical_revision=False):
    """Commit Excel and JSON with a durable roll-forward journal and process lock."""
    try:
        recover_schedule_pair()
        if not allow_historical_revision and not _past_schedule_is_safe(frame, details):
            return False
        _commit_schedule_pair(frame, details)
    except Exception as exc:
        st.error(f"Gagal menyimpan jadwal dan detail: {exc}. Periksa jurnal pemulihan sebelum mencoba ulang.")
        return False
    _backup_schedule_change("Jadwal dan Detail SPG")
    return True

def team_mapping():
    defaults = {f"Team SPG {number}": f"Team SPG {number}" for number in range(1, 21)}
    if not os.path.exists(TEAM_NAMES_FILE):
        return defaults
    mapping = read_json(TEAM_NAMES_FILE, {})
    if isinstance(mapping, dict):
        defaults.update({key: str(mapping.get(key, key)).strip() for key in defaults})
    return defaults


def team_choices():
    teams = [team for team in team_mapping().values() if team]
    if teams and not all(re.fullmatch(r"Team SPG \d+", team, flags=re.IGNORECASE) for team in teams):
        return teams
    return get_schedule_team_names() or teams


def spg_choices():
    master_spgs = read_json(MASTER_SPG_FILE, DEFAULT_SPGS)
    if not isinstance(master_spgs, list):
        master_spgs = DEFAULT_SPGS

    choices = []
    seen = set()
    for value in master_spgs:
        name = clean_str_cell(value)
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            choices.append(name)
    return choices


def supervisi_choices(details=None):
    names = read_json(MASTER_SUPERVISI_FILE, [])
    if not isinstance(names, list):
        names = []
    choices = []
    seen = set()
    for name in names:
        cleaned = clean_str_cell(name)
        normalized = cleaned.casefold()
        if not cleaned or normalized == "-" or normalized in seen:
            continue
        seen.add(normalized)
        choices.append(cleaned)
    return sorted(choices, key=str.casefold)


def schedule_team_names(frame, date_cols):
    names = []
    seen = set()
    for _, row in frame.iterrows():
        for date_col in date_cols:
            value = row.get(date_col)
            if not is_active(value):
                continue
            name = str(value).strip()
            normalized = name.casefold()
            if normalized not in seen:
                seen.add(normalized)
                names.append(name)
    return names


def brands_for_team(team):
    all_brands = read_json(BRANDS_FILE, DEFAULT_BRANDS)
    if not isinstance(all_brands, list) or not all_brands:
        all_brands = DEFAULT_BRANDS
    allocations = read_json(TEAM_BRANDS_FILE, {})
    names_map = team_mapping()
    return resolve_team_allowed_brands(
        team_name=team,
        all_brands=all_brands,
        team_brands_map=allocations if isinstance(allocations, dict) else {},
        team_names_map=names_map,
        prefer_keyword_match=True,
    )


def vehicle_choices():
    vehicles = read_json(VEHICLES_FILE, DEFAULT_VEHICLES)
    if isinstance(vehicles, dict):
        vehicles = list(vehicles.values())
    if not isinstance(vehicles, list):
        vehicles = DEFAULT_VEHICLES
    cleaned = list(dict.fromkeys(str(vehicle).strip() for vehicle in vehicles if str(vehicle).strip()))
    return cleaned or DEFAULT_VEHICLES


@st.cache_data(ttl=3600, show_spinner=False)
def _cached_geo_districts(filename: str, mtime: float) -> list[str]:
    try:
        with open(filename, "r", encoding="utf-8") as file:
            geojson = json.load(file)
        districts = []
        for feature in geojson.get("features", []):
            props = feature.get("properties") or {}
            for col_name in ["nm_kecamatan", "KECAMATAN", "kecamatan", "Name", "NAME"]:
                val = props.get(col_name)
                if val is not None and str(val).strip():
                    districts.append(str(val).strip())
                    break
        if districts:
            return sorted(set(districts))
    except (OSError, ValueError, TypeError):
        pass
    return ["Tegalsari", "Wonokromo", "Rungkut", "Asemrowo", "Benowo"]


def get_geo_districts(city):
    filename = "Gresik.geojson" if city == "Gresik" else "Surabaya Barat.geojson"
    return _cached_geo_districts(filename, _file_mtime(filename))


def is_active(value):
    if pd.isna(value):
        return False
    return str(value).strip().lower() not in {"", "-", "nan", "none"}


SCHEDULE_DISPLAY_DATE_FORMAT = "%d-%m-%Y"


def parse_schedule_date(value):
    """Read Excel dates and legacy internal keys without month/day ambiguity."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (datetime, date, pd.Timestamp)):
        return value.date() if isinstance(value, datetime) else value
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        return None
    text = str(value).strip()
    if not text or text.casefold() in {"nan", "nat", "none", "-"}:
        return None
    # Existing matrix headers: YYYY-MM-DD 00:00:00; Excel: DD-MM-YYYY.
    for pattern, fmt in (
        (r"\d{4}-\d{1,2}-\d{1,2}(?:[ T]00:00:00)?", "%Y-%m-%d"),
        (r"\d{4}/\d{1,2}/\d{1,2}", "%Y/%m/%d"),
        (r"\d{1,2}-\d{1,2}-\d{4}", "%d-%m-%Y"),
        (r"\d{1,2}/\d{1,2}/\d{4}", "%d/%m/%Y"),
    ):
        if re.fullmatch(pattern, text):
            try:
                return datetime.strptime(text[:10] if fmt == "%Y-%m-%d" else text, fmt).date()
            except ValueError:
                return None
    return None


def schedule_date_label(value):
    parsed = parse_schedule_date(value)
    return parsed.strftime(SCHEDULE_DISPLAY_DATE_FORMAT) if parsed else ""


def clean_str_cell(value) -> str:
    if pd.isna(value):
        return ""
    text = str(value).strip()
    return "" if text.casefold() in {"nan", "none"} else text


def date_column(value):
    return pd.Timestamp(value).strftime("%Y-%m-%d 00:00:00")


def assignment_key(work_date, city, district):
    normalized_city = str(city).strip().casefold()
    normalized_district = str(district).strip().casefold()
    return f"{date_column(work_date)}|{normalized_city}|{normalized_district}"


def _flat_schedule_as_matrix(frame):
    if frame is None or frame.empty:
        return None

    column_map = {str(column).strip().casefold(): column for column in frame.columns}
    if not FLAT_SCHEDULE_REQUIRED_COLS.issubset(column_map):
        return None

    locations = {}
    date_columns = set()
    details = {}
    for _, row in frame.iterrows():
        work_date = parse_schedule_date(row.get(column_map["tanggal"]))
        team = clean_str_cell(row.get(column_map["nama team"]))
        city = clean_str_cell(row.get(column_map["kota"]))
        district = clean_str_cell(row.get(column_map["sektor"]))
        if work_date is None:
            raise ValueError(f"Tanggal Excel tidak valid: {row.get(column_map['tanggal'])!r}. Gunakan DD-MM-YYYY.")
        if not team or not city or not district:
            raise ValueError("Baris jadwal Excel wajib berisi Nama Team, Kota, dan Sektor.")

        date_col = date_column(work_date)
        date_columns.add(date_col)
        location_key = (city.casefold(), district.casefold())
        location = locations.setdefault(
            location_key,
            {"Kota": city, "Kecamatan": district},
        )
        location[date_col] = team

        details[assignment_key(work_date, city, district)] = {
            "tanggal": work_date.strftime("%Y-%m-%d"),
            "kota": city,
            "kecamatan": district,
            "team": team,
            "spg_1": clean_str_cell(row.get(column_map["nama spg 1"])),
            "spg_2": clean_str_cell(row.get(column_map["nama spg 2"])),
            "supervisi": clean_str_cell(row.get(column_map["nama supervisi"])),
            "vehicle": clean_str_cell(row.get(column_map["kendaraan / plat nomor"])),
            "brands": brands_for_team(team),
        }

    ordered_dates = sorted(date_columns)
    matrix = pd.DataFrame(
        list(locations.values()),
        columns=["Kota", "Kecamatan", *ordered_dates],
    )
    return matrix, details


def assignment_details(details, work_date, city, district, team):
    saved = details.get(assignment_key(work_date, city, district), {})
    saved = saved if isinstance(saved, dict) else {}
    return {
        "team": team,
        "spg_1": str(saved.get("spg_1", "")),
        "spg_2": str(saved.get("spg_2", "")),
        "supervisi": str(saved.get("supervisi", "")),
        "vehicle": str(saved.get("vehicle", "")),
        "brands": saved.get("brands", []) if isinstance(saved.get("brands", []), list) else [],
    }


def schedule_assignments_snapshot(schedule, details) -> dict:
    """Return active assignments in a stable form for before/after auditing."""
    if schedule is None or schedule.empty:
        return {}

    frame = schedule.copy()
    city_col, district_col = find_meta_columns(frame)
    date_columns = [
        column
        for column in frame.columns
        if column not in {city_col, district_col}
        and parse_schedule_date(column) is not None
    ]
    assignments = {}
    for _, row in frame.iterrows():
        city = clean_str_cell(row.get(city_col, ""))
        district = clean_str_cell(row.get(district_col, ""))
        if not city or not district:
            continue
        for date_col in date_columns:
            team = clean_str_cell(row.get(date_col, ""))
            if not is_active(team):
                continue
            work_date = parse_schedule_date(date_col)
            saved = assignment_details(details, work_date, city, district, team)
            assignments[assignment_key(work_date, city, district)] = {
                "tanggal": work_date.isoformat(),
                "kota": city,
                "kecamatan": district,
                "team": team,
                "spg_1": clean_str_cell(saved["spg_1"]),
                "spg_2": clean_str_cell(saved["spg_2"]),
                "supervisi": clean_str_cell(saved["supervisi"]),
                "vehicle": clean_str_cell(saved["vehicle"]),
                "brands": [
                    clean_str_cell(brand)
                    for brand in saved["brands"]
                    if clean_str_cell(brand)
                ],
            }
    return assignments


def _schedule_assignment_signature(assignment: dict) -> tuple:
    fields = (
        "tanggal",
        "kota",
        "kecamatan",
        "team",
        "spg_1",
        "spg_2",
        "supervisi",
        "vehicle",
    )
    scalar_values = tuple(
        str(assignment.get(field, "")).strip().casefold() for field in fields
    )
    brands = tuple(
        sorted(
            str(brand).strip().casefold()
            for brand in assignment.get("brands", [])
            if str(brand).strip()
        )
    )
    return (*scalar_values, brands)


def _schedule_audit_local_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone(timedelta(hours=7)))


def build_schedule_audit_events(
    before: dict,
    after: dict,
    actor: str = "Admin",
    changed_at: str | None = None,
) -> list[dict]:
    """Build auditable additions, removals, and replacements without mutating inputs."""
    timestamp = changed_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    events = []
    for key in sorted(set(before) | set(after)):
        previous = before.get(key)
        current = after.get(key)
        if previous is None:
            action = "added"
        elif current is None:
            action = "removed"
        elif _schedule_assignment_signature(previous) != _schedule_assignment_signature(current):
            action = "updated"
        else:
            continue
        events.append(
            {
                "id": uuid.uuid4().hex,
                "changed_at": timestamp,
                "actor": str(actor or "Admin"),
                "action": action,
                "before": previous,
                "after": current,
            }
        )
    return events


def load_schedule_audit() -> list[dict]:
    if not os.path.exists(SCHEDULE_AUDIT_FILE):
        return []
    events = _cached_read_json_file(
        SCHEDULE_AUDIT_FILE,
        _file_mtime(SCHEDULE_AUDIT_FILE),
    )
    if not isinstance(events, list):
        raise ValueError("Format log perubahan jadwal harus berupa daftar.")
    return [event for event in events if isinstance(event, dict)]


def record_schedule_audit(before: dict, after: dict, actor: str = "Admin") -> int:
    events = build_schedule_audit_events(before, after, actor=actor)
    if not events:
        return 0
    write_json_atomic(SCHEDULE_AUDIT_FILE, [*load_schedule_audit(), *events])
    _backup_schedule_change("Log Perubahan Jadwal")
    return len(events)


def _record_schedule_audit_safely(before: dict, after: dict) -> None:
    try:
        record_schedule_audit(before, after, actor="Admin")
    except (OSError, TypeError, ValueError) as exc:
        st.warning(f"Jadwal tersimpan, tetapi log perubahan gagal disimpan: {exc}")


def _assignment_summary(assignment: dict | None) -> str:
    if not assignment:
        return "—"
    spg = " & ".join(
        name for name in (assignment.get("spg_1"), assignment.get("spg_2")) if name
    ) or "—"
    brands = ", ".join(assignment.get("brands", [])) or "—"
    return (
        f"Team: {assignment.get('team') or '—'}; SPG: {spg}; "
        f"Supervisi: {assignment.get('supervisi') or '—'}; "
        f"Plat: {assignment.get('vehicle') or '—'}; Brand: {brands}"
    )


def render_schedule_audit() -> None:
    st.markdown("## 🕘 Log Perubahan Jadwal SPG & Supervisi")
    st.caption(
        "Riwayat perubahan mulai dari fitur ini diterapkan. Akun admin saat ini "
        "menggunakan kata sandi bersama, jadi log hanya dapat mengidentifikasi "
        "peran Admin, bukan nama operator tertentu."
    )
    try:
        audit_events = load_schedule_audit()
    except (OSError, TypeError, ValueError) as exc:
        st.error(f"Gagal membaca log perubahan jadwal: {exc}")
        return
    events = sorted(
        audit_events,
        key=lambda event: str(event.get("changed_at", "")),
        reverse=True,
    )
    if not events:
        st.info("Belum ada perubahan jadwal yang tercatat.")
        return

    event_dates = []
    for event in events:
        try:
            event_dates.append(
                _schedule_audit_local_datetime(event.get("changed_at", "")).date()
            )
        except (TypeError, ValueError):
            continue
    earliest = min(event_dates) if event_dates else date.today()
    latest = max(event_dates) if event_dates else date.today()
    col_start, col_end, col_action = st.columns(3)
    with col_start:
        start_date = st.date_input(
            "Perubahan dari",
            value=earliest,
            key="schedule_audit_start",
            format="DD-MM-YYYY",
        )
    with col_end:
        end_date = st.date_input(
            "Sampai",
            value=latest,
            key="schedule_audit_end",
            format="DD-MM-YYYY",
        )
    with col_action:
        action_labels = {
            "Semua perubahan": "",
            "Ditambahkan": "added",
            "Diubah": "updated",
            "Dihapus": "removed",
        }
        selected_action = st.selectbox(
            "Jenis perubahan",
            list(action_labels),
            key="schedule_audit_action",
        )
    spg_query = st.text_input(
        "Cari nama SPG atau Supervisi",
        key="schedule_audit_personnel",
    ).strip().casefold()
    if start_date > end_date:
        st.warning("Tanggal mulai harus sebelum atau sama dengan tanggal akhir.")
        return

    filtered = []
    for event in events:
        try:
            changed_date = _schedule_audit_local_datetime(
                event.get("changed_at", "")
            ).date()
        except (TypeError, ValueError):
            continue
        if not start_date <= changed_date <= end_date:
            continue
        if action_labels[selected_action] and event.get("action") != action_labels[selected_action]:
            continue
        if spg_query:
            people = []
            for side in ("before", "after"):
                assignment = event.get(side)
                if isinstance(assignment, dict):
                    people.extend(
                        str(assignment.get(field, ""))
                        for field in ("spg_1", "spg_2", "supervisi")
                    )
            if not any(spg_query in person.casefold() for person in people):
                continue
        filtered.append(event)

    st.caption(f"{len(filtered)} perubahan ditemukan.")
    if not filtered:
        st.info("Tidak ada perubahan yang sesuai dengan filter.")
        return

    action_names = {"added": "Ditambahkan", "updated": "Diubah", "removed": "Dihapus"}
    rows = []
    for event in filtered:
        before = event.get("before") or {}
        after = event.get("after") or {}
        record = after or before
        try:
            changed_at = _schedule_audit_local_datetime(event.get("changed_at", ""))
            timestamp_label = changed_at.strftime("%d-%m-%Y %H:%M WIB")
        except (TypeError, ValueError):
            timestamp_label = str(event.get("changed_at", ""))
        rows.append(
            {
                "Waktu": timestamp_label,
                "Tanggal kerja": schedule_date_label(record.get("tanggal")) or "—",
                "Kota / Sektor": " · ".join(
                    value
                    for value in (record.get("kota", ""), record.get("kecamatan", ""))
                    if value
                ),
                "Aksi": action_names.get(event.get("action"), event.get("action", "")),
                "Sebelum": _assignment_summary(before),
                "Sesudah": _assignment_summary(after),
                "Operator": event.get("actor", "Admin"),
            }
        )
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)


def get_scheduled_vehicles(schedule_rows, work_date):
    if schedule_rows is None or schedule_rows.empty:
        return []

    details = load_details()
    vehicles = {}
    for _, row in schedule_rows.iterrows():
        saved = details.get(
            assignment_key(work_date, row.get("Kota", ""), row.get("Kecamatan", "")),
            {},
        )
        if not isinstance(saved, dict):
            continue
        assigned = saved.get("vehicle", "")
        if not isinstance(assigned, str):
            continue
        assigned = assigned.strip()
        if assigned.casefold() not in {"", "-", "nan", "none"}:
            vehicles.setdefault(assigned.casefold(), assigned)

    return sorted(vehicles.values(), key=str.casefold)


def get_scheduled_personnel_for_team(
    team_name: str,
    work_date,
    selected_kecamatan: str = "",
) -> dict:
    return _cached_scheduled_personnel_for_team(
        team_name,
        work_date,
        selected_kecamatan,
        _file_mtime(SCHEDULE_DETAIL_FILE),
        _file_mtime(SCHEDULE_FILE),
        _file_mtime(TEAM_NAMES_FILE),
        _file_mtime(TEAM_BRANDS_FILE),
        _file_mtime(BRANDS_FILE),
    )


@st.cache_data(show_spinner=False)
def _cached_scheduled_personnel_for_team(
    team_name: str,
    work_date,
    selected_kecamatan: str,
    details_mtime: int,
    schedule_mtime: int,
    team_names_mtime: int,
    team_brands_mtime: int,
    brands_mtime: int,
) -> dict:
    """
    Mengambil data Supervisi, SPG 1, SPG 2, Plat Kendaraan, dan Brand dari jadwal_spg_detail.json
    berdasarkan nama team dan tanggal kerja (serta opsional kecamatan/sektor).
    """
    details = load_details()
    date_prefix = date_column(work_date)[:10]
    target_team = " ".join(str(team_name or "").strip().split()).casefold()
    target_kec = str(selected_kecamatan or "").strip().casefold()

    matches = []
    for key, item in details.items():
        if not isinstance(item, dict):
            continue
        if not str(key).startswith(date_prefix):
            continue
        item_team = " ".join(str(item.get("team", "")).strip().split()).casefold()
        if item_team != target_team:
            continue
        item_kec = str(item.get("kecamatan", "")).strip()
        if target_kec and item_kec.casefold() != target_kec:
            continue
        matches.append(item)

    if not matches:
        return {
            "found": False,
            "supervisi": [],
            "spg_1": [],
            "spg_2": [],
            "spg_all": [],
            "vehicles": [],
            "brands": brands_for_team(team_name),
            "records": [],
        }

    spv_list = list(dict.fromkeys(str(m.get("supervisi", "")).strip() for m in matches if str(m.get("supervisi", "")).strip()))
    spg1_list = list(dict.fromkeys(str(m.get("spg_1", "")).strip() for m in matches if str(m.get("spg_1", "")).strip()))
    spg2_list = list(dict.fromkeys(str(m.get("spg_2", "")).strip() for m in matches if str(m.get("spg_2", "")).strip()))
    spg_all = list(dict.fromkeys(spg1_list + spg2_list))
    vehicles = list(
        dict.fromkeys(
            str(m.get("vehicle", "")).strip()
            for m in matches
            if str(m.get("vehicle", "")).strip().casefold() not in {"", "-", "nan", "none"}
        )
    )
    brands = matches[0].get("brands") or brands_for_team(team_name)

    return {
        "found": True,
        "supervisi": spv_list,
        "spg_1": spg1_list,
        "spg_2": spg2_list,
        "spg_all": spg_all,
        "vehicles": vehicles,
        "brands": brands,
        "records": matches,
    }


def get_scheduled_spg_names() -> list[str]:
    names = []
    seen = set()
    for record in load_details().values():
        if not isinstance(record, dict):
            continue
        for field in ("spg_1", "spg_2"):
            name = clean_str_cell(record.get(field, ""))
            if name and name.casefold() not in seen:
                seen.add(name.casefold())
                names.append(name)
    return names


def parse_flat_schedule_header(column):
    label = str(column).strip()
    lowered = label.casefold()
    kind = "team"
    if "kendaraan" in lowered or "plat" in lowered:
        kind = "vehicle"
        label = re.sub(r"(kendaraan|plat(?:\s*(?:nomor|nomer))?)", "", label, flags=re.IGNORECASE)
    elif "nama team" in lowered:
        label = re.sub(r"nama\s*team", "", label, flags=re.IGNORECASE)
    label = label.strip(" -|:_/")
    return parse_schedule_date(label), kind


def _parse_flat_row_schedule_upload(uploaded_file):
    """
    Parser khusus format tabel baru (`Jadwal SPG AA_2.xlsx`):
    Tanggal | Nama Team | Nama SPG 1 | Nama SPG 2 | Nama Supervisi | Kendaraan / Plat Nomor | Kota | Sektor
    """
    uploaded_file.seek(0)
    raw_df = pd.read_excel(uploaded_file)
    col_map = {str(c).strip().casefold(): c for c in raw_df.columns}

    if not FLAT_SCHEDULE_REQUIRED_COLS.issubset(set(col_map.keys())):
        return None

    date_col_src = col_map["tanggal"]
    team_col_src = col_map["nama team"]
    spg1_col_src = col_map["nama spg 1"]
    spg2_col_src = col_map["nama spg 2"]
    spv_col_src = col_map["nama supervisi"]
    plat_col_src = col_map["kendaraan / plat nomor"]
    kota_col_src = col_map["kota"]
    sektor_col_src = col_map["sektor"]

    location_order = []
    location_meta = {}
    date_order = []
    assignments_grid = {}
    uploaded_details = {}
    uploaded_vehicles = {}
    uploaded_spgs = []
    master_spgs = spg_choices()
    master_supervisors = supervisi_choices()
    spg_lookup = {name.casefold(): name for name in master_spgs}
    supervisor_lookup = {name.casefold(): name for name in master_supervisors}

    for idx, row in raw_df.iterrows():
        row_num = idx + 2
        raw_date = row.get(date_col_src)
        team = clean_str_cell(row.get(team_col_src))
        spg1_input = clean_str_cell(row.get(spg1_col_src))
        spg2_input = clean_str_cell(row.get(spg2_col_src))
        spv_input = clean_str_cell(row.get(spv_col_src))
        spg1_input = "" if spg1_input == "-" else spg1_input
        spg2_input = "" if spg2_input == "-" else spg2_input
        spv_input = "" if spv_input == "-" else spv_input
        for field_label, input_name, lookup in (
            ("Nama SPG 1", spg1_input, spg_lookup),
            ("Nama SPG 2", spg2_input, spg_lookup),
            ("Nama Supervisi", spv_input, supervisor_lookup),
        ):
            if input_name and input_name.casefold() not in lookup:
                return None, None, None, None, None, None, (
                    f"Baris {row_num}: {field_label} '{input_name}' tidak terdaftar "
                    "di Master Data."
                )
        spg1 = spg_lookup.get(spg1_input.casefold(), "") if spg1_input else ""
        spg2 = spg_lookup.get(spg2_input.casefold(), "") if spg2_input else ""
        spv = supervisor_lookup.get(spv_input.casefold(), "") if spv_input else ""
        plat = clean_str_cell(row.get(plat_col_src))
        kota = clean_str_cell(row.get(kota_col_src))
        sektor = clean_str_cell(row.get(sektor_col_src))

        if not any([pd.notna(raw_date), team, spg1, spg2, spv, plat, kota, sektor]):
            continue

        # Strict day-month-year interpretation for workbook text values.
        work_date = parse_schedule_date(raw_date)
        if work_date is None:
            return None, None, None, None, None, None, f"Baris {row_num}: Format Tanggal tidak valid ({raw_date})."
        if not team or not kota or not sektor:
            return None, None, None, None, None, None, (
                f"Baris {row_num}: Kolom Nama Team, Kota, dan Sektor wajib diisi."
            )

        d_col = date_column(work_date)
        if d_col not in date_order:
            date_order.append(d_col)

        loc_key = (kota.casefold(), sektor.casefold())
        if loc_key not in location_meta:
            location_meta[loc_key] = (kota, sektor)
            location_order.append(loc_key)

        a_key = assignment_key(work_date, kota, sektor)
        if a_key in uploaded_details:
            return None, None, None, None, None, None, (
                f"Baris {row_num}: Duplikat jadwal pada tanggal {work_date.strftime('%d-%m-%Y')} "
                f"di {kota} - {sektor}."
            )

        assignments_grid[(loc_key, d_col)] = team
        vehicle_val = plat if plat and plat != "-" else "-"
        uploaded_vehicles[a_key] = vehicle_val if vehicle_val != "-" else ""

        if spg1:
            uploaded_spgs.append(spg1)
        if spg2:
            uploaded_spgs.append(spg2)

        uploaded_details[a_key] = {
            "tanggal": work_date.strftime("%Y-%m-%d"),
            "kota": kota,
            "kecamatan": sektor,
            "team": team,
            "spg_1": spg1,
            "spg_2": spg2,
            "supervisi": spv,
            "vehicle": vehicle_val if vehicle_val != "-" else "",
            "brands": brands_for_team(team),
        }

    if not uploaded_details:
        return None, None, None, None, None, None, "File Excel tidak memiliki baris jadwal yang aktif."

    date_order.sort()
    matrix_rows = []
    for loc_key in location_order:
        kota_val, sektor_val = location_meta[loc_key]
        row_dict = {"Kota": kota_val, "Kecamatan": sektor_val}
        for d_col in date_order:
            row_dict[d_col] = assignments_grid.get((loc_key, d_col), "-")
        matrix_rows.append(row_dict)

    matrix_df = pd.DataFrame(matrix_rows, columns=["Kota", "Kecamatan", *date_order])
    extra_payload = {
        "format": "flat_personnel",
        "details": uploaded_details,
        "spgs": uploaded_spgs,
    }
    return matrix_df, "Kota", "Kecamatan", date_order, uploaded_vehicles, extra_payload, None


def validate_schedule_upload(uploaded_file):
    try:
        uploaded_file.seek(0)
        head_df = pd.read_excel(uploaded_file, nrows=1)
        head_cols = {str(c).strip().casefold() for c in head_df.columns}
        if FLAT_SCHEDULE_REQUIRED_COLS.issubset(head_cols):
            return _parse_flat_row_schedule_upload(uploaded_file)

        uploaded_file.seek(0)
        raw = pd.read_excel(uploaded_file, header=None)
    except Exception as exc:
        return None, None, None, None, None, None, f"File Excel tidak dapat dibaca: {exc}"
    if raw.empty or len(raw.index) < 2:
        return None, None, None, None, None, None, "File tidak memiliki header dan data jadwal."

    header = raw.iloc[0]
    normalized_header = {
        index: str(value).strip().casefold()
        for index, value in header.items()
        if not pd.isna(value)
    }
    city_index = next((i for i, value in normalized_header.items() if "kota" in value), None)
    district_index = next((i for i, value in normalized_header.items() if "kecamatan" in value or "sektor" in value), None)
    if city_index is None or district_index is None or city_index == district_index:
        return None, None, None, None, None, None, "File harus memiliki kolom Kota dan Kecamatan/Sektor."

    subheader = raw.iloc[1]
    subheader_labels = {
        index: str(value).strip().casefold()
        for index, value in subheader.items()
        if not pd.isna(value)
    }
    team_indexes = {}
    vehicle_indexes = {}
    raw_has_two_header_rows = True
    for index, value in header.items():
        work_date = parse_schedule_date(value)
        if work_date is None:
            continue
        date_key = date_column(work_date)
        label = subheader_labels.get(index, "")
        if "kendaraan" in label or "plat" in label:
            return None, None, None, None, None, None, "Kolom tanggal harus berada di atas kolom Nama Team."
        team_index = index
        vehicle_index = None
        if "nama team" in label:
            vehicle_label = subheader_labels.get(index + 1, "")
            if "kendaraan" in vehicle_label or "plat" in vehicle_label:
                vehicle_index = index + 1
        if date_key in team_indexes:
            return None, None, None, None, None, None, f"Tanggal {date_key[:10]} muncul lebih dari sekali."
        team_indexes[date_key] = team_index
        if vehicle_index is not None:
            vehicle_indexes[date_key] = vehicle_index

    has_team_subheaders = any("nama team" in label for label in subheader_labels.values())
    if not team_indexes or not has_team_subheaders:
        uploaded_file.seek(0)
        try:
            frame = pd.read_excel(uploaded_file)
        except Exception as exc:
            return None, None, None, None, None, None, f"File Excel tidak dapat dibaca: {exc}"
        frame.columns = [str(column).strip() for column in frame.columns]
        if not len(frame.columns) or any(not column for column in frame.columns):
            return None, None, None, None, None, None, "File harus memiliki nama kolom yang valid."
        if len(set(frame.columns)) != len(frame.columns):
            return None, None, None, None, None, None, "Nama kolom pada file tidak boleh duplikat."
        city_col = next((col for col in frame.columns if "kota" in col.lower()), None)
        district_col = next((col for col in frame.columns if "kecamatan" in col.lower() or "sektor" in col.lower()), None)
        if not city_col or not district_col or city_col == district_col:
            return None, None, None, None, None, None, "File harus memiliki kolom Kota dan Kecamatan."

        team_columns = {}
        vehicle_indexes = {}
        for col in frame.columns:
            if col in {city_col, district_col}:
                continue
            work_date, column_kind = parse_flat_schedule_header(col)
            if work_date is None:
                return None, None, None, None, None, None, (
                    f"Kolom '{col}' bukan tanggal jadwal atau kolom kendaraan bertanggal yang valid."
                )
            date_key = date_column(work_date)
            target_columns = vehicle_indexes if column_kind == "vehicle" else team_columns
            if date_key in target_columns:
                column_label = "kendaraan/plat" if column_kind == "vehicle" else "nama team"
                return None, None, None, None, None, None, (
                    f"Kolom {column_label} untuk tanggal {date_key[:10]} muncul lebih dari sekali."
                )
            target_columns[date_key] = col
        missing_team_dates = sorted(set(vehicle_indexes) - set(team_columns))
        if missing_team_dates:
            return None, None, None, None, None, None, (
                f"Kolom kendaraan tidak memiliki kolom Nama Team untuk tanggal {missing_team_dates[0][:10]}."
            )
        if not team_columns:
            return None, None, None, None, None, None, "File harus memiliki kolom tanggal dan Nama Team."

        team_indexes = team_columns
        raw = frame
        raw_city_col, raw_district_col = city_col, district_col
        frame = frame[[city_col, district_col, *team_columns.values()]].rename(
            columns={
                city_col: "Kota",
                district_col: "Kecamatan",
                **{column: date_key for date_key, column in team_columns.items()},
            }
        )
        city_col, district_col = "Kota", "Kecamatan"
        date_cols = [date_key for date_key in team_indexes]
        multi_header = bool(vehicle_indexes)
        raw_has_two_header_rows = False
    else:
        city_col, district_col = "Kota", "Kecamatan"
        date_cols = list(team_indexes)
        raw_city_col, raw_district_col = city_index, district_index
        multi_header = True
        rows = []
        for _, source_row in raw.iloc[2:].iterrows():
            row = {
                city_col: source_row.get(raw_city_col),
                district_col: source_row.get(raw_district_col),
            }
            for date_key, team_index in team_indexes.items():
                row[date_key] = source_row.get(team_index)
            rows.append(row)
        frame = pd.DataFrame(rows, columns=[city_col, district_col, *date_cols])

    seen_locations = set()
    for _, row in frame.iterrows():
        has_assignment = any(is_active(row.get(column)) for column in date_cols)
        city = str(row.get(city_col, "")).strip()
        district = str(row.get(district_col, "")).strip()
        if not has_assignment and not city and not district:
            continue
        if not city or city.casefold() in {"nan", "none"} or not district or district.casefold() in {"nan", "none"}:
            if not has_assignment:
                continue
            return None, None, None, None, None, None, "Setiap baris jadwal aktif harus memiliki Kota dan Kecamatan."
        location = (city.casefold(), district.casefold())
        if location in seen_locations:
            return None, None, None, None, None, None, f"Lokasi {city} / {district} muncul lebih dari sekali."
        seen_locations.add(location)

    uploaded_vehicles = {}
    if multi_header:
        source_rows = raw.iloc[2:].iterrows() if raw_has_two_header_rows else raw.iterrows()
        for _, source_row in source_rows:
            city = str(source_row.get(raw_city_col, "")).strip()
            district = str(source_row.get(raw_district_col, "")).strip()
            if not city or not district or city.casefold() == "nan" or district.casefold() == "nan":
                continue
            for date_key, team_column in team_indexes.items():
                if not is_active(source_row.get(team_column)):
                    continue
                vehicle_column = vehicle_indexes.get(date_key)
                if vehicle_column is None:
                    continue
                vehicle = source_row.get(vehicle_column)
                uploaded_vehicles[assignment_key(parse_schedule_date(date_key), city, district)] = (
                    "" if pd.isna(vehicle) else str(vehicle).strip()
                )

    return frame, city_col, district_col, date_cols, uploaded_vehicles, {"format": "matrix"}, None


def retain_matching_schedule_details(details, frame, city_col, district_col, date_cols):
    assignments = {}
    for _, row in frame.iterrows():
        city = str(row.get(city_col, "")).strip()
        district = str(row.get(district_col, "")).strip()
        if not city or not district:
            continue
        for date_col in date_cols:
            team = row.get(date_col)
            if not is_active(team):
                continue
            work_date = parse_schedule_date(date_col)
            if work_date is not None:
                assignments[assignment_key(work_date, city, district)] = str(team).strip()

    retained = {}
    for key, saved in details.items():
        team = assignments.get(key)
        if team is None:
            continue
        saved_team = saved.get("team") if isinstance(saved, dict) else None
        if saved_team and str(saved_team).strip().casefold() != team.casefold():
            continue
        retained[key] = saved
    return retained


@st.cache_data(show_spinner=False)
def _cached_build_schedule_excel(
    sched_mtime: float,
    details_mtime: float,
    city_col: str,
    district_col: str,
) -> bytes:
    schedule = load_schedule()
    details = load_details()
    date_cols = [
        column
        for column in schedule.columns
        if column not in {city_col, district_col} and parse_schedule_date(column) is not None
    ]
    export_rows = []
    for _, source_row in schedule.iterrows():
        city = str(source_row.get(city_col, "")).strip()
        district = str(source_row.get(district_col, "")).strip()
        for column in date_cols:
            team = source_row.get(column, "")
            if not is_active(team):
                continue
            work_date = parse_schedule_date(column)
            saved = details.get(assignment_key(work_date, city, district), {})
            saved = saved if isinstance(saved, dict) else {}
            export_rows.append({
                "Tanggal": work_date.strftime("%d-%m-%Y"),
                "Nama Team": str(team).strip(),
                "Nama SPG 1": saved.get("spg_1", ""),
                "Nama SPG 2": saved.get("spg_2", ""),
                "Nama Supervisi": saved.get("supervisi", ""),
                "Kendaraan / Plat Nomor": saved.get("vehicle", ""),
                "Kota": city,
                "Sektor": district,
            })

    cols = [
        "Tanggal", "Nama Team", "Nama SPG 1", "Nama SPG 2",
        "Nama Supervisi", "Kendaraan / Plat Nomor", "Kota", "Sektor",
    ]
    df_export = pd.DataFrame(export_rows, columns=cols)
    if not df_export.empty:
        df_export = df_export.sort_values(by=["Tanggal", "Kota", "Sektor"]).reset_index(drop=True)

    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df_export.to_excel(writer, sheet_name="Sheet1", index=False)
        ws = writer.sheets["Sheet1"]
        for row_idx in range(2, len(df_export) + 2):
            ws.cell(row=row_idx, column=1).number_format = "@"
    return buffer.getvalue()


def build_schedule_excel(schedule, details, city_col, district_col):
    """Mengekspor jadwal aktif dalam format tabel datar lengkap (Tanggal, Team, SPG 1, SPG 2, Supervisi, Plat, Kota, Sektor)."""
    return _cached_build_schedule_excel(
        _file_mtime(SCHEDULE_FILE),
        _file_mtime(SCHEDULE_DETAIL_FILE),
        city_col,
        district_col,
    )


@st.cache_data(show_spinner=False)
def _cached_build_schedule_template_excel(
    week_start_iso: str,
    teams_tuple: tuple,
    vehicles_tuple: tuple,
) -> bytes:
    week_start = date.fromisoformat(week_start_iso)
    workdays = [week_start + timedelta(days=offset) for offset in range(5)]
    teams = list(teams_tuple)
    vehicles = list(vehicles_tuple)

    sample_rows = []
    for workday in workdays:
        for team in teams[:4]:
            sample_rows.append({
                "Tanggal": workday.strftime("%d-%m-%Y"),
                "Nama Team": team,
                "Nama SPG 1": "",
                "Nama SPG 2": "",
                "Nama Supervisi": "",
                "Kendaraan / Plat Nomor": vehicles[0] if vehicles else "",
                "Kota": "Surabaya",
                "Sektor": "",
            })

    cols = [
        "Tanggal", "Nama Team", "Nama SPG 1", "Nama SPG 2",
        "Nama Supervisi", "Kendaraan / Plat Nomor", "Kota", "Sektor",
    ]
    df_tpl = pd.DataFrame(sample_rows, columns=cols)

    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df_tpl.to_excel(writer, sheet_name="Sheet1", index=False)
        workbook = writer.book
        master_sheet = workbook.create_sheet("Master")
        master_sheet["A1"] = "Nama Team"
        master_sheet["B1"] = "Plat Kendaraan"
        for row_number, team in enumerate(teams, start=2):
            master_sheet.cell(row=row_number, column=1, value=team)
        for row_number, vehicle in enumerate(vehicles, start=2):
            master_sheet.cell(row=row_number, column=2, value=vehicle)
        master_sheet.sheet_state = "hidden"

        ws = writer.sheets["Sheet1"]
        ws.freeze_panes = "A2"
        widths = [14, 22, 18, 18, 18, 22, 14, 20]
        for idx, width in enumerate(widths, start=1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = width
        for row_idx in range(2, len(df_tpl) + 2):
            ws.cell(row=row_idx, column=1).number_format = "@"

        last_row = max(50, len(df_tpl) + 1)
        team_last_row = max(2, len(teams) + 1)
        vehicle_last_row = max(2, len(vehicles) + 1)
        team_validation = openpyxl.worksheet.datavalidation.DataValidation(
            type="list",
            formula1=f'=INDIRECT("\'Master\'!$A$2:$A${team_last_row}")',
            allow_blank=True,
        )
        vehicle_validation = openpyxl.worksheet.datavalidation.DataValidation(
            type="list",
            formula1=f'=INDIRECT("\'Master\'!$B$2:$B${vehicle_last_row}")',
            allow_blank=True,
        )
        ws.add_data_validation(team_validation)
        ws.add_data_validation(vehicle_validation)
        team_validation.add(f"B2:B{last_row}")
        vehicle_validation.add(f"F2:F{last_row}")

    return output.getvalue()


def build_schedule_template_excel(week_anchor):
    """Membuat template Excel format baru lengkap dengan dropdown Master Team dan Plat Kendaraan."""
    week_start = week_anchor - timedelta(days=week_anchor.weekday())
    return _cached_build_schedule_template_excel(
        week_start.isoformat(),
        tuple(team_choices()),
        tuple(vehicle_choices()),
    )


def build_schedule_preview(frame, details, city_col, district_col, date_cols, uploaded_vehicles, extra_payload=None):
    if isinstance(extra_payload, dict) and extra_payload.get("format") == "flat_personnel":
        flat_details = extra_payload.get("details", {})
        preview_rows = []
        for _, item in flat_details.items():
            preview_rows.append({
                "Tanggal": schedule_date_label(item.get("tanggal", "")),
                "Nama Team": item.get("team", ""),
                "Nama SPG 1": item.get("spg_1", "") or "-",
                "Nama SPG 2": item.get("spg_2", "") or "-",
                "Nama Supervisi": item.get("supervisi", "") or "-",
                "Kendaraan / Plat Nomor": item.get("vehicle", "") or "-",
                "Kota": item.get("kota", ""),
                "Sektor": item.get("kecamatan", ""),
                "Rokok (Otomatis)": ", ".join(item.get("brands", [])),
            })
        df_prev = pd.DataFrame(preview_rows)
        if not df_prev.empty:
            df_prev = df_prev.assign(_sort_date=df_prev["Tanggal"].map(parse_schedule_date))
            df_prev = df_prev.sort_values(by=["_sort_date", "Kota", "Sektor"]).drop(columns="_sort_date").reset_index(drop=True)
        return df_prev

    preview_rows = []
    preview_columns = [city_col, district_col]
    for date_col in date_cols:
        work_date = parse_schedule_date(date_col)
        date_label = work_date.strftime("%d-%m-%Y") if work_date else str(date_col)
        preview_columns.extend(
            [f"{date_label} - Nama Team", f"{date_label} - Kendaraan / Plat Nomor"]
        )

    for _, source_row in frame.iterrows():
        city = source_row.get(city_col, "")
        district = source_row.get(district_col, "")
        preview_row = {city_col: city, district_col: district}
        for date_col in date_cols:
            work_date = parse_schedule_date(date_col)
            team = source_row.get(date_col, "")
            key = assignment_key(work_date, city, district) if work_date else None
            saved = details.get(key, {}) if key else {}
            vehicle = uploaded_vehicles.get(key) if key in uploaded_vehicles else (
                saved.get("vehicle", "") if isinstance(saved, dict) else ""
            )
            date_label = work_date.strftime("%d-%m-%Y") if work_date else str(date_col)
            preview_row[f"{date_label} - Nama Team"] = team
            preview_row[f"{date_label} - Kendaraan / Plat Nomor"] = vehicle
        preview_rows.append(preview_row)

    return pd.DataFrame(preview_rows, columns=preview_columns)


def week_info(value):
    from shared_helpers import operational_week
    start, end, year, number = operational_week(value)
    label = f"Minggu ke-{number} ({year}) · {start:%d-%m-%Y} s.d. {end:%d-%m-%Y}"
    return label, (year, number)


def find_meta_columns(frame):
    city = next((col for col in frame.columns if "kota" in str(col).strip().lower()), "Kota")
    district = next((col for col in frame.columns if "kecamatan" in str(col).strip().lower()), "Kecamatan")
    if city not in frame.columns:
        frame[city] = ""
    if district not in frame.columns:
        frame[district] = ""
    return city, district


def add_assignments(frame, city_col, district_col, dates, city, districts, team):
    date_cols = [col for col in frame.columns if col not in {city_col, district_col}]
    conflicts = []
    for district in districts:
        matching = frame[
            frame[city_col].astype(str).str.strip().str.casefold().eq(city.strip().casefold())
            & frame[district_col].astype(str).str.strip().str.casefold().eq(district.strip().casefold())
        ]
        for workday in dates:
            column = date_column(workday)
            if not matching.empty and column in date_cols and is_active(frame.at[matching.index[0], column]):
                conflicts.append(f"{district} — {workday.strftime('%d-%m-%Y')}")
    if conflicts:
        return frame, conflicts

    for district in districts:
        for workday in dates:
            column = date_column(workday)
            if column not in frame.columns:
                frame[column] = "-"
            matching = frame[
                frame[city_col].astype(str).str.strip().str.casefold().eq(city.strip().casefold())
                & frame[district_col].astype(str).str.strip().str.casefold().eq(district.strip().casefold())
            ]
            if matching.empty:
                new_row = {col: "-" for col in frame.columns}
                new_row[city_col] = city
                new_row[district_col] = district
                new_row[column] = team
                frame = pd.concat([frame, pd.DataFrame([new_row])], ignore_index=True)
            else:
                frame.at[matching.index[0], column] = team
    return frame, []


def store_assignment_details(details, dates, city, districts, team, vehicle, brands, spg_1="", spg_2="", supervisi=""):
    for workday in dates:
        for district in districts:
            details[assignment_key(workday, city, district)] = {
                "tanggal": pd.Timestamp(workday).strftime("%Y-%m-%d"),
                "kota": city,
                "kecamatan": district,
                "team": team,
                "spg_1": str(spg_1 or "").strip(),
                "spg_2": str(spg_2 or "").strip(),
                "supervisi": str(supervisi or "").strip(),
                "vehicle": vehicle,
                "brands": list(brands),
            }
    return details


def _entry_widget_id(entry) -> str:
    content = json.dumps(
        [entry.get(k) for k in ("city", "district", "team", "spg_1", "spg_2", "supervisi", "vehicle", "brands")],
        ensure_ascii=False, default=str,
    )
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:8]
    return f"{entry['row']}_{entry['date_col']}_{digest}"


def render_today_add_schedule_form(schedule, city_col, district_col, work_date, details):
    st.markdown("### ➕ Tambah Jadwal Mendadak Hari Ini")
    st.caption("Isi jadwal untuk sektor yang belum memiliki penugasan pada hari ini.")

    col_city, col_team = st.columns(2)
    with col_city:
        city = st.selectbox("Kota / Kabupaten", CITIES, key="today_add_city")
    with col_team:
        teams = team_choices()
        team = st.selectbox("Master Team SPG", teams, key="today_add_team")

    date_col = date_column(work_date)
    occupied_districts = set()
    if date_col in schedule.columns:
        city_matches = schedule[city_col].astype(str).str.strip().str.casefold().eq(
            city.strip().casefold()
        )
        occupied_districts = {
            clean_str_cell(row.get(district_col, "")).casefold()
            for _, row in schedule[city_matches].iterrows()
            if is_active(row.get(date_col, ""))
        }
    available_districts = [
        district
        for district in get_geo_districts(city)
        if district.casefold() not in occupied_districts
    ]
    if not available_districts:
        st.info(f"Semua sektor di {city} sudah memiliki jadwal untuk hari ini.")
        return

    spg_options = ["", *spg_choices()]
    vehicle_options = vehicle_choices()
    brand_options = brands_for_team(team)
    brand_options_key = hashlib.sha256(
        json.dumps(brand_options, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:12]
    supervisors = supervisi_choices(details)
    supervisor_options = ["", *supervisors]
    supervisi_name = st.selectbox(
        "Nama Supervisi",
        options=supervisor_options,
        format_func=lambda value: value or "Pilih nama Supervisi",
        key="today_add_supervisor_choice",
    )

    with st.form("form_add_schedule_today"):
        col_spg1, col_spg2 = st.columns(2)
        with col_spg1:
            spg1_name = st.selectbox(
                "Nama SPG 1",
                options=spg_options,
                format_func=lambda name: name or "Pilih SPG",
                key="today_add_spg1",
            )
        with col_spg2:
            spg2_name = st.selectbox(
                "Nama SPG 2",
                options=spg_options,
                format_func=lambda name: name or "Pilih SPG",
                key="today_add_spg2",
            )
        districts = st.multiselect(
            "Sektor / Kecamatan yang dijadwalkan",
            available_districts,
            key=f"today_add_districts_{city}",
        )
        col_vehicle, col_brands = st.columns(2)
        with col_vehicle:
            vehicle = st.selectbox(
                "Kendaraan / Plat Nomor",
                vehicle_options,
                key="today_add_vehicle",
            )
        with col_brands:
            brands = st.multiselect(
                "Rokok yang dibawa",
                options=brand_options,
                default=brand_options,
                key=f"today_add_brands_{team}_{brand_options_key}",
                help="Pilihan merek mengikuti alokasi pada Master Team & Brand.",
            )
        submit = st.form_submit_button(
            "💾 Simpan Jadwal Mendadak",
            type="primary",
            width="stretch",
        )

    if not submit:
        return
    if not districts:
        st.warning("Pilih minimal satu sektor/kecamatan terlebih dahulu.")
        return
    if not brands:
        st.warning("Pilih minimal satu merek rokok yang dibawa.")
        return

    updated, conflicts = add_assignments(
        schedule.copy(),
        city_col,
        district_col,
        [work_date],
        city,
        districts,
        team,
    )
    if conflicts:
        st.error(
            "Sektor berikut sudah memiliki jadwal hari ini: "
            + ", ".join(conflicts)
        )
        return
    audit_before = schedule_assignments_snapshot(schedule, details)
    if save_schedule(updated):
        updated_details = store_assignment_details(
            details,
            [work_date],
            city,
            districts,
            team,
            vehicle,
            brands,
            spg_1=spg1_name,
            spg_2=spg2_name,
            supervisi=supervisi_name,
        )
        if save_details(updated_details):
            _record_schedule_audit_safely(
                audit_before,
                schedule_assignments_snapshot(updated, updated_details),
            )
            st.success(
                f"Jadwal mendadak tersimpan untuk {len(districts)} sektor."
            )
            st.rerun()


def render_today_schedule_editor(
    work_date: date,
    show_add_form: bool = True,
    allow_historical_revision: bool = False,
) -> None:
    schedule = load_schedule()
    city_col, district_col = find_meta_columns(schedule)
    if schedule.empty or not city_col or not district_col:
        schedule = pd.DataFrame(columns=["Kota", "Kecamatan"])
        city_col, district_col = find_meta_columns(schedule)
    date_col = date_column(work_date)
    details = load_details()
    audit_before = schedule_assignments_snapshot(schedule, details)
    st.markdown("### Jadwal yang Sudah Dibuat")

    teams = team_choices()
    spgs = spg_choices()
    supervisors = supervisi_choices(details)
    entries = []
    for row_index, row in schedule.iterrows():
        team = clean_str_cell(row.get(date_col, ""))
        if not is_active(team):
            continue
        city = clean_str_cell(row.get(city_col, ""))
        district = clean_str_cell(row.get(district_col, ""))
        saved = assignment_details(details, work_date, city, district, team)
        entries.append(
            {
                "row": row_index,
                "date_col": date_col,
                "city": city,
                "district": district,
                "team": team,
                **saved,
            }
        )

    if not entries:
        st.info(
            "Tidak ada jadwal team yang tercatat pada "
            f"{work_date.strftime('%d-%m-%Y')}."
        )
    else:
        st.caption(
            f"{len(entries)} penugasan wilayah pada "
            f"{work_date.strftime('%d-%m-%Y')}."
        )
    for entry in entries:
        entry_id = _entry_widget_id(entry)
        spg_caption = " & ".join(
            name for name in (entry["spg_1"], entry["spg_2"]) if name
        ) or "Belum diatur"
        heading = (
            f"{entry['district'] or 'Sektor belum diisi'} · {entry['team']} · "
            f"SPV: {entry['supervisi'] or '-'} · SPG: {spg_caption}"
        )
        with st.expander(f"📍 {heading}", expanded=False):
            entry_teams = teams if entry["team"] in teams else [entry["team"], *teams]
            st.caption(f"{entry['city']} · Kendaraan: {entry['vehicle'] or 'Belum diatur'}")
            with st.form(f"edit_today_schedule_{entry_id}"):
                edited_team = st.selectbox(
                    "Master Team SPG",
                    entry_teams,
                    index=entry_teams.index(entry["team"]),
                    key=f"today_team_{entry_id}",
                )
                col_spv, col_spg1, col_spg2 = st.columns(3)
                with col_spv:
                    supervisor_options = ["", *supervisors]
                    edited_supervisi = st.selectbox(
                        "Nama Supervisi",
                        options=supervisor_options,
                        index=supervisor_options.index(entry["supervisi"])
                        if entry["supervisi"] in supervisor_options
                        else 0,
                        format_func=lambda name: name or "Pilih nama Supervisi",
                        key=f"today_spv_{entry_id}",
                    )
                spg_options = ["", *spgs]
                with col_spg1:
                    edited_spg1 = st.selectbox(
                        "Nama SPG 1",
                        options=spg_options,
                        index=spg_options.index(entry["spg_1"])
                        if entry["spg_1"] in spg_options
                        else 0,
                        format_func=lambda name: name or "Pilih SPG",
                        key=f"today_spg1_{entry_id}",
                    )
                with col_spg2:
                    edited_spg2 = st.selectbox(
                        "Nama SPG 2",
                        options=spg_options,
                        index=spg_options.index(entry["spg_2"])
                        if entry["spg_2"] in spg_options
                        else 0,
                        format_func=lambda name: name or "Pilih SPG",
                        key=f"today_spg2_{entry_id}",
                    )

                available_brands = brands_for_team(edited_team)
                existing_brands = [
                    brand for brand in entry["brands"] if brand in available_brands
                ]
                default_brands = existing_brands or available_brands
                edited_brands = st.multiselect(
                    "Rokok yang dibawa",
                    options=available_brands,
                    default=default_brands,
                    key=f"today_brands_{entry_id}_{edited_team}",
                    help="Pilihan merek mengikuti alokasi pada Master Team & Brand.",
                )
                save_clicked = st.form_submit_button(
                    "💾 Simpan Perubahan",
                    type="primary",
                    width="stretch",
                )

            if save_clicked:
                if not edited_brands:
                    st.warning("Pilih minimal satu merek rokok yang dibawa.")
                    continue
                schedule.at[entry["row"], entry["date_col"]] = edited_team
                assignment_id = assignment_key(
                    work_date, entry["city"], entry["district"]
                )
                details[assignment_id] = {
                    "tanggal": pd.Timestamp(work_date).strftime("%Y-%m-%d"),
                    "kota": entry["city"],
                    "kecamatan": entry["district"],
                    "team": edited_team,
                    "spg_1": str(edited_spg1).strip(),
                    "spg_2": str(edited_spg2).strip(),
                    "supervisi": str(edited_supervisi).strip(),
                    "vehicle": entry["vehicle"],
                    "brands": list(edited_brands),
                }
                # The flat Excel workbook is authoritative. Update its matching
                # personnel row too, otherwise load_details() would undo the edit.
                workbook_to_save = schedule
                if allow_historical_revision:
                    raw_workbook = _read_schedule_workbook()
                    column_map = {str(c).strip().casefold(): c for c in raw_workbook.columns}
                    if FLAT_SCHEDULE_REQUIRED_COLS.issubset(column_map):
                        date_field = column_map["tanggal"]
                        city_field = column_map["kota"]
                        district_field = column_map["sektor"]
                        matches = [
                            ix for ix, raw_row in raw_workbook.iterrows()
                            if parse_schedule_date(raw_row.get(date_field)) == work_date
                            and clean_str_cell(raw_row.get(city_field)).casefold() == entry["city"].casefold()
                            and clean_str_cell(raw_row.get(district_field)).casefold() == entry["district"].casefold()
                        ]
                        if len(matches) != 1:
                            st.error("Revisi dibatalkan: baris Excel tidak unik atau tidak ditemukan.")
                            continue
                        workbook_to_save = raw_workbook.copy()
                        ix = matches[0]
                        for field, value in (
                            ("nama team", edited_team),
                            ("nama spg 1", edited_spg1),
                            ("nama spg 2", edited_spg2),
                            ("nama supervisi", edited_supervisi),
                        ):
                            workbook_to_save.at[ix, column_map[field]] = value
                if save_schedule_with_details(
                    workbook_to_save, details,
                    allow_historical_revision=allow_historical_revision,
                ):
                    _record_schedule_audit_safely(
                        audit_before,
                        schedule_assignments_snapshot(schedule, details),
                    )
                    st.success("Jadwal berhasil diperbarui.")
                    st.rerun()

    if show_add_form:
        st.divider()
        render_today_add_schedule_form(
            schedule, city_col, district_col, work_date, details
        )



def _safe_upload_assignments(frame, details):
    """Build snapshot from the uploaded matrix plus its explicit details."""
    return schedule_assignments_snapshot(frame, details)


def _safe_upload_prepare(existing_frame, existing_details, upload_frame, city_col,
                         district_col, date_cols, uploaded_vehicles, extra_payload,
                         cutoff):
    """Pure preview/merge planner. Does not mutate stored files."""
    before = schedule_assignments_snapshot(existing_frame, existing_details)
    flat = isinstance(extra_payload, dict) and extra_payload.get("format") == "flat_personnel"
    if flat:
        candidate_details = {k: dict(v) for k, v in extra_payload.get("details", {}).items()}
    else:
        candidate_details = {}
        for _, row in upload_frame.iterrows():
            city = clean_str_cell(row.get(city_col))
            district = clean_str_cell(row.get(district_col))
            for col in date_cols:
                team = clean_str_cell(row.get(col))
                if not is_active(team):
                    continue
                day = parse_schedule_date(col)
                key = assignment_key(day, city, district)
                old = existing_details.get(key, {})
                # Matrix only specifies team/optional vehicle. Retain existing personnel
                # if the team is unchanged; never erase personnel silently.
                retained = dict(old) if isinstance(old, dict) and str(old.get("team", "")).casefold() == team.casefold() else {}
                retained.update({"tanggal": day.isoformat(), "kota": city,
                                 "kecamatan": district, "team": team})
                if key in uploaded_vehicles:
                    retained["vehicle"] = uploaded_vehicles[key]
                retained.setdefault("spg_1", "")
                retained.setdefault("spg_2", "")
                retained.setdefault("supervisi", "")
                retained.setdefault("vehicle", "")
                retained.setdefault("brands", list(brands_for_team(team)))
                candidate_details[key] = retained
    incoming = _safe_upload_assignments(upload_frame, candidate_details)
    cutoff = parse_schedule_date(cutoff)
    if cutoff is None:
        raise ValueError("Tanggal batas upload tidak valid")
    eligible = {k: v for k, v in incoming.items()
                if parse_schedule_date(v.get("tanggal")) >= cutoff}
    additions = sorted(set(eligible) - set(before))
    changes = sorted(k for k in set(eligible) & set(before)
                     if _schedule_assignment_signature(eligible[k]) != _schedule_assignment_signature(before[k]))
    locked = sorted(set(incoming) - set(eligible))
    return before, eligible, candidate_details, additions, changes, locked


def _safe_upload_merge(existing_frame, existing_details, eligible, additions, changes,
                       overwrite, cutoff):
    """Apply selected keys to copies only; never delete unspecified old assignments."""
    cutoff = parse_schedule_date(cutoff)
    merged = existing_frame.copy(deep=True)
    details = {k: dict(v) if isinstance(v, dict) else v for k, v in existing_details.items()}
    city_col, district_col = find_meta_columns(merged)
    selected = additions + (changes if overwrite else [])
    for key in selected:
        item = eligible[key]
        day = parse_schedule_date(item["tanggal"])
        if day is None or day < cutoff:
            raise ValueError("Jadwal sebelum tanggal upload tidak boleh diubah")
        col = next((c for c in merged.columns if c not in {city_col, district_col}
                    and parse_schedule_date(c) == day), None)
        if col is None:
            col = date_column(day)
            merged[col] = "-"
        city, district = item["kota"], item["kecamatan"]
        matches = merged.index[
            merged[city_col].astype(str).str.strip().str.casefold().eq(city.strip().casefold()) &
            merged[district_col].astype(str).str.strip().str.casefold().eq(district.strip().casefold())]
        if len(matches):
            ix = matches[0]
        else:
            row = {c: "-" for c in merged.columns}
            row[city_col], row[district_col] = city, district
            merged = pd.concat([merged, pd.DataFrame([row])], ignore_index=True)
            ix = merged.index[-1]
        if key in additions and is_active(merged.at[ix, col]):
            raise ValueError("Konflik jadwal: lokasi sudah terisi")
        merged.at[ix, col] = item["team"]
        details[key] = dict(item)
    return merged, details

def render_schedule_entry():
    schedule = load_schedule()
    city_col, district_col = find_meta_columns(schedule)
    details = load_details()
    audit_before = schedule_assignments_snapshot(schedule, details)
    teams = team_choices()
    vehicles = vehicle_choices()
    spgs = spg_choices()
    spg_options = ["", *spgs]
    supervisors = supervisi_choices(details)

    def select_supervisor(key):
        return st.selectbox(
            "Nama Supervisi",
            options=["", *supervisors],
            format_func=lambda name: name or "Pilih nama Supervisi",
            key=key,
        )

    districts_by_city = {c: get_geo_districts(c) for c in CITIES}
    team_brands_cache = {}
    for t in teams:
        if t not in team_brands_cache:
            team_brands_cache[t] = brands_for_team(t)

    def _get_brands(t_name):
        if t_name not in team_brands_cache:
            team_brands_cache[t_name] = brands_for_team(t_name)
        return team_brands_cache[t_name]

    tab_day, tab_manage, tab_excel = st.tabs(
        [
            "➕ Tambah Hari Kerja",
            "✏️ Kelola Jadwal Aktif",
            "📥 Download / Upload Excel",
        ]
    )

    with tab_day:
        st.markdown("#### Buat jadwal untuk satu hari")
        st.caption("Data team, personel SPG/Supervisi, merek rokok, dan kendaraan tersimpan otomatis.")
        col_date, col_city, col_team = st.columns(3)
        with col_date:
            work_date = st.date_input("Tanggal kerja", value=_today_wib(), min_value=_today_wib(), key="new_workday_date", format="DD-MM-YYYY")
        with col_city:
            city = st.selectbox("Kota / Kabupaten", CITIES, key="new_workday_city")
        with col_team:
            team = st.selectbox("Master Team SPG", teams, key="new_workday_team")

        supervisi_name = select_supervisor("new_workday_spv")
        day_brand_opts = _get_brands(team)
        with st.form("form_add_schedule_day"):
            col_spg1, col_spg2 = st.columns(2)
            with col_spg1:
                spg1_name = st.selectbox(
                    "Nama SPG 1",
                    options=spg_options,
                    format_func=lambda name: name or "Pilih SPG",
                    key="new_workday_spg1",
                )
            with col_spg2:
                spg2_name = st.selectbox(
                    "Nama SPG 2",
                    options=spg_options,
                    format_func=lambda name: name or "Pilih SPG",
                    key="new_workday_spg2",
                )

            districts = st.multiselect(
                "Sektor / Kecamatan yang dijadwalkan",
                districts_by_city.get(city, []),
                key=f"new_workday_districts_{city}",
            )
            col_vehicle, col_brands = st.columns(2)
            with col_vehicle:
                vehicle = st.selectbox("Kendaraan / Plat Nomor", vehicles, key="new_workday_vehicle")
            with col_brands:
                brands = st.multiselect(
                    "Rokok yang dibawa",
                    day_brand_opts,
                    default=day_brand_opts,
                    key=f"new_workday_brands_{team}",
                    help="Pilihan merek mengikuti alokasi pada Master Team & Brand.",
                )
            submit_day = st.form_submit_button("💾 Simpan Jadwal Hari Ini", type="primary")
        if submit_day:
            if not districts:
                st.warning("Pilih minimal satu sektor/kecamatan terlebih dahulu.")
            elif not brands:
                st.warning("Pilih minimal satu merek rokok yang dibawa.")
            else:
                updated, conflicts = add_assignments(schedule.copy(), city_col, district_col, [work_date], city, districts, team)
                if conflicts:
                    st.error("Sudah ada jadwal pada lokasi dan tanggal berikut: " + ", ".join(conflicts))
                elif save_schedule(updated):
                    details = store_assignment_details(
                        details, [work_date], city, districts, team, vehicle, brands,
                        spg_1=spg1_name, spg_2=spg2_name, supervisi=supervisi_name,
                    )
                    if save_details(details):
                        _record_schedule_audit_safely(
                            audit_before,
                            schedule_assignments_snapshot(updated, details),
                        )
                        st.success(f"Jadwal {team} tersimpan untuk {len(districts)} sektor, termasuk Supervisi, SPG & brand.")
                    st.rerun()

    with tab_manage:
        st.markdown("#### Jadwal aktif")
        st.caption("Master team, personel Supervisi/SPG, alokasi merek, dan kendaraan ditampilkan pada setiap penugasan.")
        date_cols = [col for col in schedule.columns if col not in {city_col, district_col}]
        entries = []
        for row_index, row in schedule.iterrows():
            for date_col in date_cols:
                parsed_date = parse_schedule_date(date_col)
                if parsed_date is None or not is_active(row.get(date_col, "")):
                    continue
                label, sort_key = week_info(parsed_date)
                city_value = str(row.get(city_col, "") if pd.notna(row.get(city_col, "")) else "").strip()
                district_value = str(row.get(district_col, "") if pd.notna(row.get(district_col, "")) else "").strip()
                team_value = str(row.get(date_col, "")).strip()
                saved = assignment_details(details, parsed_date, city_value, district_value, team_value)
                entries.append({
                    "row": row_index, "date_col": date_col, "date": parsed_date,
                    "week": label, "week_sort": sort_key, "city": city_value,
                    "district": district_value, "team": team_value,
                    "spg_1": saved["spg_1"], "spg_2": saved["spg_2"], "supervisi": saved["supervisi"],
                    "vehicle": saved["vehicle"], "brands": saved["brands"],
                })

        if not entries:
            st.info("Belum ada jadwal aktif. Gunakan tab **Tambah Hari Kerja** atau **Upload Excel**.")
        else:
            dates_by_label = {
                entry["date"].isoformat(): entry["date"]
                for entry in entries
            }
            date_filter_options = [
                "Semua tanggal",
                *sorted(dates_by_label, reverse=True),
            ]
            selected_date_label = st.selectbox(
                "Filter tanggal",
                options=date_filter_options,
                format_func=lambda value: (
                    value
                    if value == "Semua tanggal"
                    else dates_by_label[value].strftime("%d-%m-%Y")
                ),
                key="schedule_entry_date_filter",
            )
            if selected_date_label != "Semua tanggal":
                selected_date = dates_by_label[selected_date_label]
                visible_entries = [
                    entry for entry in entries if entry["date"] == selected_date
                ]
            else:
                weeks_by_sort = {entry["week_sort"]: entry["week"] for entry in entries}
                week_labels = [weeks_by_sort[key] for key in sorted(weeks_by_sort, reverse=True)]
                selected_weeks = st.multiselect(
                    "Filter periode",
                    week_labels,
                    default=[week_labels[0]],
                    key="schedule_entry_weeks",
                )
                visible_entries = [
                    entry for entry in entries if entry["week"] in selected_weeks
                ]
            visible_entries = sorted(
                visible_entries,
                key=lambda entry: (entry["date"], entry["city"], entry["district"], entry["team"]),
            )
            st.markdown(f"**{len(visible_entries)} jadwal aktif**")

            for entry in visible_entries:
                entry_id = _entry_widget_id(entry)
                team_widget_key = f"team_{entry_id}_{entry['team']}"
                vehicle_widget_key = f"vehicle_{entry_id}_{entry['vehicle']}"
                spg_caption = " & ".join([x for x in [entry["spg_1"], entry["spg_2"]] if x]) or "Belum diatur"
                heading = (
                    f"{entry['date'].strftime('%d-%m-%Y')} · "
                    f"{entry['district'] or 'Sektor belum diisi'} · {entry['team']} · "
                    f"SPV: {entry['supervisi'] or '-'} · SPG: {spg_caption}"
                )
                with st.expander(f"📍 {heading}", expanded=False):
                    brands_allowed = _get_brands(entry["team"])
                    default_brands = [brand for brand in entry["brands"] if brand in brands_allowed]
                    entry_teams = teams if entry["team"] in teams else [entry["team"], *teams]
                    entry_vehicles = vehicles if entry["vehicle"] in vehicles else [entry["vehicle"], *vehicles]
                    saved_vehicle = entry["vehicle"] or vehicles[0]
                    st.caption(
                        f"{entry['week']} · Supervisi: {entry['supervisi'] or '-'} · "
                        f"SPG 1: {entry['spg_1'] or '-'} · SPG 2: {entry['spg_2'] or '-'} · "
                        f"Plat: {entry['vehicle'] or '-'}"
                    )
                    if entry["date"] < _today_wib():
                        st.info("🔒 Jadwal sudah selesai dan tidak bisa diubah.")
                        continue
                    with st.form(f"edit_schedule_{entry_id}"):
                        col_date_edit, col_city_edit = st.columns(2)
                        with col_date_edit:
                            edited_date = st.date_input("Tanggal kerja", value=entry["date"], min_value=_today_wib(), key=f"date_{entry_id}", format="DD-MM-YYYY")
                        with col_city_edit:
                            city_index = CITIES.index(entry["city"]) if entry["city"] in CITIES else 0
                            edited_city = st.selectbox("Kota / Kabupaten", CITIES, index=city_index, key=f"city_{entry_id}")
                        col_district_edit, col_team_edit = st.columns(2)
                        with col_district_edit:
                            district_options = districts_by_city.get(edited_city, [])
                            district_index = district_options.index(entry["district"]) if entry["district"] in district_options else None
                            if district_index is None:
                                edited_district = st.text_input("Sektor / Kecamatan", value=entry["district"], key=f"district_{entry_id}")
                            else:
                                edited_district = st.selectbox("Sektor / Kecamatan", district_options, index=district_index, key=f"district_{entry_id}")
                        with col_team_edit:
                            edited_team = st.selectbox(
                                "Master Team SPG", entry_teams,
                                index=entry_teams.index(entry["team"]), key=team_widget_key,
                            )

                        col_spv_e, col_spg1_e, col_spg2_e = st.columns(3)
                        with col_spv_e:
                            supervisor_options = ["", *supervisors]
                            edited_spv = st.selectbox(
                                "Nama Supervisi",
                                options=supervisor_options,
                                index=supervisor_options.index(entry["supervisi"])
                                if entry["supervisi"] in supervisor_options
                                else 0,
                                format_func=lambda name: name or "Pilih nama Supervisi",
                                key=f"spv_{entry_id}",
                            )
                        with col_spg1_e:
                            edit_spg_options = ["", *spgs]
                            edited_spg1 = st.selectbox(
                                "Nama SPG 1",
                                options=edit_spg_options,
                                index=edit_spg_options.index(entry["spg_1"]) if entry["spg_1"] in edit_spg_options else 0,
                                format_func=lambda name: name or "Pilih SPG",
                                key=f"spg1_{entry_id}",
                            )
                        with col_spg2_e:
                            edited_spg2 = st.selectbox(
                                "Nama SPG 2",
                                options=edit_spg_options,
                                index=edit_spg_options.index(entry["spg_2"]) if entry["spg_2"] in edit_spg_options else 0,
                                format_func=lambda name: name or "Pilih SPG",
                                key=f"spg2_{entry_id}",
                            )

                        col_vehicle_edit, col_brands_edit = st.columns(2)
                        with col_vehicle_edit:
                            edited_vehicle = st.selectbox(
                                "Kendaraan / Plat Nomor", entry_vehicles,
                                index=entry_vehicles.index(saved_vehicle), key=vehicle_widget_key,
                            )
                        with col_brands_edit:
                            edited_brands = st.multiselect(
                                "Rokok yang dibawa", _get_brands(edited_team), default=default_brands,
                                key=f"brands_{entry_id}", help="Pilihan merek mengikuti alokasi Master Team & Brand.",
                            )
                        save_col, delete_col = st.columns(2)
                        with save_col:
                            save_clicked = st.form_submit_button("💾 Simpan Perubahan", type="primary", width="stretch")
                        with delete_col:
                            delete_clicked = st.form_submit_button("🗑️ Hapus Jadwal Ini", width="stretch")

                    if save_clicked:
                        if not str(edited_district).strip():
                            st.warning("Sektor / Kecamatan wajib diisi.")
                        elif not edited_brands:
                            st.warning("Pilih minimal satu merek rokok.")
                        else:
                            destination_col = date_column(edited_date)
                            destination_rows = schedule[
                                schedule[city_col].astype(str).str.strip().str.casefold().eq(edited_city.strip().casefold())
                                & schedule[district_col].astype(str).str.strip().str.casefold().eq(edited_district.strip().casefold())
                            ].index
                            destination_row = destination_rows[0] if len(destination_rows) else entry["row"]
                            destination_value = schedule.at[destination_row, destination_col] if destination_col in schedule.columns else "-"
                            same_assignment = (
                                destination_col == entry["date_col"]
                                and destination_row == entry["row"]
                            )
                            if not same_assignment and is_active(destination_value):
                                st.error("Tanggal dan sektor tujuan sudah memiliki jadwal aktif. Pilih tujuan lain.")
                            else:
                                if destination_col not in schedule.columns:
                                    schedule[destination_col] = "-"
                                old_key = assignment_key(entry["date"], entry["city"], entry["district"])
                                new_key = assignment_key(edited_date, edited_city, edited_district)
                                if not same_assignment:
                                    schedule.at[entry["row"], entry["date_col"]] = "-"
                                    if len(destination_rows) == 0:
                                        new_row = {col: "-" for col in schedule.columns}
                                        new_row[city_col] = edited_city
                                        new_row[district_col] = edited_district.strip()
                                        schedule = pd.concat([schedule, pd.DataFrame([new_row])], ignore_index=True)
                                        destination_row = schedule.index[-1]
                                schedule.at[destination_row, city_col] = edited_city
                                schedule.at[destination_row, district_col] = edited_district.strip()
                                schedule.at[destination_row, destination_col] = edited_team
                                if old_key != new_key:
                                    details.pop(old_key, None)
                                details[new_key] = {
                                    "tanggal": pd.Timestamp(edited_date).strftime("%Y-%m-%d"),
                                    "kota": edited_city,
                                    "kecamatan": edited_district.strip(),
                                    "team": edited_team,
                                    "spg_1": str(edited_spg1).strip(),
                                    "spg_2": str(edited_spg2).strip(),
                                    "supervisi": str(edited_spv).strip(),
                                    "vehicle": edited_vehicle,
                                    "brands": list(edited_brands),
                                }
                                if save_schedule_with_details(schedule, details):
                                    _record_schedule_audit_safely(
                                        audit_before,
                                        schedule_assignments_snapshot(schedule, details),
                                    )
                                    st.success("Jadwal, personel, kendaraan, dan brand berhasil diperbarui.")
                                    st.rerun()

                    if delete_clicked:
                        schedule.at[entry["row"], entry["date_col"]] = "-"
                        details.pop(assignment_key(entry["date"], entry["city"], entry["district"]), None)
                        if save_schedule_with_details(schedule, details):
                            _record_schedule_audit_safely(
                                audit_before,
                                schedule_assignments_snapshot(schedule, details),
                            )
                            st.success("Jadwal berhasil dihapus.")
                            st.rerun()

    if st.button("🔄 Muat Ulang Jadwal", key="reload_schedule"):
        st.rerun()

    with tab_excel:
        st.markdown("#### Unduh dan unggah jadwal melalui Excel")
        st.caption(
            "Mendukung file format baru dengan kolom: Tanggal, Nama Team, Nama SPG 1, Nama SPG 2, "
            "Nama Supervisi, Kendaraan / Plat Nomor, Kota, dan Sektor. "
            "Nama SPG dan Supervisi harus sesuai dengan Master Data; nama yang tidak terdaftar ditolak."
        )

        template_anchor = st.date_input(
            "Tanggal acuan minggu template",
            value=_today_wib(),
            key="schedule_template_week",
            format="DD-MM-YYYY",
        )
        st.download_button(
            "📄 Download Template Jadwal SPG (Format Baru)",
            data=build_schedule_template_excel(template_anchor),
            file_name="Template Jadwal SPG.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width="stretch",
            key="download_schedule_template",
        )

        st.download_button(
            "⬇️ Download Jadwal SPG Saat Ini",
            data=build_schedule_excel(schedule, details, city_col, district_col),
            file_name="Jadwal SPG.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width="stretch",
            key="download_current_schedule",
        )

        uploaded_file = st.file_uploader(
            "Pilih file Excel jadwal untuk diunggah",
            type=["xlsx"],
            key="upload_schedule_excel",
        )
        if uploaded_file is not None:
            (
                upload_frame,
                upload_city_col,
                upload_district_col,
                upload_date_cols,
                uploaded_vehicles,
                extra_payload,
                upload_error,
            ) = validate_schedule_upload(uploaded_file)
            if upload_error:
                st.error(upload_error)
            else:
                st.markdown("##### Pratinjau jadwal yang akan diunggah")
                st.dataframe(
                    build_schedule_preview(
                        upload_frame,
                        load_details(),
                        upload_city_col,
                        upload_district_col,
                        upload_date_cols,
                        uploaded_vehicles,
                        extra_payload=extra_payload,
                    ),
                    width="stretch",
                    hide_index=True,
                )
                # The uploaded workbook is the authority for incoming schedule dates.
                # Past dates are shown for review but remain protected by the existing
                # historical lock; never silently swap or rewrite persisted dates.
                st.caption("Tanggal sumber: Excel (DD-MM-YYYY). Tanggal yang telah tersimpan tidak dikoreksi otomatis.")
                batas_tanggal = _today_wib()
                st.info(f"Jadwal sebelum {batas_tanggal:%d-%m-%Y} terkunci. "
                        "Jadwal hari ini dan setelahnya dapat ditimpa setelah konfirmasi.")
                before, eligible, candidate_details, additions, changes, locked = _safe_upload_prepare(
                    schedule, details, upload_frame, upload_city_col, upload_district_col,
                    upload_date_cols, uploaded_vehicles, extra_payload, batas_tanggal)
                st.caption(f"Perbandingan: {len(additions)} jadwal baru; {len(changes)} berbeda; "
                           f"{len(eligible)-len(additions)-len(changes)} sama; "
                           f"{len(locked)} jadwal historis terkunci.")
                if locked:
                    st.warning(f"{len(locked)} jadwal sebelum {batas_tanggal:%d-%m-%Y} dilewati.")
                if changes:
                    st.warning("Ada jadwal berbeda. Pilih mode timpa hanya setelah memeriksa perubahan.")
                    st.dataframe(pd.DataFrame([
                        {"Tanggal": schedule_date_label(eligible[k]["tanggal"]), "Kota": eligible[k]["kota"],
                         "Kecamatan": eligible[k]["kecamatan"],
                         "Sebelum": _assignment_summary(before[k]),
                         "Dari Excel": _assignment_summary(eligible[k])}
                        for k in changes]), hide_index=True, width="stretch")
                mode = st.radio("Pilihan upload jadwal", [
                    "Tambahkan jadwal yang belum ada (aman)",
                    "Tambahkan dan timpa jadwal berbeda mulai hari upload"],
                    index=0, key="schedule_upload_safe_mode")
                overwrite = mode.startswith("Tambahkan dan timpa")
                approved = st.checkbox(
                    f"Saya yakin akan menimpa {len(changes)} jadwal mulai {batas_tanggal:%d-%m-%Y}",
                    value=False, key="schedule_upload_safe_approve") if overwrite and changes else False
                count_changes = len(changes) if overwrite and approved else 0
                st.caption(f"Akan disimpan: {len(additions)} tambahan dan {count_changes} perubahan. "
                           "Jadwal yang tidak tercantum dalam Excel tetap dipertahankan.")
                uploaded_team_names = schedule_team_names(upload_frame, upload_date_cols)
                valid_teams = 0 < len(uploaded_team_names) <= 20
                if not valid_teams:
                    st.error("File harus memiliki 1 sampai 20 nama team.")
                if st.button("Simpan Jadwal Sesuai Pilihan", type="primary",
                             key="confirm_schedule_excel_upload",
                             disabled=(not valid_teams or (not additions and not count_changes)
                                       or (overwrite and bool(changes) and not approved))):
                    # Never trust a stale preview: reload immediately before committing.
                    latest_frame, latest_details = load_schedule(), load_details()
                    if schedule_assignments_snapshot(latest_frame, latest_details) != before:
                        st.error("Jadwal berubah sejak pratinjau. Muat ulang sebelum menyimpan.")
                        st.stop()
                    if _today_wib() != batas_tanggal:
                        st.error("Tanggal upload telah berubah. Muat ulang untuk validasi ulang.")
                        st.stop()
                    merged, merged_details = _safe_upload_merge(
                        latest_frame, latest_details, eligible, additions, changes,
                        overwrite and approved, batas_tanggal)
                    if save_schedule_with_details(merged, merged_details):
                        _record_schedule_audit_safely(
                            before, schedule_assignments_snapshot(merged, merged_details))
                        # Synchronize only names/vehicles actually saved, never historical uploads.
                        selected = additions + (changes if overwrite and approved else [])
                        selected_vehicles = {k: uploaded_vehicles[k] for k in selected if k in uploaded_vehicles}
                        selected_spgs = [name for k in selected for name in
                                         (eligible[k].get("spg_1"), eligible[k].get("spg_2")) if name]
                        selected_teams = list(dict.fromkeys(eligible[k]["team"] for k in selected))
                        sync_ok, sync_info = sync_masters_from_schedule_upload(
                            uploaded_team_names=selected_teams,
                            uploaded_vehicles=selected_vehicles,
                            uploaded_spgs=selected_spgs,
                            team_names_file=TEAM_NAMES_FILE,
                            team_brands_file=TEAM_BRANDS_FILE,
                            vehicles_file=VEHICLES_FILE,
                            brands_file=BRANDS_FILE,
                            spg_file=MASTER_SPG_FILE,
                        )
                        if not sync_ok:
                            st.warning("Jadwal Excel dan JSON tersimpan, tetapi sinkronisasi master gagal: "
                                       + str(sync_info.get("error", "")))
                        else:
                            st.success(f"Berhasil: {len(additions)} tambahan, {count_changes} perubahan. "
                                       "Jadwal historis dipertahankan.")
                            st.rerun()
                    else:
                        st.error("Penyimpanan Excel/JSON gagal. Data asli dipulihkan bila memungkinkan.")
