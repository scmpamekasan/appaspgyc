import base64
import copy
from difflib import SequenceMatcher
import hashlib
import hmac
import json
import math
import numbers
import os
import re
import tempfile
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from functools import lru_cache
from html import escape
from io import BytesIO
from textwrap import dedent


import pandas as pd
import requests
import sqlparse
import streamlit as st
from sqlparse.tokens import Comment
import schedule_entry as _schedule_entry
from shared_helpers import (
    DEFAULT_BRAND_NAMES,
    file_mtime as _file_mtime,
    format_dataframe_dates_for_display,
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
st.set_page_config(
    page_title="YC Agency | Laporan & Monitoring SPG",
    page_icon="📝",
    layout="wide",
    initial_sidebar_state="expanded",
)


QUEUE_FILE_PATH = "supabase_entry_sync_queue.json"


def clear_supabase_entry_queue() -> int:
    """Clear pending entries under the same lock as enqueue and flush."""
    queue_path = os.path.abspath(QUEUE_FILE_PATH)
    with _supabase_queue_guard(queue_path):
        data = _read_queue(queue_path)
        write_json_atomic(queue_path, [])
        return len(data)


from schedule_entry import (
    SCHEDULE_AUDIT_FILE,
    SCHEDULE_DETAIL_FILE,
    brands_for_team,
    get_scheduled_personnel_for_team,
    get_scheduled_spg_names,
    get_scheduled_vehicles,
    load_details,
    location_master_for_storage,
    normalize_location_master_columns,
    render_today_schedule_editor,
    render_schedule_audit,
    render_schedule_entry,
    schedule_last_updated_label,
)
from team_brand_sync import resolve_team_allowed_brands
from import_rekap_excel import render_import_rekap_excel, render_import_supabase_csv
from import_supabase_frame import (
    render_import_supabase_csv_with_mode,
    render_import_supabase_frame,
)

# ====================================================
# KONFIGURASI APLIKASI, NAMA FILE, DAN SKEMA DATA
# ====================================================
# Source: config/constants.py
WEB_APP_URL = "https://script.google.com/macros/s/AKfycbwF5mjcLr4YQ_F5onegsv6C72ykL-4J3aZduF4srMn6v88sIrHb1vrVVF4lUCeMycQF3w/exec"
LOCAL_ENV_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "config", ".env"
)

DB_FILE = "rekap_laporan_spg.csv"
DB_SUPERVISI_KONTAK_FILE = "rekap_kontak_supervisi.csv"
SUPABASE_ENTRY_QUEUE_FILE = "supabase_entry_sync_queue.json"
MASTER_BRAND_FILE = "master_brand_rokok.json"
MASTER_TARGET_FILE = "master_target_brand.json"
MASTER_HARGA_FILE = "master_harga_konsumen.json"
MASTER_FEE_FILE = "master_fee_spg_supervisi.json"
MASTER_MANAGEMENT_FEE_FILE = "master_management_fee.json"
DEFAULT_FEE_MASTER = {
    "fee_spg_per_hari": 350_000,
    "fee_supervisi_per_hari": 200_000,
}
FEE_MASTER_MODE_OLD = "lama"
FEE_MASTER_MODE_NEW = "baru"
DEFAULT_FEE_MASTER_NEW = {
    "fee_spg_per_hari": 450_000,
    "fee_supervisi_per_hari": 250_000,
}
MANAGEMENT_FEE_MODE_TARGET_BASED = "target_based"
MANAGEMENT_FEE_MODE_DEFAULT_10 = "default_10"
DEFAULT_MANAGEMENT_FEE_MASTER = {"mode": MANAGEMENT_FEE_MODE_TARGET_BASED}
STOK_SUPERVISI_FILE = "stok_rokok_supervisi.json"
MASTER_AKSES_FILE = "master_akses_user.json"
MASTER_LOKASI_FILE = "WarkopLKK_Sudah_Validasi_Geotag.xlsx"
MASTER_SPG_FILE = "master_nama_spg.json"
MASTER_SPG_PHOTOS_FILE = "master_foto_spg.json"
SPG_OF_MONTH_FILE = "spg_of_the_month.json"
MASTER_SUPERVISI_FILE = "master_nama_supervisi.json"
MASTER_TEAM_BRAND_FILE = "master_team_brand.json"
MASTER_PLAT_FILE = "master_plat_kendaraan.json"
MASTER_TEAM_NAME_FILE = "master_nama_team.json"
JADWAL_SPG_FILE = "Jadwal SPG YC.xlsx"
LOCKED_LKK_POINT_FILE = "titik_lkk_aktif_team.json"
LOCKED_LKK_HISTORY_KEY = "_riwayat_lock_titik_supervisi"
WARKOP_VISIT_STATUS_FILE = "status_warkop_kunjungan.json"
GEO_TAG_SETTINGS_FILE = "pengaturan_geotag.json"
GEOJSON_INDEX_FILE = os.path.join("geojson_by_kecamatan", "_index.json")
GEO_TAG_REQUIRE_POLYGON = "require_polygon"
GEO_TAG_ALLOW_OUTSIDE = "allow_outside"
MASTER_BUMO_FILE = "Master_BUMO.xlsx"
EVENT_DATA_FILE = "data_event.json"
BUMO_MANUAL_SENTINEL = "➕ Lainnya (Ketik Manual)"
RESTORE_BOOT_FLAG_FILE = ".supabase_boot_restored.flag"
RESTORE_SAFETY_SNAPSHOT_FILE = ".supabase_restore_safety/latest.json"

WARKOP_GEOJSON_FILE = MASTER_LOKASI_FILE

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
  "LA Bold 16 - Venue Shamrock": 31000
}


EXPECTED_COLUMNS = [
    "Waktu",
    "Transaction_ID",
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
    "Harga_Konsumen",
    "Omset_Rp",
    "Target_SPG_Snapshot",
    "Target_Team_Snapshot",
    "Target_Group_Snapshot",
    "Fee_SPG_Snapshot",
    "Fee_Supervisi_Snapshot",
    "Management_Fee_Mode_Snapshot",
    "Rokok_Asal_BUMO",
    "Latitude",
    "Longitude",
]

SNAPSHOT_COLUMNS = ("Harga_Konsumen", "Omset_Rp", "Target_SPG_Snapshot", "Target_Team_Snapshot", "Target_Group_Snapshot", "Fee_SPG_Snapshot", "Fee_Supervisi_Snapshot", "Management_Fee_Mode_Snapshot")

EXPECTED_SUPERVISI_COLUMNS = [
    "Waktu",
    "Transaction_ID",
    "Promotor",
    "Nama_Supervisi",
    "Plat_Mobil",
    "Kota_Kab",
    "Kecamatan",
    "Warkop_LKK",
    "Alamat_Warkop",
    "Jumlah_Kontak_Manual",
    "Latitude",
    "Longitude",
]

VISIT_STATUS_WAJIB = "Wajib Kunjung"
VISIT_STATUS_TIDAK_WAJIB = "Opsional"
VISIT_STATUS_OPTIONS = [VISIT_STATUS_WAJIB, VISIT_STATUS_TIDAK_WAJIB]

MAX_KUNJUNGAN_LKK_PER_MINGGU = 2
MANUAL_LKK_SENTINEL = "➕ Tambah LKK baru (input manual)…"
LKK_DUPLICATE_DISTANCE_WARNING_METERS = 50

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
DEFAULT_PLATS = ["L 1234 ABC"]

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
    "LA Ice 16": {"target_spg": 50, "target_team": 100, "group": "LA_Bold_Combined"},
    "LA Ice Purple Boost 16": {"target_spg": 50, "target_team": 100, "group": "LA_Bold_Combined"},
    "LA Ice Mangoboost 16": {"target_spg": 50, "target_team": 100, "group": "LA_Bold_Combined"},
    "LA Bold 16": {"target_spg": 50, "target_team": 100, "group": "LA_Bold_Combined"},
    "LA Bold 20": {"target_spg": 50, "target_team": 100, "group": "LA_Bold_Combined"},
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
    "LA_Bold_Combined": "LA Ice & LA Bold (Gabungan)",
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
    "LA_Bold_Combined": TARGET_GROUP_LABELS["LA_Bold_Combined"],
    "Venue_Shamrock": TARGET_GROUP_LABELS["Venue_Shamrock"],
}

@st.cache_data(show_spinner=False, max_entries=16)
def _cached_read_csv(path: str, mtime: int) -> pd.DataFrame:
    return pd.read_csv(path)


@st.cache_data(show_spinner=False, max_entries=16)
def _cached_read_excel(path: str, mtime: int) -> pd.DataFrame:
    df = pd.read_excel(path)
    df.columns = [str(column).strip() for column in df.columns]
    return df


@st.cache_data(show_spinner=False, max_entries=16)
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


def load_geo_tag_mode() -> str:
    settings = _read_json_safe(GEO_TAG_SETTINGS_FILE)
    if isinstance(settings, dict) and settings.get("mode") == GEO_TAG_REQUIRE_POLYGON:
        return GEO_TAG_REQUIRE_POLYGON
    return GEO_TAG_ALLOW_OUTSIDE


def render_toggleable_dataframe(
    data,
    state_key: str,
    title: str = "Tabel Data",
    default_visible: bool = False,
    **dataframe_kwargs,
) -> None:
    is_visible = bool(st.session_state.get(state_key, default_visible))
    col_lbl, col_btn = st.columns([0.72, 0.28])
    with col_lbl:
        st.caption(f"📋 {title}")
    with col_btn:
        btn_label = "🙈 Unview Tabel" if is_visible else "👁️ View Tabel"
        if st.button(btn_label, key=f"btn_toggle_{state_key}", width="stretch"):
            st.session_state[state_key] = not is_visible
            st.rerun()
    if st.session_state.get(state_key, default_visible):
        st.dataframe(paginate_dataframe(data, state_key), **dataframe_kwargs)


def paginate_dataframe(data, state_key: str, page_size: int = 100):
    if isinstance(data, pd.DataFrame):
        dataframe = data
        styler = None
    elif isinstance(data, pd.io.formats.style.Styler):
        dataframe = data.data
        styler = copy.copy(data)
    else:
        return data

    if len(dataframe) <= page_size:
        return data

    page_count = (len(dataframe) + page_size - 1) // page_size
    page_key = f"{state_key}_page"
    try:
        current_page = int(st.session_state.get(page_key, 1))
    except (TypeError, ValueError):
        current_page = 1
    st.session_state[page_key] = min(max(current_page, 1), page_count)

    page = st.number_input(
        "Halaman tabel",
        min_value=1,
        max_value=page_count,
        step=1,
        key=page_key,
    )
    start = (int(page) - 1) * page_size
    end = min(start + page_size, len(dataframe))
    st.caption(f"Menampilkan baris {start + 1}–{end} dari {len(dataframe)}.")
    if styler is not None:
        styler.data = dataframe.iloc[start:end]
        return styler
    return dataframe.iloc[start:end]


def save_geo_tag_mode(mode: str) -> None:
    if mode not in {GEO_TAG_REQUIRE_POLYGON, GEO_TAG_ALLOW_OUTSIDE}:
        raise ValueError(f"Mode geotag tidak valid: {mode}")
    write_json_atomic(GEO_TAG_SETTINGS_FILE, {"mode": mode})
    trigger_auto_supabase_backup("Pengaturan Geotag")


def can_submit_spg_sale(mode: str, gps_available: bool, is_inside_geofence: bool) -> bool:
    return gps_available and (
        mode == GEO_TAG_ALLOW_OUTSIDE or is_inside_geofence
    )


@st.cache_data(show_spinner=False, max_entries=16)
def _cached_load_db_transformed(path: str, mtime: int) -> pd.DataFrame:
    df = pd.read_csv(path)
    if "Usia" in df.columns and "Range_Umur" not in df.columns:
        df = df.rename(columns={"Usia": "Range_Umur"})
    for column in EXPECTED_COLUMNS:
        if column not in df.columns:
            df[column] = "-"
    return df[EXPECTED_COLUMNS]


def load_database():
    if os.path.exists(DB_FILE):
        try:
            return _cached_load_db_transformed(DB_FILE, _file_mtime(DB_FILE)).copy()
        except Exception:
            return pd.DataFrame(columns=EXPECTED_COLUMNS)
    return pd.DataFrame(columns=EXPECTED_COLUMNS)


def save_database(df):
    with _supabase_queue_guard(DB_FILE):
        write_dataframe_atomic(df, DB_FILE)


def _normalize_consumer_name(value) -> str:
    if value is None or pd.isna(value):
        return ""
    return " ".join(str(value).casefold().split())


def find_consecutive_consumer_duplicate(
    existing_records: pd.DataFrame,
    new_record: dict,
) -> dict | None:
    """Return the latest same-context record if the consumer name is repeated."""
    required_columns = {
        "Waktu",
        "Promotor",
        "Kota_Kab",
        "Kecamatan",
        "Warkop_LKK",
        "Nama_Konsumen",
    }
    if existing_records.empty or not required_columns.issubset(existing_records.columns):
        return None

    consumer_name = _normalize_consumer_name(new_record.get("Nama_Konsumen"))
    work_date = str(new_record.get("Waktu", "")).strip()[:10]
    if not consumer_name or len(work_date) != 10:
        return None

    same_context = existing_records.copy()
    for column in ("Promotor", "Kota_Kab", "Kecamatan", "Warkop_LKK"):
        expected = _normalize_consumer_name(new_record.get(column))
        same_context = same_context[
            same_context[column].map(_normalize_consumer_name) == expected
        ]
    same_context = same_context[
        same_context["Waktu"].fillna("").astype(str).str.startswith(work_date)
    ]
    if same_context.empty:
        return None

    previous_record = same_context.iloc[-1]
    if _normalize_consumer_name(previous_record["Nama_Konsumen"]) == consumer_name:
        return previous_record.to_dict()
    return None


def parse_uploaded_sales_file(uploaded_file) -> pd.DataFrame:
    file_name = (getattr(uploaded_file, "name", "") or "").lower()
    if file_name.endswith(".xlsx"):
        excel_file = pd.ExcelFile(uploaded_file)
        sheet_name = "Data_Penjualan" if "Data_Penjualan" in excel_file.sheet_names else excel_file.sheet_names[0]
        df = pd.read_excel(excel_file, sheet_name=sheet_name)
    elif file_name.endswith(".csv"):
        df = pd.read_csv(uploaded_file)
    else:
        raise ValueError("Format file harus berupa .xlsx atau .csv.")

    df.columns = [str(col).strip() for col in df.columns]
    if "Usia" in df.columns and "Range_Umur" not in df.columns:
        df = df.rename(columns={"Usia": "Range_Umur"})

    legacy_required = [c for c in EXPECTED_COLUMNS if c not in SNAPSHOT_COLUMNS and c != "Transaction_ID"]
    missing_cols = [col for col in legacy_required if col not in df.columns]
    if missing_cols:
        raise ValueError(f"Kolom wajib tidak ditemukan: {', '.join(missing_cols)}")

    for col in (*SNAPSHOT_COLUMNS, "Transaction_ID"):
        if col not in df.columns:
            df[col] = pd.NA
    df = df[EXPECTED_COLUMNS].copy()
    df["Jumlah_Bungkus"] = pd.to_numeric(df["Jumlah_Bungkus"], errors="coerce").fillna(0).astype(int)
    df["Waktu"] = df["Waktu"].astype(str).str.strip()
    return df


def _sanitize_json_payload(value):
    if isinstance(value, dict):
        return {str(k): _sanitize_json_payload(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_json_payload(v) for v in value]
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if hasattr(value, "item"):
        try:
            return _sanitize_json_payload(value.item())
        except Exception:
            pass
    return value


WIB_TIMEZONE = timezone(timedelta(hours=7))
WIB_TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"


def _parse_waktu_datetime(value):
    if pd.isna(value):
        return pd.NaT

    text = str(value).strip()
    if not text:
        return pd.NaT
    if text.casefold().endswith("(wib)"):
        text = text[:-5].strip()

    day_first = bool(re.match(r"^\d{1,2}[-/]\d{1,2}[-/]\d{4}", text))
    parsed = pd.to_datetime(text, errors="coerce", dayfirst=day_first)
    if pd.isna(parsed):
        return pd.NaT
    if getattr(parsed, "tzinfo", None) is not None:
        parsed = parsed.tz_convert(WIB_TIMEZONE).tz_localize(None)
    return parsed


def _parse_waktu_series(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series.apply(_parse_waktu_datetime), errors="coerce")


def _format_waktu_wib(value) -> str:
    parsed = _parse_waktu_datetime(value)
    if pd.isna(parsed):
        raise ValueError(f"Format tanggal/waktu tidak valid: {value!r}")
    return f"{parsed.strftime(WIB_TIMESTAMP_FORMAT)} (WIB)"


def _format_schedule_date(value) -> str:
    if value is None or pd.isna(value):
        return ""
    raw_value = str(value).strip()
    if not raw_value:
        return ""
    normalized = re.sub(r"\s*\(WIB\)\s*$", "", raw_value, flags=re.IGNORECASE)
    if not normalized:
        return ""
    # DD-MM-YYYY (format Excel jadwal) tidak boleh dibaca sebagai MM-DD-YYYY.
    parsed = _schedule_entry.parse_schedule_date(normalized)
    if parsed is None:
        iso = re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}", normalized)
        parsed = pd.to_datetime(normalized, errors="coerce", dayfirst=not iso)
    if pd.isna(parsed):
        raise ValueError(f"Format tanggal jadwal tidak valid: {value!r}")
    return parsed.strftime("%Y-%m-%d")


def _schedule_date_header(value) -> str:
    # Format header kolom tanggal yang dipakai schedule_entry.date_column().
    formatted = _format_schedule_date(value)
    return f"{formatted} 00:00:00" if formatted else formatted


def _normalize_schedule_date_header(value) -> str:
    if isinstance(value, (date, datetime, pd.Timestamp)):
        return _schedule_date_header(value)
    label = str(value).strip()
    if re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:\b|[ T])", label):
        return _schedule_date_header(label)
    return label


def _normalize_waktu_to_wib(series: pd.Series) -> pd.Series:
    normalized = []
    invalid_rows = []
    for row_number, value in enumerate(series.tolist(), start=2):
        parsed = _parse_waktu_datetime(value)
        if pd.isna(parsed):
            invalid_rows.append(row_number)
            normalized.append("")
        else:
            normalized.append(f"{parsed.strftime(WIB_TIMESTAMP_FORMAT)} (WIB)")

    if invalid_rows:
        rows = ", ".join(str(row) for row in invalid_rows[:10])
        more = " dan lainnya" if len(invalid_rows) > 10 else ""
        raise ValueError(
            "Format Waktu tidak valid pada baris "
            f"{rows}{more}. Gunakan YYYY-MM-DD HH:MM:SS (WIB)."
        )
    return pd.Series(normalized, index=series.index, dtype="object")


def render_admin_upload_sales():
    st.markdown("## 📤 Upload Data Penjualan (XLSX & CSV)")
    st.caption("Unggah file rekap penjualan harian format `.xlsx` (sheet `Data_Penjualan`) atau `.csv`.")

    uploaded_file = st.file_uploader(
        "Pilih file penjualan (.xlsx atau .csv)",
        type=["xlsx", "csv"],
        key="admin_upload_sales_file",
    )
    if uploaded_file is None:
        st.info("Silakan pilih file `.xlsx` atau `.csv` untuk memulai pratinjau dan import.")
        if st.button("⬅️ Kembali ke Dashboard", key="btn_back_upload_sales_empty"):
            st.session_state["admin_view"] = "Dashboard"
            st.rerun()
        return

    try:
        df_incoming = parse_uploaded_sales_file(uploaded_file)
        if "Waktu" in df_incoming.columns:
            df_incoming = df_incoming.copy()
            df_incoming["Waktu"] = _normalize_waktu_to_wib(df_incoming["Waktu"])
    except Exception as exc:
        st.error(f"Gagal membaca file: {exc}")
        return

    col1, col2, col3 = st.columns(3)
    col1.metric("Jumlah Baris", f"{len(df_incoming):,}")
    col2.metric("Total Bungkus", f"{int(df_incoming['Jumlah_Bungkus'].sum()):,}")
    col3.metric("Jumlah Brand Unik", f"{df_incoming['Brand_Rokok'].nunique():,}")

    st.dataframe(df_incoming.head(20), width="stretch", hide_index=True)

    import_mode = st.radio(
        "Mode penyimpanan ke database lokal (`rekap_laporan_spg.csv`)",
        options=["Gabungkan & Hapus Duplikat", "Timpa Seluruh Data Lama"],
        index=0,
        key="admin_upload_sales_mode",
    )
    is_overwrite = import_mode == "Timpa Seluruh Data Lama"
    if is_overwrite:
        st.warning("Mode Timpa akan mengganti SELURUH data penjualan lokal dengan isi file. Backup CSV lama dibuat otomatis sebelum penggantian. Transaksi baru yang masuk setelah impor tetap dapat ditambahkan.")
        st.info("Perhatian: riwayat transaksi di Supabase tidak dihapus. Saat startup/replay, transaksi lama dari Supabase mungkin muncul kembali. Gunakan mode ini hanya setelah memastikan strategi sinkronisasi data Anda.")
        confirm_overwrite = st.checkbox(
            "Saya memahami bahwa seluruh data penjualan lokal lama akan diganti.",
            key="admin_upload_sales_confirm_overwrite",
        )
    else:
        confirm_overwrite = True
    sync_supabase = st.checkbox(
        "Antrikan / sinkronkan juga ke Supabase (jika tersedia)",
        value=False,
        key="admin_upload_sales_sync_supa",
        disabled=is_overwrite,
    )

    c_save, c_back = st.columns([1, 1])
    with c_save:
        if st.button("💾 Proses & Simpan Data Penjualan", type="primary", width="stretch", key="btn_save_uploaded_sales"):
            if not confirm_overwrite:
                st.error("Centang konfirmasi Timpa Seluruh Data Lama terlebih dahulu.")
                st.stop()
            if df_incoming.empty:
                st.error("File penjualan tidak berisi transaksi. Impor dibatalkan.")
                st.stop()
            try:
                df_final = import_transactions_atomic(
                df_incoming, import_mode, DB_FILE, EXPECTED_COLUMNS,
                    ["Waktu", "Promotor", "Nama_SPG", "Warkop_LKK", "Brand_Rokok", "Nama_Konsumen", "Jumlah_Bungkus"],
                )
            except (OSError, RuntimeError, ValueError) as exc:
                st.error(f"Impor dibatalkan: {exc}")
                st.stop()

            if sync_supabase and not is_overwrite:
                clean_records = _sanitize_json_payload(
                    df_incoming.astype(object).where(pd.notna(df_incoming), None).to_dict(orient="records")
                )
                for row in clean_records:
                    enqueue_supabase_entry("spg_sale", row)
                try:
                    flush_supabase_entry_queue()
                except Exception as exc:
                    st.warning(
                        f"Data tersimpan lokal & masuk antrean, tetapi sinkronisasi langsung ke Supabase tertunda: {exc}"
                    )

            st.success(f"✅ Berhasil menyimpan {len(df_incoming):,} baris. Total data aktif sekarang: {len(df_final):,} baris.")
    with c_back:
        if st.button("⬅️ Kembali ke Dashboard", width="stretch", key="btn_back_upload_sales"):
            st.session_state["admin_view"] = "Dashboard"
            st.rerun()


def parse_uploaded_supervisi_file(uploaded_file) -> pd.DataFrame:
    file_name = (getattr(uploaded_file, "name", "") or "").lower()
    if file_name.endswith(".xlsx"):
        excel_file = pd.ExcelFile(uploaded_file)
        sheet_name = (
            "Rekap_Kontak_Supervisi"
            if "Rekap_Kontak_Supervisi" in excel_file.sheet_names
            else excel_file.sheet_names[0]
        )
        frame = pd.read_excel(excel_file, sheet_name=sheet_name)
    elif file_name.endswith(".csv"):
        frame = pd.read_csv(uploaded_file)
    else:
        raise ValueError("Format file harus berupa .xlsx atau .csv.")

    frame.columns = [str(column).strip() for column in frame.columns]
    required_columns = [
        "Waktu",
        "Promotor",
        "Kota_Kab",
        "Kecamatan",
        "Warkop_LKK",
        "Jumlah_Kontak_Manual",
    ]
    missing_columns = [
        column for column in required_columns if column not in frame.columns
    ]
    if missing_columns:
        raise ValueError(
            "Kolom wajib tidak ditemukan: " + ", ".join(missing_columns)
        )

    for column in EXPECTED_SUPERVISI_COLUMNS:
        if column not in frame.columns:
            frame[column] = "-"
    frame = frame[EXPECTED_SUPERVISI_COLUMNS].copy()
    frame["Waktu"] = _normalize_waktu_to_wib(frame["Waktu"])
    frame["Jumlah_Kontak_Manual"] = pd.to_numeric(
        frame["Jumlah_Kontak_Manual"], errors="coerce"
    )
    invalid_contacts = (
        frame["Jumlah_Kontak_Manual"].isna()
        | frame["Jumlah_Kontak_Manual"].lt(0)
        | frame["Jumlah_Kontak_Manual"].mod(1).ne(0)
    )
    if invalid_contacts.any():
        rows = (frame.index[invalid_contacts] + 2).tolist()
        row_labels = ", ".join(str(row) for row in rows[:10])
        more = " dan lainnya" if len(rows) > 10 else ""
        raise ValueError(
            "Jumlah_Kontak_Manual harus berupa bilangan bulat ≥ 0 pada baris "
            f"{row_labels}{more}."
        )
    frame["Jumlah_Kontak_Manual"] = frame["Jumlah_Kontak_Manual"].astype(int)
    for column in (
        "Promotor",
        "Plat_Mobil",
        "Kota_Kab",
        "Kecamatan",
        "Warkop_LKK",
        "Alamat_Warkop",
    ):
        frame[column] = frame[column].fillna("-").astype(str).str.strip()

    return frame


def render_admin_upload_supervisi():
    st.markdown("## 📤 Upload Data Laporan Supervisi (XLSX & CSV)")
    st.caption(
        "Unggah data jumlah kontak konsumen Supervisi. File Excel akan memakai "
        "sheet `Rekap_Kontak_Supervisi` jika tersedia, selain itu sheet pertama."
    )

    uploaded_file = st.file_uploader(
        "Pilih file laporan Supervisi (.xlsx atau .csv)",
        type=["xlsx", "csv"],
        key="admin_upload_supervisi_file",
    )
    if uploaded_file is None:
        st.info("Silakan pilih file untuk melihat pratinjau dan mengimpor laporan Supervisi.")
        if st.button(
            "⬅️ Kembali ke Dashboard",
            key="btn_back_upload_supervisi_empty",
        ):
            st.session_state["admin_view"] = "Dashboard"
            st.rerun()
        return

    try:
        incoming = parse_uploaded_supervisi_file(uploaded_file)
    except Exception as exc:
        st.error(f"Gagal membaca file laporan Supervisi: {exc}")
        return

    col1, col2 = st.columns(2)
    col1.metric("Jumlah Baris", f"{len(incoming):,}")
    col2.metric(
        "Total Kontak Konsumen",
        f"{int(incoming['Jumlah_Kontak_Manual'].sum()):,}",
    )
    st.dataframe(incoming.head(20), width="stretch", hide_index=True)

    import_mode = st.radio(
        f"Mode penyimpanan ke database lokal (`{DB_SUPERVISI_KONTAK_FILE}`)",
        options=["Gabungkan & Hapus Duplikat", "Timpa Seluruh Data Lama"],
        index=0,
        key="admin_upload_supervisi_mode",
    )
    is_overwrite = import_mode == "Timpa Seluruh Data Lama"
    if is_overwrite:
        st.warning(
            "Mode Timpa akan mengganti SELURUH data laporan Supervisi lokal dengan isi file. "
            "Backup CSV lama dibuat otomatis sebelum penggantian. Laporan baru yang masuk "
            "setelah impor tetap dapat ditambahkan."
        )
        st.info(
            "Perhatian: riwayat laporan Supervisi di Supabase tidak dihapus. "
            "Saat startup/replay, laporan lama dari Supabase mungkin muncul kembali. "
            "Gunakan mode ini hanya setelah memastikan strategi sinkronisasi data Anda."
        )
        confirm_overwrite = st.checkbox(
            "Saya memahami bahwa seluruh data laporan Supervisi lokal lama akan diganti.",
            key="admin_upload_supervisi_confirm_overwrite",
        )
    else:
        confirm_overwrite = True
    sync_supabase = st.checkbox(
        "Antrikan / sinkronkan juga ke Supabase (jika tersedia)",
        value=False,
        key="admin_upload_supervisi_sync_supa",
        disabled=is_overwrite,
    )

    save_column, back_column = st.columns(2)
    with save_column:
        if st.button(
            "💾 Proses & Simpan Laporan Supervisi",
            type="primary",
            width="stretch",
            key="btn_save_uploaded_supervisi",
        ):
            if not confirm_overwrite:
                st.error("Centang konfirmasi Timpa Seluruh Data Lama terlebih dahulu.")
                st.stop()
            if incoming.empty:
                st.error("File laporan Supervisi tidak berisi data. Impor dibatalkan.")
                st.stop()
            try:
                final = import_transactions_atomic(
                    incoming,
                    import_mode,
                    DB_SUPERVISI_KONTAK_FILE,
                    EXPECTED_SUPERVISI_COLUMNS,
                    [
                        "Waktu",
                        "Promotor",
                        "Kota_Kab",
                        "Kecamatan",
                        "Warkop_LKK",
                        "Jumlah_Kontak_Manual",
                    ],
                )
            except (OSError, RuntimeError, ValueError) as exc:
                st.error(f"Impor dibatalkan: {exc}")
                st.stop()

            if sync_supabase and not is_overwrite:
                clean_records = _sanitize_json_payload(
                    incoming.astype(object)
                    .where(pd.notna(incoming), None)
                    .to_dict(orient="records")
                )
                for row in clean_records:
                    enqueue_supabase_entry("supervisor_report", row)
                try:
                    flush_supabase_entry_queue()
                except Exception as exc:
                    st.warning(
                        "Data tersimpan lokal dan masuk antrean, tetapi sinkronisasi "
                        f"langsung ke Supabase tertunda: {exc}"
                    )

            st.success(
                f"Berhasil mengimpor {len(incoming):,} baris. "
                f"Total laporan Supervisi sekarang: {len(final):,} baris."
            )
    with back_column:
        if st.button(
            "⬅️ Kembali ke Dashboard",
            width="stretch",
            key="btn_back_upload_supervisi",
        ):
            st.session_state["admin_view"] = "Dashboard"
            st.rerun()


@st.cache_data(show_spinner=False)
def _cached_load_sup_transformed(path: str, mtime: int) -> pd.DataFrame:
    df = pd.read_csv(path)
    for column in EXPECTED_SUPERVISI_COLUMNS:
        if column not in df.columns:
            df[column] = "-"
    return df[EXPECTED_SUPERVISI_COLUMNS]


def load_supervisi_database():
    if os.path.exists(DB_SUPERVISI_KONTAK_FILE):
        try:
            return _cached_load_sup_transformed(
                DB_SUPERVISI_KONTAK_FILE,
                _file_mtime(DB_SUPERVISI_KONTAK_FILE),
            ).copy()
        except Exception:
            return pd.DataFrame(columns=EXPECTED_SUPERVISI_COLUMNS)
    return pd.DataFrame(columns=EXPECTED_SUPERVISI_COLUMNS)


def save_supervisi_database(df):
    with _supabase_queue_guard(DB_SUPERVISI_KONTAK_FILE):
        write_dataframe_atomic(df, DB_SUPERVISI_KONTAK_FILE)


def load_master_lokasi_excel():
    path = MASTER_LOKASI_FILE
    if os.path.exists(path):
        try:
            df = _cached_read_excel(path, _file_mtime(path)).copy()
        except Exception as exc:
            st.error(f"Gagal membaca file Excel {path}: {exc}")
            return pd.DataFrame(columns=["Kota", "Kecamatan", "Nama Warkop / LKK", "Alamat Warkop / LKK"])

        df = normalize_location_master_columns(df)

        for col in ["Kota", "Kecamatan", "Nama Warkop / LKK", "Alamat Warkop / LKK"]:
            if col not in df.columns:
                df[col] = ""
            df[col] = df[col].fillna("").astype(str).str.strip()

        valid_name = ~df["Nama Warkop / LKK"].str.casefold().isin(
            {"", "nan", "none"}
        )
        valid_district = ~df["Kecamatan"].str.casefold().isin(
            {"", "nan", "none"}
        )
        df = df[valid_name & valid_district].copy()

        return df.reset_index(drop=True)

    st.error(f"File {path} tidak ditemukan di root project.")
    return pd.DataFrame(columns=["Kota", "Kecamatan", "Nama Warkop / LKK", "Alamat Warkop / LKK"])


def save_master_lokasi_excel(df_excel):
    try:
        write_dataframe_atomic(
            location_master_for_storage(df_excel),
            MASTER_LOKASI_FILE,
            sheet_name="Data LKK Rapih",
        )
        return True
    except Exception as exc:
        st.error(f"Gagal menyimpan file Excel: {exc}")
        return False


def append_new_lkk_to_master(
    kota: str,
    kecamatan: str,
    nama_warkop: str,
    alamat: str,
    latitude: float,
    longitude: float,
    allow_duplicate: bool = False,
) -> bool:
    """Append an LKK only after validating its district and duplicate status."""
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError):
        return False
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        return False

    df_master = load_master_lokasi_excel()
    if df_master is None:
        df_master = pd.DataFrame(
            columns=["Kota", "Kecamatan", "Nama Warkop / LKK", "Alamat Warkop / LKK"]
        )

    c_kota = next((c for c in df_master.columns if "kota" in str(c).lower()), "Kota")
    c_kec = next((c for c in df_master.columns if "kec" in str(c).lower() or "wilayah" in str(c).lower()), "Kecamatan")
    c_wrk = next((c for c in df_master.columns if "warkop" in str(c).lower() or "lkk" in str(c).lower() or "nama" in str(c).lower()), "Nama Warkop / LKK")
    c_alm = next((c for c in df_master.columns if "alamat" in str(c).lower() or "address" in str(c).lower()), "Alamat Warkop / LKK")
    c_lat = next(
        (c for c in df_master.columns if str(c).strip().casefold() == "latitude"),
        "Latitude",
    )
    c_lon = next(
        (c for c in df_master.columns if str(c).strip().casefold() == "longitude"),
        "Longitude",
    )

    kota_cf = _normalize_lkk_value(kota)
    kec_cf = _normalize_lkk_value(kecamatan)
    wrk_cf = _normalize_lkk_value(nama_warkop)

    if not wrk_cf or not kec_cf:
        return False

    dup = (
        df_master[c_kec].map(_normalize_lkk_value).eq(kec_cf)
        & df_master[c_wrk].map(_normalize_lkk_value).eq(wrk_cf)
    )
    if c_kota in df_master.columns:
        dup &= df_master[c_kota].map(_normalize_lkk_value).eq(kota_cf)
    if c_alm in df_master.columns:
        exact_address = (
            df_master[c_alm]
            .astype(str)
            .map(_normalize_lkk_value)
            .eq(_normalize_lkk_value(alamat))
        )
        if (dup & exact_address).any():
            return False
    if dup.any() and not allow_duplicate:
        return False
    if is_point_within_kecamatan(kecamatan, latitude, longitude) is not True:
        return False

    new_row = {
        c_kota: str(kota or "Surabaya").strip(),
        c_kec: str(kecamatan).strip(),
        c_wrk: str(nama_warkop).strip(),
        c_alm: str(alamat or "-").strip() or "-",
        c_lat: latitude,
        c_lon: longitude,
    }
    df_master = pd.concat([df_master, pd.DataFrame([new_row])], ignore_index=True)
    return save_master_lokasi_excel(df_master)


def find_similar_lkk_master_names(
    df_master: pd.DataFrame,
    nama_warkop: str,
    kota: str,
    kecamatan: str,
) -> list[tuple[str, float]]:
    """Cari nama LKK di kota/kecamatan yang sama dengan kemiripan minimal 80%."""
    if df_master is None or df_master.empty or not nama_warkop.strip():
        return []

    required_columns = {"Kota", "Kecamatan", "Nama Warkop / LKK"}
    if not required_columns.issubset(df_master.columns):
        return []

    def normalize_name(value: object) -> str:
        return re.sub(r"[^\w]+", " ", str(value).casefold()).strip()

    proposed = normalize_name(nama_warkop)
    same_area = df_master[
        df_master["Kota"].astype(str).str.strip().str.casefold()
        .eq(str(kota).strip().casefold())
        & df_master["Kecamatan"].astype(str).str.strip().str.casefold()
        .eq(str(kecamatan).strip().casefold())
    ]

    matches: dict[str, tuple[str, float]] = {}
    for existing_name in same_area["Nama Warkop / LKK"].dropna().astype(str):
        normalized_existing = normalize_name(existing_name)
        if not normalized_existing:
            continue
        similarity = SequenceMatcher(
            None, proposed, normalized_existing, autojunk=False
        ).ratio()
        if similarity >= 0.8:
            matches[normalized_existing] = (existing_name.strip(), similarity)

    return sorted(matches.values(), key=lambda match: match[1], reverse=True)


def _normalize_lkk_value(value: object) -> str:
    text = str(value).strip()
    if text.casefold() in {"nan", "none", "<na>"}:
        return ""
    return " ".join(text.casefold().split())


def find_exact_lkk_master_duplicate(
    df_master: pd.DataFrame,
    kota: str,
    kecamatan: str,
    nama_warkop: str,
    alamat: str,
) -> tuple[str, str] | None:
    if df_master is None or df_master.empty:
        return None
    required_columns = {"Kota", "Kecamatan", "Nama Warkop / LKK"}
    if not required_columns.issubset(df_master.columns):
        return None
    alamat_column = next(
        (column for column in df_master.columns if "alamat" in str(column).casefold()),
        None,
    )
    for _, row in df_master.iterrows():
        if (
            _normalize_lkk_value(row.get("Kota")) == _normalize_lkk_value(kota)
            and _normalize_lkk_value(row.get("Kecamatan"))
            == _normalize_lkk_value(kecamatan)
            and _normalize_lkk_value(row.get("Nama Warkop / LKK"))
            == _normalize_lkk_value(nama_warkop)
            and _normalize_lkk_value(row.get(alamat_column, "") if alamat_column else "")
            == _normalize_lkk_value(alamat)
        ):
            return (
                str(row.get("Nama Warkop / LKK", "")).strip(),
                str(row.get(alamat_column, "") if alamat_column else "").strip(),
            )
    return None


def find_nearby_lkk_master_points(
    df_master: pd.DataFrame,
    latitude: float,
    longitude: float,
    threshold_meters: float = LKK_DUPLICATE_DISTANCE_WARNING_METERS,
) -> list[tuple[str, str, float]]:
    if df_master is None or df_master.empty:
        return []
    latitude_column = next(
        (column for column in df_master.columns if str(column).strip().casefold() == "latitude"),
        None,
    )
    longitude_column = next(
        (column for column in df_master.columns if str(column).strip().casefold() == "longitude"),
        None,
    )
    name_column = next(
        (
            column
            for column in df_master.columns
            if "warkop" in str(column).casefold()
            or "lkk" in str(column).casefold()
            or "nama" in str(column).casefold()
        ),
        None,
    )
    address_column = next(
        (column for column in df_master.columns if "alamat" in str(column).casefold()),
        None,
    )
    if not latitude_column or not longitude_column or not name_column:
        return []

    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError):
        return []
    if not math.isfinite(latitude) or not math.isfinite(longitude):
        return []
    latitude_radians = math.radians(latitude)
    nearby = []
    seen = set()
    for _, row in df_master.iterrows():
        existing_latitude = _normalize_map_coordinate(
            row.get(latitude_column), "latitude"
        )
        existing_longitude = _normalize_map_coordinate(
            row.get(longitude_column), "longitude"
        )
        if not math.isfinite(existing_latitude) or not math.isfinite(existing_longitude):
            continue

        lat_delta = math.radians(existing_latitude - latitude)
        lon_delta = math.radians(existing_longitude - longitude)
        haversine = (
            math.sin(lat_delta / 2) ** 2
            + math.cos(latitude_radians)
            * math.cos(math.radians(existing_latitude))
            * math.sin(lon_delta / 2) ** 2
        )
        distance = 6_371_000 * 2 * math.atan2(
            math.sqrt(haversine), math.sqrt(max(0, 1 - haversine))
        )
        if distance > threshold_meters:
            continue

        name = str(row.get(name_column, "")).strip()
        address = str(row.get(address_column, "") if address_column else "").strip()
        key = (_normalize_lkk_value(name), _normalize_lkk_value(address), round(distance))
        if key not in seen:
            seen.add(key)
            nearby.append((name, address, distance))
    return sorted(nearby, key=lambda match: match[2])


def _build_lkk_duplicate_confirmation_signature(
    kota: str,
    kecamatan: str,
    nama_warkop: str,
    alamat: str,
    similar_matches: list[tuple[str, float]],
    nearby_matches: list[tuple[str, str, float]],
) -> tuple:
    return (
        _normalize_lkk_value(kota),
        _normalize_lkk_value(kecamatan),
        _normalize_lkk_value(nama_warkop),
        _normalize_lkk_value(alamat),
        tuple(
            (_normalize_lkk_value(name), round(similarity, 4))
            for name, similarity in similar_matches
        ),
        tuple(
            sorted(
                (
                    _normalize_lkk_value(name),
                    _normalize_lkk_value(address),
                )
                for name, address, _ in nearby_matches
            )
        ),
    )

@st.cache_data(show_spinner=False)
def load_warkop_titik(path: str = WARKOP_GEOJSON_FILE, mtime: int = 0) -> pd.DataFrame:
    """Load titik warkop dari Excel (sheet Data LKK Rapih) untuk layer peta."""
    empty_cols = ["Nama", "Alamat", "Latitude", "Longitude", "Sektor", "Zona"]

    if not os.path.exists(path):
        return pd.DataFrame(columns=empty_cols)

    try:
        xls = pd.ExcelFile(path)
        sheet_name = "Data LKK Rapih" if "Data LKK Rapih" in xls.sheet_names else xls.sheet_names[0]
        df = pd.read_excel(xls, sheet_name=sheet_name)
    except Exception:
        return pd.DataFrame(columns=empty_cols)

    df.columns = [str(c).strip() for c in df.columns]
    if "Sektor" not in df.columns:
        sector_column = next(
            (
                column
                for column in df.columns
                if str(column).strip().casefold()
                in {"kecamatan", "kecamatan/sektor", "wilayah"}
            ),
            None,
        )
        if sector_column is not None:
            df = df.rename(columns={sector_column: "Sektor"})
    rename_map = {
        "Nama LKK (Rapih)": "Nama",
        "Nama LKK": "Nama",
        "Nama Warkop / LKK": "Nama",
        "Alamat LKK (Rapih)": "Alamat",
        "Alamat LKK": "Alamat",
        "Alamat Warkop / LKK": "Alamat",
        "SEKTOR": "Sektor",
        "Sektor": "Sektor",
        "ZONA": "Zona",
        "Zona": "Zona",
    }
    df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})

    if "Latitude" not in df.columns:
        df["Latitude"] = None
    if "Longitude" not in df.columns:
        df["Longitude"] = None
    df["Latitude"] = pd.to_numeric(df["Latitude"], errors="coerce")
    df["Longitude"] = pd.to_numeric(df["Longitude"], errors="coerce")
    df = df.dropna(subset=["Latitude", "Longitude"]).copy()

    for col in ("Nama", "Alamat", "Sektor", "Zona"):
        if col not in df.columns:
            df[col] = ""
        df[col] = df[col].astype(str).str.strip()

    return df[empty_cols].reset_index(drop=True)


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


def save_master_akses(akses_cfg: dict) -> bool:
    payload = {
        "supervisi_default_pin": str(akses_cfg.get("supervisi_default_pin") or DEFAULT_SUPERVISI_PIN).strip(),
        "spg_default_pin": str(akses_cfg.get("spg_default_pin") or DEFAULT_SPG_PIN).strip(),
        "require_spg_pin": bool(akses_cfg.get("require_spg_pin", False)),
        "supervisi_pins": {
            str(key).strip(): str(value).strip()
            for key, value in (akses_cfg.get("supervisi_pins") or {}).items()
            if str(key).strip() and str(value).strip()
        },
        "spg_pins": {
            str(key).strip(): str(value).strip()
            for key, value in (akses_cfg.get("spg_pins") or {}).items()
            if str(key).strip() and str(value).strip()
        },
    }
    write_json_atomic(MASTER_AKSES_FILE, payload)
    trigger_auto_supabase_backup("PIN & Hak Akses")
    return True


def verify_user_pin(role: str, person_name: str, entered_pin: str, akses_cfg: dict | None = None) -> bool:
    cfg = akses_cfg if isinstance(akses_cfg, dict) else load_master_akses()
    pin_in = str(entered_pin or "").strip()
    if not pin_in:
        return False

    role_norm = str(role or "").strip().casefold()
    person_key = str(person_name or "").strip().casefold()

    if role_norm == "supervisi":
        expected = cfg.get("supervisi_default_pin", DEFAULT_SUPERVISI_PIN)
        for key, value in cfg.get("supervisi_pins", {}).items():
            if str(key).strip().casefold() == person_key and str(value).strip():
                expected = str(value).strip()
                break
        return hmac.compare_digest(_hash_pin(pin_in), _hash_pin(expected))

    if role_norm == "spg":
        expected = cfg.get("spg_default_pin", DEFAULT_SPG_PIN)
        for key, value in cfg.get("spg_pins", {}).items():
            if str(key).strip().casefold() == person_key and str(value).strip():
                expected = str(value).strip()
                break
        return hmac.compare_digest(_hash_pin(pin_in), _hash_pin(expected))

    return False


def verify_admin_password(entered_password: str) -> bool:
    try:
        expected = st.secrets.get("ADMIN_PASSWORD")
    except FileNotFoundError:
        expected = None
    expected = expected or os.environ.get("ADMIN_PASSWORD")
    if not expected:
        st.error("Password admin belum dikonfigurasi. Atur ADMIN_PASSWORD di Streamlit secrets atau environment.")
        return False
    return hmac.compare_digest(str(entered_password or ""), str(expected or ""))


def reset_session_on_user_change():
    st.session_state["logged_in"] = False
    st.session_state.pop("spg_pending_consumer_report", None)
    st.session_state["user_spg"] = st.session_state.get("selected_team_login", "")
    st.session_state["nama_supervisi_aktif"] = ""
    st.session_state["spg_terjadwal_list"] = []
    st.session_state["sektor_terjadwal_login"] = ""
    st.session_state["spg_authenticated_name"] = ""
    st.session_state["show_titik_lkk_spg"] = False
    st.session_state["draft_konsumen"] = ""
    st.session_state["draft_nohp"] = ""
    st.session_state["draft_ig"] = ""
    st.session_state["draft_bungkus"] = 0
    st.session_state["draft_bumo"] = ""
    st.session_state["draft_brand"] = ""
    st.session_state["draft_gender"] = "L"
    st.session_state["draft_range_umur"] = ""
    st.session_state["spg_form_nonce"] = st.session_state.get("spg_form_nonce", 0) + 1
    st.session_state["sup_kontak_nonce"] = st.session_state.get("sup_kontak_nonce", 0) + 1

# ====================================================
# BACKUP DAN RESTORE GOOGLE SHEETS / SUPABASE
# ====================================================
# Source: core/backup.py
GOOGLE_SHEET_BACKUP_TABS = {
    "rekap_laporan": "Rekap_Laporan",
    "rekap_supervisi": "Rekap_Supervisi",
    "jadwal_spg": "Jadwal_SPG",
    "master_warkop": "Master_Warkop",
    "nama_spg": "Master_Nama_SPG",
    "nama_supervisi": "Master_Nama_Supervisi",
    "nama_team": "Master_Nama_Team",
    "team_brand": "Master_Team_Brand",
    "brand_rokok": "Master_Brand_Rokok",
    "target_brand": "Master_Target_Brand",
    "harga_konsumen": "Master_Harga_Konsumen",
    "fee_master": "Master_Fee_SPG_Supervisi",
    "management_fee_master": "Master_Management_Fee",
    "plat_kendaraan": "Master_Plat_Kendaraan",
    "jadwal_detail": "Jadwal_SPG_Detail",
    "akses_user": "Master_Akses_User",
    "status_warkop": "Status_Warkop_Kunjungan",
    "pengaturan_geotag": "Pengaturan_Geotag",
    "stok_supervisi": "Stok_Supervisi",
    "titik_lkk_aktif": "Titik_LKK_Aktif_Team",
    "master_bumo": "Master_BUMO",
    "geojson_index": "GeoJSON_Index",
}


def get_google_sheet_backup_token():
    try:
        token = st.secrets.get(
            "GOOGLE_SHEET_TOKEN",
            os.environ.get("GOOGLE_SHEET_TOKEN", ""),
        )
    except FileNotFoundError:
        token = os.environ.get("GOOGLE_SHEET_TOKEN", "")
    return str(token or "").strip()


def _snapshot_fingerprint(snapshot: dict) -> str:
    payload = {
        key: value for key, value in snapshot.items() if key != "snapshot_sha256"
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=google_json_default,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validate_supabase_snapshot(snapshot: dict) -> bool:
    if not isinstance(snapshot, dict) or snapshot.get("backup_version") != 1:
        raise RuntimeError("Versi backup Supabase tidak didukung.")
    fingerprint = snapshot.get("snapshot_sha256")
    if fingerprint is not None:
        if not isinstance(fingerprint, str) or not hmac.compare_digest(
            fingerprint, _snapshot_fingerprint(snapshot)
        ):
            raise RuntimeError(
                "Fingerprint backup Supabase tidak cocok; snapshot rusak."
            )
    return True


def _seal_supabase_snapshot(snapshot: dict) -> dict:
    sealed = {key: value for key, value in snapshot.items() if key != "snapshot_sha256"}
    sealed["snapshot_sha256"] = _snapshot_fingerprint(sealed)
    return sealed


def _read_geojson_snapshot_files() -> dict:
    directory = "geojson_by_kecamatan"
    if not os.path.isdir(directory):
        return {}
    files = {}
    for filename in sorted(os.listdir(directory)):
        if not filename.lower().endswith(".geojson"):
            continue
        path = os.path.join(directory, filename)
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as geojson_file:
                files[filename] = geojson_file.read()
    return files


def load_supabase_backup_data(include_warkop_data: bool = True):
    datasets = {
        "rekap_laporan": df_to_sheet_rows(load_database()),
        "rekap_supervisi": df_to_sheet_rows(load_supervisi_database()),
        "jadwal_spg": df_to_sheet_rows(load_jadwal_spg()),
    }
    if include_warkop_data:
        datasets["master_warkop"] = df_to_sheet_rows(load_master_lokasi_excel())

    master_bumo = None
    if os.path.exists(MASTER_BUMO_FILE):
        master_bumo = df_to_sheet_rows(
            _cached_read_excel(MASTER_BUMO_FILE, _file_mtime(MASTER_BUMO_FILE))
        )

    team_names = _read_json_safe(MASTER_TEAM_NAME_FILE)
    if not isinstance(team_names, dict):
        scheduled_teams = get_schedule_team_names()[:20]
        team_names = {
            f"Team SPG {index}": (
                scheduled_teams[index - 1]
                if index <= len(scheduled_teams)
                else f"Team SPG {index}"
            )
            for index in range(1, 21)
        }
    else:
        team_names = {
            f"Team SPG {index}": str(
                team_names.get(f"Team SPG {index}", f"Team SPG {index}")
            ).strip()
            for index in range(1, 21)
        }

    snapshot = {
        "backup_version": 1,
        # Waktu data dibaca; dipakai untuk memutar ulang transaksi yang lebih baru.
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "datasets": datasets,
        "master_data": {
            "nama_spg": load_master_spgs(),
            "foto_spg": _read_json_safe(MASTER_SPG_PHOTOS_FILE) or {},
            "spg_of_the_month": _read_json_safe(SPG_OF_MONTH_FILE),
            "nama_supervisi": load_master_supervisors(),
            "nama_team": team_names,
            "team_brand": load_master_team_brands(),
            "brand_rokok": load_master_brands(),
            "target_brand": load_target_rules(),
            "harga_konsumen": load_harga_konsumen(),
            "fee_master": load_fee_master_config(),
            "management_fee_master": load_management_fee_master(),
            "plat_kendaraan": load_master_plat_kendaraan(),
            "jadwal_detail": load_details(),
            "jadwal_audit": _read_json_safe(SCHEDULE_AUDIT_FILE) or [],
            "akses_user": _read_json_safe(MASTER_AKSES_FILE),
            "pengaturan_geotag": _read_json_safe(GEO_TAG_SETTINGS_FILE),
            "stok_supervisi": _read_json_safe(STOK_SUPERVISI_FILE),
            "titik_lkk_aktif": _read_json_safe(LOCKED_LKK_POINT_FILE),
            "master_bumo": master_bumo,
            "geojson_index": _read_json_safe(GEOJSON_INDEX_FILE),
            "geojson_files": _read_geojson_snapshot_files(),
            "data_event": _read_json_safe(EVENT_DATA_FILE),
        },
    }
    if include_warkop_data:
        snapshot["master_data"]["status_warkop"] = _read_json_safe(
            WARKOP_VISIT_STATUS_FILE
        )
    return _seal_supabase_snapshot(snapshot)


def df_to_sheet_rows(df: pd.DataFrame):
    if df is None:
        return []
    columns = [_normalize_schedule_date_header(column) for column in df.columns]
    if df.empty:
        return [columns] if columns else []

    rows = []
    for row in df.itertuples(index=False, name=None):
        serialized_row = []
        for column, value in zip(columns, row):
            if pd.isna(value):
                serialized_row.append("")
            elif column.strip().casefold() == "tanggal":
                serialized_row.append(_format_schedule_date(value))
            elif column.strip().casefold() == "waktu":
                serialized_row.append(_format_waktu_wib(value))
            elif isinstance(value, (datetime, pd.Timestamp)):
                serialized_row.append(_format_waktu_wib(value))
            elif isinstance(value, date):
                serialized_row.append(_format_waktu_wib(value))
            else:
                serialized_row.append(str(value))
        rows.append(serialized_row)

    return [columns] + rows


def google_json_default(value):
    if isinstance(value, (datetime, date)):
        return _format_waktu_wib(value)
    item = getattr(value, "item", None)
    if callable(item):
        return item()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def sheet_rows_to_df(rows, expected_columns=None):
    if not rows:
        return pd.DataFrame(columns=expected_columns)

    columns = [_normalize_schedule_date_header(column) for column in rows[0]]
    dataframe = pd.DataFrame(rows[1:], columns=columns)
    if expected_columns is not None:
        for column in expected_columns:
            if column not in dataframe.columns:
                dataframe[column] = ""
        dataframe = dataframe[expected_columns]
    if "Tanggal" in dataframe.columns:
        dataframe["Tanggal"] = dataframe["Tanggal"].map(_format_schedule_date)
    return dataframe


class GoogleSheetBackupUnverifiedError(RuntimeError):
    """Apps Script may have written the backup but returned no verifiable JSON."""


def post_google_sheet(payload):
    """Post backup to GAS; classify HTML/redirect failures without leaking payload/token."""
    if not isinstance(payload, dict):
        raise ValueError("Payload Google Sheet harus berupa object.")
    token = get_google_sheet_backup_token()
    if not token:
        raise RuntimeError("GOOGLE_SHEET_TOKEN belum diatur di Streamlit Secrets.")
    payload = dict(payload)
    payload["token"] = token
    payload_json = json.dumps(payload, ensure_ascii=False, default=google_json_default)
    if not str(WEB_APP_URL).startswith("https://script.google.com/macros/s/") or not str(WEB_APP_URL).endswith("/exec"):
        raise RuntimeError("WEB_APP_URL bukan URL deployment Google Apps Script /exec yang valid.")
    try:
        response = requests.post(
            WEB_APP_URL,
            data=payload_json.encode("utf-8"),
            headers={"Content-Type": "text/plain; charset=utf-8"},
            allow_redirects=True,
            timeout=(15, 180),
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError("Koneksi Google Apps Script gagal. Periksa deployment, izin, dan log Executions.") from exc
    try:
        result = response.json()
    except ValueError as exc:
        content_type = response.headers.get("Content-Type", "tidak diketahui")
        host = __import__("urllib.parse", fromlist=["urlparse"]).urlparse(response.url).hostname or "tidak diketahui"
        # Do not display response body: it may contain private account information.
        message = (
            f"Google Apps Script mengembalikan bukan JSON (HTTP {response.status_code}; "
            f"Content-Type {content_type}; host akhir {host}). "
            "Kemungkinan halaman login/izin, deployment usang, atau error Google. "
            "Periksa Apps Script > Executions dan deployment Web App. "
            "Jangan ulangi backup sebelum memastikan apakah sheet sudah terisi."
        )
        if payload.get("action") == "backup" and response.status_code == 200:
            raise GoogleSheetBackupUnverifiedError(
                "Backup mungkin sudah tersimpan, tetapi respons Google tidak dapat "
                "diverifikasi (HTTP 200). Periksa isi sheet sebelum mencoba lagi."
            ) from exc
        raise RuntimeError(message) from exc
    if not isinstance(result, dict):
        raise RuntimeError("Respons Apps Script harus berupa object JSON.")
    return result


def validate_google_sheet_backup_response(response):
    if not isinstance(response, dict) or response.get("status") != "success":
        message = response.get("message", "Backup Google Sheet gagal.") if isinstance(response, dict) else "Format respons Google Sheet tidak valid."
        raise RuntimeError(str(message))

    updated_sheets = response.get("updated_sheets")
    if not isinstance(updated_sheets, list):
        raise RuntimeError(
            "Apps Script belum mengonfirmasi tab yang diperbarui; deploy ulang Apps Script."
        )

    missing_sheets = set(GOOGLE_SHEET_BACKUP_TABS.values()) - {
        str(sheet) for sheet in updated_sheets
    }
    if missing_sheets:
        raise RuntimeError(
            "Backup Google Sheet belum memperbarui semua tab: "
            + ", ".join(sorted(missing_sheets))
            + ". Deploy ulang Apps Script."
        )
    return response


def validate_google_sheet_load_response(snapshot):
    if not isinstance(snapshot, dict) or snapshot.get("backup_version") != 1:
        raise RuntimeError("Format atau versi backup Google Sheet tidak didukung.")

    loaded_sheets = snapshot.get("loaded_sheets")
    if not isinstance(loaded_sheets, list):
        raise RuntimeError(
            "Google Apps Script belum mengonfirmasi tab yang dimuat; deploy ulang Apps Script."
        )
    missing_sheets = set(GOOGLE_SHEET_BACKUP_TABS.values()) - {
        str(sheet) for sheet in loaded_sheets
    }
    missing_sheets.discard(GOOGLE_SHEET_BACKUP_TABS["fee_master"])
    missing_sheets.discard(
        GOOGLE_SHEET_BACKUP_TABS["management_fee_master"]
    )
    if missing_sheets:
        raise RuntimeError(
            "Data Google Sheet tidak lengkap; tab berikut belum dimuat: "
            + ", ".join(sorted(missing_sheets))
            + ". Deploy ulang Apps Script."
        )

    datasets = snapshot.get("datasets")
    master_data = snapshot.get("master_data")
    required_datasets = {"rekap_laporan", "rekap_supervisi", "jadwal_spg", "master_warkop"}
    required_masters = {
        "nama_spg",
        "nama_supervisi",
        "nama_team",
        "team_brand",
        "brand_rokok",
        "target_brand",
        "harga_konsumen",
        "plat_kendaraan",
        "jadwal_detail",
        "akses_user",
        "status_warkop",
        "pengaturan_geotag",
    }
    if (
        not isinstance(datasets, dict)
        or not required_datasets.issubset(datasets)
        or not isinstance(master_data, dict)
        or not required_masters.issubset(master_data)
    ):
        raise RuntimeError("Struktur data backup Google Sheet tidak lengkap.")
    return snapshot


def _read_local_env_value(name):
    try:
        with open(LOCAL_ENV_FILE, "r", encoding="utf-8") as env_file:
            lines = env_file.readlines()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise RuntimeError("File konfigurasi lokal tidak dapat dibaca.") from exc

    for line in lines:
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        if entry.startswith("export "):
            entry = entry[len("export "):].strip()
        key, separator, value = entry.partition("=")
        if not separator or key.strip() != name:
            continue

        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        return value or None
    return None


def _get_streamlit_secret(name):
    try:
        return st.secrets.get(name)
    except FileNotFoundError:
        return None


def get_supabase_config():
    supabase_url = (
        _get_streamlit_secret("SUPABASE_URL") or os.environ.get("SUPABASE_URL")
    )
    supabase_key = (
        _get_streamlit_secret("SUPABASE_KEY") or os.environ.get("SUPABASE_KEY")
    )
    supabase_url = supabase_url or _read_local_env_value("SUPABASE_URL")
    supabase_key = supabase_key or _read_local_env_value("SUPABASE_KEY")

    if not supabase_url or not supabase_key:
        raise RuntimeError(
            "Konfigurasi SUPABASE_URL dan SUPABASE_KEY belum tersedia di Streamlit secrets, environment, atau config/.env."
        )

    return supabase_url.rstrip("/"), supabase_key


def get_latest_supabase_backup(timeout=(10, 120)):
    supabase_url, supabase_key = get_supabase_config()
    try:
        response = requests.get(
            f"{supabase_url}/rest/v1/app_backups",
            params={
                "select": "id,created_at,data",
                "order": "created_at.desc",
                "limit": "1",
            },
            headers={
                "apikey": supabase_key,
                "Authorization": f"Bearer {supabase_key}",
            },
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None)
        hint = {
            401: "SUPABASE_KEY ditolak (salah, sudah diganti, atau dinonaktifkan)",
            403: "SUPABASE_KEY tidak punya izin; gunakan secret/service_role key",
            404: "tabel app_backups belum ada, atau SUPABASE_URL salah",
        }.get(code, type(exc).__name__)
        raise RuntimeError(
            f"Tidak dapat mengambil backup dari Supabase (HTTP {code or '-'}: {hint})."
        ) from exc

    try:
        backups = response.json()
    except ValueError as exc:
        raise RuntimeError("Respons backup Supabase bukan JSON yang valid.") from exc
    if not isinstance(backups, list):
        raise RuntimeError("Format daftar backup Supabase tidak valid.")
    if not backups:
        raise RuntimeError("Belum ada backup yang tersimpan di Supabase.")
    backup = backups[0]
    if not isinstance(backup, dict) or not isinstance(backup.get("data"), dict):
        raise RuntimeError("Format backup terbaru dari Supabase tidak valid.")
    validate_supabase_snapshot(backup["data"])
    return backup


def post_supabase_backup(snapshot):
    validate_supabase_snapshot(snapshot)
    snapshot = _seal_supabase_snapshot(snapshot)
    supabase_url, supabase_key = get_supabase_config()

    response = requests.post(
        f"{supabase_url}/rest/v1/app_backups",
        json={"data": snapshot},
        headers={
            "apikey": supabase_key,
            "Authorization": f"Bearer {supabase_key}",
            "Content-Type": "application/json",
            "Prefer": "return=minimal",
        },
        timeout=(10, 120),
    )

    response.raise_for_status()


_LAST_BACKUP_SIGNATURE_KEY = "AYU_LAST_BACKUP_SIGNATURE"


def _backup_file_signature() -> str:
    """Sidik jari semua file yang ikut di-backup (untuk mendeteksi perubahan)."""
    paths = [
        DB_FILE, DB_SUPERVISI_KONTAK_FILE, JADWAL_SPG_FILE, SCHEDULE_DETAIL_FILE,
        SCHEDULE_AUDIT_FILE, MASTER_LOKASI_FILE, WARKOP_VISIT_STATUS_FILE,
        MASTER_BUMO_FILE, EVENT_DATA_FILE, MASTER_SPG_FILE, MASTER_SPG_PHOTOS_FILE,
        SPG_OF_MONTH_FILE, MASTER_SUPERVISI_FILE, MASTER_TEAM_NAME_FILE,
        MASTER_TEAM_BRAND_FILE, MASTER_BRAND_FILE, MASTER_TARGET_FILE,
        MASTER_HARGA_FILE, MASTER_FEE_FILE, MASTER_MANAGEMENT_FEE_FILE,
        MASTER_PLAT_FILE, MASTER_AKSES_FILE, GEO_TAG_SETTINGS_FILE,
        STOK_SUPERVISI_FILE, LOCKED_LKK_POINT_FILE, GEOJSON_INDEX_FILE,
    ]
    if os.path.isdir("geojson_by_kecamatan"):
        paths.extend(
            os.path.join("geojson_by_kecamatan", filename)
            for filename in os.listdir("geojson_by_kecamatan")
            if filename.lower().endswith(".geojson")
        )
    parts = []
    for path in paths:
        try:
            info = os.stat(path)
        except OSError:
            continue
        parts.append(f"{path}:{info.st_mtime_ns}:{info.st_size}")
    return "|".join(parts)


def _auto_backup_blocked() -> bool:
    """True bila pemulihan awal gagal: data lokal mungkin masih versi lama dari repo."""
    try:
        status = json.loads(os.environ.get(_AUTO_RESTORE_ENV_KEY) or "{}").get("status")
    except (TypeError, ValueError, AttributeError):
        return False
    return status in {"error", "skipped", "running"}


def _post_full_backup() -> None:
    signature = _backup_file_signature()
    post_supabase_backup(load_supabase_backup_data())
    os.environ[_LAST_BACKUP_SIGNATURE_KEY] = signature


def trigger_auto_supabase_backup(reason):
    if _auto_backup_blocked():
        st.warning(
            f"Auto-backup ({reason}) ditahan karena data belum dipulihkan dari Supabase. "
            "Pulihkan data di menu Backup lebih dulu agar backup yang baik tidak tertimpa."
        )
        return False
    try:
        _post_full_backup()
    except (OSError, RuntimeError, TypeError, ValueError, requests.RequestException) as exc:
        st.warning(f"Auto-backup Supabase ({reason}) tertunda: {exc}")
        return False
    return True


def backup_if_files_changed() -> None:
    """Backup perubahan admin yang belum ikut ter-backup (edit/hapus/upload data)."""
    if not st.session_state.get("admin_logged_in"):
        return
    last = os.environ.get(_LAST_BACKUP_SIGNATURE_KEY)
    if last is None:
        os.environ[_LAST_BACKUP_SIGNATURE_KEY] = _backup_file_signature()
    elif last != _backup_file_signature():
        trigger_auto_supabase_backup("Perubahan data")


_schedule_entry.set_schedule_backup_callback(trigger_auto_supabase_backup)


def validate_restore_csv_rows(rows, expected_columns, dataset_name):
    """Reject malformed snapshot CSV data before any local file is replaced."""
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], list):
        raise RuntimeError(f"Backup {dataset_name} tidak memiliki header CSV yang valid.")
    header = rows[0]
    if len(header) != len(set(map(str, header))):
        raise RuntimeError(f"Backup {dataset_name} memiliki kolom duplikat.")
    required = set(expected_columns)
    if dataset_name == "rekap_laporan":
        required -= set(SNAPSHOT_COLUMNS)
    required.discard("Transaction_ID")
    missing = required - set(header)
    if missing:
        raise RuntimeError(f"Backup {dataset_name} kehilangan kolom: {sorted(missing)}")
    for index, row in enumerate(rows[1:], start=2):
        if not isinstance(row, list) or len(row) != len(header):
            raise RuntimeError(f"Backup {dataset_name} rusak pada baris {index}.")
    return True


def restore_local_csv_backup_checked(backup_path, destination_path, expected_columns):
    """Validate a local pre-import CSV backup before atomic restoration."""
    try:
        with open(backup_path, "rb") as source:
            raw = source.read()
        if not raw:
            raise ValueError("File backup kosong.")
        dataframe = pd.read_csv(BytesIO(raw), encoding="utf-8", on_bad_lines="error")
        if list(dataframe.columns) != list(expected_columns):
            raise ValueError("Kolom backup tidak sesuai.")
        if dataframe.empty or ("Waktu" in dataframe and dataframe["Waktu"].isna().any()):
            raise ValueError("Isi backup tidak valid.")
    except (OSError, UnicodeError, ValueError, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise RuntimeError(f"Restore dibatalkan: backup CSV rusak atau tidak valid: {exc}") from exc
    with _supabase_queue_guard(destination_path):
        write_dataframe_atomic(dataframe, destination_path)
    st.cache_data.clear()
    return len(dataframe)


def restore_files_with_rollback(file_contents):
    """Stage all replacements and restore previous bytes on ordinary write errors.

    A rollback failure is reported explicitly. This does not protect against
    sudden power loss or independent writers that ignore the restore lock.
    """
    import contextlib
    if not isinstance(file_contents, dict):
        raise ValueError("Daftar file restore tidak valid.")
    paths = [os.path.abspath(os.fspath(p)) for p in file_contents]
    if len(paths) != len(set(paths)):
        raise ValueError("Target restore duplikat.")
    staged = {}
    previous = {}
    committed = []
    with contextlib.ExitStack() as locks:
        for path in sorted(paths):
            locks.enter_context(_supabase_queue_guard(path))
        try:
            for original_path, path in zip(file_contents, paths):
                content = file_contents[original_path]
                if not isinstance(content, bytes):
                    raise ValueError(f"Isi restore bukan bytes: {path}")
                previous[path] = open(path, "rb").read() if os.path.exists(path) else None
                with tempfile.NamedTemporaryFile(
                    mode="wb", dir=os.path.dirname(path),
                    prefix=f".{os.path.basename(path)}.", suffix=".restore.tmp", delete=False
                ) as temp:
                    temp.write(content)
                    staged[path] = temp.name
            for path in paths:
                os.replace(staged[path], path)
                committed.append(path)
        except Exception as exc:
            failures = []
            for path in reversed(committed):
                try:
                    original = previous[path]
                    if original is None:
                        os.remove(path)
                    else:
                        with tempfile.NamedTemporaryFile(
                            mode="wb", dir=os.path.dirname(path),
                            prefix=f".{os.path.basename(path)}.", suffix=".rollback.tmp", delete=False
                        ) as temp:
                            temp.write(original)
                            rollback_tmp = temp.name
                        try:
                            os.replace(rollback_tmp, path)
                        finally:
                            if os.path.exists(rollback_tmp):
                                os.remove(rollback_tmp)
                except Exception as rollback_exc:
                    failures.append(f"{path}: {rollback_exc}")
            if failures:
                raise RuntimeError("Restore gagal dan rollback tidak lengkap: " + "; ".join(failures)) from exc
            raise RuntimeError("Restore multi-file gagal; perubahan yang berhasil telah dibatalkan.") from exc
        finally:
            for temp_path in staged.values():
                if os.path.exists(temp_path):
                    os.remove(temp_path)


def repair_swapped_schedule_dates(frame: pd.DataFrame, details) -> pd.DataFrame:
    """Backup lama menukar tanggal/bulan jadwal; kembalikan memakai jadwal_detail."""
    columns = {str(c).strip().casefold(): c for c in frame.columns}
    needed = [columns.get(n) for n in ("tanggal", "kota", "sektor", "nama team")]
    if not isinstance(details, dict) or any(c is None for c in needed):
        return frame
    date_col, city_col, district_col, team_col = needed
    frame = frame.copy()

    def matches(day, row):
        key = _schedule_entry.assignment_key(day, row[city_col], row[district_col])
        saved = details.get(key)
        return isinstance(saved, dict) and str(saved.get("team", "")).strip().casefold() == str(row[team_col]).strip().casefold()

    for index, row in frame.iterrows():
        day = _schedule_entry.parse_schedule_date(row[date_col])
        if day is None or day.day > 12 or day.day == day.month:
            continue
        swapped = date(day.year, day.day, day.month)
        if not matches(day, row) and matches(swapped, row):
            frame.at[index, date_col] = swapped.strftime("%Y-%m-%d")
    return frame


RESTORE_MODE_LABELS = {
    "full_replace": "Full replace — semua data aplikasi",
    "master_replace": "Master replace — master, konfigurasi, dan jadwal",
    "data_replace": "Data replace — laporan, rekap, dan transaksi",
    "merge": "Merge — gabungkan data lokal dan snapshot",
}
RESTORE_MASTER_KEYS = {
    "nama_spg", "foto_spg", "spg_of_the_month", "nama_supervisi", "nama_team",
    "team_brand", "brand_rokok", "target_brand", "harga_konsumen", "fee_master",
    "management_fee_master", "plat_kendaraan", "jadwal_detail", "jadwal_audit",
    "akses_user", "pengaturan_geotag", "master_bumo", "geojson_index",
    "geojson_files",
}
RESTORE_DATA_KEYS = {
    "data_event", "status_warkop", "stok_supervisi", "titik_lkk_aktif",
}
RESTORE_DATASETS = {"rekap_laporan", "rekap_supervisi"}
RESTORE_MASTER_DATASETS = {"jadwal_spg", "master_warkop"}


def _merge_snapshot_rows(local_rows, snapshot_rows, dataset_name):
    if not isinstance(snapshot_rows, list) or not snapshot_rows:
        return local_rows
    if not isinstance(local_rows, list) or not local_rows:
        return snapshot_rows
    local_df = sheet_rows_to_df(local_rows)
    snapshot_df = sheet_rows_to_df(snapshot_rows)
    columns = list(dict.fromkeys([*local_df.columns, *snapshot_df.columns]))
    local_df = local_df.reindex(columns=columns, fill_value="")
    snapshot_df = snapshot_df.reindex(columns=columns, fill_value="")
    key_columns = {
        "rekap_laporan": [
            "Waktu", "Nama_SPG", "Warkop_LKK", "Brand_Rokok",
            "Nama_Konsumen", "No_HP",
        ],
        "rekap_supervisi": [
            "Waktu", "Promotor", "Nama_Supervisi", "Warkop_LKK",
        ],
        "jadwal_spg": ["Tanggal", "Kota", "Kecamatan"],
        "master_warkop": ["Warkop_LKK", "Kecamatan", "Kota_Kab"],
    }.get(dataset_name, [])
    if not key_columns or not set(key_columns).issubset(columns):
        key_columns = columns

    def row_key(row):
        selected = key_columns
        if any(not _norm_entry_cell(row.get(column, "")) for column in selected):
            selected = columns
        return tuple(_norm_entry_cell(row.get(column, "")) for column in selected)

    # Preserve multiplicity: identical legacy rows can be separate real transactions.
    # Snapshot wins for the overlapping occurrences, but surplus local rows survive.
    from collections import Counter
    def fingerprint(row):
        return tuple(_norm_entry_cell(row.get(col, "")) for col in columns)
    local_records = local_df.to_dict("records")
    snapshot_records = snapshot_df.to_dict("records")
    snapshot_counts = Counter(fingerprint(row) for row in snapshot_records)
    seen_local = Counter()
    merged_records = list(snapshot_records)
    for row in local_records:
        identity = fingerprint(row)
        seen_local[identity] += 1
        if seen_local[identity] > snapshot_counts[identity]:
            merged_records.append(row)
    merged = pd.DataFrame(merged_records, columns=columns)
    return df_to_sheet_rows(merged)


def _merge_snapshot_value(local_value, snapshot_value):
    if isinstance(local_value, dict) and isinstance(snapshot_value, dict):
        merged = dict(local_value)
        for key, value in snapshot_value.items():
            merged[key] = (
                _merge_snapshot_value(local_value[key], value)
                if key in local_value
                else value
            )
        return merged
    if isinstance(local_value, list) and isinstance(snapshot_value, list):
        all_items_have_id = all(
            isinstance(item, dict) and item.get("id")
            for item in [*local_value, *snapshot_value]
        )
        if all_items_have_id:
            merged_by_id = {str(item["id"]): item for item in local_value}
            for item in snapshot_value:
                merged_by_id[str(item["id"])] = item
            return list(merged_by_id.values())
        merged = list(local_value)
        seen = {
            json.dumps(item, ensure_ascii=False, sort_keys=True, default=google_json_default)
            for item in merged
        }
        for item in snapshot_value:
            identity = json.dumps(
                item, ensure_ascii=False, sort_keys=True, default=google_json_default
            )
            if identity not in seen:
                merged.append(item)
                seen.add(identity)
        return merged
    return snapshot_value if snapshot_value is not None else local_value


def _snapshot_for_restore_mode(snapshot, mode):
    if mode not in RESTORE_MODE_LABELS:
        raise ValueError(f"Mode restore tidak dikenal: {mode}")
    if mode == "merge":
        local_snapshot = load_supabase_backup_data()
        datasets = dict(local_snapshot.get("datasets", {}))
        for name, rows in snapshot.get("datasets", {}).items():
            datasets[name] = _merge_snapshot_rows(
                datasets.get(name), rows, name
            )
        master_data = dict(local_snapshot.get("master_data", {}))
        for name, value in snapshot.get("master_data", {}).items():
            master_data[name] = _merge_snapshot_value(
                master_data.get(name), value
            )
    else:
        datasets = dict(snapshot.get("datasets", {}))
        master_data = dict(snapshot.get("master_data", {}))
        if mode == "master_replace":
            datasets = {
                name: value for name, value in datasets.items()
                if name in RESTORE_MASTER_DATASETS
            }
            master_data = {
                name: value for name, value in master_data.items()
                if name in RESTORE_MASTER_KEYS
            }
        elif mode == "data_replace":
            datasets = {
                name: value for name, value in datasets.items()
                if name in RESTORE_DATASETS
            }
            master_data = {
                name: value for name, value in master_data.items()
                if name in RESTORE_DATA_KEYS
            }
    return {**snapshot, "datasets": datasets, "master_data": master_data}


def _write_restore_safety_snapshot() -> str:
    snapshot = load_supabase_backup_data()
    from restore_crash_recovery import restore_files_durable
    restore_files_durable({
        RESTORE_SAFETY_SNAPSHOT_FILE: json.dumps(
            snapshot, ensure_ascii=False, indent=2, default=google_json_default
        ).encode("utf-8")
    })
    return RESTORE_SAFETY_SNAPSHOT_FILE


def restore_supabase_backup(
    snapshot,
    include_warkop_data: bool = True,
    skip_datasets=(),
    mode: str = "full_replace",
):
    if not isinstance(snapshot, dict):
        raise RuntimeError("Format backup Supabase tidak valid.")

    validate_supabase_snapshot(snapshot)
    if not isinstance(snapshot.get("datasets"), dict) or not isinstance(
        snapshot.get("master_data"), dict
    ):
        raise RuntimeError("Struktur data backup Supabase tidak lengkap.")
    snapshot = _snapshot_for_restore_mode(snapshot, mode)

    datasets = snapshot.get("datasets")
    master_data = snapshot.get("master_data")

    dataset_specs = {
        "rekap_laporan": (DB_FILE, EXPECTED_COLUMNS, "csv"),
        "rekap_supervisi": (DB_SUPERVISI_KONTAK_FILE, EXPECTED_SUPERVISI_COLUMNS, "csv"),
        "jadwal_spg": (JADWAL_SPG_FILE, None, "excel"),
    }
    if mode == "master_replace":
        dataset_specs = {
            name: spec for name, spec in dataset_specs.items()
            if name in RESTORE_MASTER_DATASETS
        }
    elif mode == "data_replace":
        dataset_specs = {
            name: spec for name, spec in dataset_specs.items()
            if name in RESTORE_DATASETS
        }
    if include_warkop_data and mode in {"full_replace", "master_replace", "merge"}:
        dataset_specs["master_warkop"] = (MASTER_LOKASI_FILE, None, "excel")

    master_file_paths = {
        "nama_spg": MASTER_SPG_FILE,
        "foto_spg": MASTER_SPG_PHOTOS_FILE,
        "spg_of_the_month": SPG_OF_MONTH_FILE,
        "nama_supervisi": MASTER_SUPERVISI_FILE,
        "nama_team": MASTER_TEAM_NAME_FILE,
        "team_brand": MASTER_TEAM_BRAND_FILE,
        "brand_rokok": MASTER_BRAND_FILE,
        "target_brand": MASTER_TARGET_FILE,
        "harga_konsumen": MASTER_HARGA_FILE,
        "fee_master": MASTER_FEE_FILE,
        "management_fee_master": MASTER_MANAGEMENT_FEE_FILE,
        "plat_kendaraan": MASTER_PLAT_FILE,
        "jadwal_detail": SCHEDULE_DETAIL_FILE,
        "jadwal_audit": SCHEDULE_AUDIT_FILE,
        "akses_user": MASTER_AKSES_FILE,
        "pengaturan_geotag": GEO_TAG_SETTINGS_FILE,
        "stok_supervisi": STOK_SUPERVISI_FILE,
        "titik_lkk_aktif": LOCKED_LKK_POINT_FILE,
        "geojson_index": GEOJSON_INDEX_FILE,
        "geojson_files": None,
        "data_event": EVENT_DATA_FILE,
    }
    if include_warkop_data and mode in {"full_replace", "data_replace", "merge"}:
        master_file_paths["status_warkop"] = WARKOP_VISIT_STATUS_FILE
    required_masters = {
        "nama_spg",
        "nama_supervisi",
        "nama_team",
        "team_brand",
        "brand_rokok",
        "target_brand",
        "harga_konsumen",
        "plat_kendaraan",
        "jadwal_detail",
    }
    if mode == "data_replace":
        required_masters = set()
    required_datasets = set(dataset_specs) - {"master_warkop"}

    file_contents = {}
    dataset_counts = {}

    for dataset_name, (file_path, expected_columns, file_type) in dataset_specs.items():
        if dataset_name in skip_datasets:
            continue
        rows = datasets.get(dataset_name)
        # Backup lama belum memuat master Warkop: pertahankan file lokal.
        if dataset_name == "master_warkop" and (
            not isinstance(rows, list)
            or (not rows and not snapshot.get("snapshot_sha256"))
        ):
            continue
        if not isinstance(rows, list):
            if dataset_name not in required_datasets:
                continue
            raise RuntimeError(
                f"Data `{dataset_name}` tidak ditemukan pada backup Supabase."
            )

        if file_type == "csv":
            validate_restore_csv_rows(rows, expected_columns, dataset_name)
        dataframe = sheet_rows_to_df(rows, expected_columns)
        if dataset_name == "rekap_laporan":
            for col in SNAPSHOT_COLUMNS:
                if col not in dataframe.columns:
                    dataframe[col] = pd.NA
            dataframe = dataframe.reindex(columns=EXPECTED_COLUMNS)
        if dataset_name == "jadwal_spg" and not snapshot.get("captured_at"):
            dataframe = repair_swapped_schedule_dates(dataframe, master_data.get("jadwal_detail"))
        if file_type == "csv":
            file_contents[file_path] = dataframe.to_csv(index=False).encode("utf-8")
        else:
            excel_buffer = BytesIO()
            dataframe.to_excel(excel_buffer, index=False)
            file_contents[file_path] = excel_buffer.getvalue()
        dataset_counts[dataset_name] = len(dataframe)

    # Missing optional fields in legacy snapshots leave local values untouched.
    for master_name, file_path in master_file_paths.items():
        if master_name not in master_data:
            if master_name in required_masters:
                raise RuntimeError(
                    f"Data master `{master_name}` tidak ditemukan pada backup Supabase."
                )
            continue
        master_value = master_data[master_name]
        if master_name == "geojson_files" and master_value is None:
            if snapshot.get("snapshot_sha256"):
                master_value = {}
            else:
                continue
        if master_value is None:
            if snapshot.get("snapshot_sha256"):
                file_contents[file_path] = None
            continue
        if master_name == "geojson_files":
            if not isinstance(master_value, dict):
                raise RuntimeError("Format file GeoJSON pada backup tidak valid.")
            included = set()
            for filename, content in master_value.items():
                if (
                    not isinstance(filename, str)
                    or os.path.basename(filename) != filename
                    or not filename.lower().endswith(".geojson")
                    or not isinstance(content, str)
                ):
                    raise RuntimeError("Path atau isi GeoJSON pada backup tidak valid.")
                try:
                    json.loads(content)
                except ValueError as exc:
                    raise RuntimeError(
                        f"GeoJSON `{filename}` pada backup tidak valid."
                    ) from exc
                target = os.path.join("geojson_by_kecamatan", filename)
                file_contents[target] = content.encode("utf-8")
                included.add(os.path.abspath(target))
            if mode != "merge":
                for filename in os.listdir("geojson_by_kecamatan") if os.path.isdir("geojson_by_kecamatan") else []:
                    target = os.path.join("geojson_by_kecamatan", filename)
                    if filename.lower().endswith(".geojson") and os.path.abspath(target) not in included:
                        file_contents[target] = None
            continue
        file_contents[file_path] = json.dumps(
            master_value, ensure_ascii=False, indent=2
        ).encode("utf-8")

    if "master_bumo" in master_data:
        master_bumo = master_data["master_bumo"]
        if master_bumo is None:
            if snapshot.get("snapshot_sha256"):
                file_contents[MASTER_BUMO_FILE] = None
        else:
            if not isinstance(master_bumo, list):
                raise RuntimeError("Format data master `master_bumo` tidak valid.")
            bumo_buffer = BytesIO()
            sheet_rows_to_df(master_bumo).to_excel(bumo_buffer, index=False)
            file_contents[MASTER_BUMO_FILE] = bumo_buffer.getvalue()

    if not file_contents:
        raise RuntimeError("Tidak ada data yang cocok dengan mode restore ini.")
    safety_snapshot = _write_restore_safety_snapshot()
    from restore_crash_recovery import restore_files_durable
    restore_files_durable(file_contents)
    recover_transaction_journal()
    st.cache_data.clear()
    st.cache_resource.clear()
    refresh_target_rules()
    return {
        "mode": mode,
        "datasets": dataset_counts,
        "files_written": len(file_contents),
        "safety_snapshot": safety_snapshot,
    }


_AUTO_RESTORE_ENV_KEY = "AYU_AUTO_RESTORE_RESULT"


def restore_newer_event_backup(snapshot_created_at: str) -> bool:
    """Data Event punya tabel backup sendiri; pakai bila lebih baru dari snapshot."""
    from event_mode import get_latest_event_backup
    try:
        event_backup = get_latest_event_backup()
        newer = pd.Timestamp(event_backup.get("created_at")) > pd.Timestamp(snapshot_created_at)
    except (RuntimeError, TypeError, ValueError):
        return False
    if newer:
        from restore_crash_recovery import restore_files_durable
        restore_files_durable({
            EVENT_DATA_FILE: json.dumps(
                event_backup["data"], ensure_ascii=False, indent=2
            ).encode("utf-8")
        })
    return bool(newer)


def list_supabase_backups(limit: int = 30) -> list[dict]:
    supabase_url, supabase_key = get_supabase_config()
    try:
        response = requests.get(
            f"{supabase_url}/rest/v1/app_backups",
            params={"select": "id,created_at", "order": "created_at.desc", "limit": str(limit)},
            headers={"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"},
            timeout=(5, 20),
        )
        response.raise_for_status()
        backups = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError("Tidak dapat mengambil daftar backup dari Supabase.") from exc
    return [item for item in backups if isinstance(item, dict)] if isinstance(backups, list) else []


def get_supabase_backup_by_id(backup_id) -> dict:
    supabase_url, supabase_key = get_supabase_config()
    try:
        response = requests.get(
            f"{supabase_url}/rest/v1/app_backups",
            params={"select": "id,created_at,data", "id": f"eq.{backup_id}", "limit": "1"},
            headers={"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"},
            timeout=(10, 120),
        )
        response.raise_for_status()
        backups = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError("Tidak dapat mengambil backup dari Supabase.") from exc
    if not backups or not isinstance(backups[0].get("data"), dict):
        raise RuntimeError("Backup yang dipilih tidak ditemukan atau tidak valid.")
    return backups[0]


def auto_restore_from_supabase_on_startup() -> dict:
    """Jalankan auto-restore tepat SEKALI per proses server.

    Sebelumnya memakai st.cache_resource, tetapi restore_supabase_backup memanggil
    st.cache_resource.clear() sehingga cache fungsi ini ikut terhapus dan restore
    berjalan lagi di setiap rerun (menimpa titik LKK terkunci dengan snapshot lama).
    os.environ bertahan selama proses hidup dan tidak ikut terhapus.
    """
    from restore_crash_recovery import recover_pending_restores
    recover_pending_restores()
    saved = os.environ.get(_AUTO_RESTORE_ENV_KEY)
    if saved:
        try:
            return json.loads(saved)
        except (TypeError, ValueError):
            pass
    # Tandai "sedang berjalan" dulu agar sesi lain tidak ikut restore bersamaan.
    os.environ[_AUTO_RESTORE_ENV_KEY] = json.dumps({"status": "running"})
    result = _auto_restore_from_supabase_impl()
    # Setelah snapshot master dipulihkan, putar ulang entry transaksi terbaru dari app_entries.
    if result.get("status") == "restored":
        try:
            result["replay"] = replay_supabase_entries_into_local(
                result.get("captured_at")
            )
        except Exception as exc:
            result["replay_error"] = str(exc)
    try:
        if result.get("replay_error"):
            raise RuntimeError("Replay gagal; sinkronisasi jurnal ditunda demi keamanan.")
        recover_transaction_journal()
        flush_transaction_journal()
    except Exception as exc:
        result["transaction_journal_warning"] = str(exc)
    os.environ[_AUTO_RESTORE_ENV_KEY] = json.dumps(result)
    return result


def _auto_restore_from_supabase_impl() -> dict:
    try:
        backup = get_latest_supabase_backup(timeout=(5, 60))
        snapshot = backup.get("data")
        if not isinstance(snapshot, dict):
            return {"status": "skipped", "message": "Format backup Supabase tidak valid."}
        validate_supabase_snapshot(snapshot)
        restore_summary = restore_supabase_backup(snapshot)
        restore_newer_event_backup(backup.get("created_at", ""))
        st.cache_data.clear()

        with open(RESTORE_BOOT_FLAG_FILE, "w", encoding="utf-8") as flag_file:
            flag_file.write(
                f"restored_at={datetime.utcnow().isoformat()}Z\n"
                f"backup_created_at={backup.get('created_at', '')}\n"
            )

        return {
            "status": "restored",
            "created_at": backup.get("created_at", ""),
            "captured_at": snapshot.get("captured_at") or backup.get("created_at", ""),
            "restore": restore_summary,
        }
    except Exception as exc:
        return {"status": "error", "message": str(exc)}

# ====================================================
# KONEKSI DATABASE DAN VALIDASI QUERY SQL
# ====================================================
# Source: core/supabase_sql.py
def get_supabase_database_url():
    try:
        database_url = st.secrets.get(
            "SUPABASE_DB_URL",
            os.environ.get("SUPABASE_DB_URL"),
        )
    except FileNotFoundError:
        database_url = os.environ.get("SUPABASE_DB_URL")

    if not database_url:
        raise RuntimeError(
            "SUPABASE_DB_URL belum diatur. Simpan connection string PostgreSQL "
            "Supabase di Streamlit secrets atau environment."
        )
    return database_url


def split_sql_statements(query):
    statements = []
    for statement in sqlparse.split(query):
        parsed_statements = sqlparse.parse(statement)
        contains_sql = any(
            token.value.strip()
            and token.value != ";"
            and token.ttype not in Comment
            for parsed in parsed_statements
            for token in parsed.flatten()
        )
        if contains_sql:
            statements.append(statement.strip())
    if not statements:
        raise ValueError("Masukkan setidaknya satu perintah SQL.")
    return statements


def execute_supabase_sql(query, max_rows=1000):
    from psycopg import Error as PsycopgError
    from psycopg import connect

    statements = split_sql_statements(query)
    database_url = get_supabase_database_url()
    results = []

    try:
        with connect(
            database_url,
            connect_timeout=10,
            sslmode="require",
            options="-c statement_timeout=60000 -c lock_timeout=10000",
        ) as connection:
            with connection.cursor() as cursor:
                for statement in statements:
                    cursor.execute(statement)
                    if cursor.description:
                        columns = [column.name for column in cursor.description]
                        rows = cursor.fetchmany(max_rows + 1)
                        results.append(
                            {
                                "columns": columns,
                                "rows": rows[:max_rows],
                                "truncated": len(rows) > max_rows,
                                "rowcount": cursor.rowcount,
                            }
                        )
                    else:
                        results.append(
                            {
                                "columns": [],
                                "rows": [],
                                "truncated": False,
                                "rowcount": cursor.rowcount,
                            }
                        )
    except PsycopgError as exc:
        raise RuntimeError(f"Eksekusi SQL gagal: {exc}") from exc

    return results

# ====================================================
# SINKRONISASI ENTRY DAN ANTREAN SUPABASE
# ====================================================
# Source: core/supabase_sync.py
_QUEUE_LOCK = threading.RLock()
_ENTRY_TYPES = {"spg_sale", "supervisor_report"}
_ENTRY_OPERATIONS = {"insert", "update", "delete"}


# Protect the on-disk queue across Streamlit workers/processes on Linux.
# The lock file must remain stable; never delete it while the app runs.
from contextlib import contextmanager
import fcntl


@contextmanager
def _supabase_queue_guard(queue_path):
    with _QUEUE_LOCK:
        lock_path = os.path.abspath(queue_path) + ".lock"
        with open(lock_path, "a+b") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _read_queue(queue_path):
    if not os.path.exists(queue_path):
        return []
    try:
        with open(queue_path, "r", encoding="utf-8") as file:
            queue = json.load(file)
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("Antrean sinkronisasi Supabase tidak dapat dibaca.") from exc

    if not isinstance(queue, list) or any(
        not isinstance(entry, dict)
        or not {"id", "entry_type", "data"}.issubset(entry)
        for entry in queue
    ):
        raise RuntimeError("Format antrean sinkronisasi Supabase tidak valid.")
    return queue


def _entry_key_columns(entry_type):
    return {
        "spg_sale": [
            "Waktu", "Nama_SPG", "Warkop_LKK", "Brand_Rokok",
            "Nama_Konsumen", "No_HP",
        ],
        "supervisor_report": [
            "Waktu", "Promotor", "Nama_Supervisi", "Warkop_LKK",
        ],
    }[entry_type]


def _stable_entry_record_id(entry_type, data):
    key = _entry_dedupe_key(data, _entry_key_columns(entry_type))
    payload = json.dumps([entry_type, key], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def enqueue_supabase_entry(
    entry_type,
    data,
    queue_path=SUPABASE_ENTRY_QUEUE_FILE,
    operation="insert",
    record_id=None,
    previous_data=None,
):
    if entry_type not in _ENTRY_TYPES:
        raise ValueError(f"Tipe entry Supabase tidak dikenal: {entry_type}")
    if not isinstance(data, dict):
        raise ValueError("Data entry Supabase harus berupa object.")
    if operation not in _ENTRY_OPERATIONS:
        raise ValueError(f"Operasi entry Supabase tidak dikenal: {operation}")
    if previous_data is not None and not isinstance(previous_data, dict):
        raise ValueError("Data sebelumnya harus berupa object.")
    identity_data = previous_data if previous_data is not None else data
    if operation in ("update", "delete"):
        candidate = str(identity_data.get("Transaction_ID") or "").strip()
        try:
            uuid.UUID(candidate)
        except (ValueError, TypeError, AttributeError):
            raise ValueError("UPDATE/DELETE memerlukan Transaction_ID UUID valid; data historis harus dimigrasikan secara aman.")
    identity = str(record_id or identity_data.get("Transaction_ID") or _stable_entry_record_id(entry_type, identity_data))

    entry = {
        "id": str(uuid.uuid4()),
        "entry_type": entry_type,
        "operation": operation,
        "record_id": identity,
        "data": data,
    }
    if previous_data is not None:
        entry["previous_data"] = previous_data
    with _supabase_queue_guard(queue_path):
        queue = _read_queue(queue_path)
        queue.append(entry)
        write_json_atomic(queue_path, queue)
    return entry["id"]


def _post_supabase_entry(entry):
    supabase_url, supabase_key = get_supabase_config()
    try:
        response = requests.post(
            f"{supabase_url}/rest/v1/app_entries",
            params={"on_conflict": "id"},
            json=[entry],
            headers={
                "apikey": supabase_key,
                "Authorization": f"Bearer {supabase_key}",
                "Content-Type": "application/json",
                "Prefer": "resolution=ignore-duplicates,return=minimal",
            },
            timeout=(10, 30),
        )
        response.raise_for_status()
    except requests.HTTPError as exc:
        raise RuntimeError(
            f"Supabase entry sync mengembalikan HTTP {response.status_code}: "
            f"{response.text[:300]}"
        ) from exc
    except requests.RequestException as exc:
        raise RuntimeError("Tidak dapat menghubungi Supabase untuk menyinkronkan entry.") from exc


def flush_supabase_entry_queue(queue_path=SUPABASE_ENTRY_QUEUE_FILE):
    synced_count = 0
    with _supabase_queue_guard(queue_path):
        queue = _read_queue(queue_path)
        while queue:
            _post_supabase_entry(queue[0])
            queue = queue[1:]
            write_json_atomic(queue_path, queue)
            synced_count += 1
    return synced_count


def pending_supabase_entry_count(queue_path=SUPABASE_ENTRY_QUEUE_FILE):
    with _supabase_queue_guard(queue_path):
        return len(_read_queue(queue_path))

def _norm_entry_cell(value) -> str:
    text = str(value if value is not None else "").strip()
    text = re.sub(r"\s*\(WIB\)\s*$", "", text, flags=re.IGNORECASE)
    if re.fullmatch(r"-?\d+\.0+", text):
        text = text.split(".")[0]
    return text.casefold()


def _entry_dedupe_key(row: dict, key_columns) -> tuple:
    values = []
    for column in key_columns:
        cell = _norm_entry_cell(row.get(column, ""))
        if column == "Waktu":
            cell = cell[:19]
        values.append(cell)
    return tuple(values)


def _normalize_entry_data(data, columns):
    return {
        column: "" if data.get(column) is None else str(data.get(column))
        for column in columns
    }


def replay_supabase_entries_into_local(since: str | None = None) -> dict:
    """Replay journal insert/update/delete secara idempoten ke dua dataset transaksi."""
    supabase_url, supabase_key = get_supabase_config()
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
    }
    page_size = 1000
    offset = 0
    entries = []
    # Entry lama sudah ada di snapshot (atau sengaja dihapus admin): jangan dihidupkan lagi.
    since_filter = {}
    if since:
        since_filter = {"created_at": f"gte.{pd.Timestamp(since).isoformat()}"}
    while True:
        response = requests.get(
            f"{supabase_url}/rest/v1/app_entries",
            params={
                "select": "id,entry_type,operation,record_id,previous_data,data,created_at",
                "order": "created_at.asc,id.asc",
                "limit": str(page_size),
                "offset": str(offset),
                **since_filter,
            },
            headers=headers,
            timeout=(10, 60),
        )
        if not response.ok:
            # Tampilkan pesan asli PostgREST (mis. kolom tidak ada) agar penyebab 400 terlihat.
            raise RuntimeError(
                f"Supabase app_entries menolak permintaan ({response.status_code}): "
                f"{response.text[:500]}"
            )
        page = response.json()
        if not isinstance(page, list):
            raise RuntimeError("Format respons app_entries tidak valid.")
        entries.extend(item for item in page if isinstance(item, dict))
        if len(page) < page_size:
            break
        offset += page_size

    targets = {
        "spg_sale": (
            DB_FILE,
            EXPECTED_COLUMNS,
            _entry_key_columns("spg_sale"),
        ),
        "supervisor_report": (
            DB_SUPERVISI_KONTAK_FILE,
            EXPECTED_SUPERVISI_COLUMNS,
            _entry_key_columns("supervisor_report"),
        ),
    }
    summary = {"fetched": len(entries), "inserted": {}, "updated": {}, "deleted": {}}
    replacements = {}
    for entry_type, (path, columns, key_columns) in targets.items():
        if os.path.exists(path):
            local_df = pd.read_csv(path, dtype=str, keep_default_na=False)
        else:
            local_df = pd.DataFrame(columns=columns)
        for column in columns:
            if column not in local_df.columns:
                local_df[column] = ""
        local_df = local_df[columns]
        records = local_df.to_dict("records")
        for operation in ("insert", "update", "delete"):
            summary[{"insert": "inserted", "update": "updated", "delete": "deleted"}[operation]][entry_type] = 0
        relevant = [
            item for item in entries
            if item.get("entry_type") == entry_type
            and isinstance(item.get("data"), dict)
        ]
        for item in relevant:
            operation = item.get("operation") or "insert"
            if operation not in _ENTRY_OPERATIONS:
                raise RuntimeError(f"Operasi entry Supabase tidak valid: {operation}")
            data = _normalize_entry_data(item["data"], columns)
            previous = item.get("previous_data")
            lookup = _normalize_entry_data(
                previous if isinstance(previous, dict) else item["data"], columns
            )
            target_key = _entry_dedupe_key(lookup, key_columns)
            # Fail closed: legacy placeholder IDs are not stable identities.
            import uuid
            def valid_uuid(value):
                try:
                    uuid.UUID(str(value).strip())
                    return True
                except (ValueError, TypeError, AttributeError):
                    return False

            identity = lookup.get("Transaction_ID")
            new_identity = data.get("Transaction_ID")
            record_identity = item.get("record_id")
            if valid_uuid(identity):
                tx_id = str(identity).strip()
            elif valid_uuid(record_identity):
                tx_id = str(record_identity).strip()
            elif valid_uuid(new_identity):
                tx_id = str(new_identity).strip()
            else:
                tx_id = None

            if tx_id:
                matches = [i for i, row in enumerate(records)
                           if valid_uuid(row.get("Transaction_ID"))
                           and str(row.get("Transaction_ID")).strip() == tx_id]
            else:
                # Only legacy rows may be compared by composite key.
                matches = [i for i, row in enumerate(records)
                           if not valid_uuid(row.get("Transaction_ID"))
                           and _entry_dedupe_key(row, key_columns) == target_key]

            if len(matches) > 1:
                raise RuntimeError(
                    f"Replay dihentikan: identitas ambigu pada {entry_type}, "
                    f"operasi {operation}; {len(matches)} baris cocok."
                )
            match_index = matches[0] if matches else None
            if operation == "delete":
                if match_index is None:
                    raise RuntimeError(f"Replay DELETE tanpa target: {entry_type}")
                records.pop(match_index)
                summary["deleted"][entry_type] += 1
            elif operation == "update":
                if match_index is None:
                    raise RuntimeError(f"Replay UPDATE tanpa target: {entry_type}")
                if tx_id and valid_uuid(data.get("Transaction_ID")) and str(data["Transaction_ID"]).strip() != tx_id:
                    raise RuntimeError(f"Replay UPDATE mengubah identitas: {entry_type}")
                records[match_index] = data
                summary["updated"][entry_type] += 1
            elif match_index is None:
                records.append(data)
                summary["inserted"][entry_type] += 1
        merged = pd.DataFrame(records, columns=columns)
        replacements[path] = merged.to_csv(index=False).encode("utf-8")
    if replacements:
        from restore_crash_recovery import restore_files_durable
        restore_files_durable(replacements)
        st.cache_data.clear()
    return summary


def load_jadwal_spg():
    if os.path.exists(JADWAL_SPG_FILE):
        try:
            return _cached_read_excel(JADWAL_SPG_FILE, _file_mtime(JADWAL_SPG_FILE)).copy()
        except Exception as exc:
            st.error(f"Gagal membaca file Jadwal SPG {JADWAL_SPG_FILE}: {exc}")
            return pd.DataFrame()
    return pd.DataFrame()


def save_jadwal_spg(df):
    try:
        safe_df = df if isinstance(df, pd.DataFrame) else pd.DataFrame()
        write_dataframe_atomic(safe_df, JADWAL_SPG_FILE)
        st.cache_data.clear()
        try:
            trigger_auto_supabase_backup("Jadwal SPG")
        except Exception as backup_exc:
            st.warning(f"Jadwal SPG tersimpan, tetapi auto-backup tertunda: {backup_exc}")
        return True
    except Exception as exc:
        st.error(f"Gagal menyimpan file Jadwal SPG {JADWAL_SPG_FILE}: {exc}")
        return False


@st.cache_data(show_spinner=False)
def _cached_schedule_info_for_team(team_name, reference_date, schedule_mtime: int):
    df_jadwal = load_jadwal_spg()
    if df_jadwal.empty:
        return False, "Tidak Ada Jadwal Team Tersebut Untuk Hari Ini", "Surabaya", [], pd.DataFrame()

    city_column, district_column = _location_columns(df_jadwal)
    if not city_column or not district_column:
        return False, "Tidak Ada Jadwal Team Tersebut Untuk Hari Ini", "Surabaya", [], pd.DataFrame()

    date_column = _named_column(df_jadwal, "tanggal")
    team_column = _named_column(df_jadwal, "nama team", "nama tim", "team", "tim")

    if date_column and team_column:
        matched_rows = []
        for _, row in df_jadwal.iterrows():
            if _parsed_schedule_date(row.get(date_column)) != reference_date:
                continue
            if not _is_same_team_reference(row.get(team_column, ""), team_name):
                continue
            district = normalize_text(row.get(district_column, ""))
            if not district:
                continue
            matched_row = row.to_dict()
            matched_row.setdefault("Kota", normalize_text(row.get(city_column, "")))
            matched_row.setdefault("Kecamatan", district)
            matched_rows.append(matched_row)

        if not matched_rows:
            return False, "Tidak Ada Jadwal Team Tersebut Untuk Hari Ini", "Surabaya", [], pd.DataFrame()

        districts = sorted({normalize_text(row.get("Kecamatan", "")) for row in matched_rows if row.get("Kecamatan")})
        cities = [normalize_text(row.get("Kota", "")) for row in matched_rows if row.get("Kota")]
        city = cities[0] if cities else "Surabaya"
        return True, "", city, districts, pd.DataFrame(matched_rows)

    today_column = None
    for column in df_jadwal.columns:
        if _parsed_schedule_date(column) == reference_date:
            today_column = column
            break

    if not today_column:
        return False, "Tidak Ada Jadwal Team Tersebut Untuk Hari Ini", "Surabaya", [], pd.DataFrame()

    matched_rows = []
    for _, row in df_jadwal.iterrows():
        value = normalize_text(row.get(today_column, ""))
        if not value or value.lower() == "nan" or value == "-":
            continue
        if _is_same_team_reference(value, team_name):
            city_value = normalize_text(row.get(city_column, ""))
            district_value = normalize_text(row.get(district_column, ""))
            if city_value or district_value:
                matched_rows.append({"Kota": city_value, "Kecamatan": district_value})

    if not matched_rows:
        return False, "Tidak Ada Jadwal Team Tersebut Untuk Hari Ini", "Surabaya", [], pd.DataFrame()

    districts = sorted({row["Kecamatan"] for row in matched_rows if row["Kecamatan"]})
    cities = [row["Kota"] for row in matched_rows if row["Kota"]]
    city = cities[0] if cities else "Surabaya"
    return True, "", city, districts, pd.DataFrame(matched_rows)


def get_schedule_info_for_team(team_name, target_date=None):
    reference_date = target_date or (datetime.utcnow() + timedelta(hours=7)).date()
    return _cached_schedule_info_for_team(
        team_name,
        reference_date,
        _file_mtime(JADWAL_SPG_FILE),
    )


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


def _merge_login_team_names(team_mapping, scheduled_team_names) -> list[str]:
    candidates = list(team_mapping.values()) if isinstance(team_mapping, dict) else []
    candidates.extend(scheduled_team_names or [])

    names = []
    seen = set()
    for candidate in candidates:
        name = normalize_text(candidate)
        key = " ".join(name.casefold().split())
        if not name or key in {"-", "nan", "none"} or key in seen:
            continue
        seen.add(key)
        names.append(name)
    return names


def _scheduled_team_choices(scheduled_slots: list[dict]) -> list[str]:
    return _merge_login_team_names(
        {},
        [slot.get("team", "") for slot in scheduled_slots if isinstance(slot, dict)],
    )


def get_scheduled_slots_for_date(target_date: date | None = None) -> list[dict]:
    """Get schedule assignments (date, team, city, district) from the schedule workbook."""
    df_jadwal = load_jadwal_spg()
    if df_jadwal is None or df_jadwal.empty:
        return []

    city_column, district_column = _location_columns(df_jadwal)
    if not city_column or not district_column:
        return []

    reference_date = target_date or (datetime.utcnow() + timedelta(hours=7)).date()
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
                "tanggal_str": parsed_date.strftime("%d %b %Y"),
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
                "tanggal_str": parsed_date.strftime("%d %b %Y"),
                "team": team_value,
                "kota": city_value,
                "kecamatan": district_value,
            })

    slots.sort(key=lambda slot: (
        slot["tanggal"], slot["team"].casefold(), slot["kota"].casefold(), slot["kecamatan"].casefold()
    ))
    return slots

# ====================================================
# ATURAN TARGET BRAND DAN PERHITUNGAN PENCAPAIAN
# ====================================================
# Source: domain/target.py
def load_target_rules():
    data = _read_json_safe(MASTER_TARGET_FILE)
    return data if isinstance(data, dict) else dict(DEFAULT_TARGET_RULES)


TARGET_RULES = load_target_rules()


def refresh_target_rules():
    TARGET_RULES.clear()
    TARGET_RULES.update(load_target_rules())
    return TARGET_RULES


def save_target_rules(rules):
    cleaned = rules if isinstance(rules, dict) else {}
    write_json_atomic(MASTER_TARGET_FILE, cleaned)
    refresh_target_rules()
    trigger_auto_supabase_backup("Merek & Target")


def normalize_brand_key(brand):
    return "".join(str(brand).casefold().split())


def get_brand_target_rule(brand):
    brand_key = normalize_brand_key(brand)
    exact_rule = next(
        (
            rule
            for rule_brand, rule in TARGET_RULES.items()
            if normalize_brand_key(rule_brand) == brand_key
        ),
        {},
    )
    if exact_rule:
        return exact_rule

    if "apel" in brand_key:
        return next(
            (
                rule
                for rule in TARGET_RULES.values()
                if rule.get("group") == "D_76_Apel"
            ),
            {},
        )
    return {}


def clean_brand_target_name(brand):
    group = get_brand_target_rule(brand).get("group")
    return TARGET_GROUP_LABELS.get(group, brand)


def get_group_target(group_name, target_key, default_val):
    for rule in TARGET_RULES.values():
        rule_group = rule.get("group")
        if rule_group == "Black_Siro_Kuro":
            rule_group = "Black_Matcha"
        if rule_group == group_name and target_key in rule:
            return rule[target_key]
    return default_val


def get_target_for_brand(brand, target_key, default_val):
    brand_str = str(brand or "").strip()
    if not brand_str:
        return default_val

    for group_key, label in TARGET_GROUP_LABELS.items():
        if brand_str.casefold() == label.casefold():
            canonical_group = "Black_Matcha" if group_key == "Black_Siro_Kuro" else group_key
            return get_group_target(canonical_group, target_key, default_val)

    rule = get_brand_target_rule(brand_str)
    group = rule.get("group")
    if group:
        canonical_group = "Black_Matcha" if group == "Black_Siro_Kuro" else group
        return get_group_target(canonical_group, target_key, default_val)
    return rule.get(target_key, default_val)


def _get_spg_target_for_brand(brand, default_val=25):
    rule = get_brand_target_rule(brand)
    if "target_spg" in rule:
        return rule["target_spg"]
    return get_target_for_brand(brand, "target_spg", default_val)


def style_status_target(val):
    if val == "Not Achieved":
        return "color: #DC2626; font-weight: 700;"
    if val == "Achieved":
        return "color: #16A34A; font-weight: 700;"
    return ""

# ====================================================
# PEMUATAN POLIGON DAN DATA WILAYAH
# ====================================================
# Source: geo/loader.py
def _normalize_district_key(value) -> str:
    return "".join(str(value or "").split()).casefold()


def _canonical_district_name(name: str) -> str:
    target_key = _normalize_district_key(name)
    if not target_key:
        return ""
    for item in load_geojson_index(_file_mtime(GEOJSON_INDEX_FILE)).values():
        canonical_name = str(item.get("nm_kecamatan") or "").strip()
        if _normalize_district_key(canonical_name) == target_key:
            return canonical_name
    return str(name).strip()


@st.cache_data(ttl=3600, max_entries=8, show_spinner=False)
def _get_kecamatan_filepath_map(index_mtime: int) -> dict:
    """Cache mapping kecamatan names to their GeoJSON files."""
    result = {}
    if os.path.exists(GEOJSON_INDEX_FILE):
        try:
            index = _cached_read_json(GEOJSON_INDEX_FILE, _file_mtime(GEOJSON_INDEX_FILE))
            if isinstance(index, dict):
                for key, value in index.items():
                    if isinstance(value, dict) and value.get("file"):
                        result[str(key).strip().casefold()] = value["file"]
        except Exception:
            pass
    return result


@st.cache_data(ttl=3600, show_spinner=False)
def load_geojson_index(mtime: float = 0.0) -> dict:
    if os.path.exists(GEOJSON_INDEX_FILE):
        try:
            raw_index = _cached_read_json(GEOJSON_INDEX_FILE, _file_mtime(GEOJSON_INDEX_FILE))
            if isinstance(raw_index, dict):
                return {
                    str(key).strip().casefold(): {"nm_kecamatan": str(key).strip(), **value}
                    for key, value in raw_index.items()
                    if isinstance(value, dict)
                }
        except Exception:
            pass
    return {}


def _resolve_kecamatan_filepath(nm_kecamatan: str) -> str | None:
    if not nm_kecamatan:
        return None
    target = str(nm_kecamatan).strip()
    file_map = _get_kecamatan_filepath_map(_file_mtime(GEOJSON_INDEX_FILE))
    target_key = _normalize_district_key(target)
    candidate = next(
        (
            filepath
            for name, filepath in file_map.items()
            if _normalize_district_key(name) == target_key
        ),
        None,
    )
    if candidate:
        if os.path.exists(candidate):
            return candidate
        base_candidate = os.path.join("geojson_by_kecamatan", os.path.basename(candidate))
        if os.path.exists(base_candidate):
            return base_candidate
    slug = re.sub(r"[^a-z0-9]+", "_", target.lower()).strip("_")
    fallback_path = os.path.join("geojson_by_kecamatan", f"{slug}.geojson")
    if os.path.exists(fallback_path):
        return fallback_path
    return None


@st.cache_data(ttl=3600, max_entries=40, show_spinner=False)
def load_kecamatan_geojson(nm_kecamatan: str, mtime: float = 0.0) -> dict | None:
    filepath = _resolve_kecamatan_filepath(nm_kecamatan)
    if not filepath:
        return None
    try:
        with open(filepath, "r", encoding="utf-8") as file:
            return json.load(file)
    except Exception as exc:
        st.error(f"Gagal memuat GeoJSON kecamatan '{nm_kecamatan}': {exc}")
        return None


@st.cache_data(ttl=3600, max_entries=40, show_spinner=False)
def load_kecamatan_gdf(nm_kecamatan: str, mtime: float = 0.0):
    data = load_kecamatan_geojson(nm_kecamatan, mtime)
    if not data:
        return None
    try:
        import geopandas as gpd

        gdf = gpd.GeoDataFrame.from_features(data)
        if gdf.crs is None:
            gdf.set_crs("EPSG:4326", inplace=True)
        return gdf
    except Exception as exc:
        st.error(f"Gagal memproses geometri kecamatan '{nm_kecamatan}': {exc}")
        return None


def _build_map_tooltip_text(fields: list[tuple[str, object]]) -> str:
    rows = []
    for label, value in fields:
        text = "" if value is None else str(value).strip()
        if text.casefold() in {"", "nan", "none", "<na>"}:
            text = "-"
        rows.append(f"{label}: {text}")
    return "\n".join(rows)


def _build_pydeck_point_records(dataframe: pd.DataFrame) -> list[dict]:
    cols = [
        "Longitude",
        "Latitude",
        "Urutan",
        "Titik_Color",
        "Indikator_Titik",
        "Tooltip_Text",
    ]
    for extra in ("Point_Option_Label", "Link_Google_Maps", "Koordinat_Str", "Label_Titik"):
        if extra in dataframe.columns:
            cols.append(extra)

    records = dataframe[cols].to_dict(orient="records")
    for record in records:
        record["Longitude"] = float(record["Longitude"])
        record["Latitude"] = float(record["Latitude"])
        record["Urutan"] = int(record["Urutan"])
        record["Titik_Color"] = [int(value) for value in record["Titik_Color"]]
        record["Indikator_Titik"] = str(record["Indikator_Titik"])
        record["Tooltip_Text"] = str(record["Tooltip_Text"])
        for extra in ("Point_Option_Label", "Link_Google_Maps", "Koordinat_Str", "Label_Titik"):
            if extra in record:
                record[extra] = str(record[extra] or "")
    return records


def _normalize_map_coordinate(value, axis: str) -> float:
    numeric = pd.to_numeric(value, errors="coerce")
    if pd.isna(numeric):
        return float("nan")
    numeric = float(numeric)

    if axis == "latitude":
        coordinate_limit = 90
        degree_digits = 1
        plausible_bounds = (-8, -6)
    elif axis == "longitude":
        coordinate_limit = 180
        degree_digits = 3
        plausible_bounds = (112, 114)
    else:
        raise ValueError(f"Sumbu koordinat tidak valid: {axis}")

    if abs(numeric) <= coordinate_limit:
        return numeric
    if not numeric.is_integer():
        return float("nan")

    digits = str(abs(int(numeric)))
    if len(digits) <= degree_digits:
        return float("nan")
    restored = float(f"{digits[:degree_digits]}.{digits[degree_digits:]}")
    if numeric < 0:
        restored *= -1
    return (
        restored
        if plausible_bounds[0] <= restored <= plausible_bounds[1]
        else float("nan")
    )


def _calculate_map_view(
    dataframes: list[pd.DataFrame],
    polygon_features: list[dict] | None = None,
) -> tuple[float, float, float] | None:
    coordinate_frames = []
    for dataframe in dataframes:
        if dataframe.empty or not {"Latitude", "Longitude"}.issubset(dataframe.columns):
            continue
        coordinates = dataframe[["Latitude", "Longitude"]].apply(
            pd.to_numeric, errors="coerce"
        ).dropna()
        coordinates = coordinates[
            coordinates["Latitude"].between(-90, 90)
            & coordinates["Longitude"].between(-180, 180)
        ]
        if not coordinates.empty:
            coordinate_frames.append(coordinates)

    if polygon_features:
        from shapely.geometry import shape

        polygon_bounds = []
        for feature in polygon_features:
            geometry = feature.get("geometry")
            if not geometry:
                continue
            min_lon, min_lat, max_lon, max_lat = shape(geometry).bounds
            polygon_bounds.extend(
                [
                    {"Latitude": min_lat, "Longitude": min_lon},
                    {"Latitude": max_lat, "Longitude": max_lon},
                ]
            )
        if polygon_bounds:
            coordinate_frames.append(pd.DataFrame(polygon_bounds))

    if not coordinate_frames:
        return None

    coordinates = pd.concat(coordinate_frames, ignore_index=True)
    min_lat, max_lat = coordinates["Latitude"].min(), coordinates["Latitude"].max()
    min_lon, max_lon = coordinates["Longitude"].min(), coordinates["Longitude"].max()
    center_lat = (min_lat + max_lat) / 2
    center_lon = (min_lon + max_lon) / 2
    latitude_span = max(max_lat - min_lat, 0.001)
    longitude_span = max(max_lon - min_lon, 0.001) * math.cos(
        math.radians(center_lat)
    )
    visible_span = max(latitude_span, longitude_span)
    zoom = min(13.0, max(8.0, math.log2(360 * 600 / (512 * visible_span))))
    return center_lat, center_lon, zoom


def _build_team_route_records(
    dataframe: pd.DataFrame,
) -> list[dict]:
    red_route_color = [220, 38, 38, 220]
    route_records = []
    for (date_value, team_value), group in dataframe.groupby(
        ["Tanggal", "Promotor"], dropna=False, sort=False
    ):
        team_name = "-" if pd.isna(team_value) else str(team_value).strip() or "-"
        date_name = "-" if pd.isna(date_value) else str(date_value)
        path = group[["Longitude", "Latitude"]].values.tolist()
        if len(path) < 2:
            continue
        route_records.append(
            {
                "path": path,
                "name": f"Rute {team_name} | {date_name}",
                "Urutan": 0,
                "Rute_Color": red_route_color,
                "Tooltip_Text": f"Team: {team_name}\nTanggal: {date_name}",
            }
        )
    return route_records


@st.cache_data(show_spinner=False)
def _load_warkop_titik_cached(filepath: str, mtime: float) -> pd.DataFrame:
    df_w = load_warkop_titik(filepath, mtime)
    if df_w is None or df_w.empty:
        return pd.DataFrame()

    df_w = df_w.copy()
    nama_s = df_w.get("Nama", pd.Series("-", index=df_w.index)).fillna("-").astype(str)
    alamat_s = df_w.get("Alamat", pd.Series("-", index=df_w.index)).fillna("-").astype(str)
    sektor_s = df_w.get("Sektor", pd.Series("-", index=df_w.index)).fillna("-").astype(str)

    df_w["Tooltip_Text"] = (
        "Nama Warkop/LKK: " + nama_s
        + "\nAlamat: " + alamat_s
        + "\nKecamatan/Sektor: " + sektor_s
    )
    return df_w


def _build_filtered_sales_tooltip(df: pd.DataFrame) -> pd.Series:
    urutan_s = "#" + df["Urutan"].astype(str) + " (Jam: " + df["Jam_Label"].astype(str) + ")"
    warkop_s = df.get("Warkop_LKK", pd.Series("-", index=df.index)).fillna("-").astype(str)
    kota_s = df.get("Kota_Kab", pd.Series("-", index=df.index)).fillna("-").astype(str)
    kec_s = df.get("Kecamatan", pd.Series("-", index=df.index)).fillna("-").astype(str)
    team_s = df.get("Promotor", pd.Series("-", index=df.index)).fillna("-").astype(str)
    spg_s = df.get("Nama_SPG", pd.Series("-", index=df.index)).fillna("-").astype(str)
    plat_s = df.get("Plat_Mobil", pd.Series("-", index=df.index)).fillna("-").astype(str)
    brand_s = df.get("Brand_Rokok", pd.Series("-", index=df.index)).fillna("-").astype(str)
    bks_s = df.get("Jumlah_Bungkus", pd.Series("-", index=df.index)).fillna("-").astype(str)
    coord_s = df["Koordinat_Str"].fillna("-").astype(str)
    waktu_s = df.get("Waktu", pd.Series("-", index=df.index)).fillna("-").astype(str)

    return (
        "Kunjungan Ke: " + urutan_s
        + "\nWarkop/LKK: " + warkop_s
        + "\nWilayah: " + kota_s + " / " + kec_s
        + "\nTeam: " + team_s
        + "\nSPG: " + spg_s
        + "\nPlat: " + plat_s
        + "\nBrand & Penjualan: " + brand_s + " (" + bks_s + " bks)"
        + "\nKoordinat: " + coord_s
        + "\nWaktu: " + waktu_s
    )

MAP_POLYGON_SIMPLIFY_TOLERANCE_DEGREES = 0.00002


@st.cache_data(ttl=3600, show_spinner=False)
def build_polygon_features(
    kecamatan_tuple: tuple,
    source_signature: tuple = (),
) -> list:
    """Build combined PyDeck features for the selected districts."""
    from shapely.geometry import mapping, shape

    gresik_set = {name.casefold() for name in KECAMATAN_BY_KOTA["Gresik"]}
    source_by_name = {
        name: (filepath, mtime)
        for name, filepath, mtime in source_signature
    }
    features = []
    for kecamatan_name in kecamatan_tuple:
        is_gresik = kecamatan_name.strip().casefold() in gresik_set
        fill_color = [16, 185, 129, 35] if is_gresik else [30, 144, 255, 35]
        line_color = [5, 150, 105, 210] if is_gresik else [37, 99, 235, 210]
        city_label = "Gresik" if is_gresik else "Surabaya"
        filepath, mtime = source_by_name.get(kecamatan_name, (None, 0))
        if filepath is None:
            filepath = _resolve_kecamatan_filepath(kecamatan_name)
            mtime = _file_mtime(filepath) if filepath else 0
        geojson = load_kecamatan_geojson(kecamatan_name, mtime)
        if not geojson or not isinstance(geojson.get("features"), list):
            continue
        for feature in geojson["features"]:
            properties = dict(feature.get("properties") or {})
            properties.setdefault("Kota_Wilayah", city_label)
            properties["fill_color"] = fill_color
            properties["line_color"] = line_color
            tooltip_text = _build_map_tooltip_text(
                [
                    (
                        "Sektor",
                        properties.get("nm_kecamatan")
                        or properties.get("Sektor")
                        or properties.get("Kecamatan")
                        or kecamatan_name,
                    ),
                    (
                        "Kota",
                        properties.get("Kota_Wilayah")
                        or properties.get("kota_kab")
                        or city_label,
                    ),
                ]
            )
            properties["Tooltip_Text"] = tooltip_text
            geometry = feature.get("geometry")
            if geometry:
                geometry = mapping(
                    shape(geometry).simplify(
                        MAP_POLYGON_SIMPLIFY_TOLERANCE_DEGREES,
                        preserve_topology=True,
                    )
                )
            features.append({
                "type": "Feature",
                "properties": properties,
                "geometry": geometry,
                "Tooltip_Text": tooltip_text,
            })
    return features


def load_master_wilayah(kota, kecamatan_list=None):
    city = str(kota or "").strip().casefold()
    if city == "surabaya":
        all_districts = KECAMATAN_BY_KOTA["Surabaya"]
    elif city == "gresik":
        all_districts = KECAMATAN_BY_KOTA["Gresik"]
    else:
        return None

    target_districts = (
        [str(name).strip() for name in kecamatan_list if str(name).strip()]
        if kecamatan_list is not None
        else all_districts
    )
    geodataframes = []
    for district in target_districts:
        filepath = _resolve_kecamatan_filepath(district)
        mtime = _file_mtime(filepath) if filepath else 0
        geodataframe = load_kecamatan_gdf(district, mtime)
        if geodataframe is not None and not geodataframe.empty:
            geodataframe_copy = geodataframe.copy()
            if "nm_kecamatan" not in geodataframe_copy.columns:
                geodataframe_copy["nm_kecamatan"] = district
            geodataframes.append(geodataframe_copy)
    if not geodataframes:
        return None
    import geopandas as gpd

    combined = pd.concat(geodataframes, ignore_index=True)
    return gpd.GeoDataFrame(combined, crs="EPSG:4326")


def _city_geojson_signature(kota: str) -> tuple:
    city = str(kota or "").strip().casefold()
    districts = (
        KECAMATAN_BY_KOTA["Surabaya"]
        if city == "surabaya"
        else KECAMATAN_BY_KOTA["Gresik"]
        if city == "gresik"
        else []
    )
    signature = []
    for district in districts:
        filepath = _resolve_kecamatan_filepath(district)
        signature.append(
            (district, filepath or "", _file_mtime(filepath) if filepath else 0)
        )
    return tuple(signature)


@st.cache_resource(ttl=3600, max_entries=4, show_spinner=False)
def _cached_city_boundary(kota: str, geojson_signature: tuple):
    from shapely.geometry import shape
    from shapely.ops import unary_union

    geometries = []
    for district, _, mtime in geojson_signature:
        geojson = load_kecamatan_geojson(district, mtime)
        if not geojson or not isinstance(geojson.get("features"), list):
            continue
        for feature in geojson["features"]:
            geometry = feature.get("geometry")
            if isinstance(geometry, dict):
                try:
                    geometries.append(shape(geometry))
                except (TypeError, ValueError) as exc:
                    st.error(
                        f"Gagal memproses geometri kecamatan '{district}': {exc}"
                    )
    if not geometries:
        return None
    boundary = unary_union(geometries)
    return None if boundary is None or boundary.is_empty else boundary


def is_point_within_city(kota, point) -> bool | None:
    """Check a GPS point against the combined district polygons for a city."""
    city_geodata_signature = _city_geojson_signature(kota)
    if not city_geodata_signature:
        return None
    city_boundary = _cached_city_boundary(
        str(kota or "").strip(), city_geodata_signature
    )
    if city_boundary is None:
        return None
    return bool(city_boundary.covers(point))


@st.cache_resource(ttl=3600, max_entries=40, show_spinner=False)
def _cached_kecamatan_boundary(kecamatan: str, filepath: str, mtime: int):
    from shapely.geometry import shape
    from shapely.ops import unary_union

    geojson = load_kecamatan_geojson(kecamatan, mtime)
    if not geojson or not isinstance(geojson.get("features"), list):
        return None

    geometries = []
    for feature in geojson["features"]:
        geometry = feature.get("geometry")
        if isinstance(geometry, dict):
            try:
                geometries.append(shape(geometry))
            except (TypeError, ValueError) as exc:
                st.error(f"Gagal memproses poligon kecamatan '{kecamatan}': {exc}")
                return None
    if not geometries:
        return None
    boundary = unary_union(geometries)
    return None if boundary is None or boundary.is_empty else boundary


def is_point_within_kecamatan(
    kecamatan: str,
    latitude: float,
    longitude: float,
) -> bool | None:
    """Return whether a GPS point falls inside a district polygon, or None if unavailable."""
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError):
        return False
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        return False

    filepath = _resolve_kecamatan_filepath(kecamatan)
    if not filepath:
        return None
    boundary = _cached_kecamatan_boundary(
        str(kecamatan).strip(),
        filepath,
        _file_mtime(filepath),
    )
    if boundary is None:
        return None

    from shapely.geometry import Point

    return bool(boundary.covers(Point(longitude, latitude)))


def build_warkop_polygon_audit_dataframe(df_master: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "No",
        "Kota",
        "Kecamatan",
        "Nama Warkop / LKK",
        "Latitude",
        "Longitude",
        "Hasil Poligon",
        "Kecamatan dari Poligon",
        "Lihat di peta",
    ]
    if df_master is None or df_master.empty:
        return pd.DataFrame(columns=columns)

    districts = get_geo_districts("")
    rows = []
    for _, row in df_master.iterrows():
        district = str(row.get("Kecamatan") or "").strip()
        latitude = _normalize_map_coordinate(row.get("Latitude"), "latitude")
        longitude = _normalize_map_coordinate(row.get("Longitude"), "longitude")
        polygon_district = "-"
        map_link = ""
        if (
            not district
            or not math.isfinite(latitude)
            or not math.isfinite(longitude)
            or not -90 <= latitude <= 90
            or not -180 <= longitude <= 180
            or (latitude == 0 and longitude == 0)
        ):
            result = "Koordinat tidak valid"
        else:
            map_link = (
                "https://www.google.com/maps/search/?api=1&query="
                f"{latitude:.6f},{longitude:.6f}"
            )
            within_assigned_district = is_point_within_kecamatan(
                district,
                latitude,
                longitude,
            )
            if within_assigned_district is True:
                result = "Sesuai poligon"
                polygon_district = district
            elif within_assigned_district is None:
                result = "Poligon kecamatan tidak ditemukan"
            else:
                matching_districts = [
                    candidate
                    for candidate in districts
                    if _normalize_district_key(candidate)
                    != _normalize_district_key(district)
                    and is_point_within_kecamatan(
                        candidate,
                        latitude,
                        longitude,
                    )
                    is True
                ]
                result = "Di luar poligon sektor"
                polygon_district = ", ".join(matching_districts) or (
                    "Tidak masuk poligon manapun"
                )

        audit_row = {
            "No": row.get("No", ""),
            "Kota": row.get("Kota", ""),
            "Kecamatan": district,
            "Nama Warkop / LKK": row.get("Nama Warkop / LKK", ""),
            "Latitude": latitude,
            "Longitude": longitude,
            "Hasil Poligon": result,
            "Kecamatan dari Poligon": polygon_district,
            "Lihat di peta": map_link,
        }
        rows.append(audit_row)

    return pd.DataFrame(rows, columns=columns)


def get_geo_districts(kota: str) -> list[str]:
    """Get district names without loading all polygon data."""
    city = str(kota or "").strip().casefold()
    if city == "surabaya":
        return sorted(KECAMATAN_BY_KOTA["Surabaya"])
    if city == "gresik":
        return sorted(KECAMATAN_BY_KOTA["Gresik"])
    index = load_geojson_index(_file_mtime(GEOJSON_INDEX_FILE))
    return sorted(item["nm_kecamatan"] for item in index.values())

# ====================================================
# KOMPONEN UI, FORMAT DATA, DAN TABEL
# ====================================================
# Source: ui/components.py
_SALES_NUMBER_MARKERS = (
    "bungkus",
    "omset",
    "terjual",
    "stok",
    "uang",
    "harga",
    "transaksi",
    "konsumen_beli",
    "target",
)


def format_indonesian_number(value):
    """Format a numeric table value with Indonesian thousands separators."""
    if value is None or pd.isna(value):
        return "-"

    if isinstance(value, numbers.Integral):
        return f"{int(value):,}".replace(",", ".")

    try:
        number = float(value)
    except (TypeError, ValueError):
        return value

    if not math.isfinite(number):
        return "-"
    if number.is_integer():
        return f"{int(number):,}".replace(",", ".")

    whole, decimal = f"{number:,.2f}".split(".")
    return f"{whole.replace(',', '.')},{decimal.rstrip('0')}"


def format_sales_table(data, columns=None):
    """Return a Styler that formats sales-related numeric columns for display."""
    if isinstance(data, pd.DataFrame):
        dataframe = data
        styler = data.style
    else:
        styler = data
        dataframe = data.data

    if columns is None:
        columns = [
            column
            for column in dataframe.columns
            if any(marker in str(column).casefold() for marker in _SALES_NUMBER_MARKERS)
            and pd.api.types.is_numeric_dtype(dataframe[column])
        ]
    else:
        columns = [column for column in columns if column in dataframe.columns]

    return styler.format({column: format_indonesian_number for column in columns})


def render_dashboard_card(content_html: str, label: str):
    content_html = dedent(content_html).strip()
    st.markdown(
        f'<div class="dashboard-card">{content_html}'
        f'<div class="card-label">{label}</div></div>',
        unsafe_allow_html=True,
    )


def render_address_box(
    kecamatan: str,
    warkop: str,
    status: str,
    alamat: str,
    warkop_fallback: str = "",
):
    markup = dedent(
        f"""
        <div class="address-box">
            📍 <b>Kecamatan:</b> {kecamatan} &nbsp;|&nbsp; <b>Warkop / LKK:</b> {warkop or warkop_fallback} &nbsp;|&nbsp; <b>Status:</b> {status}<br/>
            🏠 <b>Alamat:</b> {alamat}
        </div>
        """
    ).strip()
    st.markdown(
        markup,
        unsafe_allow_html=True,
    )

# ====================================================
# TEMA TAMPILAN BERDASARKAN TEAM
# ====================================================
# Source: ui/theme.py
def get_team_theme(team_name: str) -> dict:
    """Return a dynamic color palette based on the team name."""
    name = str(team_name or "").casefold()
    if "matcha" in name:
        return {
            "banner_bg": "linear-gradient(135deg, #090D0B 0%, #132A1E 100%)",
            "banner_border": "#22C55E",
            "badge_bg": "rgba(34, 197, 94, 0.18)",
            "badge_color": "#4ADE80",
            "btn_bg": "linear-gradient(135deg, #16A34A 0%, #052E16 100%)",
            "btn_shadow": "0 4px 12px rgba(22, 163, 74, 0.30)",
            "addr_bg": "#ECFDF5",
            "addr_border": "#86EFAC",
            "addr_accent": "#16A34A",
            "addr_text": "#064E3B",
            "accent_hex": "#22C55E",
        }
    if "super" in name:
        return {
            "banner_bg": "linear-gradient(135deg, #7F1D1D 0%, #450A0A 100%)",
            "banner_border": "#F59E0B",
            "badge_bg": "rgba(245, 158, 11, 0.20)",
            "badge_color": "#FCD34D",
            "btn_bg": "linear-gradient(135deg, #DC2626 0%, #B45309 100%)",
            "btn_shadow": "0 4px 12px rgba(220, 38, 38, 0.30)",
            "addr_bg": "#FFFBEB",
            "addr_border": "#FDE68A",
            "addr_accent": "#D97706",
            "addr_text": "#78350F",
            "accent_hex": "#F59E0B",
        }
    if "aksara" in name or "akasar" in name:
        return {
            "banner_bg": "linear-gradient(135deg, #0F1115 0%, #27200E 100%)",
            "banner_border": "#EAB308",
            "badge_bg": "rgba(234, 179, 8, 0.20)",
            "badge_color": "#FACC15",
            "btn_bg": "linear-gradient(135deg, #18181B 0%, #CA8A04 100%)",
            "btn_shadow": "0 4px 12px rgba(202, 138, 4, 0.28)",
            "addr_bg": "#FEFCE8",
            "addr_border": "#FEF08A",
            "addr_accent": "#CA8A04",
            "addr_text": "#713F3F",
            "accent_hex": "#EAB308",
        }
    if "apel" in name:
        return {
            "banner_bg": "linear-gradient(135deg, #9A3412 0%, #7F1D1D 100%)",
            "banner_border": "#EF4444",
            "badge_bg": "rgba(239, 68, 68, 0.20)",
            "badge_color": "#FCA5A5",
            "btn_bg": "linear-gradient(135deg, #EA580C 0%, #DC2626 100%)",
            "btn_shadow": "0 4px 12px rgba(234, 88, 12, 0.30)",
            "addr_bg": "#FFF7ED",
            "addr_border": "#FDBA74",
            "addr_accent": "#EA580C",
            "addr_text": "#7C2D12",
            "accent_hex": "#EF4444",
        }
    return {
        "banner_bg": "linear-gradient(135deg, #0F172A 0%, #1E293B 100%)",
        "banner_border": "#DC2626",
        "badge_bg": "rgba(56, 189, 248, 0.15)",
        "badge_color": "#38BDF8",
        "btn_bg": "linear-gradient(135deg, #DC2626 0%, #B91C1C 100%)",
        "btn_shadow": "0 4px 12px rgba(220, 38, 38, 0.25)",
        "addr_bg": "#EFF6FF",
        "addr_border": "#BFDBFE",
        "addr_accent": "#2563EB",
        "addr_text": "#1E3A8A",
        "accent_hex": "#DC2626",
    }


def apply_team_theme_css(team_name: str):
    """Apply the team color theme to SPG and supervisor pages."""
    theme = get_team_theme(team_name)
    st.markdown(
        f"""
        <style>
        .user-banner {{
            background: {theme["banner_bg"]} !important;
            border-left: 5px solid {theme["banner_border"]} !important;
        }}
        .badge-mode {{
            background-color: {theme["badge_bg"]} !important;
            color: {theme["badge_color"]} !important;
        }}
        [data-testid="stFormSubmitButton"] > button,
        div.stButton > button[kind="primary"] {{
            background: {theme["btn_bg"]} !important;
            box-shadow: {theme["btn_shadow"]} !important;
        }}
        .address-box {{
            background-color: color-mix(in srgb, {theme["addr_bg"]} 28%, var(--surface)) !important;
            border: 1px solid color-mix(in srgb, {theme["addr_border"]} 72%, var(--line)) !important;
            border-left: 4px solid {theme["addr_accent"]} !important;
            color: var(--ink) !important;
        }}
        .section-title {{
            border-left: 4px solid {theme["accent_hex"]};
            padding-left: 10px;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_global_styles():
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

        .stApp {
            --ink: #17212f;
            --ink: light-dark(#17212f, #e7ebf1);
            --muted: #4b5563;
            --muted: light-dark(#4b5563, #aab4c2);
            --line: #e5e9f0;
            --line: light-dark(rgba(23, 33, 47, 0.14), rgba(231, 235, 241, 0.16));
            --canvas: #f4f6fa;
            --canvas: light-dark(#f4f6fa, #101722);
            --surface: #ffffff;
            --surface: light-dark(#ffffff, #171f2b);
            --surface-alt: #f0f2f6;
            --surface-alt: light-dark(#f0f2f6, #202a38);
            --accent: #a52b36;
            --accent: light-dark(#a52b36, #f28691);
            --accent-deep: #7f1d2b;
            --accent-soft: #fbf0f0;
            --accent-soft: color-mix(in srgb, var(--accent) 9%, var(--surface));
            --positive-text: #087443;
            --positive-text: light-dark(#087443, #6bd3a0);
            --danger-text: #b42318;
            --danger-text: light-dark(#b42318, #ff8a80);
            --accent-deep: color-mix(in srgb, var(--accent) 78%, #111827);
            --shadow-card: 0 14px 36px rgba(22, 34, 51, 0.07);
        }

        html, body, [class*="css"] {
            font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        }

        .stApp {
            background:
                radial-gradient(ellipse at 10% 0%, color-mix(in srgb, var(--ink) 4%, transparent), transparent 34rem),
                var(--canvas);
            color: var(--ink);
        }

        header[data-testid="stHeader"] {
            background: color-mix(in srgb, var(--canvas) 88%, transparent);
        }

        [data-testid="stMainBlockContainer"],
        .main .block-container {
            max-width: 1480px;
            padding: 2rem clamp(1rem, 3vw, 2.5rem) 4rem;
        }

        h1, h2, h3, h4 {
            color: var(--ink);
            letter-spacing: -0.035em;
        }

        h1 { font-weight: 800; }
        h2, h3 { font-weight: 750; }
        [data-testid="stCaptionContainer"], .stMarkdown small { color: var(--muted); }
        hr { border-color: var(--line); margin: 1.5rem 0; }

        .login-header {
            isolation: isolate;
            position: relative;
            overflow: hidden;
            margin: 0 0 2rem;
            padding: clamp(2rem, 5vw, 3.5rem) 1.5rem;
            border: 1px solid rgba(255, 255, 255, 0.15);
            border-radius: 28px;
            background:
                radial-gradient(circle at 82% 18%, rgba(255, 255, 255, 0.15), transparent 15rem),
                linear-gradient(128deg, #202a39 0%, #111927 58%, #6f202b 100%);
            color: #fff;
            text-align: center;
            box-shadow: 0 24px 54px rgba(31, 40, 55, 0.2);
        }
        .login-header::before,
        .login-header::after {
            position: absolute;
            z-index: -1;
            content: "";
            border: 1px solid rgba(255, 255, 255, 0.11);
            border-radius: 50%;
            pointer-events: none;
        }
        .login-header::before {
            width: 310px;
            height: 310px;
            top: -190px;
            right: -70px;
        }
        .login-header::after {
            width: 230px;
            height: 230px;
            bottom: -180px;
            left: -40px;
        }
        .login-header > div:first-child {
            display: grid;
            width: 62px;
            height: 62px;
            place-items: center;
            margin: 0 auto 1rem !important;
            border: 1px solid rgba(255, 255, 255, 0.22);
            border-radius: 20px;
            background: rgba(255, 255, 255, 0.12);
            box-shadow: inset 0 1px rgba(255, 255, 255, 0.12);
            backdrop-filter: blur(8px);
        }
        .login-kicker {
            display: block;
            margin-bottom: 0.65rem;
            color: #f6c7c9;
            font-size: 0.72rem;
            font-weight: 800;
            letter-spacing: 0.19em;
        }
        .login-header h1 {
            margin: 0;
            color: #fff;
            font-size: clamp(1.45rem, 3vw, 2.15rem);
            font-weight: 800;
            letter-spacing: -0.045em;
        }
        .login-header p {
            max-width: 38rem;
            margin: 0.7rem auto 0;
            color: #d7dce5;
            font-size: 0.95rem;
            font-weight: 500;
            line-height: 1.65;
        }

        .ui-card {
            margin-bottom: 1rem;
            padding: 1.4rem;
            border: 1px solid var(--line);
            border-radius: 20px;
            background: var(--surface);
            box-shadow: var(--shadow-card);
        }
        [data-testid="stVerticalBlockBorderWrapper"] {
            border-color: var(--line) !important;
            border-radius: 20px !important;
            background: var(--surface);
            box-shadow: 0 10px 28px rgba(22, 34, 51, 0.045);
        }
        [data-testid="stForm"] {
            padding: clamp(1rem, 2.5vw, 1.6rem);
            border: 1px solid var(--line);
            border-radius: 20px;
            background: var(--surface);
            box-shadow: 0 12px 32px rgba(22, 34, 51, 0.06);
        }

        .stTextInput input,
        .stNumberInput input,
        .stDateInput input,
        .stTimeInput input,
        .stTextArea textarea,
        [data-baseweb="select"] > div {
            border-color: var(--line) !important;
            border-radius: 12px !important;
            background-color: var(--canvas) !important;
            color: var(--ink) !important;
            transition: border-color 160ms ease, box-shadow 160ms ease;
        }
        .stTextInput input:focus,
        .stNumberInput input:focus,
        .stDateInput input:focus,
        .stTextArea textarea:focus,
        [data-baseweb="select"]:focus-within > div {
            border-color: var(--accent) !important;
            box-shadow: 0 0 0 3px rgba(165, 43, 54, 0.11) !important;
        }
        label, [data-testid="stWidgetLabel"] p {
            color: var(--ink) !important;
            font-weight: 650 !important;
        }

        div.stButton > button,
        [data-testid="stFormSubmitButton"] > button,
        [data-testid="stDownloadButton"] > button {
            min-height: 2.7rem;
            border-radius: 12px !important;
            font-weight: 700 !important;
            transition: transform 160ms ease, box-shadow 160ms ease, border-color 160ms ease !important;
        }
        div.stButton > button[kind="primary"],
        [data-testid="stFormSubmitButton"] > button,
        [data-testid="stDownloadButton"] > button {
            border: 1px solid transparent !important;
            background: linear-gradient(135deg, #ad3540 0%, #83222e 100%) !important;
            color: #fff !important;
            box-shadow: 0 8px 18px rgba(146, 36, 48, 0.2) !important;
        }
        div.stButton > button[kind="primary"]:hover,
        [data-testid="stFormSubmitButton"] > button:hover,
        [data-testid="stDownloadButton"] > button:hover {
            transform: translateY(-1px);
            box-shadow: 0 12px 22px rgba(146, 36, 48, 0.26) !important;
        }
        div.stButton > button[kind="secondary"] {
            border: 1px solid var(--line) !important;
            background: var(--surface) !important;
            color: var(--ink) !important;
            box-shadow: 0 2px 6px rgba(22, 34, 51, 0.035);
        }
        div.stButton > button[kind="secondary"]:hover {
            border-color: color-mix(in srgb, var(--ink) 28%, transparent) !important;
            background: var(--surface-alt) !important;
        }

        [data-testid="stTabs"] [role="tablist"] {
            gap: 0.35rem;
            border-bottom: 1px solid var(--line);
        }
        [data-testid="stTabs"] button[role="tab"] {
            min-height: 2.8rem;
            border-radius: 11px 11px 0 0;
            color: var(--muted);
            font-weight: 700;
        }
        [data-testid="stTabs"] button[aria-selected="true"] {
            color: var(--accent) !important;
        }
        [data-testid="stAlert"] {
            border-radius: 14px;
            border: 1px solid var(--line);
            box-shadow: 0 6px 16px rgba(22, 34, 51, 0.035);
        }
        [data-testid="stExpander"] {
            overflow: hidden;
            border: 1px solid var(--line);
            border-radius: 14px;
            background: var(--surface);
        }
        [data-testid="stDataFrame"],
        [data-testid="stTable"] {
            overflow: hidden;
            border: 1px solid var(--line);
            border-radius: 16px;
            background: var(--surface);
        }
        [data-testid="stFileUploaderDropzone"] {
            border: 1px dashed color-mix(in srgb, var(--ink) 25%, transparent);
            border-radius: 16px;
            background: var(--surface);
        }

        .user-banner {
            position: relative;
            overflow: hidden;
            margin-bottom: 1rem;
            padding: 1.2rem 1.35rem;
            border: 1px solid rgba(255, 255, 255, 0.12);
            border-left: 4px solid #b94a54;
            border-radius: 18px;
            background: linear-gradient(125deg, #1d2939 0%, #101827 100%);
            color: #f8fafc;
            box-shadow: 0 14px 32px rgba(15, 23, 42, 0.16);
        }
        .user-banner-title {
            display: flex;
            align-items: center;
            gap: 0.55rem;
            margin-bottom: 0.45rem;
            color: #fff;
            font-size: 1.08rem;
            font-weight: 750;
        }
        .badge-mode {
            padding: 0.25rem 0.65rem;
            border: 1px solid rgba(255, 255, 255, 0.12);
            border-radius: 999px;
            background: rgba(255, 255, 255, 0.1);
            color: #f2c6c8;
            font-size: 0.75rem;
            font-weight: 700;
        }
        .user-banner-sub { color: #c6ced9; font-size: 0.84rem; }

        .dashboard-card {
            display: flex;
            min-height: 148px;
            flex-direction: column;
            justify-content: space-between;
            margin-bottom: 0.75rem;
            padding: 1.2rem;
            border: 1px solid var(--line);
            border-radius: 18px;
            background: linear-gradient(145deg, var(--surface) 0%, var(--surface-alt) 100%);
            box-shadow: 0 10px 24px rgba(22, 34, 51, 0.055);
            transition: transform 180ms ease, border-color 180ms ease, box-shadow 180ms ease;
        }
        .dashboard-card:hover {
            transform: translateY(-2px);
            border-color: color-mix(in srgb, var(--ink) 22%, transparent);
            box-shadow: 0 16px 30px rgba(22, 34, 51, 0.09);
        }
        .card-value, .card-value-green {
            color: var(--ink);
            font-size: clamp(1.45rem, 2.2vw, 1.9rem);
            font-weight: 800;
            letter-spacing: -0.045em;
            line-height: 1.15;
        }
        .card-value-green { color: var(--positive-text); }
        .card-subtext {
            margin-top: 0.35rem;
            color: var(--muted);
            font-size: 0.79rem;
            line-height: 1.45;
        }
        .card-label {
            margin-top: 0.9rem;
            color: var(--muted);
            font-size: 0.79rem;
            font-weight: 700;
            letter-spacing: 0.015em;
        }
        .progress-bar-container {
            width: 100%;
            height: 8px;
            overflow: hidden;
            margin: 0.8rem 0 0.3rem;
            border-radius: 999px;
            background: var(--surface-alt);
        }
        .progress-bar-fill {
            height: 100%;
            border-radius: inherit;
            background: linear-gradient(90deg, #16734d, #4baa78);
        }

        .address-box {
            margin: 0.6rem 0 1rem;
            padding: 0.9rem 1rem;
            border: 1px solid var(--line);
            border-left: 4px solid #547f91;
            border-radius: 14px;
            background: var(--surface);
            color: var(--ink);
            font-size: 0.86rem;
            line-height: 1.7;
        }
        .section-title {
            display: flex;
            align-items: center;
            gap: 0.55rem;
            margin: 1.3rem 0 0.8rem;
            padding: 0.65rem 0.9rem;
            border: 1px solid var(--line);
            border-left: 3px solid var(--accent);
            border-radius: 0 12px 12px 0;
            background: var(--surface);
            color: var(--ink);
            font-size: 0.95rem;
            font-weight: 750;
        }
        .footer-note {
            margin-top: 2rem;
            padding: 1rem 0 0.5rem;
            border-top: 1px solid var(--line);
            color: var(--muted);
            font-size: 0.75rem;
            text-align: center;
        }

        [data-testid="stSidebar"] {
            border-right: 1px solid rgba(255, 255, 255, 0.08);
            background: linear-gradient(180deg, #17212f 0%, #101722 100%);
        }
        [data-testid="stSidebar"] [data-testid="stExpander"] {
            border-color: rgba(255, 255, 255, 0.12) !important;
            background: #17212f !important;
            color: #e7ebf1 !important;
        }
        [data-testid="stSidebar"] [data-testid="stExpander"] summary {
            background: #b42318 !important;
            border-radius: 12px !important;
            color: #ffffff !important;
        }
        [data-testid="stSidebar"] [data-testid="stExpander"] summary * {
            color: #ffffff !important;
        }
        [data-testid="stSidebar"] [data-testid="stExpander"] summary:hover {
            background: #912018 !important;
        }
        [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
        [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h3,
        [data-testid="stSidebar"] label {
            color: #e7ebf1 !important;
        }
        [data-testid="stSidebar"] [data-testid="stCaptionContainer"] {
            color: #aab4c2 !important;
        }
        [data-testid="stSidebar"] div.stButton > button[kind="secondary"] {
            border-color: rgba(255, 255, 255, 0.12) !important;
            background: rgba(255, 255, 255, 0.055) !important;
            color: #e7ebf1 !important;
            box-shadow: none;
        }
        [data-testid="stSidebar"] div.stButton > button[kind="secondary"]:hover {
            border-color: rgba(255, 255, 255, 0.24) !important;
            background: rgba(255, 255, 255, 0.11) !important;
        }
        .card-person-name { color: var(--ink); }

        @media (max-width: 640px) {
            [data-testid="stMainBlockContainer"], .main .block-container {
                padding: 1rem 0.85rem 2.5rem;
            }
            .login-header {
                margin-bottom: 1.3rem;
                padding: 1.8rem 1rem;
                border-radius: 22px;
            }
            .login-header p { font-size: 0.86rem; }
            [data-testid="stForm"] { padding: 1rem; border-radius: 16px; }
            .dashboard-card { min-height: 128px; padding: 1rem; border-radius: 16px; }
            .section-title { font-size: 0.88rem; }
        }
        @media (prefers-reduced-motion: reduce) {
            *, *::before, *::after {
                scroll-behavior: auto !important;
                transition-duration: 0.01ms !important;
                animation-duration: 0.01ms !important;
                animation-iteration-count: 1 !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

# ====================================================
# ADMIN: PENGELOLAAN PIN DAN HAK AKSES
# ====================================================
# Source: pages/admin/access.py
def render_admin_access():
    st.markdown("## 🔑 Pengaturan PIN & Hak Akses SPG / Supervisi")
    st.caption(
        "Atur PIN login Supervisi dan SPG agar setiap peran/orang tidak saling masuk ke akun atau mengubah data milik rekan lain."
    )
    akses_cfg = load_master_akses()
    # Gabungkan master personel dengan nama dari jadwal dan PIN lama.
    # Nama baru di Master Supervisi langsung tersedia untuk pengaturan PIN.
    spv_list_known = sorted(
        set(
            load_master_supervisors()
            + [s.get("supervisi", "") for s in get_scheduled_slots_for_date(None) if s.get("supervisi")]
            + list(akses_cfg.get("supervisi_pins", {}).keys())
        )
    )
    sched_detail_raw = _read_json_safe(SCHEDULE_DETAIL_FILE)
    if isinstance(sched_detail_raw, dict):
        for rec in sched_detail_raw.values():
            if isinstance(rec, dict):
                spv_v = str(rec.get("supervisi") or "").strip()
                if spv_v and spv_v not in spv_list_known:
                    spv_list_known.append(spv_v)
    spv_list_known = sorted(set(spv_list_known))
    spg_list_known = sorted(set(load_master_spgs() + list(akses_cfg.get("spg_pins", {}).keys())))

    with st.form("form_pengaturan_akses_pin"):
        col_pin1, col_pin2 = st.columns(2)
        with col_pin1:
            sup_def_pin = st.text_input(
                "PIN Default Supervisi",
                value=akses_cfg.get("supervisi_default_pin", DEFAULT_SUPERVISI_PIN),
                key="cfg_sup_def_pin",
            )
        with col_pin2:
            spg_def_pin = st.text_input(
                "PIN Default SPG",
                value=akses_cfg.get("spg_default_pin", DEFAULT_SPG_PIN),
                key="cfg_spg_def_pin",
            )

        req_spg_pin = st.checkbox(
            "Wajibkan PIN saat login SPG (mengunci nama SPG per sesi agar tidak saling mengganti nama)",
            value=bool(akses_cfg.get("require_spg_pin", False)),
            key="cfg_req_spg_pin",
        )

        st.markdown("---")
        st.markdown("#### 🧑‍💼 PIN Khusus Per Nama Supervisi (Opsional)")
        edited_sup_pins = {}
        for idx_sp, sp_nm in enumerate(spv_list_known):
            edited_sup_pins[sp_nm] = st.text_input(
                f"PIN Supervisi — {sp_nm}",
                value=akses_cfg.get("supervisi_pins", {}).get(sp_nm, ""),
                placeholder=f"Kosongkan untuk pakai PIN default ({sup_def_pin})",
                key=f"cfg_sup_pin_{idx_sp}_{sp_nm}",
            )

        st.markdown("---")
        st.markdown("#### 👩‍💼 PIN Khusus Per Nama SPG (Opsional)")
        edited_spg_pins = {}
        for idx_sg, sg_nm in enumerate(spg_list_known):
            edited_spg_pins[sg_nm] = st.text_input(
                f"PIN SPG — {sg_nm}",
                value=akses_cfg.get("spg_pins", {}).get(sg_nm, ""),
                placeholder=f"Kosongkan untuk pakai PIN default ({spg_def_pin})",
                key=f"cfg_spg_pin_{idx_sg}_{sg_nm}",
            )

        if st.form_submit_button("💾 Simpan Pengaturan PIN & Akses", type="primary", width="stretch"):
            new_cfg = {
                "supervisi_default_pin": sup_def_pin.strip() or DEFAULT_SUPERVISI_PIN,
                "spg_default_pin": spg_def_pin.strip() or DEFAULT_SPG_PIN,
                "require_spg_pin": req_spg_pin,
                "supervisi_pins": {k: v.strip() for k, v in edited_sup_pins.items() if v.strip()},
                "spg_pins": {k: v.strip() for k, v in edited_spg_pins.items() if v.strip()},
            }
            if save_master_akses(new_cfg):
                st.success("✅ Pengaturan PIN & hak akses berhasil disimpan!")
                st.rerun()

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard", key="btn_back_master_akses"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()

# ====================================================
# ADMIN: PENGATURAN GEOTAG DAN GEOFENCING
# ====================================================
# Source: admin geotag settings
def render_admin_geotag():
    st.markdown("## 📍 Pengaturan Geotag Penjualan")
    st.caption(
        "Atur apakah laporan penjualan SPG harus dikirim dari dalam poligon wilayah."
    )
    current_mode = load_geo_tag_mode()
    options = {
        GEO_TAG_REQUIRE_POLYGON: "Wajib sesuai poligon",
        GEO_TAG_ALLOW_OUTSIDE: "Boleh jualan di luar poligon",
    }

    with st.form("form_pengaturan_geotag"):
        selected_mode = st.radio(
            "Aturan lokasi untuk mengirim laporan penjualan SPG",
            options=list(options),
            format_func=options.get,
            index=list(options).index(current_mode),
            help=(
                "Mode wajib akan menahan laporan jika GPS tidak tersedia, posisi di luar "
                "poligon, atau batas wilayah tidak dapat diverifikasi."
            ),
        )
        st.info(
            "GPS tetap wajib dan koordinatnya dicatat pada laporan. Mode ini hanya "
            "mengatur validasi poligon untuk penjualan SPG, bukan laporan kontak Supervisi."
        )
        if st.form_submit_button(
            "💾 Simpan Pengaturan Geotag",
            type="primary",
            width="stretch",
        ):
            save_geo_tag_mode(selected_mode)
            st.success("Pengaturan geotag berhasil disimpan.")
            st.rerun()

    if st.button("⬅️ Kembali ke Dashboard", key="btn_back_admin_geotag"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()

# ====================================================
# ADMIN: ANALISIS MARKET ATTRACTIVENESS
# ====================================================
# Source: pages/admin/analytics.py
def _render_market_donut(counts, chart_key: str):
    """Donut persentase dengan legenda dan tooltip, tanpa mengubah data transaksi."""
    import altair as alt
    values = pd.to_numeric(counts, errors="coerce").fillna(0)
    values = values[values > 0]
    if values.empty:
        st.info("Belum ada data untuk grafik ini.")
        return
    chart_data = values.rename("Jumlah").rename_axis("Kategori").reset_index()
    chart_data["Kategori"] = chart_data["Kategori"].astype(str)
    chart_data["Persentase"] = chart_data["Jumlah"] / chart_data["Jumlah"].sum()
    chart = (alt.Chart(chart_data)
        .mark_arc(innerRadius=70, outerRadius=125)
        .encode(
            theta=alt.Theta("Jumlah:Q", stack=True),
            color=alt.Color("Kategori:N", legend=alt.Legend(title="Kategori")),
            tooltip=[alt.Tooltip("Kategori:N"), alt.Tooltip("Jumlah:Q", format=",.0f"),
                     alt.Tooltip("Persentase:Q", format=".1%")],
        ).properties(height=310))
    st.altair_chart(chart, use_container_width=True, key=chart_key)
    st.dataframe(chart_data.assign(Persentase=chart_data["Persentase"].map(lambda v: f"{v:.1%}")),
                 hide_index=True, use_container_width=True)


def render_admin_analytics():
    st.markdown("## 📊 Market Attractiveness")
    st.caption("Analisis daya tarik pasar melalui demografi konsumen, performa tim, dan sebaran wilayah.")

    df_all_users = load_database()
    if not df_all_users.empty:
        df_all_users["Jumlah_Bungkus"] = pd.to_numeric(df_all_users["Jumlah_Bungkus"], errors="coerce").fillna(0)

        c1, c2 = st.columns(2)
        with c1:
            st.markdown("#### 👥 Demografi Konsumen (Gender)")
            gender_count = df_all_users["Gender"].value_counts()
            _render_market_donut(gender_count, "market_donut_gender")
        with c2:
            st.markdown("#### 📊 Sebaran Range Umur Konsumen")
            if "Range_Umur" in df_all_users.columns:
                age_count = df_all_users["Range_Umur"].value_counts()
                _render_market_donut(age_count, "market_donut_age")
            else:
                st.info("Data Range Umur belum tersedia.")

        st.markdown("---")
        st.markdown("#### 🏙️ Sebaran per Wilayah (Kota/Kab)")
        kota_count = df_all_users["Kota_Kab"].value_counts()
        _render_market_donut(kota_count, "market_donut_kota")

        st.markdown("---")
        st.markdown("#### 🗺️ Sebaran Kunjungan & Omset per Kecamatan")

        list_kota_analitik = ["Semua Wilayah"] + sorted(df_all_users["Kota_Kab"].dropna().unique().tolist())
        pilih_kota_kec = st.selectbox("Filter Kota/Kabupaten untuk Sebaran Kecamatan", list_kota_analitik)

        df_kec_analitik = df_all_users.copy()
        if pilih_kota_kec != "Semua Wilayah":
            df_kec_analitik = df_kec_analitik[df_kec_analitik["Kota_Kab"] == pilih_kota_kec]

        if not df_kec_analitik.empty:
            df_sebaran_kec = (
                df_kec_analitik.groupby(["Kota_Kab", "Kecamatan"])
                .agg(
                    Titik_Warkop=("Warkop_LKK", lambda x: x.nunique()),
                    Total_Konsumen=("Nama_Konsumen", "count"),
                    Total_Omset_Bungkus=("Jumlah_Bungkus", "sum"),
                )
                .reset_index()
                .sort_values(by="Total_Omset_Bungkus", ascending=False)
            )
            chart_kec = df_sebaran_kec.set_index("Kecamatan")["Total_Omset_Bungkus"]
            st.bar_chart(chart_kec)
            render_toggleable_dataframe(
                format_sales_table(df_sebaran_kec),
                state_key="view_tbl_analytics_sebaran_kec",
                title="Tabel Sebaran Wilayah & Kecamatan",
                width="stretch",
            )
        else:
            st.info("Tidak ada data pada wilayah yang dipilih.")
    else:
        st.info("Belum ada data untuk ditampilkan dalam grafik analitik.")

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()


# ====================================================
# ADMIN: MASTER BRAND DAN TARGET PENJUALAN
# ====================================================
# Source: pages/admin/brands_targets.py
def render_admin_brands_targets():
    st.markdown("## 🚬 Master Data: Merek Rokok & Target")
    st.caption("Tambah atau hapus brand, dan ubah target per SPG maupun per Team.")

    current_brands = load_master_brands()
    target_rules_data = load_target_rules()

    with st.form("form_tambah_brand"):
        st.markdown("#### Tambah Merek Rokok & Target Baru")
        new_brand_name = st.text_input("Nama Merek Rokok Baru", placeholder="Contoh: Djarum Super Extra")
        t_spg = st.number_input("Target per SPG (Bungkus)", min_value=1, value=30, step=1)
        t_team = st.number_input("Target per Team (Bungkus)", min_value=1, value=60, step=1)
        new_group = st.selectbox(
            "Grup target gabungan",
            options=list(TARGET_GROUP_OPTIONS),
            format_func=lambda group: TARGET_GROUP_OPTIONS[group],
        )
        btn_add_brand = st.form_submit_button("➕ Tambah Merek Rokok")

        if btn_add_brand:
            b_clean = new_brand_name.strip()
            if b_clean:
                if b_clean not in current_brands:
                    current_brands.append(b_clean)
                    save_master_brands(current_brands)
                    target_rules_data[b_clean] = {
                        "target_spg": int(t_spg),
                        "target_team": int(t_team),
                    }
                    if new_group:
                        target_rules_data[b_clean]["group"] = new_group
                    save_target_rules(target_rules_data)
                    refresh_target_rules()
                    st.success(f"✅ Merek rokok '{b_clean}' berhasil ditambahkan!")
                    st.rerun()
                else:
                    st.warning("Merek rokok tersebut sudah ada dalam daftar.")
            else:
                st.warning("Mohon masukkan nama merek rokok.")

    st.markdown("---")
    st.markdown("#### 📋 Daftar Merek Rokok & Pengaturan Target")

    for idx, b in enumerate(current_brands):
        rule = target_rules_data.get(b, {"target_spg": 25, "target_team": 50})
        with st.expander(f"🚬 {b} (SPG: {rule.get('target_spg', 25)} bks | Team: {rule.get('target_team', 50)} bks)"):
            with st.form(f"form_edit_target_{idx}"):
                edit_tspg = st.number_input("Target per SPG (Bungkus)", min_value=1, value=int(rule.get("target_spg", 25)), key=f"tspg_{idx}")
                edit_tteam = st.number_input("Target per Team (Bungkus)", min_value=1, value=int(rule.get("target_team", 50)), key=f"tteam_{idx}")
                rule_group = rule.get("group")
                if rule_group == "Black_Siro_Kuro":
                    rule_group = "Black_Matcha"
                group_index = list(TARGET_GROUP_OPTIONS).index(
                    rule_group if rule_group in TARGET_GROUP_OPTIONS else ""
                )
                edit_group = st.selectbox(
                    "Grup target gabungan",
                    options=list(TARGET_GROUP_OPTIONS),
                    index=group_index,
                    format_func=lambda group: TARGET_GROUP_OPTIONS[group],
                    key=f"grp_{idx}",
                )

                col_ed1, col_ed2 = st.columns(2)
                with col_ed1:
                    btn_save_edit = st.form_submit_button("💾 Simpan Perubahan Target")
                with col_ed2:
                    btn_del_brand = st.form_submit_button("🗑️ Hapus Brand Ini")

                if btn_save_edit:
                    target_rules_data[b] = {
                        "target_spg": int(edit_tspg),
                        "target_team": int(edit_tteam),
                    }
                    if edit_group:
                        target_rules_data[b]["group"] = edit_group
                    save_target_rules(target_rules_data)
                    refresh_target_rules()
                    st.success(f"✅ Target brand '{b}' berhasil diperbarui!")
                    st.rerun()

                if btn_del_brand:
                    current_brands.remove(b)
                    save_master_brands(current_brands)
                    if b in target_rules_data:
                        del target_rules_data[b]
                        save_target_rules(target_rules_data)
                    refresh_target_rules()
                    st.success(f"🗑️ Brand '{b}' berhasil dihapus!")
                    st.rerun()

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()

# ====================================================
# ADMIN: DASHBOARD DAN KOMPONEN MONITORING
# ====================================================
# Source: pages/admin/dashboard.py
def _open_admin_view(view: str) -> None:
    st.session_state["admin_view"] = view
    st.rerun()


def _set_admin_date_range_preset(preset: str, key_prefix: str) -> None:
    today = (datetime.utcnow() + timedelta(hours=7)).date()
    if preset == "7 Hari":
        start = today - timedelta(days=6)
    elif preset == "Bulan Ini":
        start = today.replace(day=1)
    else:
        start = today
    st.session_state[f"{key_prefix}_start"] = start
    st.session_state[f"{key_prefix}_end"] = today
    st.session_state[f"{key_prefix}_applied_start"] = start
    st.session_state[f"{key_prefix}_applied_end"] = today

    brand_options = st.session_state.get(f"{key_prefix}_brand_options")
    if brand_options is not None:
        selected_brand = st.session_state.get(
            f"{key_prefix}_brand",
            ALL_BRAND_OPTION,
        )
        st.session_state[f"{key_prefix}_applied_brands"] = (
            list(brand_options)
            if selected_brand == ALL_BRAND_OPTION or not selected_brand
            else [selected_brand]
        )
    st.session_state[f"{key_prefix}_invalid_range"] = False


def _select_all_filter_options(state_key, options):
    st.session_state[state_key] = list(options)


ALL_BRAND_OPTION = "All Brand"


def _render_admin_date_range_filter(
    key_prefix: str,
    default_start: date | None = None,
    default_end: date | None = None,
    brand_options: list[str] | None = None,
) -> tuple[date, date, list[str]]:
    today = (datetime.utcnow() + timedelta(hours=7)).date()
    start_key = f"{key_prefix}_start"
    end_key = f"{key_prefix}_end"
    applied_start_key = f"{key_prefix}_applied_start"
    applied_end_key = f"{key_prefix}_applied_end"
    brand_key = f"{key_prefix}_brand"
    applied_brand_key = f"{key_prefix}_applied_brands"
    brand_options_key = f"{key_prefix}_brand_options"

    show_brand_filter = brand_options is not None
    clean_brand_options = list(dict.fromkeys(brand_options or []))
    brand_choices = [ALL_BRAND_OPTION] + clean_brand_options

    if show_brand_filter:
        previous_brand_options = st.session_state.get(brand_options_key)
        current_choice = st.session_state.get(brand_key)
        if previous_brand_options is not None and current_choice not in (
            None,
            ALL_BRAND_OPTION,
        ):
            if current_choice not in clean_brand_options:
                st.session_state[brand_key] = ALL_BRAND_OPTION
        st.session_state[brand_options_key] = clean_brand_options

    st.session_state.setdefault(start_key, default_start or today)
    st.session_state.setdefault(end_key, default_end or today)
    st.session_state.setdefault(applied_start_key, st.session_state[start_key])
    st.session_state.setdefault(applied_end_key, st.session_state[end_key])

    if show_brand_filter:
        st.session_state.setdefault(brand_key, ALL_BRAND_OPTION)
        st.session_state.setdefault(applied_brand_key, list(clean_brand_options))

    date_columns = st.columns(2)
    with date_columns[0]:
        st.date_input("Dari", key=start_key)
    with date_columns[1]:
        st.date_input("Sampai", key=end_key)

    if show_brand_filter:
        brand_columns = st.columns([5, 1])
        with brand_columns[0]:
            st.selectbox(
                "Filter Brand / Merek Rokok",
                options=brand_choices,
                key=brand_key,
            )
        st.caption(
            "Pilih satu brand atau pilih 'All Brand' untuk menampilkan semua brand."
        )

    preset_columns = st.columns(3)
    for column, preset in zip(
        preset_columns, ("Hari Ini", "7 Hari", "Bulan Ini")
    ):
        with column:
            st.button(
                preset,
                key=f"{key_prefix}_preset_{preset}",
                on_click=_set_admin_date_range_preset,
                args=(preset, key_prefix),
                type="secondary",
                width="stretch",
            )

    if st.button(
        "⌕  Tampilkan",
        key=f"{key_prefix}_apply",
        type="primary",
        width="stretch",
    ):
        start = st.session_state[start_key]
        end = st.session_state[end_key]
        if start > end:
            st.session_state[f"{key_prefix}_invalid_range"] = True
        else:
            st.session_state[applied_start_key] = start
            st.session_state[applied_end_key] = end
            if show_brand_filter:
                chosen = st.session_state.get(brand_key, ALL_BRAND_OPTION)
                if chosen == ALL_BRAND_OPTION or not chosen:
                    st.session_state[applied_brand_key] = list(clean_brand_options)
                else:
                    st.session_state[applied_brand_key] = [chosen]
            st.session_state[f"{key_prefix}_invalid_range"] = False

    if st.session_state.get(f"{key_prefix}_invalid_range"):
        st.warning("Tanggal mulai harus sebelum atau sama dengan tanggal akhir.")

    return (
        st.session_state[applied_start_key],
        st.session_state[applied_end_key],
        st.session_state.get(applied_brand_key, []) if show_brand_filter else [],
    )

def _get_brand_filter_options(sales: pd.DataFrame) -> list[str]:
    brands = list(load_master_brands())
    if "Brand_Rokok" in sales.columns:
        brands.extend(sales["Brand_Rokok"].dropna().astype(str).tolist())
    unique_brands = {}
    for brand in brands:
        label = str(brand or "").strip()
        if label and label.casefold() not in {"-", "nan", "none"}:
            unique_brands.setdefault(label.casefold(), label)
    return sorted(unique_brands.values(), key=str.casefold)


def _render_sales_grouped_bar_chart(
    sales: pd.DataFrame,
    category_column: str,
    category_label: str,
    category_order: list[str] | None = None,
    date_category: bool = False,
) -> None:
    import altair as alt

    chart_sales = sales[
        [category_column, "Brand_Rokok", "Jumlah_Bungkus"]
    ].copy()
    if date_category:
        chart_sales["_Chart_Category"] = chart_sales[category_column].map(
            lambda value: value.strftime("%d-%m-%Y")
        )
        category_order = (
            chart_sales[[category_column]]
            .drop_duplicates()
            .sort_values(category_column)[category_column]
            .map(lambda value: value.strftime("%d-%m-%Y"))
            .tolist()
        )
    else:
        chart_sales["_Chart_Category"] = (
            chart_sales[category_column].fillna("").astype(str).str.strip()
        )

    chart_sales["Brand_Rokok"] = (
        chart_sales["Brand_Rokok"].fillna("").astype(str).str.strip()
    )
    missing_brand = chart_sales["Brand_Rokok"].str.casefold().isin(
        {"", "-", "nan", "none"}
    )
    chart_sales.loc[missing_brand, "Brand_Rokok"] = "(Tidak Diisi)"
    chart_sales["Jumlah_Bungkus"] = pd.to_numeric(
        chart_sales["Jumlah_Bungkus"], errors="coerce"
    ).fillna(0)
    chart = (
        chart_sales.groupby(
            ["_Chart_Category", "Brand_Rokok"],
            as_index=False,
            dropna=False,
        )["Jumlah_Bungkus"]
        .sum()
    )
    if category_order is None:
        category_order = sorted(chart["_Chart_Category"].unique())
    brand_order = sorted(chart["Brand_Rokok"].unique(), key=str.casefold)
    sales_chart = (
        alt.Chart(chart)
        .mark_bar()
        .encode(
            x=alt.X(
                "_Chart_Category:N",
                title=category_label,
                sort=category_order,
                axis=alt.Axis(labelAngle=-45),
            ),
            xOffset=alt.XOffset("Brand_Rokok:N", sort=brand_order),
            y=alt.Y("Jumlah_Bungkus:Q", title="Jumlah Bungkus"),
            color=alt.Color("Brand_Rokok:N", title="Merek", sort=brand_order),
            tooltip=[
                alt.Tooltip("_Chart_Category:N", title=category_label),
                alt.Tooltip("Brand_Rokok:N", title="Merek"),
                alt.Tooltip(
                    "Jumlah_Bungkus:Q",
                    title="Jumlah Bungkus",
                    format=",",
                ),
            ],
        )
    )
    st.altair_chart(sales_chart, width="stretch")


def _get_spg_filter_options(
    sales: pd.DataFrame,
    scheduled_days: pd.DataFrame,
) -> list[str]:
    names = []
    for frame in (sales, scheduled_days):
        if "Nama_SPG" in frame.columns:
            names.extend(frame["Nama_SPG"].dropna().astype(str).tolist())
    unique_names = {}
    for name in names:
        label = name.strip()
        if label and label.casefold() not in {"-", "nan", "none"}:
            unique_names.setdefault(label.casefold(), label)
    return sorted(unique_names.values(), key=str.casefold)


def _render_spg_name_filter(
    sales: pd.DataFrame,
    scheduled_days: pd.DataFrame,
) -> set[str] | None:
    options = _get_spg_filter_options(sales, scheduled_days)
    all_spgs_label = "Semua SPG"
    state_key = "admin_spg_leaderboard_selected_spg"
    filter_options = [all_spgs_label, *options]
    if st.session_state.get(state_key) not in filter_options:
        st.session_state[state_key] = all_spgs_label

    selected_name = st.selectbox(
        "Filter SPG",
        options=filter_options,
        key=state_key,
    )
    if selected_name == all_spgs_label:
        return None
    return {" ".join(selected_name.casefold().split())}


def render_admin_dashboard():
    st.markdown("## Dashboard")
    st.caption("Ringkasan penjualan dan aktivitas lapangan. Gunakan navigasi di sidebar untuk pengelolaan data.")

    with st.container(border=True):
        st.markdown("### Filter Tanggal Dashboard")
        st.caption(
            "Rentang tanggal ini mengatur ringkasan, tabel penjualan, dan grafik "
            "di Dashboard Utama."
        )
        today = (datetime.utcnow() + timedelta(hours=7)).date()
        st.session_state.setdefault("admin_sales_start", today)
        st.session_state.setdefault("admin_sales_end", today)
        sales = load_admin_dashboard_sales()
        dashboard_start_date, dashboard_end_date, dashboard_brands = (
            _render_admin_date_range_filter(
                "admin_sales",
                brand_options=_get_brand_filter_options(sales),
            )
        )
        dashboard_brand_keys = {
            normalize_brand_key(brand) for brand in dashboard_brands
        }

        st.markdown("### Grafik Penjualan")
        if sales.empty or "Waktu" not in sales.columns:
            st.info("Belum ada data penjualan pada rentang tanggal ini.")
        else:
            sales = sales[
                sales["Tanggal_Date"].between(
                    dashboard_start_date, dashboard_end_date
                )
            ].copy()
            if dashboard_brand_keys and "_Brand_Rokok_Key" in sales.columns:
                sales = sales[
                    sales["_Brand_Rokok_Key"]
                    .isin(dashboard_brand_keys)
                ]
            if sales.empty:
                st.info(
                    "Belum ada data penjualan untuk rentang tanggal dan brand "
                    "yang dipilih."
                )
            else:
                _render_sales_grouped_bar_chart(
                    sales,
                    category_column="Tanggal_Date",
                    category_label="Tanggal",
                    date_category=True,
                )

    if not st.toggle(
        "Tampilkan ringkasan dan rincian penjualan",
        value=False,
        key="admin_dashboard_show_sales_details",
    ):
        return

    st.markdown("---")
    st.markdown("#### 🌐 Ringkasan Cepat Data Masuk (All User)")

    df_all_users = load_admin_dashboard_sales()
    df_all_supervisi = load_supervisi_database()

    if not df_all_users.empty:
        df_all_users = df_all_users[
            df_all_users["Tanggal_Date"].between(
                dashboard_start_date, dashboard_end_date
            )
        ].copy()
        if dashboard_brand_keys and "_Brand_Rokok_Key" in df_all_users.columns:
            df_all_users = df_all_users[
                df_all_users["_Brand_Rokok_Key"]
                .isin(dashboard_brand_keys)
            ].copy()
        if df_all_users.empty:
            st.info(
                "Tidak ada data penjualan pada rentang tanggal dan brand yang dipilih."
            )
            return
        df_all_users = df_all_users.drop(columns=["_Brand_Rokok_Key"], errors="ignore")

        total_packs_range = int(df_all_users["Jumlah_Bungkus"].sum())
        total_consumers_range = len(df_all_users)
        target_groups = (
            df_all_users.groupby(
                ["Tanggal", "Promotor", "Kota_Kab", "Brand_Rokok"],
                dropna=False,
            )
            .size()
            .reset_index(name="Jumlah_Entry")
        )
        target_groups["Brand_Rokok_Clean"] = target_groups[
            "Brand_Rokok"
        ].apply(clean_brand_target_name)
        target_groups = target_groups.drop_duplicates(
            ["Tanggal", "Promotor", "Kota_Kab", "Brand_Rokok_Clean"]
        )
        target_total_range = int(
            target_groups["Brand_Rokok_Clean"]
            .apply(lambda brand: get_target_for_brand(brand, "target_team", 50))
            .sum()
        )
        achievement_range = (
            int(total_packs_range / target_total_range * 100)
            if target_total_range > 0
            else 0
        )

        range_label = (
            f"{dashboard_start_date.strftime('%d-%m-%Y')} – "
            f"{dashboard_end_date.strftime('%d-%m-%Y')}"
        )
        kpi_col1, kpi_col2, kpi_col3, kpi_col4 = st.columns(4)
        with kpi_col1:
            render_dashboard_card(
                f"""
                <div>
                    <div class="card-value">{total_packs_range:,} bks</div>
                    <div class="card-subtext">{range_label}</div>
                </div>""",
                "Omset Periode Dipilih",
            )
        with kpi_col2:
            render_dashboard_card(
                f"""
                <div>
                    <div class="card-value">{target_total_range:,} bks</div>
                    <div class="card-subtext">{range_label}</div>
                </div>""",
                "Target Team Periode Dipilih",
            )
        with kpi_col3:
            render_dashboard_card(
                f"""
                <div>
                    <div class="card-value-green">{achievement_range}%</div>
                </div>""",
                "Pencapaian Target Periode Dipilih",
            )
        with kpi_col4:
            render_dashboard_card(
                f"""
                <div>
                    <div class="card-value">{total_consumers_range:,}</div>
                    <div class="card-subtext">{range_label}</div>
                </div>""",
                "Konsumen Beli Periode Dipilih",
            )

        all_teams_admin = sorted(df_all_users["Promotor"].dropna().unique().tolist())
        all_spgs_admin = sorted(df_all_users["Nama_SPG"].dropna().unique().tolist())

        st.markdown("---")
        st.markdown("### 🏆 Leaderboard Team SPG (Berdasarkan Target Team)")

        filter_lb_team = st.multiselect(
            "Filter Team SPG (Leaderboard)",
            options=all_teams_admin,
            default=all_teams_admin,
            key="admin_lb_team",
        )

        df_lb_filtered = df_all_users.copy()
        if filter_lb_team:
            df_lb_filtered = df_lb_filtered[df_lb_filtered["Promotor"].isin(filter_lb_team)]
        df_lb_filtered = df_lb_filtered[
            ~df_lb_filtered["Promotor"].map(_is_excluded_evaluation_team)
        ]

        if not df_lb_filtered.empty:
            df_team_leaderboard = (
                df_lb_filtered.groupby(["Tanggal", "Periode_Minggu", "Promotor", "Kota_Kab", "Brand_Rokok"])
                .agg(Total_Omset_Team=("Jumlah_Bungkus", "sum"), Total_Konsumen_Beli=("Nama_Konsumen", "count"))
                .reset_index()
            )
            df_team_leaderboard["Brand_Rokok_Clean"] = df_team_leaderboard["Brand_Rokok"].apply(clean_brand_target_name)
            df_team_leaderboard = (
                df_team_leaderboard.groupby(["Tanggal", "Periode_Minggu", "Promotor", "Kota_Kab", "Brand_Rokok_Clean"])
                .agg(Total_Omset_Team=("Total_Omset_Team", "sum"), Total_Konsumen_Beli=("Total_Konsumen_Beli", "sum"))
                .reset_index()
                .rename(columns={"Brand_Rokok_Clean": "Brand_Rokok"})
            )
            df_team_leaderboard["Target_Team"] = df_team_leaderboard["Brand_Rokok"].apply(
                lambda brand: get_target_for_brand(brand, "target_team", 50)
            )
            df_team_leaderboard["Status_Target_Team"] = df_team_leaderboard.apply(
                lambda r: "Achieved" if r["Total_Omset_Team"] >= r["Target_Team"] else "Not Achieved",
                axis=1
            )

            cols_lb_order = ["Tanggal", "Periode_Minggu", "Promotor", "Kota_Kab", "Brand_Rokok", "Total_Omset_Team", "Total_Konsumen_Beli", "Target_Team", "Status_Target_Team"]
            df_team_leaderboard = df_team_leaderboard[[c for c in cols_lb_order if c in df_team_leaderboard.columns]]

            render_toggleable_dataframe(
                format_sales_table(
                    df_team_leaderboard.style.map(style_status_target, subset=["Status_Target_Team"])
                ),
                state_key="view_tbl_dash_team_leaderboard",
                title="Tabel Leaderboard Team SPG",
                width="stretch",
            )
        else:
            st.info("Tidak ada data untuk filter Leaderboard yang dipilih.")

        st.markdown("---")
        st.markdown("### 🚬 Jumlah Rokok Laku Per SPG dan Per Merk")

        col_rk_team, col_rk_spg = st.columns(2)
        with col_rk_team:
            filter_rk_team = st.multiselect("Filter Team (Rokok Laku)", options=all_teams_admin, default=all_teams_admin, key="admin_rk_team")
        with col_rk_spg:
            filter_rk_spg = st.multiselect("Filter Nama SPG (Rokok Laku)", options=all_spgs_admin, default=all_spgs_admin, key="admin_rk_spg")

        df_rk_filtered = df_all_users.copy()
        if filter_rk_team:
            df_rk_filtered = df_rk_filtered[df_rk_filtered["Promotor"].isin(filter_rk_team)]
        if filter_rk_spg:
            df_rk_filtered = df_rk_filtered[df_rk_filtered["Nama_SPG"].isin(filter_rk_spg)]

        if not df_rk_filtered.empty:
            df_rokok_summary = (
                df_rk_filtered.groupby(["Tanggal", "Periode_Minggu", "Promotor", "Nama_SPG", "Brand_Rokok"])
                .agg(Jumlah_Bungkus=("Jumlah_Bungkus", "sum"))
                .reset_index()
                .pivot_table(index=["Tanggal", "Periode_Minggu", "Promotor", "Nama_SPG"], columns="Brand_Rokok", values="Jumlah_Bungkus", fill_value=0)
                .reset_index()
            )
            numeric_sales_columns = [
                column
                for column in df_rokok_summary.columns
                if pd.api.types.is_numeric_dtype(df_rokok_summary[column])
            ]
            render_toggleable_dataframe(
                format_sales_table(df_rokok_summary, columns=numeric_sales_columns),
                state_key="view_tbl_dash_rokok_laku",
                title="Tabel Jumlah Rokok Laku Per SPG & Per Merk",
                width="stretch",
            )
        else:
            st.info("Tidak ada data untuk filter Rokok Laku yang dipilih.")

# ====================================================
# ADMIN: MASTER WARKOP DAN STATUS KUNJUNGAN
# ====================================================
# Source: pages/admin/locations.py
def render_admin_locations():
    st.markdown("## 📍 Entry & Pengaturan Warkop Wajib / Tidak Wajib Kunjung")
    st.caption("Selaras dengan **Jadwal SPG**: pilih tanggal & jadwal aktif (Team — Kota / Sektor Kecamatan) untuk melihat daftar warkop yang bisa dikunjungi lalu tentukan mana yang **Wajib Kunjung** dan **Opsional**.")

    df_lokasi_excel = load_master_lokasi_excel()
    status_map_current = load_warkop_visit_status_map()
    df_warkop_view = build_warkop_status_dataframe(df_lokasi_excel, status_map_current)

    c_stat1, c_stat2, c_stat3 = st.columns(3)
    jml_wajib = int((df_warkop_view["Status Kunjungan"] == VISIT_STATUS_WAJIB).sum()) if not df_warkop_view.empty else 0
    jml_tidak_wajib = int((df_warkop_view["Status Kunjungan"] == VISIT_STATUS_TIDAK_WAJIB).sum()) if not df_warkop_view.empty else 0
    with c_stat1:
        st.metric("Total Titik Warkop / LKK", len(df_warkop_view))
    with c_stat2:
        st.metric("🔒 Wajib Kunjung", jml_wajib)
    with c_stat3:
        st.metric("🔓 Opsional", jml_tidak_wajib)

    (
        tab_wrk_jadwal,
        tab_wrk_add,
        tab_wrk_manage,
        tab_wrk_audit,
        tab_wrk_excel,
    ) = st.tabs(
        [
            "🗓️ Pengaturan per Jadwal SPG",
            "➕ Tambah Warkop Baru",
            "✏️ Kelola Warkop Aktif",
            "🗺️ Kontrol Geotag vs Poligon",
            "📥 Download / Upload Excel",
        ]
    )

    with tab_wrk_jadwal:
        st.markdown("#### Pilih Tanggal & Jadwal SPG Aktif")
        st.caption("Menampilkan jadwal SPG pada tanggal terpilih beserta daftar warkop pada wilayah/sektor kecamatan jadwal tersebut.")

        default_sched_date = (datetime.utcnow() + timedelta(hours=7)).date()
        selected_sched_date = st.date_input(
            "Tanggal Jadwal SPG",
            value=default_sched_date,
            key="wrk_sched_date",
        )

        sched_slots_today = get_scheduled_slots_for_date(selected_sched_date)
        all_sched_slots = get_scheduled_slots_for_date(None)

        if not sched_slots_today:
            st.warning(
                f"Tidak ada jadwal SPG aktif pada tanggal **{selected_sched_date.strftime('%d %b %Y')}**. "
                "Anda dapat memilih jadwal dari tanggal lain di bawah atau menambahkan jadwal pada menu **Entry & Jadwal SPG**."
            )
            active_slot_pool = all_sched_slots
        else:
            active_slot_pool = sched_slots_today

        if active_slot_pool:
            slot_labels = [
                f"{s['tanggal_str']} — {s['team']} | Wilayah / Sektor: {s['kota']} — {s['kecamatan']}"
                for s in active_slot_pool
            ]
            selected_slot_idx = st.selectbox(
                "Jadwal SPG Aktif",
                options=range(len(slot_labels)),
                format_func=lambda i: slot_labels[i],
                key="wrk_sched_slot_select",
            )
            chosen_slot = active_slot_pool[selected_slot_idx]
            slot_kota = chosen_slot["kota"]
            slot_kec = chosen_slot["kecamatan"]
            slot_team = chosen_slot["team"]
            slot_tgl_str = chosen_slot["tanggal_str"]

            st.info(
                f"📅 **Jadwal Terpilih:** **{slot_tgl_str}** • Team: **{slot_team}** • "
                f"Wilayah / Sektor: **{slot_kota} — {slot_kec}**"
            )

            sub_wrk_df = df_warkop_view[
                (df_warkop_view["Kota"].astype(str).str.strip().str.casefold() == slot_kota.strip().casefold())
                & (df_warkop_view["Kecamatan"].astype(str).str.strip().str.casefold() == slot_kec.strip().casefold())
            ].copy()

            all_wrk_names = sub_wrk_df["Nama Warkop / LKK"].tolist() if not sub_wrk_df.empty else []
            default_wajib_names = [
                r["Nama Warkop / LKK"]
                for _, r in sub_wrk_df.iterrows()
                if r["Status Kunjungan"] == VISIT_STATUS_WAJIB
            ] if not sub_wrk_df.empty else []

            if not all_wrk_names:
                st.warning(
                    f"Belum ada daftar warkop terdaftar untuk wilayah/sektor **{slot_kota} — {slot_kec}**. "
                    "Tambahkan warkop baru pada tab **Tambah Warkop Baru**."
                )
            else:
                with st.form("form_batch_status_warkop"):
                    st.markdown(f"#### List Warkop yang Bisa Dikunjungi ({slot_kota} — {slot_kec})")
                    st.caption(
                        f"Tersedia **{len(all_wrk_names)}** warkop pada sektor **{slot_kec}**. "
                        "Centang satu per satu warkop yang **Wajib Kunjung**; yang tidak dicentang otomatis menjadi **Opsional**."
                    )
                    checked_wajib = []
                    for idx, w in enumerate(all_wrk_names):
                        is_checked = st.checkbox(
                            w,
                            value=(w in default_wajib_names),
                            key=f"chk_wajib_{slot_kota}_{slot_kec}_{slot_tgl_str}_{idx}_{w}",
                        )
                        if is_checked:
                            checked_wajib.append(w)
                    opsional_preview = [w for w in all_wrk_names if w not in checked_wajib]
                    st.caption(
                        f"Ringkasan: **{len(checked_wajib)} Wajib Kunjung** • "
                        f"**{len(opsional_preview)} Opsional** "
                        f"({', '.join(opsional_preview) if opsional_preview else '-'})"
                    )
                    btn_save_batch = st.form_submit_button(
                        "💾 Simpan Status Wajib / Opsional Jadwal Ini",
                        type="primary",
                    )

                    if btn_save_batch:
                        wajib_set = {str(x).strip().casefold() for x in checked_wajib}
                        for _, r in sub_wrk_df.iterrows():
                            k_str = _warkop_status_key(r["Kota"], r["Kecamatan"], r["Nama Warkop / LKK"])
                            if str(r["Nama Warkop / LKK"]).strip().casefold() in wajib_set:
                                status_map_current[k_str] = VISIT_STATUS_WAJIB
                            else:
                                status_map_current[k_str] = VISIT_STATUS_TIDAK_WAJIB
                        if save_warkop_visit_status_map(status_map_current):
                            st.success(
                                f"✅ Status warkop untuk **{slot_team}** ({slot_kota} — {slot_kec}, {slot_tgl_str}) "
                                f"disimpan: **{len(checked_wajib)} Wajib Kunjung** & **{len(opsional_preview)} Opsional**."
                            )
                            st.rerun()
        else:
            st.info("Belum ada data jadwal pada `Jadwal SPG YC.xlsx`.")

    with tab_wrk_add:
        st.markdown("#### Tambah titik warkop / LKK baru")
        st.caption("Tentukan Kota, Kecamatan, Nama Warkop/LKK, Alamat, dan status Wajib Kunjung atau Opsional.")
        with st.form("form_tambah_lokasi_excel"):
            col_kota_input = st.selectbox("Kota / Kabupaten", options=["Surabaya", "Gresik"], key="add_l_kota")
            kec_geo_opts = get_geo_districts(col_kota_input)
            kec_existing_opts = sorted(
                df_warkop_view[df_warkop_view["Kota"].str.casefold() == col_kota_input.casefold()]["Kecamatan"]
                .dropna()
                .unique()
                .tolist()
            )
            kec_combined_opts = sorted(set(kec_geo_opts + kec_existing_opts))
            col_kec_select = st.selectbox(
                "Pilih Kecamatan (atau ketik manual di bawah)",
                options=[""] + kec_combined_opts,
                key="add_l_kec_select",
            )
            col_kec_input = st.text_input(
                "Kecamatan",
                value=col_kec_select,
                placeholder="Contoh: Tegalsari atau Sawahan",
                key="add_l_kec_input",
            )
            col_warkop_input = st.text_input("Nama Warkop / LKK", placeholder="Contoh: Warkop Barokah", key="add_l_warkop")
            col_alamat_input = st.text_input("Alamat Warkop", placeholder="Contoh: Jl. Ngagel Tirto No. 10", key="add_l_alamat")
            col_status_input = st.selectbox(
                "Status Kunjungan",
                options=VISIT_STATUS_OPTIONS,
                index=1,
                key="add_l_status",
                help="Pilih Wajib Kunjung untuk titik prioritas wajib, atau Opsional untuk titik non-wajib.",
            )
            btn_add_excel = st.form_submit_button("💾 Simpan Warkop Baru", type="primary")

            if btn_add_excel:
                kec_clean = col_kec_input.strip()
                wrk_clean = col_warkop_input.strip()
                if kec_clean and wrk_clean:
                    kota_col_name = next((c for c in df_lokasi_excel.columns if "kota" in c.lower()), "Kota")
                    kec_col_name = next((c for c in df_lokasi_excel.columns if "kec" in c.lower() or "wilayah" in c.lower()), "Kecamatan")
                    warkop_col_name = next((c for c in df_lokasi_excel.columns if "warkop" in c.lower() or "lkk" in c.lower() or "nama" in c.lower()), "Nama Warkop / LKK")
                    alamat_col_name = next((c for c in df_lokasi_excel.columns if "alamat" in c.lower() or "address" in c.lower()), "Alamat Warkop / LKK")

                    new_row = {
                        kota_col_name: col_kota_input,
                        kec_col_name: kec_clean,
                        warkop_col_name: wrk_clean,
                        alamat_col_name: col_alamat_input.strip() if col_alamat_input.strip() else "-",
                    }
                    df_lokasi_excel = pd.concat([df_lokasi_excel, pd.DataFrame([new_row])], ignore_index=True)
                    status_map_current[_warkop_status_key(col_kota_input, kec_clean, wrk_clean)] = col_status_input
                    if save_master_lokasi_excel(df_lokasi_excel) and save_warkop_visit_status_map(status_map_current):
                        st.success(f"✅ Warkop '{wrk_clean}' ({col_status_input}) berhasil disimpan!")
                        st.rerun()
                else:
                    st.warning("Mohon isi nama Kecamatan dan Nama Warkop/LKK.")

    with tab_wrk_manage:
        st.markdown("#### Kelola & edit data warkop aktif")
        st.caption("Filter berdasarkan Kota, Kecamatan, atau Status Kunjungan untuk mengubah atau menghapus titik warkop.")
        if df_warkop_view.empty:
            st.info("Belum ada data warkop aktif.")
        else:
            col_f_k, col_f_kec, col_f_st = st.columns(3)
            with col_f_k:
                f_kota_opts = ["Semua Kota"] + sorted(df_warkop_view["Kota"].unique().tolist())
                f_kota = st.selectbox("Filter Kota", options=f_kota_opts, key="wrk_manage_kota")
            df_after_kota = df_warkop_view if f_kota == "Semua Kota" else df_warkop_view[df_warkop_view["Kota"] == f_kota]
            with col_f_kec:
                f_kec_opts = ["Semua Kecamatan"] + sorted(df_after_kota["Kecamatan"].unique().tolist())
                f_kec = st.selectbox("Filter Kecamatan", options=f_kec_opts, key="wrk_manage_kec")
            with col_f_st:
                f_st = st.selectbox("Filter Status Kunjungan", options=["Semua Status"] + VISIT_STATUS_OPTIONS, key="wrk_manage_status")

            filtered_manage_df = df_after_kota.copy()
            if f_kec != "Semua Kecamatan":
                filtered_manage_df = filtered_manage_df[filtered_manage_df["Kecamatan"] == f_kec]
            if f_st != "Semua Status":
                filtered_manage_df = filtered_manage_df[filtered_manage_df["Status Kunjungan"] == f_st]

            st.markdown(f"**{len(filtered_manage_df)} titik warkop ditampilkan**")
            edited_wrk_df = st.data_editor(
                filtered_manage_df,
                width="stretch",
                hide_index=True,
                column_config={
                    "Status Kunjungan": st.column_config.SelectboxColumn(
                        "Status Kunjungan",
                        options=VISIT_STATUS_OPTIONS,
                        required=True,
                    )
                },
                key="editor_excel_warkop_terstruktur",
            )
            if st.button("💾 Simpan Perubahan Tabel Warkop", type="primary", key="btn_save_wrk_table"):
                kota_col_name = next((c for c in df_lokasi_excel.columns if "kota" in c.lower()), "Kota")
                kec_col_name = next((c for c in df_lokasi_excel.columns if "kec" in c.lower() or "wilayah" in c.lower()), "Kecamatan")
                warkop_col_name = next((c for c in df_lokasi_excel.columns if "warkop" in c.lower() or "lkk" in c.lower() or "nama" in c.lower()), "Nama Warkop / LKK")
                alamat_col_name = next((c for c in df_lokasi_excel.columns if "alamat" in c.lower() or "address" in c.lower()), "Alamat Warkop / LKK")

                updated_lokasi = df_lokasi_excel.copy()
                for _, er in edited_wrk_df.iterrows():
                    k_v = str(er.get("Kota", "")).strip()
                    kc_v = str(er.get("Kecamatan", "")).strip()
                    w_v = str(er.get("Nama Warkop / LKK", "")).strip()
                    a_v = str(er.get("Alamat Warkop / LKK", "-")).strip() or "-"
                    st_v = str(er.get("Status Kunjungan", VISIT_STATUS_WAJIB)).strip()
                    if not w_v:
                        continue
                    status_map_current[_warkop_status_key(k_v, kc_v, w_v)] = st_v
                    m_idx = updated_lokasi[
                        updated_lokasi[kec_col_name].astype(str).str.strip().str.casefold().eq(kc_v.casefold())
                        & updated_lokasi[warkop_col_name].astype(str).str.strip().str.casefold().eq(w_v.casefold())
                    ].index
                    if len(m_idx) > 0:
                        updated_lokasi.at[m_idx[0], kota_col_name] = k_v
                        updated_lokasi.at[m_idx[0], alamat_col_name] = a_v

                if save_master_lokasi_excel(updated_lokasi) and save_warkop_visit_status_map(status_map_current):
                    st.success("✅ Perubahan data warkop dan status Wajib / Opsional berhasil disimpan!")
                    st.rerun()

    with tab_wrk_audit:
        st.markdown("#### Kontrol Koordinat Warkop/LKK terhadap Poligon Kecamatan")
        st.caption(
            "Memeriksa apakah setiap koordinat berada di dalam poligon kecamatan "
            "yang tercatat. Jika berada di luar, tabel menunjukkan poligon lain "
            "yang mencakup titik tersebut bila ditemukan."
        )
        audit_df = build_warkop_polygon_audit_dataframe(df_lokasi_excel)
        if audit_df.empty:
            st.info("Belum ada data Warkop/LKK untuk diperiksa.")
        else:
            outside_count = int(
                audit_df["Hasil Poligon"].eq("Di luar poligon sektor").sum()
            )
            invalid_count = int(
                audit_df["Hasil Poligon"].eq("Koordinat tidak valid").sum()
            )
            missing_polygon_count = int(
                audit_df["Hasil Poligon"]
                .eq("Poligon kecamatan tidak ditemukan")
                .sum()
            )
            needs_review = audit_df.loc[
                audit_df["Hasil Poligon"].ne("Sesuai poligon")
            ]
            metric_columns = st.columns(3)
            metric_columns[0].metric("Total titik", f"{len(audit_df):,}")
            metric_columns[1].metric(
                "Sesuai poligon",
                f"{len(audit_df) - len(needs_review):,}",
            )
            metric_columns[2].metric(
                "Perlu diperiksa",
                f"{len(needs_review):,}",
            )
            if outside_count or invalid_count or missing_polygon_count:
                st.caption(
                    f"Di luar sektor: {outside_count:,} • Koordinat tidak valid: "
                    f"{invalid_count:,} • Poligon tidak ditemukan: "
                    f"{missing_polygon_count:,}"
                )
            display_choice = st.radio(
                "Tampilkan data",
                options=["Perlu diperiksa", "Semua titik"],
                horizontal=True,
                key="warkop_polygon_audit_filter",
            )
            display_df = (
                audit_df
                if display_choice == "Semua titik"
                else needs_review
            )
            if display_df.empty:
                st.success("Semua koordinat Warkop/LKK sesuai dengan poligon sektornya.")
            else:
                st.dataframe(
                    display_df,
                    width="stretch",
                    hide_index=True,
                    column_config={
                        "Lihat di peta": st.column_config.LinkColumn(
                            "Lihat di peta",
                            display_text="Buka Maps 📍",
                        )
                    },
                )

    with tab_wrk_excel:
        st.markdown("#### Unduh dan unggah daftar warkop & status kunjungan melalui Excel")
        st.caption("Download seluruh data master warkop, termasuk koordinat tervalidasi, beserta kolom `Status Kunjungan`; edit di Excel lalu unggah kembali.")
        df_warkop_export = df_lokasi_excel.copy()
        df_warkop_export["Status Kunjungan"] = [
            get_warkop_visit_status(
                row["Kota"],
                row["Kecamatan"],
                row["Nama Warkop / LKK"],
                status_map_current,
            )
            for _, row in df_warkop_export.iterrows()
        ]
        wrk_export_buf = BytesIO()
        with pd.ExcelWriter(wrk_export_buf, engine="openpyxl") as writer:
            df_warkop_export.to_excel(
                writer,
                index=False,
                sheet_name="Data LKK Rapih",
            )

        st.download_button(
            "⬇️ Download Master Warkop & Status Kunjungan (.xlsx)",
            data=wrk_export_buf.getvalue(),
            file_name="Master WarkopLKK Status.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width="stretch",
            key="download_master_warkop_status_xlsx",
        )

        uploaded_wrk_file = st.file_uploader(
            "Pilih file Excel warkop untuk diunggah",
            type=["xlsx"],
            key="upload_master_warkop_xlsx",
        )
        if uploaded_wrk_file is not None:
            try:
                df_up_wrk = normalize_location_master_columns(
                    pd.read_excel(uploaded_wrk_file)
                )
                st.dataframe(df_up_wrk.head(20), width="stretch", hide_index=True)
                if st.button("Ganti Master Warkop dengan File Excel Ini", type="primary", key="btn_confirm_up_wrk"):
                    c_k = next((c for c in df_up_wrk.columns if "kota" in c.lower()), None) or "Kota"
                    c_kc = next((c for c in df_up_wrk.columns if "kec" in c.lower() or "wilayah" in c.lower()), None) or "Kecamatan"
                    c_w = next((c for c in df_up_wrk.columns if "warkop" in c.lower() or "lkk" in c.lower() or "nama" in c.lower()), None) or "Nama Warkop / LKK"
                    c_a = next((c for c in df_up_wrk.columns if "alamat" in c.lower() or "address" in c.lower()), None) or "Alamat Warkop / LKK"
                    c_s = next((c for c in df_up_wrk.columns if "status" in c.lower() or "wajib" in c.lower()), None)

                    df_to_save_wrk = df_up_wrk.drop(
                        columns=[c_s] if c_s else [],
                        errors="ignore",
                    )
                    new_status_map = {}
                    for _, r in df_up_wrk.iterrows():
                        k_val = str(r.get(c_k, "Surabaya")).strip()
                        kc_val = str(r.get(c_kc, "")).strip()
                        w_val = str(r.get(c_w, "")).strip()
                        if not w_val:
                            continue
                        raw_st = str(r.get(c_s, VISIT_STATUS_WAJIB) if c_s else VISIT_STATUS_WAJIB).strip()
                        st_val = VISIT_STATUS_TIDAK_WAJIB if ("tidak" in raw_st.casefold() or "opsional" in raw_st.casefold()) else VISIT_STATUS_WAJIB
                        new_status_map[_warkop_status_key(k_val, kc_val, w_val)] = st_val

                    if save_master_lokasi_excel(df_to_save_wrk) and save_warkop_visit_status_map(new_status_map):
                        st.success("✅ Master Warkop dan status Wajib / Opsional berhasil diperbarui dari Excel!")
                        st.rerun()
            except Exception as exc:
                st.error(f"Gagal membaca file Excel warkop: {exc}")

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard", key="btn_back_master_lokasi"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()

# ====================================================
# ADMIN: LOGIN DAN AUTENTIKASI
# ====================================================
# Source: pages/admin/login.py
def render_admin_login():
    st.markdown(
        """
        <div class="login-header">
            <div style="font-size: 2.2rem; margin-bottom: 4px;">🔐</div>
            <span class="login-kicker">YC Agency · CONTROL CENTER</span>
            <h1>PORTAL ADMIN &amp; SUPERVISOR</h1>
            <p>Kelola data master dan pantau operasional lapangan dari satu tempat.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    with st.container(border=True):
        with st.form("form_admin_portal_login"):
            admin_pass_main = st.text_input("Kata Sandi Admin", type="password", placeholder="Masukkan kata sandi admin")
            btn_admin_portal = st.form_submit_button("🔓 Masuk Halaman Admin", type="primary", width="stretch")
            if btn_admin_portal:
                if verify_admin_password(admin_pass_main):
                    st.session_state["admin_logged_in"] = True
                    st.session_state["admin_view"] = "Dashboard"
                    st.rerun()
                else:
                    st.error("❌ Kata sandi admin salah!")
    st.stop()

# ====================================================
# ADMIN: PETA RUTE, POLIGON, DAN TITIK LAPANGAN
# ====================================================
# Source: pages/admin/map.py
def _prepare_warkop_quick_search_results(
    df_warkop: pd.DataFrame,
    query: str,
) -> pd.DataFrame:
    columns = ["Nama", "Alamat", "Sektor", "Zona", "Koordinat", "Google Maps"]
    if df_warkop.empty:
        return pd.DataFrame(columns=columns)

    results = df_warkop.copy()
    results["Nama"] = results["Nama"].fillna("").astype(str).str.strip()
    results["Latitude"] = results["Latitude"].map(
        lambda value: _normalize_map_coordinate(value, "latitude")
    )
    results["Longitude"] = results["Longitude"].map(
        lambda value: _normalize_map_coordinate(value, "longitude")
    )
    results = results.dropna(subset=["Latitude", "Longitude"])
    results = results[
        ~results["Nama"].str.casefold().isin({"", "-", "nan", "none"})
    ].copy()

    search_text = str(query or "").strip()
    if search_text:
        results = results[
            results["Nama"].str.contains(search_text, case=False, regex=False)
        ].copy()

    latitudes = results["Latitude"].map(lambda value: f"{value:.6f}")
    longitudes = results["Longitude"].map(lambda value: f"{value:.6f}")
    coordinate_pairs = list(zip(latitudes.tolist(), longitudes.tolist()))
    results["Koordinat"] = [
        f"{latitude}, {longitude}" for latitude, longitude in coordinate_pairs
    ]
    results["Google Maps"] = [
        f"https://www.google.com/maps/search/?api=1&query={latitude},{longitude}"
        for latitude, longitude in coordinate_pairs
    ]
    return results[columns].reset_index(drop=True)


def _filter_warkop_map_points(
    df_warkop: pd.DataFrame,
    selected_sectors: list[str],
) -> pd.DataFrame:
    if df_warkop.empty:
        return df_warkop.copy()

    selected_sector_keys = {
        _normalize_district_key(sector)
        for sector in selected_sectors
        if str(sector).strip()
    }
    if not selected_sector_keys:
        return df_warkop.iloc[0:0].copy()

    sectors = df_warkop.get(
        "Sektor",
        pd.Series("", index=df_warkop.index),
    ).fillna("").astype(str).map(
        _normalize_district_key
    )
    return df_warkop.loc[sectors.isin(selected_sector_keys)].copy()


def _prepare_supervisi_lock_map_points(
    lock_history,
    df_warkop: pd.DataFrame | None = None,
    df_supervisi: pd.DataFrame | None = None,
    schedule_details: dict | None = None,
) -> pd.DataFrame:
    columns = [
        "Promotor",
        "Nama_Supervisi",
        "Kota_Kab",
        "Kecamatan",
        "Warkop_LKK",
        "Alamat_Warkop",
        "Tanggal",
        "Waktu",
        "Latitude",
        "Longitude",
        "Koordinat_Str",
        "Link_Google_Maps",
        "Tooltip_Text",
    ]
    history_entries = []
    if isinstance(lock_history, list):
        history_entries.extend(lock_history)
    elif isinstance(lock_history, dict):
        nested_history = lock_history.get(LOCKED_LKK_HISTORY_KEY)
        if isinstance(nested_history, list):
            history_entries.extend(nested_history)
        for key, payload in lock_history.items():
            if key == LOCKED_LKK_HISTORY_KEY or not isinstance(payload, dict):
                continue
            active_entry = dict(payload)
            if not active_entry.get("team"):
                active_entry["team"] = str(key).strip()
            history_entries.append(active_entry)

    scheduled_supervisors = {}
    for assignment_key_value, detail in (schedule_details or {}).items():
        if not isinstance(detail, dict):
            continue
        key_parts = str(assignment_key_value).split("|")
        date_key = _map_date_key(
            detail.get("tanggal")
            or (key_parts[0] if key_parts else "")
        )
        city = normalize_text(detail.get("kota", ""))
        district = normalize_text(detail.get("kecamatan", ""))
        if len(key_parts) >= 3:
            city = city or key_parts[1]
            district = district or key_parts[2]
        supervisor_name = normalize_text(detail.get("supervisi", ""))
        if not date_key or not supervisor_name or supervisor_name.casefold() in {
            "-",
            "nan",
            "none",
        }:
            continue
        scheduled_supervisors[
            (
                date_key,
                _normalize_district_key(city),
                _normalize_district_key(district),
            )
        ] = supervisor_name

    warkop_lookup = {}
    if isinstance(df_warkop, pd.DataFrame) and not df_warkop.empty:
        for _, row in df_warkop.iterrows():
            warkop_name = str(row.get("Nama") or "").strip()
            if not warkop_name:
                continue
            latitude = _normalize_map_coordinate(row.get("Latitude"), "latitude")
            longitude = _normalize_map_coordinate(row.get("Longitude"), "longitude")
            if not math.isfinite(latitude) or not math.isfinite(longitude):
                continue
            key = " ".join(warkop_name.split()).casefold()
            warkop_lookup.setdefault(key, (latitude, longitude))

    if isinstance(df_supervisi, pd.DataFrame) and not df_supervisi.empty:
        required = {"Promotor", "Warkop_LKK", "Waktu"}
        if required.issubset(set(df_supervisi.columns)):
            for _, row in df_supervisi.iterrows():
                warkop_name = str(row.get("Warkop_LKK") or "").strip()
                warkop_key = " ".join(warkop_name.split()).casefold()
                matched = warkop_lookup.get(warkop_key)
                latitude = _normalize_map_coordinate(
                    row.get("Latitude"), "latitude"
                )
                longitude = _normalize_map_coordinate(
                    row.get("Longitude"), "longitude"
                )
                if (
                    not math.isfinite(latitude)
                    or not math.isfinite(longitude)
                ) and matched:
                    latitude, longitude = matched
                if not math.isfinite(latitude) or not math.isfinite(longitude):
                    continue
                history_entries.append(
                    {
                        "team": str(row.get("Promotor") or "").strip(),
                        "nama_supervisi": "",
                        "kota": str(row.get("Kota_Kab") or "").strip(),
                        "kecamatan": str(row.get("Kecamatan") or "").strip(),
                        "warkop": warkop_name,
                        "alamat": str(row.get("Alamat_Warkop") or "").strip(),
                        "tanggal": str(row.get("Waktu") or "")[:10],
                        "locked_at": str(row.get("Waktu") or "").strip(),
                        "latitude": latitude,
                        "longitude": longitude,
                    }
                )

    if not history_entries:
        return pd.DataFrame(columns=columns)

    records = []
    seen_points = set()
    for entry in history_entries:
        if not isinstance(entry, dict):
            continue
        latitude = _normalize_map_coordinate(entry.get("latitude"), "latitude")
        longitude = _normalize_map_coordinate(entry.get("longitude"), "longitude")
        if not math.isfinite(latitude) or not math.isfinite(longitude):
            warkop_name = str(entry.get("warkop") or "").strip()
            warkop_key = " ".join(warkop_name.split()).casefold()
            matched = warkop_lookup.get(warkop_key)
            if matched:
                latitude, longitude = matched
        if not math.isfinite(latitude) or not math.isfinite(longitude):
            continue
        point_key = (
            str(entry.get("team") or "").strip().casefold(),
            str(entry.get("tanggal") or entry.get("locked_at") or "")[:10],
            str(entry.get("kecamatan") or "").strip().casefold(),
            str(entry.get("warkop") or "").strip().casefold(),
            f"{latitude:.6f}",
            f"{longitude:.6f}",
        )
        if point_key in seen_points:
            continue
        seen_points.add(point_key)

        koordinat = f"{latitude:.6f}, {longitude:.6f}"
        link = (
            "https://www.google.com/maps/search/?api=1&query="
            f"{latitude:.6f},{longitude:.6f}"
        )
        waktu = str(entry.get("locked_at") or "").strip()
        tanggal = str(entry.get("tanggal") or waktu[:10]).strip()
        nama_supervisi = normalize_text(entry.get("nama_supervisi", ""))
        if not nama_supervisi or nama_supervisi.casefold() in {"-", "nan", "none"}:
            nama_supervisi = scheduled_supervisors.get(
                (
                    _map_date_key(tanggal or waktu[:10]),
                    _normalize_district_key(entry.get("kota", "")),
                    _normalize_district_key(entry.get("kecamatan", "")),
                ),
                "",
            )
        record = {
            "Promotor": str(entry.get("team") or "").strip() or "-",
            "Nama_Supervisi": nama_supervisi or "-",
            "Kota_Kab": str(entry.get("kota") or "").strip() or "-",
            "Kecamatan": str(entry.get("kecamatan") or "").strip() or "-",
            "Warkop_LKK": str(entry.get("warkop") or "").strip() or "-",
            "Alamat_Warkop": str(entry.get("alamat") or "").strip() or "-",
            "Tanggal": tanggal,
            "Waktu": waktu or "-",
            "Latitude": latitude,
            "Longitude": longitude,
            "Koordinat_Str": koordinat,
            "Link_Google_Maps": link,
        }
        record["Tooltip_Text"] = _build_map_tooltip_text(
            [
                ("Supervisi", record["Nama_Supervisi"]),
                ("Team", record["Promotor"]),
                ("Warkop / LKK", record["Warkop_LKK"]),
                ("Lokasi", f"{record['Kecamatan']}, {record['Kota_Kab']}"),
                ("Jam lock", record["Waktu"]),
                ("Koordinat", koordinat),
            ]
        )
        records.append(record)

    return pd.DataFrame(records, columns=columns)


def _map_date_key(value) -> str:
    if value is None or pd.isna(value):
        return ""
    if isinstance(value, (date, datetime, pd.Timestamp)):
        return value.strftime("%Y-%m-%d")

    text = str(value).strip()
    for pattern, date_format in (
        (r"^(\d{4}-\d{2}-\d{2})(?=$|[ T])", "%Y-%m-%d"),
        (r"^(\d{2}-\d{2}-\d{4})(?=$|[ T])", "%d-%m-%Y"),
    ):
        match = re.match(pattern, text)
        if match:
            try:
                return datetime.strptime(match.group(1), date_format).strftime(
                    "%Y-%m-%d"
                )
            except ValueError:
                return text
    return text


def _map_date_label(value: str) -> str:
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%d-%m-%Y")
    except ValueError:
        return value


def _map_date_filter_labels(*date_series: pd.Series) -> dict[str, str]:
    date_keys = {
        key
        for series in date_series
        for value in series.dropna()
        if (key := _map_date_key(value))
    }
    return {
        key: _map_date_label(key)
        for key in sorted(date_keys, reverse=True)
    }


def _filter_map_points_by_date(
    dataframe: pd.DataFrame,
    selected_date: str,
) -> pd.DataFrame:
    if selected_date == "Semua Tanggal" or "Tanggal" not in dataframe.columns:
        return dataframe.copy()
    date_keys = dataframe["Tanggal"].map(_map_date_key)
    return dataframe.loc[date_keys.eq(selected_date)].copy()


def _scheduled_district_names(scheduled_slots: list[dict]) -> list[str]:
    districts = {}
    for slot in scheduled_slots:
        district = _canonical_district_name(
            str(slot.get("kecamatan") or "").strip()
        )
        if district:
            districts.setdefault(_normalize_district_key(district), district)
    return sorted(districts.values(), key=str.casefold)


def _filter_schedule_slots_by_district(
    scheduled_slots: list[dict],
    selected_district: str,
) -> list[dict]:
    if selected_district == "Semua Kecamatan/Sektor":
        return list(scheduled_slots)
    selected_key = _normalize_district_key(selected_district)
    return [
        slot
        for slot in scheduled_slots
        if _normalize_district_key(slot.get("kecamatan")) == selected_key
    ]


def _filter_map_points_by_district(
    dataframe: pd.DataFrame,
    selected_district: str,
) -> pd.DataFrame:
    if dataframe.empty or "Kecamatan" not in dataframe.columns:
        return dataframe.copy()
    selected_key = _normalize_district_key(selected_district)
    district_keys = dataframe["Kecamatan"].fillna("").astype(str).map(
        _normalize_district_key
    )
    return dataframe.loc[district_keys.eq(selected_key)].copy()


def _map_layers_for_mode(layers: list, mode: str) -> list:
    polygon_layers = [
        layer
        for layer in layers
        if getattr(layer, "id", None) == "layer_poligon_kecamatan"
    ]
    if mode == "Gabungan":
        return list(layers)

    layer_ids_by_mode = {
        "Kunjungan SPG": {"layer_rute_spg", "layer_titik_spg"},
        "Titik Warkop": {"layer_titik_warkop"},
        "Titik Supervisi": {"layer_titik_supervisi"},
    }
    selected_ids = layer_ids_by_mode.get(mode, set())
    return polygon_layers + [
        layer for layer in layers if getattr(layer, "id", None) in selected_ids
    ]


def _gps_distance_m(lat1, lon1, lat2, lon2):
    """Haversine meters, None for invalid coordinates."""
    try:
        values = [float(x) for x in (lat1, lon1, lat2, lon2)]
        if not all(math.isfinite(x) for x in values):
            return None
        a, b, c, d = map(math.radians, values)
        delta = math.sin((c-a)/2)**2 + math.cos(a)*math.cos(c)*math.sin((d-b)/2)**2
        return 6371000 * 2 * math.asin(min(1, math.sqrt(delta)))
    except (ValueError, TypeError):
        return None


def _gps_anomaly_table(spg_points, supervisor_points, master_points):
    """Read-only audit; only unique name+district master matches are trusted."""
    if master_points.empty:
        return pd.DataFrame()
    master = {}
    for _, r in master_points.iterrows():
        key = (str(r.get("Nama", "")).strip().casefold(), str(r.get("Sektor", "")).strip().casefold())
        master.setdefault(key, []).append(r)
    entries = []
    sources = [("SPG", spg_points, "Warkop_LKK", "Nama_SPG"),
               ("Supervisi", supervisor_points, "Warkop_LKK", "Nama_Supervisi")]
    for source, frame, location_field, person_field in sources:
        if frame.empty:
            continue
        for _, r in frame.iterrows():
            name = str(r.get(location_field, r.get("Nama_Warkop", ""))).strip()
            district = str(r.get("Kecamatan", r.get("Sektor", ""))).strip()
            matches = master.get((name.casefold(), district.casefold()), [])
            if len(matches) != 1:
                continue
            m = matches[0]
            distance = _gps_distance_m(r.get("Latitude"), r.get("Longitude"), m.get("Latitude"), m.get("Longitude"))
            if distance is not None and distance > 100:
                entries.append({"Sumber": source, "Tanggal": str(r.get("Tanggal", "")),
                                "Petugas": str(r.get(person_field, "")), "Warkop/LKK": name,
                                "Kecamatan": district, "Jarak ke Master (m)": round(distance, 1),
                                "Catatan": "ANOMALI >100 m - Perlu verifikasi GPS/master"})
    return pd.DataFrame(entries)


def render_admin_map():
    import pydeck as pdk

    st.markdown("## 🗺️ Visualisasi Peta Rute & Poligon Kecamatan")
    st.caption(
        "Pantau urutan kunjungan, jam, rute perjalanan, dan batas wilayah poligon kecamatan "
        "berdasarkan filter Team SPG, Nama SPG, dan Tanggal."
    )

    df_peta_all = load_admin_dashboard_sales()
    df_warkop_supervisi_lookup = _load_warkop_titik_cached(
        WARKOP_GEOJSON_FILE,
        _file_mtime(WARKOP_GEOJSON_FILE),
    )
    locked_points_state = load_locked_lkk_points()
    df_supervisi_all = _prepare_supervisi_lock_map_points(
        locked_points_state,
        df_warkop=df_warkop_supervisi_lookup,
        df_supervisi=load_supervisi_database(),
        schedule_details=load_details(),
    )
    df_supervisi_map = df_supervisi_all.copy()
    layers_list = []
    view_state = None
    df_filtered_map = pd.DataFrame()
    mode_warna_titik = "Per Tanggal"
    scheduled_slots = []
    kecamatan_peta_terpilih = []
    pilih_tgl = "Semua Tanggal"

    # ============================================================
    # FILTER (hanya jika ada data penjualan)
    # ============================================================
    if (
        not df_peta_all.empty
        and "Latitude" in df_peta_all.columns
        and "Longitude" in df_peta_all.columns
    ):
        df_peta_all = df_peta_all.copy()
        if "_Latitude_Num" in df_peta_all.columns:
            df_peta_all["Latitude"] = df_peta_all["_Latitude_Num"]
        else:
            df_peta_all["Latitude"] = pd.to_numeric(
                df_peta_all["Latitude"], errors="coerce"
            )

        if "_Longitude_Num" in df_peta_all.columns:
            df_peta_all["Longitude"] = df_peta_all["_Longitude_Num"]
        else:
            df_peta_all["Longitude"] = pd.to_numeric(
                df_peta_all["Longitude"], errors="coerce"
            )

        df_peta_all["Latitude"] = df_peta_all["Latitude"].map(
            lambda value: _normalize_map_coordinate(value, "latitude")
        )
        df_peta_all["Longitude"] = df_peta_all["Longitude"].map(
            lambda value: _normalize_map_coordinate(value, "longitude")
        )
        df_peta_all = df_peta_all.dropna(subset=["Latitude", "Longitude"])

        col_p1, col_p2, col_p3 = st.columns(3)
        with col_p1:
            team_options = set(
                df_peta_all["Promotor"].dropna().astype(str).tolist()
            )
            if not df_supervisi_all.empty:
                team_options.update(
                    df_supervisi_all["Promotor"].dropna().astype(str).tolist()
                )
            team_options.update(
                str(slot.get("team") or "").strip()
                for slot in get_scheduled_slots_for_date(None)
                if str(slot.get("team") or "").strip()
            )
            list_team_filter = ["Semua Team"] + sorted(
                team_options,
                key=str.casefold,
            )
            pilih_team = st.selectbox(
                "Filter Team", list_team_filter, key="peta_filter_team"
            )
        with col_p2:
            list_spg_filter = ["Semua SPG"] + sorted(
                df_peta_all["Nama_SPG"].dropna().astype(str).unique().tolist()
            )
            pilih_spg = st.selectbox(
                "Filter Nama SPG", list_spg_filter, key="peta_filter_spg"
            )
        with col_p3:
            tanggal_labels = _map_date_filter_labels(
                df_peta_all["Tanggal"],
                df_supervisi_all["Tanggal"],
            )
            all_schedule_slots = get_scheduled_slots_for_date(None)
            schedule_date_keys = sorted(
                {
                    str(slot["tanggal"])
                    for slot in all_schedule_slots
                    if slot.get("tanggal") is not None
                },
                reverse=True,
            )
            for date_key in schedule_date_keys:
                if date_key not in tanggal_labels:
                    tanggal_labels[date_key] = _map_date_label(date_key)

            list_tgl_filter = ["Semua Tanggal", *tanggal_labels]
            today_key = (datetime.utcnow() + timedelta(hours=7)).strftime("%Y-%m-%d")
            if "peta_filter_tgl" not in st.session_state:
                st.session_state["peta_filter_tgl"] = (
                    today_key if today_key in tanggal_labels else "Semua Tanggal"
                )
            elif st.session_state["peta_filter_tgl"] not in list_tgl_filter:
                st.session_state["peta_filter_tgl"] = (
                    today_key if today_key in tanggal_labels else "Semua Tanggal"
                )

            pilih_tgl = st.selectbox(
                "Filter Tanggal",
                list_tgl_filter,
                format_func=lambda value: (
                    value
                    if value == "Semua Tanggal"
                    else tanggal_labels[value]
                ),
                key="peta_filter_tgl",
            )

        if pilih_tgl != "Semua Tanggal":
            try:
                scheduled_date = datetime.strptime(pilih_tgl, "%Y-%m-%d").date()
            except ValueError:
                scheduled_date = None
            scheduled_slots = (
                get_scheduled_slots_for_date(scheduled_date)
                if scheduled_date is not None
                else []
            )
        else:
            scheduled_slots = get_scheduled_slots_for_date(None)

        if pilih_team != "Semua Team":
            scheduled_slots = [
                slot
                for slot in scheduled_slots
                if _is_same_team_reference(slot.get("team", ""), pilih_team)
            ]

        df_filtered_map = df_peta_all.copy()
        if pilih_team != "Semua Team":
            df_filtered_map = df_filtered_map[
                df_filtered_map["Promotor"].astype(str) == pilih_team
            ]
        if pilih_spg != "Semua SPG":
            df_filtered_map = df_filtered_map[
                df_filtered_map["Nama_SPG"].astype(str) == pilih_spg
            ]
        if pilih_tgl != "Semua Tanggal":
            df_filtered_map = _filter_map_points_by_date(
                df_filtered_map,
                pilih_tgl,
            )

        if pilih_team != "Semua Team":
            df_supervisi_map = df_supervisi_map[
                df_supervisi_map["Promotor"].astype(str) == pilih_team
            ]
        if pilih_tgl != "Semua Tanggal":
            df_supervisi_map = _filter_map_points_by_date(
                df_supervisi_map,
                pilih_tgl,
            )

        mode_warna_titik = st.selectbox(
            "Warna Titik Kunjungan",
            options=["Per Tanggal", "Per Nama SPG", "Seragam (Oranye)"],
            key="peta_warna_titik",
        )

    else:
        st.info(
            "Belum ada data koordinat GPS yang terekam. Peta tetap menampilkan titik warkop."
        )
        scheduled_slots = get_scheduled_slots_for_date(None)

    district_options = _scheduled_district_names(scheduled_slots)
    all_districts_label = "Semua Kecamatan/Sektor"
    district_filter_options = [all_districts_label, *district_options]
    district_filter_key = "peta_filter_kecamatan_geojson"
    if st.session_state.get(district_filter_key) not in district_filter_options:
        st.session_state[district_filter_key] = all_districts_label
    pilih_kecamatan = st.selectbox(
        "Filter Kecamatan/Sektor",
        district_filter_options,
        key=district_filter_key,
        help="Pilihan kecamatan mengikuti jadwal kunjungan pada tanggal dan Team yang dipilih.",
    )
    selected_schedule_slots = _filter_schedule_slots_by_district(
        scheduled_slots,
        pilih_kecamatan,
    )
    kecamatan_peta_terpilih = _scheduled_district_names(
        selected_schedule_slots
    )
    if pilih_kecamatan != all_districts_label:
        df_filtered_map = _filter_map_points_by_district(
            df_filtered_map,
            pilih_kecamatan,
        )
        df_supervisi_map = _filter_map_points_by_district(
            df_supervisi_map,
            pilih_kecamatan,
        )

    # ============================================================
    # LAYER POLIGON
    # ============================================================
    polygon_kecamatan = tuple(kecamatan_peta_terpilih)
    polygon_signature = tuple(
        (
            name,
            (filepath := _resolve_kecamatan_filepath(name)),
            _file_mtime(filepath) if filepath else 0,
        )
        for name in polygon_kecamatan
    )
    features_gabungan = build_polygon_features(
        polygon_kecamatan,
        polygon_signature,
    )
    if features_gabungan:
        layers_list.append(
            pdk.Layer(
                "GeoJsonLayer",
                id="layer_poligon_kecamatan",
                data={"type": "FeatureCollection", "features": features_gabungan},
                stroked=True,
                filled=True,
                get_fill_color="properties.fill_color",
                get_line_color="properties.line_color",
                get_line_width=3,
                line_width_min_pixels=2,
                pickable=True,
                auto_highlight=True,
            )
        )
    elif kecamatan_peta_terpilih:
        st.warning(
            "⚠️ File GeoJSON untuk kecamatan terpilih tidak ditemukan atau kosong di folder `geojson_by_kecamatan/`."
        )

    # ============================================================
    # LAYER MASTER TITIK WARKOP (tidak dibatasi oleh jadwal team/tanggal)
    # ============================================================
    df_warkop_titik = _load_warkop_titik_cached(
        WARKOP_GEOJSON_FILE,
        _file_mtime(WARKOP_GEOJSON_FILE),
    ).copy()
    df_warkop_search = df_warkop_titik.copy()

    df_warkop_titik = _filter_warkop_map_points(
        df_warkop_titik,
        kecamatan_peta_terpilih,
    )

    if not df_warkop_titik.empty:
        _wk_lat = pd.to_numeric(df_warkop_titik["Latitude"], errors="coerce")
        _wk_lon = pd.to_numeric(df_warkop_titik["Longitude"], errors="coerce")
        df_warkop_titik["Latitude"] = _wk_lat.map(
            lambda v: _normalize_map_coordinate(v, "latitude")
        )
        df_warkop_titik["Longitude"] = _wk_lon.map(
            lambda v: _normalize_map_coordinate(v, "longitude")
        )
        df_warkop_titik = df_warkop_titik.dropna(
            subset=["Latitude", "Longitude"]
        ).copy()

        if not df_warkop_titik.empty:
            _wk_lat_str = df_warkop_titik["Latitude"].map(lambda x: f"{x:.6f}")
            _wk_lon_str = df_warkop_titik["Longitude"].map(lambda x: f"{x:.6f}")
            df_warkop_titik["Koordinat_Str"] = _wk_lat_str + ", " + _wk_lon_str
            df_warkop_titik["Link_Google_Maps"] = (
                "https://www.google.com/maps/search/?api=1&query="
                + _wk_lat_str
                + ","
                + _wk_lon_str
            )
            nama_col = (
                "Nama"
                if "Nama" in df_warkop_titik.columns
                else df_warkop_titik.columns[0]
            )
            sektor_series = (
                df_warkop_titik["Sektor"].fillna("-")
                if "Sektor" in df_warkop_titik.columns
                else "-"
            )
            df_warkop_titik["Label_Titik"] = (
                "Warkop: " + df_warkop_titik[nama_col].fillna("-").astype(str)
            )
            df_warkop_titik["Tooltip_Text"] = (
                "🏪 Warkop / LKK: "
                + df_warkop_titik[nama_col].fillna("-").astype(str)
                + "\n📍 Sektor: "
                + sektor_series.astype(str)
                + "\n🧭 Koordinat: "
                + df_warkop_titik["Koordinat_Str"]
                + "\n💡 Klik titik untuk membuka tombol Google Maps"
            )

    if not df_warkop_titik.empty:
        st.caption(
            f"⚪ Menampilkan {len(df_warkop_titik)} titik Warkop dari master."
        )
    else:
        st.caption(
            "ℹ️ Tidak ada titik warkop yang bisa ditampilkan (cek file Excel / filter kecamatan)."
        )
    if not df_supervisi_map.empty:
        st.caption(
            f"🔵 Menampilkan {len(df_supervisi_map)} titik Supervisi sesuai filter."
        )
    else:
        st.caption(
            "ℹ️ Tidak ada titik Supervisi dengan koordinat pada filter ini."
        )

    # ============================================================
    # LAYER RUTE & TITIK PENJUALAN (hanya jika ada data)
    # ============================================================
    if not df_filtered_map.empty:
        df_filtered_map = df_filtered_map.sort_values(
            by=["Waktu_Dt", "Waktu"], ascending=[True, True], na_position="last"
        ).reset_index(drop=True)

        df_filtered_map["Urutan"] = (
            df_filtered_map.groupby(
                ["Tanggal", "Promotor"], dropna=False, sort=False
            ).cumcount()
            + 1
        )

        df_filtered_map["Jam_Label"] = (
            df_filtered_map["Waktu_Dt"].dt.strftime("%H:%M").fillna("-")
        )
        df_filtered_map["Warkop_Label"] = (
            df_filtered_map["Warkop_LKK"].fillna("-").astype(str)
        )
        df_filtered_map["Indikator_Titik"] = (
            "#"
            + df_filtered_map["Urutan"].astype(str)
            + " ("
            + df_filtered_map["Jam_Label"]
            + ") - "
            + df_filtered_map["Warkop_Label"]
        )
        df_filtered_map["Label_Titik"] = df_filtered_map["Indikator_Titik"]
        _lat_str = df_filtered_map["Latitude"].map(lambda x: f"{x:.6f}")
        _lon_str = df_filtered_map["Longitude"].map(lambda x: f"{x:.6f}")
        df_filtered_map["Koordinat_Str"] = _lat_str + ", " + _lon_str
        df_filtered_map["Link_Google_Maps"] = (
            "https://www.google.com/maps/search/?api=1&query="
            + _lat_str
            + ","
            + _lon_str
        )
        df_filtered_map["Tooltip_Text"] = (
            _build_filtered_sales_tooltip(df_filtered_map)
            + "\n💡 Klik titik untuk membuka tombol Google Maps"
        )
        df_filtered_map["Point_Option_Label"] = (
            "#"
            + df_filtered_map["Urutan"].astype(str)
            + " | "
            + df_filtered_map["Tanggal"].fillna("-").astype(str)
            + " "
            + df_filtered_map["Jam_Label"].astype(str)
            + " | "
            + df_filtered_map["Warkop_LKK"].fillna("-").astype(str)
            + " ("
            + df_filtered_map["Koordinat_Str"].astype(str)
            + ")"
        )

        point_palette_rgba = [
            [234, 88, 12, 235],
            [37, 99, 235, 235],
            [22, 163, 74, 235],
            [147, 51, 234, 235],
            [219, 39, 119, 235],
            [13, 148, 136, 235],
            [202, 138, 4, 235],
            [71, 85, 105, 235],
        ]

        if mode_warna_titik == "Per Tanggal":
            categories = sorted(
                df_filtered_map["Tanggal"].fillna("-").astype(str).unique().tolist()
            )
            cat_to_idx = {
                cat: idx % len(point_palette_rgba) for idx, cat in enumerate(categories)
            }
            df_filtered_map["_color_idx"] = (
                df_filtered_map["Tanggal"].fillna("-").astype(str).map(cat_to_idx)
            )
            df_filtered_map["Titik_Color"] = df_filtered_map["_color_idx"].apply(
                lambda i: point_palette_rgba[i]
            )
        elif mode_warna_titik == "Per Nama SPG":
            categories = sorted(
                df_filtered_map["Nama_SPG"].fillna("-").astype(str).unique().tolist()
            )
            cat_to_idx = {
                cat: idx % len(point_palette_rgba) for idx, cat in enumerate(categories)
            }
            df_filtered_map["_color_idx"] = (
                df_filtered_map["Nama_SPG"].fillna("-").astype(str).map(cat_to_idx)
            )
            df_filtered_map["Titik_Color"] = df_filtered_map["_color_idx"].apply(
                lambda i: point_palette_rgba[i]
            )
        else:
            df_filtered_map["_color_idx"] = 0
            df_filtered_map["Titik_Color"] = [point_palette_rgba[0]] * len(
                df_filtered_map
            )

        map_point_records = _build_pydeck_point_records(df_filtered_map)
        center_lat = float(df_filtered_map["Latitude"].mean())
        center_lon = float(df_filtered_map["Longitude"].mean())

        route_records = _build_team_route_records(df_filtered_map)
        if route_records:
            layers_list.append(
                pdk.Layer(
                    "PathLayer",
                    id="layer_rute_spg",
                    data=route_records,
                    get_path="path",
                    get_color="Rute_Color",
                    get_width=3,
                    width_units="pixels",
                    width_min_pixels=2,
                    width_max_pixels=4,
                    pickable=True,
                )
            )

        layers_list.append(
            pdk.Layer(
                "ScatterplotLayer",
                id="layer_titik_spg",
                data=map_point_records,
                get_position=["Longitude", "Latitude"],
                get_fill_color="Titik_Color",
                get_line_color=[255, 255, 255, 240],
                line_width_min_pixels=2,
                get_radius=25,
                radius_min_pixels=6,
                radius_max_pixels=12,
                pickable=True,
                auto_highlight=True,
            )
        )

        # Layer warkop putih diletakkan paling akhir
        if not df_warkop_titik.empty:
            layers_list.append(
                pdk.Layer(
                    "ScatterplotLayer",
                    id="layer_titik_warkop",
                    data=df_warkop_titik.to_dict(orient="records"),
                    get_position=["Longitude", "Latitude"],
                    get_fill_color=[255, 255, 255, 255],
                    get_line_color=[15, 23, 42, 255],
                    stroked=True,
                    filled=True,
                    line_width_min_pixels=2,
                    get_radius=45,
                    radius_min_pixels=7,
                    radius_max_pixels=16,
                    pickable=True,
                    auto_highlight=True,
                )
            )

        view_state = pdk.ViewState(
            latitude=center_lat, longitude=center_lon, zoom=12, pitch=30
        )

    elif not df_warkop_titik.empty:
        center_lat = float(df_warkop_titik["Latitude"].mean())
        center_lon = float(df_warkop_titik["Longitude"].mean())
        view_state = pdk.ViewState(
            latitude=center_lat, longitude=center_lon, zoom=11, pitch=0
        )
        st.info(
            "Belum ada data kunjungan SPG pada filter ini. Peta menampilkan titik Warkop dan Supervisi."
        )

        layers_list.append(
            pdk.Layer(
                "ScatterplotLayer",
                id="layer_titik_warkop",
                data=df_warkop_titik.to_dict(orient="records"),
                get_position=["Longitude", "Latitude"],
                get_fill_color=[255, 255, 255, 255],
                get_line_color=[15, 23, 42, 255],
                stroked=True,
                filled=True,
                line_width_min_pixels=2,
                get_radius=45,
                radius_min_pixels=4,
                radius_max_pixels=16,
                pickable=True,
                auto_highlight=True,
            )
        )

    if not df_supervisi_map.empty:
        layers_list.append(
            pdk.Layer(
                "ScatterplotLayer",
                id="layer_titik_supervisi",
                data=df_supervisi_map.to_dict(orient="records"),
                get_position=["Longitude", "Latitude"],
                get_fill_color=[6, 182, 212, 255],
                get_line_color=[15, 23, 42, 255],
                stroked=True,
                filled=True,
                line_width_min_pixels=2,
                get_radius=38,
                radius_min_pixels=8,
                radius_max_pixels=16,
                pickable=True,
                auto_highlight=True,
            )
        )
        if view_state is None:
            view_state = pdk.ViewState(
                latitude=float(df_supervisi_map["Latitude"].mean()),
                longitude=float(df_supervisi_map["Longitude"].mean()),
                zoom=12,
                pitch=0,
            )

    # ============================================================
    # RENDER PETA — MODE: KUNJUNGAN / WARKOP / SUPERVISI / GABUNGAN
    # ============================================================
    clicked_warkop_info = None

    if layers_list and (view_state is not None or features_gabungan):
        mode_tampilan = st.radio(
            "Tampilan peta",
            options=[
                "Gabungan",
                "Kunjungan SPG",
                "Titik Warkop",
                "Titik Supervisi",
            ],
            index=0,
            horizontal=True,
            key="peta_mode_tampilan",
        )
        st.caption(
            "🔹 Titik Supervisi berwarna cyan • Titik kunjungan SPG mengikuti palet warna • "
            "Titik master Warkop berwarna kuning."
        )

        deck_tooltip = {
            "text": "{Tooltip_Text}",
            "style": {
                "backgroundColor": "#0F172A",
                "color": "white",
                "whiteSpace": "pre-line",
                "maxWidth": "340px",
                "lineHeight": "1.45",
                "padding": "10px 12px",
            },
        }

        deck_layers = _map_layers_for_mode(layers_list, mode_tampilan)

        if deck_layers:
            if mode_tampilan == "Kunjungan SPG":
                view_dataframes = [df_filtered_map]
                pitch = 30
            elif mode_tampilan == "Titik Warkop":
                view_dataframes = [df_warkop_titik]
                pitch = 0
            elif mode_tampilan == "Titik Supervisi":
                view_dataframes = [df_supervisi_map]
                pitch = 0
            else:
                view_dataframes = [
                    df_filtered_map,
                    df_warkop_titik,
                    df_supervisi_map,
                ]
                pitch = 20

            map_view = _calculate_map_view(view_dataframes, features_gabungan)
            if map_view is not None:
                center_lat, center_lon, zoom = map_view
                view_state = pdk.ViewState(
                    latitude=center_lat,
                    longitude=center_lon,
                    zoom=zoom,
                    pitch=pitch,
                )

            selected_master = st.session_state.get("quick_master_point")
            if isinstance(selected_master, dict):
                selected_layer = pdk.Layer(
                    "ScatterplotLayer", id="layer_quick_master_yellow",
                    data=[selected_master],
                    get_position=["Longitude", "Latitude"],
                    get_fill_color=[255, 215, 0, 255],
                    get_line_color=[90, 65, 0, 255],
                    stroked=True, line_width_min_pixels=3,
                    get_radius=85, radius_min_pixels=12,
                    radius_max_pixels=22, pickable=True,
                )
                deck_layers = list(deck_layers) + [selected_layer]
                view_state = pdk.ViewState(
                    latitude=selected_master["Latitude"],
                    longitude=selected_master["Longitude"], zoom=15, pitch=0,
                )

            deck_map = pdk.Deck(
                layers=deck_layers,
                map_style="road",
                initial_view_state=view_state,
                tooltip=deck_tooltip,
            )
            chart_event = st.pydeck_chart(
                deck_map,
                on_select="rerun",
                selection_mode="single-object",
                key="admin_peta_interaktif",
            )

            clicked_spg_obj = None
            clicked_warkop_obj = None
            clicked_supervisi_obj = None
            if chart_event and getattr(chart_event, "selection", None):
                objects_dict = chart_event.selection.get("objects", {})
                if isinstance(objects_dict, dict):
                    for obj in objects_dict.get("layer_titik_spg") or []:
                        if isinstance(obj, dict):
                            clicked_spg_obj = obj
                            break
                    if clicked_spg_obj is None:
                        for obj in objects_dict.get("layer_titik_warkop") or []:
                            if isinstance(obj, dict):
                                clicked_warkop_obj = obj
                                break
                    if clicked_spg_obj is None and clicked_warkop_obj is None:
                        for obj in objects_dict.get("layer_titik_supervisi") or []:
                            if isinstance(obj, dict):
                                clicked_supervisi_obj = obj
                                break

            if isinstance(clicked_spg_obj, dict) and not df_filtered_map.empty:
                lat_val = _normalize_map_coordinate(
                    clicked_spg_obj.get("Latitude"), "latitude"
                )
                lon_val = _normalize_map_coordinate(
                    clicked_spg_obj.get("Longitude"), "longitude"
                )
                gmaps_url = str(clicked_spg_obj.get("Link_Google_Maps") or "").strip()
                if gmaps_url.casefold() in {"", "nan", "none"}:
                    gmaps_url = ""
                if not gmaps_url and math.isfinite(lat_val) and math.isfinite(lon_val):
                    gmaps_url = (
                        f"https://www.google.com/maps/search/?api=1&query="
                        f"{lat_val:.6f},{lon_val:.6f}"
                    )

                judul_titik = (
                    str(clicked_spg_obj.get("Point_Option_Label") or "").strip()
                    or str(clicked_spg_obj.get("Indikator_Titik") or "").strip()
                    or "Titik Kunjungan SPG"
                )
                option_labels = df_filtered_map["Point_Option_Label"].tolist()
                matched_label = None
                if judul_titik in option_labels:
                    matched_label = judul_titik
                elif gmaps_url:
                    matched_rows = df_filtered_map[
                        df_filtered_map["Link_Google_Maps"].astype(str).str.strip()
                        == gmaps_url
                    ]
                    if not matched_rows.empty:
                        matched_label = str(matched_rows.iloc[0]["Point_Option_Label"])

                if (
                    matched_label
                    and st.session_state.get("peta_pilih_titik_gmap") != matched_label
                ):
                    st.session_state["peta_pilih_titik_gmap"] = matched_label
                    st.rerun()

            elif isinstance(clicked_warkop_obj, dict):
                lat_val = _normalize_map_coordinate(
                    clicked_warkop_obj.get("Latitude"), "latitude"
                )
                lon_val = _normalize_map_coordinate(
                    clicked_warkop_obj.get("Longitude"), "longitude"
                )
                gmaps_url = str(clicked_warkop_obj.get("Link_Google_Maps") or "").strip()
                if gmaps_url.casefold() in {"", "nan", "none"}:
                    gmaps_url = ""
                if not gmaps_url and math.isfinite(lat_val) and math.isfinite(lon_val):
                    gmaps_url = (
                        f"https://www.google.com/maps/search/?api=1&query="
                        f"{lat_val:.6f},{lon_val:.6f}"
                    )
                judul_titik = (
                    str(clicked_warkop_obj.get("Label_Titik") or "").strip()
                    or str(clicked_warkop_obj.get("Nama") or "").strip()
                    or "Titik Warkop"
                )
                koordinat_titik = (
                    str(clicked_warkop_obj.get("Koordinat_Str") or "").strip()
                    or (
                        f"{lat_val:.6f}, {lon_val:.6f}"
                        if math.isfinite(lat_val) and math.isfinite(lon_val)
                        else "-"
                    )
                )
                if gmaps_url:
                    clicked_warkop_info = (judul_titik, koordinat_titik, gmaps_url)
            elif isinstance(clicked_supervisi_obj, dict):
                lat_val = _normalize_map_coordinate(
                    clicked_supervisi_obj.get("Latitude"), "latitude"
                )
                lon_val = _normalize_map_coordinate(
                    clicked_supervisi_obj.get("Longitude"), "longitude"
                )
                gmaps_url = str(
                    clicked_supervisi_obj.get("Link_Google_Maps") or ""
                ).strip()
                if gmaps_url.casefold() in {"", "nan", "none"}:
                    gmaps_url = ""
                if not gmaps_url and math.isfinite(lat_val) and math.isfinite(lon_val):
                    gmaps_url = (
                        f"https://www.google.com/maps/search/?api=1&query="
                        f"{lat_val:.6f},{lon_val:.6f}"
                    )
                supervisor_name = str(
                    clicked_supervisi_obj.get("Nama_Supervisi") or "-"
                ).strip()
                warkop_name = str(
                    clicked_supervisi_obj.get("Warkop_LKK") or "-"
                ).strip()
                koordinat_titik = str(
                    clicked_supervisi_obj.get("Koordinat_Str") or "-"
                ).strip()
                if gmaps_url:
                    clicked_warkop_info = (
                        f"Supervisi {supervisor_name} • {warkop_name}",
                        koordinat_titik,
                        gmaps_url,
                    )
        else:
            st.info("Tidak ada layer untuk mode tampilan ini.")
    else:
        st.warning("Tidak ada layer yang bisa ditampilkan pada peta.")

    # ============================================================
    # MENU PILIHAN TITIK SPG, LINK GOOGLE MAPS & TABEL URUTAN
    # ============================================================
    if not df_filtered_map.empty:
        st.markdown("#### 🔗 Buka Titik di Google Maps")
        option_labels = df_filtered_map["Point_Option_Label"].tolist()
        option_map = dict(
            zip(
                df_filtered_map["Point_Option_Label"],
                df_filtered_map["Link_Google_Maps"],
            )
        )

        if st.session_state.get("peta_pilih_titik_gmap") not in option_map:
            st.session_state["peta_pilih_titik_gmap"] = option_labels[0]

        col_pick_gmap, col_btn_gmap = st.columns([0.65, 0.35])
        with col_pick_gmap:
            selected_point_label = st.selectbox(
                "Pilih titik kunjungan SPG",
                options=option_labels,
                key="peta_pilih_titik_gmap",
            )

        selected_rows = df_filtered_map[
            df_filtered_map["Point_Option_Label"] == selected_point_label
        ]
        selected_info = selected_rows.iloc[0] if not selected_rows.empty else None

        active_gmaps_url = str(option_map.get(selected_point_label) or "").strip()
        if not active_gmaps_url and selected_info is not None:
            lat_sel = _normalize_map_coordinate(
                selected_info.get("Latitude"), "latitude"
            )
            lon_sel = _normalize_map_coordinate(
                selected_info.get("Longitude"), "longitude"
            )
            if math.isfinite(lat_sel) and math.isfinite(lon_sel):
                active_gmaps_url = (
                    f"https://www.google.com/maps/search/?api=1&query="
                    f"{lat_sel:.6f},{lon_sel:.6f}"
                )

        with col_btn_gmap:
            st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
            if active_gmaps_url:
                st.link_button(
                    "📍 Buka Google Maps",
                    url=active_gmaps_url,
                    width="stretch",
                )


        selected_mask = df_filtered_map["Point_Option_Label"] == selected_point_label
        df_table_source = pd.concat(
            [
                df_filtered_map.loc[selected_mask],
                df_filtered_map.loc[~selected_mask],
            ],
            ignore_index=True,
        )

        df_urutan_view = df_table_source[
            [
                "Urutan",
                "Tanggal",
                "Jam_Label",
                "Promotor",
                "Nama_SPG",
                "Kota_Kab",
                "Kecamatan",
                "Warkop_LKK",
                "Brand_Rokok",
                "Jumlah_Bungkus",
                "Koordinat_Str",
                "Link_Google_Maps",
            ]
        ].rename(columns={"Jam_Label": "Jam", "Koordinat_Str": "Koordinat"})
        render_toggleable_dataframe(
            format_sales_table(df_urutan_view),
            state_key="view_tbl_map_urutan_kunjungan",
            title="Tabel Urutan Kunjungan & Koordinat",
            width="stretch",
            hide_index=True,
            column_config={
                "Link_Google_Maps": st.column_config.LinkColumn(
                    "Google Maps",
                    display_text="Buka Maps 📍",
                )
            },
        )

    if clicked_warkop_info is not None:
        w_judul, w_coord, w_url = clicked_warkop_info
        col_w_info, col_w_btn = st.columns([0.68, 0.32])
        with col_w_info:
            st.info(
                f"🏪 **Titik Warkop Dipilih:** {escape(w_judul)} (`{w_coord}`)"
            )
        with col_w_btn:
            st.link_button(
                "🗺️ Buka di Google Maps",
                url=w_url,
                width="stretch",
            )

    st.markdown("---")
    with st.container(border=True):
        st.markdown("### 🔎 Quick Search Warkop / LKK")
        st.caption("Ketik minimal 3 huruf untuk mencari dari master Warkop/LKK. Pilih hasil untuk melihat titik kuning pada peta.")
        query = st.text_input("Nama Warkop / LKK", key="peta_quick_search_warkop", placeholder="Minimal 3 huruf...").strip()
        if len(query) < 3:
            if st.session_state.pop("quick_master_point", None) is not None:
                st.rerun()
            st.info("Ketik minimal 3 huruf untuk melihat hasil.")
        else:
            master = load_master_lokasi_excel()
            matches = master[master["Nama Warkop / LKK"].str.contains(query, case=False, regex=False, na=False)].copy() if not master.empty else pd.DataFrame()
            if matches.empty:
                st.warning("Nama Warkop/LKK tidak ditemukan pada master.")
            else:
                matches = matches.head(100).reset_index(drop=True)
                labels = [f"{r['Nama Warkop / LKK']} | {r['Kecamatan']} | {r['Kota']} | #{i+1}" for i, r in matches.iterrows()]
                chosen = st.selectbox("Pilih Warkop/LKK", range(len(labels)), format_func=lambda i: labels[i], key="quick_search_master_choice")
                selected = matches.iloc[chosen]
                name = str(selected["Nama Warkop / LKK"]).strip()
                district = str(selected["Kecamatan"]).strip()
                geo_matches = df_warkop_search[
                    (df_warkop_search["Nama"].astype(str).str.strip().str.casefold() == name.casefold()) &
                    (df_warkop_search["Sektor"].astype(str).str.strip().str.casefold() == district.casefold())
                ] if not df_warkop_search.empty else pd.DataFrame()
                if len(geo_matches) != 1:
                    st.warning("Koordinat master tidak ditemukan atau ada beberapa titik dengan nama dan kecamatan yang sama. Periksa master.")
                else:
                    point = geo_matches.iloc[0]
                    lat = _normalize_map_coordinate(point.get("Latitude"), "latitude")
                    lon = _normalize_map_coordinate(point.get("Longitude"), "longitude")
                    if math.isfinite(lat) and math.isfinite(lon):
                        selected_point = {"Latitude": lat, "Longitude": lon, "Nama": name,
                                          "Sektor": district, "Tooltip_Text": f"🟡 Warkop/LKK: {name}"}
                        if st.session_state.get("quick_master_point") != selected_point:
                            st.session_state["quick_master_point"] = selected_point
                            st.rerun()
                        st.success(f"🟡 Titik {name} ditandai kuning pada peta utama di atas.")
                    else:
                        st.warning("Koordinat master belum valid.")


    with st.expander("⚠️ Daftar Anomali GPS (>100 meter)", expanded=False):
        st.caption("Pemeriksaan read-only. Jarak dihitung ke titik master yang cocok secara unik berdasarkan nama dan kecamatan. Tidak otomatis mengubah nilai SPG.")
        anomalies = _gps_anomaly_table(df_filtered_map, df_supervisi_map, df_warkop_search)
        if anomalies.empty:
            st.info("Tidak ada anomali terverifikasi dari pasangan data yang dapat dicocokkan. Data yang tidak cocok dengan master belum dinilai.")
        else:
            st.caption("Pilih Warkop/LKK untuk otomatis memilih seluruh catatan anomali terkait.")
            names = sorted(set(anomalies[["Warkop/LKK", "Kecamatan"]].drop_duplicates().itertuples(index=False, name=None)))
            options = [None] + names
            selected_warkop = st.selectbox(
                "Pilih Warkop/LKK anomali", options,
                format_func=lambda pair: "Semua Warkop/LKK (pilih manual)" if pair is None else f"{pair[0]} | {pair[1]}",
                key="gps_anomaly_warkop_choice")
            filtered_anomalies = anomalies.copy()
            if selected_warkop is not None:
                filtered_anomalies = anomalies[
                    (anomalies["Warkop/LKK"] == selected_warkop[0]) &
                    (anomalies["Kecamatan"] == selected_warkop[1])].copy()
                st.success(f"{len(filtered_anomalies)} catatan anomali terpilih otomatis.")
            view = filtered_anomalies.reset_index(drop=True).copy()
            view.insert(0, "Pilih", selected_warkop is not None)
            edited = st.data_editor(view, key="gps_anomaly_selection", hide_index=True,
                                    width="stretch", num_rows="fixed",
                                    disabled=[c for c in view.columns if c != "Pilih"],
                                    column_config={"Pilih": st.column_config.CheckboxColumn("Pilih", default=False)})
            st.download_button("Unduh daftar anomali CSV", anomalies.to_csv(index=False).encode("utf-8-sig"),
                               "anomali_gps.csv", "text/csv")
            selected = edited[edited["Pilih"].fillna(False)]
            if selected.empty:
                st.info("Centang satu atau beberapa baris untuk menampilkan peta anomali.")
            else:
                show_master = st.checkbox("🟡 Titik Warkop/LKK seharusnya", value=True, key="gps_show_master")
                show_spg = st.checkbox("🔵 Titik SPG saat transaksi", value=True, key="gps_show_spg")
                show_supervisor = st.checkbox("🟠 Titik Supervisi saat check-in", value=True, key="gps_show_supervisor")
                selected_keys = {(str(r["Warkop/LKK"]).strip().casefold(),
                                  str(r["Kecamatan"]).strip().casefold(), _map_date_key(r["Tanggal"]))
                                 for _, r in selected.iterrows()}
                records = []
                st.caption("Peta menampilkan semua titik SPG dan Supervisi pada Warkop dan tanggal terpilih, termasuk titik normal (≤100 m), selama koordinat tersedia.")
                def add_records(frame, source, name_field, district_field, color):
                    if frame.empty:
                        return
                    for _, r in frame.iterrows():
                        key = (str(r.get(name_field, "")).strip().casefold(),
                               str(r.get(district_field, "")).strip().casefold(), _map_date_key(r.get("Tanggal", "")))
                        if key not in selected_keys:
                            continue
                        lat = _normalize_map_coordinate(r.get("Latitude"), "latitude")
                        lon = _normalize_map_coordinate(r.get("Longitude"), "longitude")
                        if math.isfinite(lat) and math.isfinite(lon):
                            records.append({"Latitude": lat, "Longitude": lon, "Warna": color,
                                            "Label": f"{source}: {r.get(name_field, '')}"})
                if show_spg:
                    add_records(df_filtered_map, "SPG", "Warkop_LKK", "Kecamatan", [36, 116, 219, 235])
                if show_supervisor:
                    add_records(df_supervisi_map, "Supervisi", "Warkop_LKK", "Kecamatan", [245, 134, 52, 235])
                if show_master and not df_warkop_search.empty:
                    for name, district, _ in selected_keys:
                        candidates = df_warkop_search[
                            (df_warkop_search["Nama"].astype(str).str.strip().str.casefold() == name) &
                            (df_warkop_search["Sektor"].astype(str).str.strip().str.casefold() == district)]
                        if len(candidates) != 1:
                            continue
                        r = candidates.iloc[0]
                        lat = _normalize_map_coordinate(r.get("Latitude"), "latitude")
                        lon = _normalize_map_coordinate(r.get("Longitude"), "longitude")
                        if math.isfinite(lat) and math.isfinite(lon):
                            records.append({"Latitude": lat, "Longitude": lon, "Warna": [255, 215, 0, 255],
                                            "Label": f"Master Warkop/LKK: {r.get('Nama', '')}"})
                if records:
                    map_df = pd.DataFrame(records)
                    st.pydeck_chart(pdk.Deck(
                        map_style="road",
                        initial_view_state=pdk.ViewState(latitude=float(map_df["Latitude"].mean()),
                                                         longitude=float(map_df["Longitude"].mean()), zoom=12),
                        layers=[pdk.Layer("ScatterplotLayer", data=records,
                                          get_position=["Longitude", "Latitude"],
                                          get_fill_color="Warna", get_line_color=[20, 30, 50, 255],
                                          stroked=True, line_width_min_pixels=2,
                                          get_radius=4, radius_units="pixels", radius_min_pixels=3,
                                          radius_max_pixels=5, pickable=True)],
                        tooltip={"text": "{Label}"}), use_container_width=True)
                else:
                    st.warning("Tidak ada koordinat valid untuk kombinasi titik yang dicentang.")

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()
    # ============================================================
    # RENDER PETA — MODE: KUNJUNGAN / WARKOP / GABUNGAN
    # ============================================================
    if layers_list and (view_state is not None or features_gabungan):
        mode_tampilan = st.radio(
            "Tampilan peta",
            options=["Gabungan", "Kunjungan SPG", "Titik Warkop"],
            index=0,
            horizontal=True,
            key="peta_mode_tampilan",
        )

        def _layer_punya_field(layer, field):
            data = getattr(layer, "data", None)
            return (
                isinstance(layer, pdk.Layer)
                and isinstance(data, list)
                and data
                and isinstance(data[0], dict)
                and field in data[0]
            )

        layers_poligon = [
            lyr
            for lyr in layers_list
            if isinstance(getattr(lyr, "data", None), dict)
            and getattr(lyr, "data", {}).get("type") == "FeatureCollection"
        ]
        layers_kunjungan = layers_poligon + [
            lyr for lyr in layers_list if _layer_punya_field(lyr, "Urutan")
        ]
        layers_warkop = layers_poligon + [
            lyr for lyr in layers_list if _layer_punya_field(lyr, "Nama")
        ]
        layers_gabungan = layers_list

        deck_tooltip = {
            "text": "{Tooltip_Text}",
            "style": {
                "backgroundColor": "#0F172A",
                "color": "white",
                "whiteSpace": "pre-line",
                "maxWidth": "340px",
                "lineHeight": "1.45",
                "padding": "10px 12px",
            },
        }

        if mode_tampilan == "Kunjungan SPG":
            deck_layers = layers_kunjungan
        elif mode_tampilan == "Titik Warkop":
            deck_layers = layers_warkop
        else:
            deck_layers = layers_gabungan

        if deck_layers:
            if mode_tampilan == "Kunjungan SPG":
                view_dataframes = [df_filtered_map]
                pitch = 30
            elif mode_tampilan == "Titik Warkop":
                view_dataframes = [df_warkop_titik]
                pitch = 0
            else:
                view_dataframes = [df_filtered_map, df_warkop_titik]
                pitch = 20

            map_view = _calculate_map_view(view_dataframes, features_gabungan)
            if map_view is not None:
                center_lat, center_lon, zoom = map_view
                view_state = pdk.ViewState(
                    latitude=center_lat,
                    longitude=center_lon,
                    zoom=zoom,
                    pitch=pitch,
                )

            deck_map = pdk.Deck(
                layers=deck_layers,
                initial_view_state=view_state,
                tooltip=deck_tooltip,
            )
            chart_event = st.pydeck_chart(
                deck_map,
                on_select="rerun",
                selection_mode="single-object",
                key="admin_peta_interaktif",
            )
            st.write("DEBUG chart_event:", getattr(chart_event, "selection", None))

            clicked_spg_obj = None
            clicked_warkop_obj = None
            if chart_event and getattr(chart_event, "selection", None):
                objects_dict = chart_event.selection.get("objects", {})
                if isinstance(objects_dict, dict):
                    for obj in objects_dict.get("layer_titik_spg") or []:
                        if isinstance(obj, dict):
                            clicked_spg_obj = obj
                            break
                    if clicked_spg_obj is None:
                        for obj in objects_dict.get("layer_titik_warkop") or []:
                            if isinstance(obj, dict):
                                clicked_warkop_obj = obj
                                break

            if isinstance(clicked_spg_obj, dict):
                lat_val = _normalize_map_coordinate(
                    clicked_spg_obj.get("Latitude"), "latitude"
                )
                lon_val = _normalize_map_coordinate(
                    clicked_spg_obj.get("Longitude"), "longitude"
                )
                gmaps_url = str(clicked_spg_obj.get("Link_Google_Maps") or "").strip()
                if gmaps_url.casefold() in {"", "nan", "none"}:
                    gmaps_url = ""
                if not gmaps_url and math.isfinite(lat_val) and math.isfinite(lon_val):
                    gmaps_url = (
                        f"https://www.google.com/maps/search/?api=1&query="
                        f"{lat_val:.6f},{lon_val:.6f}"
                    )

                judul_titik = (
                    str(clicked_spg_obj.get("Point_Option_Label") or "").strip()
                    or str(clicked_spg_obj.get("Indikator_Titik") or "").strip()
                    or "Titik Kunjungan SPG"
                )
                koordinat_titik = (
                    str(clicked_spg_obj.get("Koordinat_Str") or "").strip()
                    or (
                        f"{lat_val:.6f}, {lon_val:.6f}"
                        if math.isfinite(lat_val) and math.isfinite(lon_val)
                        else "-"
                    )
                )

                if gmaps_url:
                    col_sel_info, col_sel_btn = st.columns([0.68, 0.32])
                    with col_sel_info:
                        st.success(
                            f"📍 **Titik Kunjungan SPG Dipilih:** {escape(judul_titik)} (`{koordinat_titik}`)"
                        )
                    with col_sel_btn:
                        st.link_button(
                            "🗺️ Buka di Google Maps",
                            url=gmaps_url,
                            width="stretch",
                        )

                # Sinkronkan pilihan dropdown & tabel ke titik SPG yang diklik
                if "df_filtered_map" in locals() and not df_filtered_map.empty:
                    option_labels = df_filtered_map["Point_Option_Label"].tolist()
                    matched_label = None
                    if judul_titik in option_labels:
                        matched_label = judul_titik
                    elif gmaps_url:
                        matched_rows = df_filtered_map[
                            df_filtered_map["Link_Google_Maps"].astype(str).str.strip()
                            == gmaps_url
                        ]
                        if not matched_rows.empty:
                            matched_label = str(
                                matched_rows.iloc[0]["Point_Option_Label"]
                            )
                    if (
                        matched_label
                        and st.session_state.get("peta_pilih_titik_gmap") != matched_label
                    ):
                        st.session_state["peta_pilih_titik_gmap"] = matched_label


            elif isinstance(clicked_warkop_obj, dict):
                lat_val = _normalize_map_coordinate(
                    clicked_warkop_obj.get("Latitude"), "latitude"
                )
                lon_val = _normalize_map_coordinate(
                    clicked_warkop_obj.get("Longitude"), "longitude"
                )
                gmaps_url = str(clicked_warkop_obj.get("Link_Google_Maps") or "").strip()
                if gmaps_url.casefold() in {"", "nan", "none"}:
                    gmaps_url = ""
                if not gmaps_url and math.isfinite(lat_val) and math.isfinite(lon_val):
                    gmaps_url = (
                        f"https://www.google.com/maps/search/?api=1&query="
                        f"{lat_val:.6f},{lon_val:.6f}"
                    )
                judul_titik = (
                    str(clicked_warkop_obj.get("Label_Titik") or "").strip()
                    or str(clicked_warkop_obj.get("Nama") or "").strip()
                    or "Titik Warkop"
                )
                koordinat_titik = (
                    str(clicked_warkop_obj.get("Koordinat_Str") or "").strip()
                    or (
                        f"{lat_val:.6f}, {lon_val:.6f}"
                        if math.isfinite(lat_val) and math.isfinite(lon_val)
                        else "-"
                    )
                )
                if gmaps_url:
                    col_sel_info, col_sel_btn = st.columns([0.68, 0.32])
                    with col_sel_info:
                        st.info(
                            f"🏪 **Titik Warkop Dipilih:** {escape(judul_titik)} (`{koordinat_titik}`)"
                        )
                    with col_sel_btn:
                        st.link_button(
                            "🗺️ Buka di Google Maps",
                            url=gmaps_url,
                            width="stretch",
                        )
            else:
                st.caption(
                    "💡 Arahkan kursor (*hover*) untuk melihat detail, lalu **klik titik SPG di peta** "
                    "untuk memunculkan link **Google Maps**."
                )                        

        else:
            st.info("Tidak ada layer untuk mode tampilan ini.")
    else:
        st.warning("Tidak ada layer yang bisa ditampilkan pada peta.")

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()

# ====================================================
# ADMIN: PEMERIKSAAN DAN PENGELOLAAN LAPORAN MASUK
# ====================================================
# Source: pages/admin/records.py
def _row_snapshot(row):
    return tuple("" if pd.isna(value) else str(value) for value in row.tolist())


def _apply_record_edit(dataframe, row_index, edited_row):
    updated = dataframe.copy()
    for column in dataframe.columns:
        updated.at[row_index, column] = edited_row[column]
    return updated


def _delete_record(dataframe, row_index, expected_snapshot):
    if row_index not in dataframe.index:
        return None
    if _row_snapshot(dataframe.loc[row_index]) != expected_snapshot:
        return None
    return dataframe.drop(index=row_index).reset_index(drop=True)


def _record_label(dataframe, row_index, columns):
    row = dataframe.loc[row_index]
    details = [
        str(row.get(column, "")).strip()
        for column in columns
        if str(row.get(column, "")).strip()
    ]
    return f"Baris {row_index + 1} · {' · '.join(details)}"


def _filter_sales_records(
    dataframe,
    selected_date=None,
    selected_team=None,
    recent_days=None,
    today=None,
):
    filtered = dataframe
    if recent_days is not None:
        if "Waktu" not in filtered.columns:
            return filtered.iloc[0:0]
        current_date = today or (datetime.utcnow() + timedelta(hours=7)).date()
        first_date = current_date - timedelta(days=max(int(recent_days), 1) - 1)
        timestamps = _parse_waktu_series(filtered["Waktu"])
        transaction_dates = timestamps.dt.date
        filtered = filtered.loc[
            transaction_dates.between(first_date, current_date)
        ]
    if selected_date and selected_date != "Semua tanggal" and "Waktu" in filtered.columns:
        timestamps = _parse_waktu_series(filtered["Waktu"])
        filtered = filtered.loc[
            timestamps.dt.strftime("%Y-%m-%d") == selected_date
        ]
    if selected_team and selected_team != "Semua team" and "Promotor" in filtered.columns:
        filtered = filtered.loc[
            filtered["Promotor"].fillna("").astype(str).str.strip() == selected_team
        ]
    return filtered


def _render_record_manager(
    title,
    key,
    load_records,
    save_records,
    label_columns,
    filter_sales=False,
):
    records = load_records().reset_index(drop=True)
    if records.empty:
        st.info("Belum ada data untuk dikelola.")
        return

    filtered_records = records
    if filter_sales:
        filtered_records = _filter_sales_records(records, recent_days=7)
        if filtered_records.empty:
            st.info("Tidak ada transaksi SPG dalam 7 hari terakhir.")
            return

        date_options = []
        if "Waktu" in filtered_records.columns:
            timestamps = _parse_waktu_series(filtered_records["Waktu"])
            date_options = sorted(
                timestamps.dropna().dt.strftime("%Y-%m-%d").unique().tolist(),
                reverse=True,
            )
        team_options = (
            sorted(
                filtered_records["Promotor"]
                .dropna()
                .astype(str)
                .str.strip()
                .loc[lambda values: values.ne("")]
                .unique()
                .tolist(),
                key=str.casefold,
            )
            if "Promotor" in records.columns
            else []
        )
        date_filter_key = f"{key}_date_filter"
        team_filter_key = f"{key}_team_filter"
        if st.session_state.get(date_filter_key) not in [
            "Semua tanggal",
            *date_options,
        ]:
            st.session_state.pop(date_filter_key, None)
        if st.session_state.get(team_filter_key) not in [
            "Semua team",
            *team_options,
        ]:
            st.session_state.pop(team_filter_key, None)
        date_col, team_col = st.columns(2)
        with date_col:
            selected_date = st.selectbox(
                "Filter tanggal transaksi",
                options=["Semua tanggal", *date_options],
                format_func=lambda value: (
                    value
                    if value == "Semua tanggal"
                    else date.fromisoformat(value).strftime("%d-%m-%Y")
                ),
                key=date_filter_key,
            )
        with team_col:
            selected_team = st.selectbox(
                "Filter team",
                options=["Semua team", *team_options],
                key=team_filter_key,
            )
        filtered_records = _filter_sales_records(
            records,
            selected_date=selected_date,
            selected_team=selected_team,
            recent_days=7,
        )

    search = st.text_input(
        "Cari data",
        key=f"{key}_search",
        placeholder="Cari tanggal, team, SPG, merek, atau informasi lainnya",
    )
    if search.strip():
        matches = records.astype(str).apply(
            lambda column: column.str.contains(search.strip(), case=False, regex=False)
        )
        search_records = records[matches.any(axis=1)]
        filtered_records = filtered_records.loc[
            filtered_records.index.intersection(search_records.index)
        ]

    if filtered_records.empty:
        st.info("Tidak ada data yang cocok dengan pencarian.")
        return

    st.caption(f"{len(filtered_records)} data ditemukan. Pilih satu data untuk diedit atau dihapus.")
    paged_records = paginate_dataframe(filtered_records, f"{key}_records")
    selection_key = f"{key}_selected"
    if st.session_state.get(selection_key) not in paged_records.index:
        st.session_state.pop(selection_key, None)
    selected_index = st.selectbox(
        "Pilih data",
        options=paged_records.index.tolist(),
        format_func=lambda index: _record_label(records, index, label_columns),
        key=selection_key,
    )
    st.dataframe(paged_records, width="stretch", hide_index=True)

    pending_key = f"{key}_pending_delete"
    selected_row = records.loc[selected_index]
    selected_snapshot = _row_snapshot(selected_row)
    with st.form(key=f"{key}_edit_form_{selected_index}"):
        edited = st.data_editor(
            records.loc[[selected_index], records.columns],
            hide_index=True,
            num_rows="fixed",
            width="stretch",
            key=f"{key}_editor_{selected_index}",
        )
        save_clicked = st.form_submit_button("💾 Simpan perubahan", type="primary")

    if save_clicked:
        if len(edited) != 1:
            st.error("Perubahan tidak disimpan karena baris yang diedit tidak valid.")
        else:
            updated = _apply_record_edit(records, selected_index, edited.iloc[0])
            save_records(updated)
            st.success(f"Perubahan pada {title.lower()} berhasil disimpan.")
            st.rerun()

    if st.button("🗑️ Hapus data terpilih", key=f"{key}_delete_{selected_index}"):
        st.session_state[pending_key] = {
            "row_index": selected_index,
            "snapshot": selected_snapshot,
            "label": _record_label(records, selected_index, label_columns),
        }

    pending_delete = st.session_state.get(pending_key)
    if pending_delete:
        st.warning(f"Yakin ingin menghapus permanen: **{pending_delete['label']}**?")
        confirm_col, cancel_col = st.columns(2)
        with confirm_col:
            confirm_delete = st.button(
                "Ya, hapus permanen",
                type="primary",
                key=f"{key}_confirm_delete",
            )
        with cancel_col:
            cancel_delete = st.button("Batalkan", key=f"{key}_cancel_delete")

        if cancel_delete:
            del st.session_state[pending_key]
            st.rerun()
        if confirm_delete:
            latest_records = load_records().reset_index(drop=True)
            reduced_records = _delete_record(
                latest_records,
                pending_delete["row_index"],
                pending_delete["snapshot"],
            )
            if reduced_records is None:
                del st.session_state[pending_key]
                st.error("Data sudah berubah sejak dipilih. Muat ulang lalu pilih kembali.")
            else:
                save_records(reduced_records)
                del st.session_state[pending_key]
                st.success(f"{title} berhasil dihapus.")
                st.rerun()


def render_admin_records():
    st.markdown("## 🧾 Edit & Hapus Transaksi dan Laporan")
    st.caption("Pilih data untuk memperbarui isinya atau menghapusnya secara permanen.")

    spg_tab, supervisi_tab = st.tabs(["Transaksi Penjualan SPG", "Laporan Supervisi"])
    with spg_tab:
        st.markdown("#### Transaksi Penjualan SPG")
        st.caption("Daftar edit hanya menampilkan transaksi dari 7 hari terakhir.")
        _render_record_manager(
            "transaksi penjualan SPG",
            "admin_spg_records",
            load_database,
            save_database,
            ["Waktu", "Promotor", "Nama_SPG", "Brand_Rokok", "Nama_Konsumen"],
            filter_sales=True,
        )

    with supervisi_tab:
        st.markdown("#### Laporan Supervisi")
        _render_record_manager(
            "laporan supervisi",
            "admin_supervisi_records",
            load_supervisi_database,
            save_supervisi_database,
            ["Waktu", "Promotor", "Kecamatan", "Warkop_LKK"],
        )

    st.stop()

# ====================================================
# ADMIN: ENTRY DAN MONITORING JADWAL SPG
# ====================================================
# Source: pages/admin/schedule.py
def render_admin_schedule():
    st.markdown("## 📅 Entry & Monitoring Jadwal SPG (Kecamatan, Team & Tanggal)")
    watch_schedule_files_for_auto_backup()
    render_schedule_entry()
    watch_schedule_files_for_auto_backup()
    st.stop()


EXCLUDED_EVALUATION_TEAM_KEYWORDS = ("forte",)


def _is_excluded_evaluation_team(team_name) -> bool:
    """Team yang dikeluarkan dari leaderboard & penilaian SPG (omset maupun target)."""
    label = str(team_name or "").casefold()
    return any(keyword in label for keyword in EXCLUDED_EVALUATION_TEAM_KEYWORDS)


def _custom_week_ending(value):
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    from operational_calendar import operational_week
    return operational_week(parsed)[1]


def _get_spg_schedule_data():
    shift_days = {}
    shift_targets = {}
    for key, record in load_details().items():
        if not isinstance(record, dict):
            continue
        if _is_excluded_evaluation_team(record.get("team", "")):
            continue
        date_value = record.get("tanggal") or str(key).split("|", 1)[0]
        parsed_date = pd.to_datetime(date_value, errors="coerce")
        if pd.isna(parsed_date):
            continue
        work_date = parsed_date.date()
        week_ending = _custom_week_ending(work_date)
        if week_ending is None:
            continue
        brands = record.get("brands")
        if not isinstance(brands, list) or not brands:
            brands = brands_for_team(record.get("team", ""))
        brand_names = []
        for raw_brand in brands:
            if pd.isna(raw_brand):
                continue
            brand = str(raw_brand).strip()
            if brand and brand.casefold() not in {"-", "nan", "none"}:
                brand_names.append(brand)

        for field in ("spg_1", "spg_2"):
            raw_name = record.get(field, "")
            if pd.isna(raw_name):
                continue
            name = str(raw_name).strip()
            if name.casefold() in {"", "-", "nan", "none"}:
                continue
            spg_key = " ".join(name.casefold().split())
            day_key = (spg_key, work_date)
            shift_days.setdefault(
                day_key,
                {
                    "SPG_Key": spg_key,
                    "Nama_SPG": name,
                    "Minggu_Akhir": week_ending,
                    "Tanggal": work_date,
                },
            )
            for brand in brand_names:
                brand_key = normalize_brand_key(brand)
                target_group = get_brand_target_rule(brand).get("group")
                if target_group == "Black_Siro_Kuro":
                    target_group = "Black_Matcha"
                # Apel & Apel Royal digabung 1 grup (target 50 SPG/hari).
                target_label_key = (
                    f"GRP::{target_group}"
                    if target_group
                    else f"BRD::{brand_key}"
                )
                target_key = (spg_key, work_date, target_label_key)
                try:
                    target_spg = max(
                        0,
                        float(
                            _get_spg_target_for_brand(brand, default_val=25)
                        ),
                    )
                except (TypeError, ValueError):
                    target_spg = 0
                shift_targets[target_key] = max(
                    shift_targets.get(target_key, 0),
                    target_spg,
                )

    shift_day_columns = [
        "SPG_Key",
        "Nama_SPG",
        "Minggu_Akhir",
        "Tanggal",
    ]
    target_columns = ["SPG_Key", "Tanggal", "Target_SPG"]
    if not shift_days:
        scheduled_days = pd.DataFrame(
            columns=[*shift_day_columns, "Target_SPG", "Target_Per_Group"]
        )
        weekly_shifts = pd.DataFrame(
            columns=["Minggu_Akhir", "SPG_Key", "Nama_SPG", "Jumlah_Shift"]
        )
        return scheduled_days, weekly_shifts

    scheduled_days = pd.DataFrame(shift_days.values())
    target_rows = [
        {
            "SPG_Key": spg_key,
            "Tanggal": work_date,
            "Target_Group_Key": target_group_key,
            "Target_SPG": target,
        }
        for (spg_key, work_date, target_group_key), target in shift_targets.items()
    ]
    target_by_day = pd.DataFrame(target_rows, columns=target_columns)
    target_per_group = {}
    target_per_brand = {}
    for row in target_rows:
        day_key = (row["SPG_Key"], row["Tanggal"])
        target_per_group.setdefault(day_key, {})[row["Target_Group_Key"]] = row[
            "Target_SPG"
        ]
        target_key = row["Target_Group_Key"]
        if target_key.startswith("BRD::"):
            target_per_brand.setdefault(day_key, {})[
                target_key.removeprefix("BRD::")
            ] = row["Target_SPG"]
    if not target_by_day.empty:
        target_by_day = target_by_day.groupby(
            ["SPG_Key", "Tanggal"], as_index=False
        )["Target_SPG"].sum()
        scheduled_days = scheduled_days.merge(
            target_by_day,
            on=["SPG_Key", "Tanggal"],
            how="left",
        )
    else:
        scheduled_days["Target_SPG"] = 0
    scheduled_days["Target_SPG"] = scheduled_days["Target_SPG"].fillna(0)
    scheduled_days["Target_Per_Group"] = [
        target_per_group.get((row["SPG_Key"], row["Tanggal"]), {})
        for _, row in scheduled_days.iterrows()
    ]
    scheduled_days["Target_Per_Brand"] = [
        target_per_brand.get((row["SPG_Key"], row["Tanggal"]), {})
        for _, row in scheduled_days.iterrows()
    ]

    weekly_shifts = (
        scheduled_days.groupby(
            ["Minggu_Akhir", "SPG_Key"], as_index=False
        )
        .agg(
            Nama_SPG=("Nama_SPG", "first"),
            Jumlah_Shift=("Tanggal", "nunique"),
        )[["Minggu_Akhir", "SPG_Key", "Nama_SPG", "Jumlah_Shift"]]
    )
    return scheduled_days, weekly_shifts


# Bobot penilaian leaderboard per kata kunci nama team (target kecil -> bobot setengah).
LEADERBOARD_TEAM_WEIGHTS = {"shamrock": 0.5}


def _leaderboard_team_weight(team_name) -> float:
    label = str(team_name or "").casefold()
    for keyword, weight in LEADERBOARD_TEAM_WEIGHTS.items():
        if keyword in label:
            return weight
    return 1.0


def _compute_spg_date_range_leaderboard(
    sales,
    scheduled_days,
    start_date,
    end_date,
    selected_spg_keys=None,
):
    """Leaderboard SPG dengan aturan yang sama seperti Evaluasi Personal › Target per SPG.

    - Berbasis penjualan: hari dihitung hanya bila SPG punya penjualan pada hari itu
      (sampai hari ini; tanggal mendatang tidak dihitung).
    - Target per hari = jumlah target_spg dari grup/brand unik yang dijual hari itu
      (brand satu grup dihitung sekali); brand tanpa aturan memakai default 40.
    - Realisasi = total bungkus SPG pada rentang tanggal (team Forte sudah dikeluarkan).
    Jadwal hanya dipakai untuk tabel "Jumlah Shift SPG per Minggu".
    """
    empty_weekly = pd.DataFrame(
        columns=["Minggu_Akhir", "SPG_Key", "Nama_SPG", "Jumlah_Shift"]
    )
    today = (datetime.utcnow() + timedelta(hours=7)).date()
    if selected_spg_keys is not None:
        selected_spg_keys = set(selected_spg_keys)

    # --- tabel shift per minggu (berbasis jadwal, sampai hari ini) ---
    weekly_shifts = empty_weekly
    if scheduled_days is not None and not scheduled_days.empty:
        selected_days = scheduled_days[
            scheduled_days["Tanggal"].between(start_date, end_date)
            & (scheduled_days["Tanggal"] <= today)
        ].copy()
        if selected_spg_keys is not None:
            selected_days = selected_days[
                selected_days["SPG_Key"].isin(selected_spg_keys)
            ]
        # Jadwal tanpa omset positif diabaikan dalam hitungan shift leaderboard.
        if sales is not None and not sales.empty:
            active = sales.loc[pd.to_numeric(sales["Jumlah_Bungkus"], errors="coerce").fillna(0) > 0,
                               ["SPG_Key", "Tanggal"]].drop_duplicates()
            selected_days = selected_days.merge(active, on=["SPG_Key", "Tanggal"], how="inner")
        else:
            selected_days = selected_days.iloc[0:0]
        if not selected_days.empty:
            weekly_shifts = (
                selected_days.groupby(["Minggu_Akhir", "SPG_Key"], as_index=False)
                .agg(
                    Nama_SPG=("Nama_SPG", "first"),
                    Jumlah_Shift=("Tanggal", "nunique"),
                )[["Minggu_Akhir", "SPG_Key", "Nama_SPG", "Jumlah_Shift"]]
            )

    # --- penilaian berbasis penjualan ---
    if sales is None or sales.empty:
        return pd.DataFrame(), weekly_shifts, pd.DataFrame()
    period_sales = sales[
        sales["Tanggal"].notna()
        & (sales["Tanggal"] >= start_date)
        & (sales["Tanggal"] <= end_date)
        & (sales["Tanggal"] <= today)
    ].copy()
    if selected_spg_keys is not None:
        period_sales = period_sales[period_sales["SPG_Key"].isin(selected_spg_keys)]
    # Hari dihitung hanya jika total bungkus SPG pada hari tersebut positif.
    if not period_sales.empty:
        totals = period_sales.groupby(["SPG_Key", "Tanggal"], as_index=False)["Jumlah_Bungkus"].sum()
        valid = totals.loc[totals["Jumlah_Bungkus"] > 0, ["SPG_Key", "Tanggal"]]
        period_sales = period_sales.merge(valid, on=["SPG_Key", "Tanggal"], how="inner")
    if period_sales.empty:
        return pd.DataFrame(), weekly_shifts, pd.DataFrame()

    if "Promotor" in period_sales.columns:
        period_sales["_Bobot"] = period_sales["Promotor"].map(_leaderboard_team_weight)
    else:
        period_sales["_Bobot"] = 1.0
    period_sales["_Bungkus_W"] = period_sales["Jumlah_Bungkus"] * period_sales["_Bobot"]
    period_sales["_Omset_W"] = period_sales["Omset_Rp"] * period_sales["_Bobot"]

    target_lookup = {}
    for brand in period_sales["Brand_Rokok"].dropna().astype(str).str.strip().unique():
        rule = get_brand_target_rule(brand)
        group = rule.get("group")
        if group == "Black_Siro_Kuro":
            group = "Black_Matcha"
        key = f"GRP::{group}" if group else f"BRD::{normalize_brand_key(brand)}"
        try:
            target = max(0.0, float(_get_spg_target_for_brand(brand, default_val=40)))
        except (TypeError, ValueError):
            target = 0.0
        target_lookup[brand] = (key, target)
    brand_clean = period_sales["Brand_Rokok"].astype(str).str.strip()
    period_sales["_Target_Key"] = brand_clean.map(
        lambda b: target_lookup.get(b, (f"BRD::{b.casefold()}", 0.0))[0]
    )
    period_sales["_Target_Value"] = brand_clean.map(
        lambda b: target_lookup.get(b, ("", 0.0))[1]
    )
    period_sales["_Target_Weighted"] = period_sales["_Target_Value"] * period_sales["_Bobot"]

    per_day_group = (
        period_sales.groupby(["SPG_Key", "Tanggal", "_Target_Key"], as_index=False)[
            ["_Target_Value", "_Target_Weighted"]
        ].max()
    )
    per_day = per_day_group.groupby(["SPG_Key", "Tanggal"], as_index=False)[
        ["_Target_Value", "_Target_Weighted"]
    ].sum()
    scheduled_targets = per_day.groupby("SPG_Key", as_index=False).agg(
        Target_SPG=("_Target_Value", "sum"),
        Target_Dinilai=("_Target_Weighted", "sum"),
        Hari_Berjadwal=("Tanggal", "nunique"),
    )
    sales_totals = period_sales.groupby("SPG_Key", as_index=False).agg(
        Nama_SPG=("Nama_SPG", "first"),
        Minggu_Berjadwal=("Minggu_Akhir", "nunique"),
        Omset_Bungkus=("Jumlah_Bungkus", "sum"),
        Bungkus_Dinilai=("_Bungkus_W", "sum"),
        Omset_Rp=("Omset_Rp", "sum"),
        Konsumen_Beli=("Nama_Konsumen", "count"),
    )
    performance = sales_totals.merge(scheduled_targets, on="SPG_Key", how="left")
    performance["Target_Pencapaian"] = performance["Target_SPG"].fillna(0)
    for column in ("Hari_Berjadwal", "Target_SPG", "Omset_Bungkus", "Omset_Rp", "Konsumen_Beli"):
        performance[column] = performance[column].fillna(0)
    performance["Target_Dinilai"] = performance["Target_Dinilai"].fillna(0)
    # Nilai capaian memakai bobot (Shamrock 0,5); angka target & bungkus yang ditampilkan tetap aktual.
    performance["Pencapaian_Target_Persen"] = (
        performance["Bungkus_Dinilai"]
        .div(performance["Target_Dinilai"].where(performance["Target_Dinilai"] > 0))
        .mul(100)
        .fillna(0)
    )

    # Skor target 40, produktivitas 20, konsistensi 20, kualitas 20.
    ratio = performance["Pencapaian_Target_Persen"].clip(lower=0).div(100).clip(upper=1)
    performance["Poin_Target"] = (40 * ratio).round(2)
    # Produktivitas murni = total bungkus / jumlah hari beromset positif.
    # Pembanding = rata-rata bungkus/hari semua SPG beromset pada periode yang sama.
    # Tidak memakai pencapaian target lagi; nilai maksimal 20.
    performance["Bungkus_Per_Hari"] = (
        pd.to_numeric(performance["Omset_Bungkus"], errors="coerce")
        .div(pd.to_numeric(performance["Hari_Berjadwal"], errors="coerce").where(
            pd.to_numeric(performance["Hari_Berjadwal"], errors="coerce") > 0
        ))).fillna(0)
    produktivitas_rata2 = float(performance.loc[
        performance["Bungkus_Per_Hari"] > 0, "Bungkus_Per_Hari"
    ].mean()) if (performance["Bungkus_Per_Hari"] > 0).any() else 0.0
    performance["Poin_Produktivitas"] = (
        20 * performance["Bungkus_Per_Hari"].div(produktivitas_rata2).clip(upper=1)
        if produktivitas_rata2 > 0 else pd.Series(0.0, index=performance.index)
    ).round(2)
    actual_days = period_sales.groupby(["SPG_Key", "Tanggal"], as_index=False)["Jumlah_Bungkus"].sum()
    day_scores = actual_days.merge(per_day[["SPG_Key", "Tanggal", "_Target_Value"]], on=["SPG_Key", "Tanggal"], how="left")
    day_scores["_Lolos"] = ((day_scores["_Target_Value"] > 0) &
        (day_scores["Jumlah_Bungkus"] >= 0.8 * day_scores["_Target_Value"]))
    consistency = day_scores.groupby("SPG_Key")["_Lolos"].mean()
    performance["Poin_Konsistensi"] = (20 * performance["SPG_Key"].map(consistency).fillna(0)).round(2)
    # Validitas per transaksi: 10 poin data wajib (Range_Umur dan BUMO),
    # 10 poin jarak GPS transaksi ke koordinat MASTER LKK yang tepat.
    # Jika master hilang/ambigu atau koordinat tidak tersedia, GPS belum terverifikasi (0).
    def _present(value):
        return pd.notna(value) and str(value).strip().casefold() not in {
            "", "nan", "none", "null", "-", "belum diisi", "tidak ada", "n/a"
        }

    def _coordinate(value, limit):
        try:
            v = float(str(value).strip().replace(",", "."))
            return v if math.isfinite(v) and -limit <= v <= limit else None
        except (TypeError, ValueError):
            return None

    def _haversine_m(lat1, lon1, lat2, lon2):
        r1, r2 = math.radians(lat1), math.radians(lat2)
        dr = r2 - r1
        dl = math.radians(lon2 - lon1)
        a = math.sin(dr / 2) ** 2 + math.cos(r1) * math.cos(r2) * math.sin(dl / 2) ** 2
        return 6371000.0 * 2 * math.asin(min(1.0, math.sqrt(a)))

    def _key(value):
        return " ".join(str(value).strip().casefold().split()) if _present(value) else ""

    master = load_master_lokasi_excel()
    master_lookup = {}
    if not master.empty and {"Nama Warkop / LKK", "Kecamatan", "Latitude", "Longitude"}.issubset(master.columns):
        for _, m in master.iterrows():
            lat_m = _coordinate(m.get("Latitude"), 90)
            lon_m = _coordinate(m.get("Longitude"), 180)
            if lat_m is None or lon_m is None or (lat_m == 0 and lon_m == 0):
                continue
            k = (_key(m.get("Nama Warkop / LKK")), _key(m.get("Kecamatan")))
            if all(k):
                master_lookup.setdefault(k, set()).add((lat_m, lon_m))

    quality_values = []
    for _, tx in period_sales.iterrows():
        age = tx.get("Range_Umur", tx.get("Usia"))
        bumo = tx.get("Rokok_Asal_BUMO")
        required_score = 5.0 * _present(age) + 5.0 * _present(bumo)
        gps_score = 0.0
        tx_lat = _coordinate(tx.get("Latitude"), 90)
        tx_lon = _coordinate(tx.get("Longitude"), 180)
        k = (_key(tx.get("Warkop_LKK")), _key(tx.get("Kecamatan")))
        coords = master_lookup.get(k, set())
        if (tx_lat is not None and tx_lon is not None and
                (tx_lat != 0 or tx_lon != 0) and len(coords) == 1):
            lat_m, lon_m = next(iter(coords))
            distance = _haversine_m(tx_lat, tx_lon, lat_m, lon_m)
            # <=100m penuh; 100-200m turun linear; >200m nol.
            gps_score = 10.0 if distance <= 100 else max(0.0, 10.0 * (200.0 - distance) / 100.0)
        quality_values.append(required_score + gps_score)
    quality = pd.Series(quality_values, index=period_sales.index, dtype=float)
    quality_spg = pd.DataFrame({"SPG_Key": period_sales["SPG_Key"], "quality": quality}).groupby("SPG_Key")["quality"].mean()
    performance["Poin_Validitas"] = performance["SPG_Key"].map(quality_spg).fillna(0).round(2)
    performance["Skor_Total"] = performance[["Poin_Target", "Poin_Produktivitas", "Poin_Konsistensi", "Poin_Validitas"]].sum(axis=1).round(2)
    ranking = performance.sort_values(
        ["Skor_Total", "Pencapaian_Target_Persen", "Omset_Bungkus", "Nama_SPG"],
        ascending=[False, False, False, True],
    ).reset_index(drop=True)
    ranking.insert(0, "Peringkat", range(1, len(ranking) + 1))

    # Rincian per SPG per hari (untuk audit target): brand dijual, target hari, bungkus.
    detail = (
        period_sales.groupby(["SPG_Key", "Tanggal"], as_index=False)
        .agg(
            Nama_SPG=("Nama_SPG", "first"),
            Brand_Dijual=(
                "Brand_Rokok",
                lambda v: ", ".join(sorted({str(x).strip() for x in v if str(x).strip()})),
            ),
            Bungkus=("Jumlah_Bungkus", "sum"),
            Bobot=("_Bobot", "min"),
        )
        .merge(
            per_day[["SPG_Key", "Tanggal", "_Target_Value"]].rename(
                columns={"_Target_Value": "Target_Hari"}
            ),
            on=["SPG_Key", "Tanggal"],
            how="left",
        )
        .sort_values(["Nama_SPG", "Tanggal"])
        .reset_index(drop=True)
    )
    return ranking, weekly_shifts, detail


def _build_spg_date_range_leaderboard(
    sales,
    scheduled_days,
    start_date,
    end_date,
    selected_spg_keys=None,
):
    ranking, weekly_shifts, _ = _compute_spg_date_range_leaderboard(
        sales, scheduled_days, start_date, end_date, selected_spg_keys
    )
    return ranking, weekly_shifts


def _build_spg_sales_schedule_crosscheck(
    sales: pd.DataFrame,
    schedule_details: dict,
    schedule_slots: list[dict],
    harga_map: dict | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    sales_columns = [
        "Tanggal",
        "Team",
        "Nama SPG",
        "SPG Terjadwal",
        "Omset (bungkus)",
        "Omset (Rp)",
        "Jumlah Transaksi",
        "Keterangan",
    ]
    scheduled_columns = [
        "Tanggal",
        "Team",
        "Nama SPG",
        "Omset (bungkus)",
        "Omset (Rp)",
        "Jumlah Transaksi",
        "Keterangan",
    ]
    if sales is None or sales.empty:
        sales_work = pd.DataFrame(
            columns=["Tanggal_Date", "Promotor", "Nama_SPG", "Jumlah_Bungkus"]
        )
    else:
        sales_work = sales.copy()

    details_by_assignment = {}
    for assignment_key_value, record in (schedule_details or {}).items():
        if not isinstance(record, dict):
            continue
        date_key = _map_date_key(
            record.get("tanggal") or str(assignment_key_value).split("|", 1)[0]
        )
        key_parts = str(assignment_key_value).split("|")
        city = normalize_text(record.get("kota", ""))
        district = normalize_text(record.get("kecamatan", ""))
        if len(key_parts) >= 3:
            city = city or key_parts[1]
            district = district or key_parts[2]
        if not date_key:
            continue
        details_by_assignment.setdefault(
            (
                date_key,
                _normalize_district_key(city),
                _normalize_district_key(district),
            ),
            record,
        )

    today_key = (datetime.utcnow() + timedelta(hours=7)).strftime("%Y-%m-%d")
    scheduled_roster = {}
    scheduled_team_labels = {}
    for slot in schedule_slots:
        if not isinstance(slot, dict):
            continue
        date_key = _map_date_key(slot.get("tanggal"))
        team = normalize_text(slot.get("team", ""))
        team_key = " ".join(team.casefold().split())
        if not date_key or date_key > today_key or not team_key:
            continue
        roster_key = (team_key, date_key)
        scheduled_team_labels.setdefault(roster_key, team)
        roster_names = scheduled_roster.setdefault(roster_key, {})
        detail = details_by_assignment.get(
            (
                date_key,
                _normalize_district_key(slot.get("kota", "")),
                _normalize_district_key(
                    normalize_text(slot.get("kecamatan", ""))
                ),
            ),
            {},
        )
        for field in ("spg_1", "spg_2"):
            name = normalize_text(detail.get(field, ""))
            name_key = " ".join(name.casefold().split())
            if name_key and name_key not in {"-", "nan", "none"}:
                roster_names.setdefault(name_key, name)

    if "Tanggal_Date" in sales_work.columns:
        sales_work["_Crosscheck_Date"] = sales_work["Tanggal_Date"].map(_map_date_key)
    elif "Tanggal" in sales_work.columns:
        sales_work["_Crosscheck_Date"] = sales_work["Tanggal"].map(_map_date_key)
    elif "Waktu" in sales_work.columns:
        sales_work["_Crosscheck_Date"] = sales_work["Waktu"].map(_map_date_key)
    else:
        sales_work["_Crosscheck_Date"] = ""

    required_columns = {"Promotor", "Nama_SPG", "Jumlah_Bungkus"}
    if not required_columns.issubset(sales_work.columns):
        sales_work = pd.DataFrame(
            columns=[
                "_Crosscheck_Date",
                "Promotor",
                "Nama_SPG",
                "Jumlah_Bungkus",
            ]
        )
    if not sales_work.empty:
        work = sales_work.copy()
    else:
        work = pd.DataFrame(
            columns=[
                "_Crosscheck_Date",
                "Promotor",
                "Nama_SPG",
                "Jumlah_Bungkus",
            ]
        )
    work["_Crosscheck_Team"] = work["Promotor"].map(normalize_text)
    work["_Crosscheck_Team_Key"] = work["_Crosscheck_Team"].map(
        lambda value: " ".join(value.casefold().split())
    )
    spg_source = (
        work["_Nama_SPG_Clean"]
        if "_Nama_SPG_Clean" in work.columns
        else work["Nama_SPG"]
    )
    work["_Crosscheck_SPG"] = spg_source.map(normalize_text)
    work["_Crosscheck_SPG_Key"] = work["_Crosscheck_SPG"].map(
        lambda value: " ".join(value.casefold().split())
    )
    work["_Crosscheck_Bundles"] = pd.to_numeric(
        work.get("Jumlah_Bungkus", 0), errors="coerce"
    ).fillna(0)
    if "Omset_Rp" in work.columns:
        work["_Crosscheck_Revenue"] = pd.to_numeric(
            work["Omset_Rp"], errors="coerce"
        ).fillna(0)
    else:
        active_prices = harga_map if isinstance(harga_map, dict) else load_harga_konsumen()
        work["_Crosscheck_Revenue"] = work.apply(
            lambda row: row["_Crosscheck_Bundles"]
            * get_harga_konsumen_brand(row.get("Brand_Rokok", ""), active_prices),
            axis=1,
        )

    work = work.loc[
        work["_Crosscheck_Date"].ne("")
        & work["_Crosscheck_Team_Key"].ne("")
        & work["_Crosscheck_Bundles"].gt(0)
    ].copy()

    sales_totals = {}
    grouped = work.groupby(
        ["_Crosscheck_Date", "_Crosscheck_Team_Key", "_Crosscheck_SPG_Key"],
        dropna=False,
        sort=False,
    )
    for (date_key, team_key, spg_key), group in grouped:
        sales_totals[(team_key, date_key, spg_key)] = {
            "team": group["_Crosscheck_Team"].iloc[0] or "-",
            "name": group["_Crosscheck_SPG"].iloc[0] or "-",
            "bundles": float(group["_Crosscheck_Bundles"].sum()),
            "revenue": float(group["_Crosscheck_Revenue"].sum()),
            "transactions": int(len(group)),
        }

    sales_mismatch_rows = []
    for (team_key, date_key, spg_key), totals in sales_totals.items():
        roster_key = (team_key, date_key)
        roster = scheduled_roster.get(roster_key)
        if roster is not None and spg_key in roster:
            continue
        sales_mismatch_rows.append(
            {
                "Tanggal": date_key,
                "Team": scheduled_team_labels.get(roster_key, totals["team"]),
                "Nama SPG": totals["name"],
                "SPG Terjadwal": (
                    ", ".join(sorted(roster.values(), key=str.casefold))
                    if roster
                    else "-"
                ),
                "Omset (bungkus)": totals["bundles"],
                "Omset (Rp)": totals["revenue"],
                "Jumlah Transaksi": totals["transactions"],
                "Keterangan": (
                    "Tidak ada jadwal team pada tanggal ini"
                    if roster is None
                    else "Nama SPG penjualan berbeda dari jadwal"
                ),
            }
        )

    scheduled_without_sales_rows = []
    for (team_key, date_key), roster in scheduled_roster.items():
        if date_key >= today_key:
            continue
        for spg_key, name in roster.items():
            if (team_key, date_key, spg_key) in sales_totals:
                continue
            scheduled_without_sales_rows.append(
                {
                    "Tanggal": date_key,
                    "Team": scheduled_team_labels[(team_key, date_key)],
                    "Nama SPG": name,
                    "Omset (bungkus)": 0,
                    "Omset (Rp)": 0,
                    "Jumlah Transaksi": 0,
                    "Keterangan": "Ada di jadwal, belum ada omset",
                }
            )

    def _sorted_result(rows: list[dict], columns: list[str]) -> pd.DataFrame:
        if not rows:
            return pd.DataFrame(columns=columns)
        return (
            pd.DataFrame(rows, columns=columns)
            .sort_values(
                ["Tanggal", "Team", "Nama SPG"],
                ascending=[False, True, True],
            )
            .reset_index(drop=True)
        )

    return (
        _sorted_result(sales_mismatch_rows, sales_columns),
        _sorted_result(scheduled_without_sales_rows, scheduled_columns),
    )


def render_admin_spg_sales_schedule_crosscheck() -> None:
    st.markdown("## 🔎 Cross-check Omset SPG vs Jadwal")
    st.caption(
        "Bandingkan nama SPG yang memiliki omset dengan jadwal team pada tanggal "
        "yang sama, dan temukan SPG terjadwal yang belum memiliki omset."
    )
    try:
        sales_mismatches, scheduled_without_sales = (
            _build_spg_sales_schedule_crosscheck(
                load_admin_dashboard_sales(),
                load_details(),
                get_scheduled_slots_for_date(None),
                load_harga_konsumen(),
            )
        )
    except (OSError, RuntimeError, TypeError, ValueError, KeyError) as exc:
        st.error(f"Gagal melakukan cross-check omset dan jadwal SPG: {exc}")
        return

    if sales_mismatches.empty and scheduled_without_sales.empty:
        st.success("Semua data SPG dan Jadwal nya sudah sesuai")
        return

    if not sales_mismatches.empty:
        st.markdown("### SPG Beromset yang Tidak Cocok dengan Jadwal")
        sales_display = sales_mismatches.copy()
        sales_display["Omset (bungkus)"] = sales_display["Omset (bungkus)"].map(
            format_indonesian_number
        )
        sales_display["Omset (Rp)"] = sales_display["Omset (Rp)"].map(
            lambda value: f"Rp {format_indonesian_number(value)}"
        )
        sales_display["Tanggal"] = sales_display["Tanggal"].map(_map_date_label)
        st.dataframe(sales_display, width="stretch", hide_index=True)
    else:
        st.markdown("### SPG Beromset yang Tidak Cocok dengan Jadwal")
        st.success("Tidak ada SPG beromset yang berbeda dari jadwal.")

    if not scheduled_without_sales.empty:
        st.markdown("### SPG Terjadwal Tanpa Omset")
        schedule_display = scheduled_without_sales.copy()
        schedule_display["Omset (bungkus)"] = schedule_display[
            "Omset (bungkus)"
        ].map(format_indonesian_number)
        schedule_display["Omset (Rp)"] = schedule_display["Omset (Rp)"].map(
            lambda value: f"Rp {format_indonesian_number(value)}"
        )
        schedule_display["Tanggal"] = schedule_display["Tanggal"].map(
            _map_date_label
        )
        st.dataframe(schedule_display, width="stretch", hide_index=True)
    else:
        st.markdown("### SPG Terjadwal Tanpa Omset")
        st.success("Semua SPG terjadwal memiliki omset.")

    revision_dates = sorted(
        set(sales_mismatches["Tanggal"].tolist())
        | set(scheduled_without_sales["Tanggal"].tolist()),
        reverse=True,
    )
    if not revision_dates:
        st.success("Semua data SPG dan Jadwal nya sudah sesuai")
        return

    st.markdown("### Revisi Jadwal Aktif")
    st.caption(
        "Perubahan di bawah ini disimpan ke jadwal aktif dan detail penugasan yang "
        "digunakan menu Jadwal & Shift."
    )
    revision_key = "admin_crosscheck_schedule_revision_date"
    if st.session_state.get(revision_key) not in revision_dates:
        st.session_state[revision_key] = revision_dates[0]
    revision_date_key = st.selectbox(
        "Tanggal jadwal yang akan direvisi",
        options=revision_dates,
        format_func=_map_date_label,
        key=revision_key,
    )
    render_today_schedule_editor(
        date.fromisoformat(revision_date_key),
        show_add_form=False,
        allow_historical_revision=True,
    )


def _build_spg_podium_entries(ranking, photos: dict | None = None) -> list[dict]:
    if ranking is None or ranking.empty:
        return []
    photo_map = photos if isinstance(photos, dict) else load_spg_photos()
    entries = []
    for position, (_, row) in enumerate(ranking.head(3).iterrows(), start=1):
        name = str(row.get("Nama_SPG", "") or "").strip()
        entries.append(
            {
                "position": position,
                "name": name,
                "photo": get_spg_photo_bytes(name, photo_map),
            }
        )
    return entries


def _qualify_spgs_by_shift_average(ranking: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    """Podium: hari beromset harus > rata-rata seluruh SPG dengan omset positif."""
    if ranking is None or ranking.empty:
        return pd.DataFrame() if ranking is None else ranking.copy(), 0.0
    positive = ranking.loc[pd.to_numeric(ranking["Omset_Bungkus"], errors="coerce").fillna(0) > 0].copy()
    if positive.empty:
        return positive, 0.0
    days = pd.to_numeric(positive["Hari_Berjadwal"], errors="coerce").fillna(0)
    avg = float(days.mean())
    result = positive.loc[days > avg].copy().reset_index(drop=True)
    result["Peringkat"] = range(1, len(result) + 1)
    return result, avg


def _spg_score_text(value):
    """Format display only; ranking keeps full-precision scores."""
    try:
        number = float(value)
        return f"{number:.2f}".replace(".", ",") if pd.notna(number) else "-"
    except (TypeError, ValueError):
        return "-"


def _render_all_spg_score_cards(full_ranking, podium_ranking):
    """Hidden by default, all evaluated SPGs including non-podium-eligible."""
    if full_ranking.empty:
        return
    st.markdown("### 🏅 Detail Poin Seluruh SPG")
    with st.expander("👁️ View / Unview Kartu Penilaian Seluruh SPG", expanded=False):
        st.caption("Setiap kartu menampilkan bobot maksimal dan poin aktual. Syarat podium: hari beromset di atas rata-rata seluruh SPG beromset.")
        eligible = set(podium_ranking["SPG_Key"].astype(str)) if not podium_ranking.empty else set()
        count = len(full_ranking)
        page_size = 12
        pages = (count + page_size - 1) // page_size
        page = st.selectbox("Halaman kartu SPG", range(1, pages + 1), format_func=lambda x: f"Halaman {x} dari {pages}", key="spg_score_card_page") if pages > 1 else 1
        subset = full_ranking.iloc[(page - 1) * page_size:page * page_size]
        for offset in range(0, len(subset), 3):
            columns = st.columns(3)
            for col, (_, row) in zip(columns, subset.iloc[offset:offset + 3].iterrows()):
                name = escape(str(row.get("Nama_SPG", "-")))
                allowed = str(row.get("SPG_Key", "")) in eligible
                status = "✅ Memenuhi syarat podium" if allowed else "ℹ️ Belum memenuhi syarat podium"
                items = [("Target", "Poin_Target", 40), ("Produktivitas", "Poin_Produktivitas", 20),
                         ("Konsistensi", "Poin_Konsistensi", 20), ("Validitas", "Poin_Validitas", 20)]
                lines = "".join(f"<div style='display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px solid #e5e7eb'><span>{label} / {maximum}</span><b>{_spg_score_text(row.get(key))}</b></div>" for label, key, maximum in items)
                html = ("<div style='border:1px solid #d0d5dd;border-radius:16px;padding:16px;background:#fff;margin:6px 0 14px'>"
                        f"<div style='font-size:1.1rem;font-weight:750;color:#172033'>{name}</div>"
                        f"<div style='color:#667085;font-size:.82rem;margin:4px 0'>{status}</div>"
                        f"<div style='font-size:1.4rem;font-weight:800;color:#175cd3;margin:10px 0'>Skor {_spg_score_text(row.get('Skor_Total'))} / 100</div>"
                        f"{lines}</div>")
                with col:
                    st.markdown(html, unsafe_allow_html=True)


def _render_spg_leaderboard_podium(ranking):
    st.markdown(
        """
        <style>
        .spg-podium-card {
            min-height: 100%;
            padding: 0.75rem;
            border: 1px solid;
            border-radius: 17px;
            box-shadow: 0 8px 20px rgba(22, 34, 51, 0.07);
        }
        .spg-podium-card.rank-1 {
            border-color: #d7bd55;
            background: linear-gradient(145deg, #fffbea, #fff3c9);
        }
        .spg-podium-card.rank-2 {
            border-color: #c8d0dc;
            background: linear-gradient(145deg, #fbfcfe, #edf1f7);
        }
        .spg-podium-card.rank-3 {
            border-color: #e2a06b;
            background: linear-gradient(145deg, #fff8f1, #ffead8);
        }
        .spg-podium-badge {
            display: inline-block;
            margin-bottom: 0.45rem;
            padding: 0.2rem 0.5rem;
            border-radius: 999px;
            background: #182033;
            color: #fff;
            font-size: 0.65rem;
            font-weight: 750;
        }
        .spg-podium-name {
            margin: 0 0 0.55rem;
            color: #172033;
            font-size: 0.9rem;
            font-weight: 750;
            overflow-wrap: anywhere;
        }
        .spg-podium-metrics {
            display: grid;
            grid-template-columns: minmax(0, 1fr);
            gap: 0.45rem;
        }
        .spg-podium-metric span {
            display: block;
            color: #667085;
            font-size: 0.65rem;
            line-height: 1.25;
        }
        .spg-podium-metric strong {
            display: block;
            margin-top: 0.1rem;
            color: #101828;
            font-size: 0.82rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    medals = ["🥇", "🥈", "🥉"]
    podium_entries = _build_spg_podium_entries(ranking)
    rank_columns = st.columns(3)
    for position, (rank_column, podium_entry) in enumerate(
        zip(rank_columns, podium_entries)
    ):
        entry = ranking.iloc[position]
        name = escape(podium_entry["name"])
        metrics = [("Skor Total (maks. 100)", _spg_score_text(entry.get("Skor_Total"))),
                   ("Poin Target (maks. 40)", _spg_score_text(entry.get("Poin_Target"))),
                   ("Poin Produktivitas (maks. 20)", _spg_score_text(entry.get("Poin_Produktivitas"))),
                   ("Poin Konsistensi (maks. 20)", _spg_score_text(entry.get("Poin_Konsistensi"))),
                   ("Poin Validitas (maks. 20)", _spg_score_text(entry.get("Poin_Validitas")))]
        metric_markup = "".join(
            "<div class='spg-podium-metric'>"
            f"<span>{label}</span><strong>{value}</strong></div>"
            for label, value in metrics
        )
        card = (
            f"<div class='spg-podium-card rank-{position + 1}'>"
            f"<div class='spg-podium-badge'>{medals[position]} JUARA {position + 1}</div>"
            f"<div class='spg-podium-name'>{name}</div>"
            f"<div class='spg-podium-metrics'>{metric_markup}</div>"
            "</div>"
        )
        with rank_column:
            photo_column, details_column = st.columns([0.65, 1.35])
            with photo_column:
                if podium_entry["photo"]:
                    st.image(
                        podium_entry["photo"],
                        width=95,
                    )
                else:
                    st.markdown("👤 **Foto belum diunggah**")
            with details_column:
                st.markdown(card, unsafe_allow_html=True)


def _prepare_spg_leaderboard_sales(sales: pd.DataFrame) -> pd.DataFrame:
    if sales is None or sales.empty:
        return pd.DataFrame(
            columns=[
                "Minggu_Akhir",
                "Tanggal",
                "Nama_SPG",
                "SPG_Key",
                "Jumlah_Bungkus",
                "Omset_Rp",
                "Nama_Konsumen",
            ]
        )
    prepared = sales.copy()
    if "Promotor" in prepared.columns:
        prepared = prepared[
            ~prepared["Promotor"].map(_is_excluded_evaluation_team)
        ].copy()
    prepared["Nama_SPG"] = prepared["_Nama_SPG_Clean"]
    prepared["Tanggal"] = prepared["Tanggal_Date"]
    prepared = _apply_historical_price(prepared)
    return prepared[
        prepared["Minggu_Akhir"].notna()
        & ~prepared["SPG_Key"].isin({"", "-", "nan", "none"})
    ].copy()


def _previous_calendar_month_range(reference_date: date) -> tuple[date, date]:
    this_month_start = reference_date.replace(day=1)
    previous_month_end = this_month_start - timedelta(days=1)
    previous_month_start = previous_month_end.replace(day=1)
    return previous_month_start, previous_month_end


def _spg_of_month_performance_label(reference_date: date) -> str:
    period_start, _ = _previous_calendar_month_range(reference_date)
    return f"{BUDGET_MONTH_NAMES[period_start.month - 1]} {period_start.year}"


def _derive_spg_of_the_month_winner(
    sales: pd.DataFrame,
    scheduled_days: pd.DataFrame,
    reference_date: date,
) -> dict | None:
    period_start, period_end = _previous_calendar_month_range(reference_date)
    ranking, _ = _build_spg_date_range_leaderboard(
        sales,
        scheduled_days,
        period_start,
        period_end,
    )
    qualified, average_shifts = _qualify_spgs_by_shift_average(ranking)
    if qualified.empty:
        return None
    winner = qualified.iloc[0]
    return {
        "name": str(winner["Nama_SPG"]),
        "spg_key": str(winner["SPG_Key"]),
        "rank": 1,
        "previous_period_start": period_start.isoformat(),
        "previous_period_end": period_end.isoformat(),
        "shift_days": int(winner["Hari_Berjadwal"]),
        "average_shift_days": average_shifts,
        "achievement_percent": float(winner["Pencapaian_Target_Persen"]),
        "omset_bungkus": float(winner["Omset_Bungkus"]),
        "consumer_count": int(winner["Konsumen_Beli"]),
    }


def get_spg_of_the_month_winner(reference_date: date | None = None) -> dict | None:
    today = reference_date or (datetime.utcnow() + timedelta(hours=7)).date()
    current_month = today.strftime("%Y-%m")
    saved = _read_json_safe(SPG_OF_MONTH_FILE)
    if isinstance(saved, dict) and saved.get("month") == current_month:
        winner = saved.get("winner")
        return winner if isinstance(winner, dict) else None

    sales = _prepare_spg_leaderboard_sales(load_admin_dashboard_sales())
    scheduled_days, _ = _get_spg_schedule_data()
    winner = _derive_spg_of_the_month_winner(sales, scheduled_days, today)
    if winner is None:
        return None
    write_json_atomic(
        SPG_OF_MONTH_FILE,
        {"month": current_month, "winner": winner},
    )
    trigger_auto_supabase_backup("SPG of The Month")
    return winner


def render_spg_of_the_month_banner() -> None:
    today = (datetime.utcnow() + timedelta(hours=7)).date()
    winner = get_spg_of_the_month_winner(today)
    if not winner:
        st.info(
            "SPG of The Month belum tersedia: belum ada hasil leaderboard "
            "yang memenuhi syarat untuk bulan sebelumnya."
        )
        return

    month_label = _spg_of_month_performance_label(today)
    image = get_spg_photo_bytes(winner["name"])
    with st.container(border=True):
        image_column, detail_column = st.columns([0.25, 0.75])
        with image_column:
            if image:
                st.image(image, width=180)
            else:
                st.markdown("## 👤")
                st.caption("Foto belum diunggah")
        with detail_column:
            st.markdown(f"### 🏆 SPG of The Month · {month_label}")
            st.markdown(f"## {escape(winner['name'])}")
            st.caption(
                f"Peringkat berdasarkan leaderboard {month_label} "
                f"({winner['previous_period_start']} s.d. "
                f"{winner['previous_period_end']}); hanya SPG dengan hari "
                f"berjadwal di atas rata-rata {winner['average_shift_days']:.2f} "
                f"hari yang memenuhi syarat. Juara terpilih: "
                f"{winner['shift_days']} hari."
            )


def render_admin_spg_leaderboard():
    st.markdown("## 🏆 Leaderboard SPG")
    st.caption(
        "Pencapaian dihitung dari total bungkus terjual ÷ total target SPG "
        "pada hari SPG berjualan sampai hari ini (sama dengan Evaluasi Personal › "
        "Target per SPG). Hari tanpa penjualan dan tanggal mendatang tidak dihitung. "
        "Target per hari = jumlah target brand/grup yang dijual; grup merek yang "
        "sama dihitung satu kali per SPG per hari. Team Forte tidak dinilai."
    )

    sales = _prepare_spg_leaderboard_sales(load_admin_dashboard_sales())

    scheduled_days, _ = _get_spg_schedule_data()
    available_dates = pd.concat(
        [
            sales["Tanggal"],
            scheduled_days["Tanggal"],
        ],
        ignore_index=True,
    ).dropna()
    today = (datetime.utcnow() + timedelta(hours=7)).date()
    default_start = available_dates.min() if not available_dates.empty else today
    default_end = available_dates.max() if not available_dates.empty else today
    st.markdown("### Filter Tanggal")
    selected_start, selected_end, _ = _render_admin_date_range_filter(
        "admin_spg_leaderboard",
        default_start=default_start,
        default_end=default_end,
    )
    selected_spg_keys = _render_spg_name_filter(sales, scheduled_days)
    st.caption(
        f"Periode leaderboard: {selected_start.strftime('%d-%m-%Y')} – "
        f"{selected_end.strftime('%d-%m-%Y')}."
    )

    all_ranking, all_weekly_shifts, detail_harian = _compute_spg_date_range_leaderboard(
        sales,
        scheduled_days,
        selected_start,
        selected_end,
    )
    ranking, average_shift_days = _qualify_spgs_by_shift_average(all_ranking)
    if selected_spg_keys is not None:
        ranking = ranking[ranking["SPG_Key"].isin(selected_spg_keys)].reset_index(
            drop=True
        )
        weekly_shifts = all_weekly_shifts[
            all_weekly_shifts["SPG_Key"].isin(selected_spg_keys)
        ].copy()
    else:
        weekly_shifts = all_weekly_shifts
    st.caption(
        "Podium peringkat 1-3 hanya untuk SPG dengan hari beromset DI ATAS "
        f"rata-rata seluruh SPG beromset ({average_shift_days:.2f} hari). "
        "Jadwal tanpa omset diabaikan. Bobot: target 40%, produktivitas 20%, "
        "konsistensi 20%, validitas laporan 20%."
    )

    if ranking.empty:
        if selected_start == today and selected_end == today:
            st.info("Belum ada data untuk hari ini.")
        else:
            st.info(
                "Belum ada SPG dengan hari beromset di atas rata-rata seluruh SPG pada periode ini."
            )
    else:
        st.markdown("### 🏆 Peringkat SPG")
        if selected_spg_keys is None:
            _render_spg_leaderboard_podium(ranking)
        else:
            st.caption("Podium foto ditampilkan saat filter SPG adalah Semua SPG.")

        st.markdown("### Capaian Teratas")
        summary_metrics = [
            (
                "Pencapaian Tertinggi",
                "Pencapaian_Target_Persen",
                "percent",
            ),
            (
                "Total Omset Tertinggi",
                "Omset_Rp",
                "currency",
            ),
            (
                "Total Konsumen Beli Terbanyak",
                "Konsumen_Beli",
                "number",
            ),
        ]
        summary_columns = st.columns(3)
        for column, (label, metric, value_type) in zip(
            summary_columns, summary_metrics
        ):
            leader = ranking.loc[ranking[metric].idxmax()]
            value = format_indonesian_number(leader[metric])
            if value_type == "percent":
                value = f"{value}%"
            elif value_type == "currency":
                value = f"Rp {value}"
            card_content = (
                f"<div><div class='card-value'>{value}</div>"
                f"<div class='card-subtext'>👑 {escape(str(leader['Nama_SPG']))}"
                "</div></div>"
            )
            with column:
                render_dashboard_card(card_content, label)

    # Daftar lengkap menampilkan SEMUA SPG berjadwal (bukan hanya yang lolos syarat
    # rata-rata hari untuk podium/peringkat), agar sama dengan rekap omset & hari kerja.
    full_ranking = all_ranking.copy()
    if selected_spg_keys is not None and not full_ranking.empty:
        full_ranking = full_ranking[
            full_ranking["SPG_Key"].isin(selected_spg_keys)
        ].reset_index(drop=True)
    if not full_ranking.empty:
        full_ranking["Selisih_Target"] = (
            full_ranking["Omset_Bungkus"] - full_ranking["Target_Pencapaian"]
        )
        full_ranking["Rata2_Bungkus_Per_Hari"] = (
            full_ranking["Omset_Bungkus"]
            .div(full_ranking["Hari_Berjadwal"].where(full_ranking["Hari_Berjadwal"] > 0))
            .round(0)
            .fillna(0)
            .astype(int)
        )

    if not full_ranking.empty:
        st.markdown("### Daftar Lengkap Penilaian SPG")
        st.caption(
            "Pencapaian = total bungkus terjual ÷ total target SPG pada rentang "
            "tanggal terpilih, dengan aturan yang sama seperti Evaluasi Personal › "
            "Target per SPG: hanya hari SPG berjualan (sampai hari ini) yang "
            "dihitung; target grup brand yang sama tidak digandakan dalam satu hari. "
            "Hari Berjadwal = jumlah hari SPG berjualan. Team LA Bold Shamrock "
            "dinilai berbobot 0,5 hanya pada nilai Pencapaian; target dan bungkus "
            "tetap ditampilkan apa adanya."
        )
        complete_ranking = full_ranking[
            [
                "Peringkat",
                "Nama_SPG",
                "Skor_Total",
                "Poin_Target",
                "Poin_Produktivitas",
                "Poin_Konsistensi",
                "Poin_Validitas",
                "Omset_Bungkus",
                "Target_Pencapaian",
                "Selisih_Target",
                "Omset_Rp",
                "Konsumen_Beli",
                "Hari_Berjadwal",
                "Rata2_Bungkus_Per_Hari",
                "Pencapaian_Target_Persen",
            ]
        ].rename(
            columns={
                "Nama_SPG": "Nama SPG",
                "Skor_Total": "Skor Total",
                "Poin_Target": "Poin Target",
                "Poin_Produktivitas": "Poin Produktivitas",
                "Poin_Konsistensi": "Poin Konsistensi",
                "Poin_Validitas": "Poin Validitas",
                "Selisih_Target": "Selisih Target",
                "Rata2_Bungkus_Per_Hari": "Rata2 Bungkus / Hari",
                "Omset_Bungkus": "Total Bungkus",
                "Target_Pencapaian": "Total Target SPG",
                "Omset_Rp": "Total Omset",
                "Konsumen_Beli": "Total Konsumen Beli",
                "Hari_Berjadwal": "Hari Berjadwal",
                "Pencapaian_Target_Persen": "Pencapaian",
            }
        )
        # Hanya format tabel: nilai asli tetap dipakai untuk sorting/podium.
        for score_column in (
            "Skor Total", "Poin Target", "Poin Produktivitas",
            "Poin Konsistensi", "Poin Validitas",
        ):
            complete_ranking[score_column] = pd.to_numeric(
                complete_ranking[score_column], errors="coerce"
            ).map(lambda value: f"{value:.2f}".replace(".", ",") if pd.notna(value) else "-")
        complete_ranking["Pencapaian"] = complete_ranking["Pencapaian"].apply(
            lambda value: f"{format_indonesian_number(value)}%"
        )
        complete_ranking["Total Omset"] = complete_ranking["Total Omset"].apply(
            lambda value: f"Rp {format_indonesian_number(value)}"
        )
        render_toggleable_dataframe(
            format_sales_table(
                complete_ranking,
                columns=[
                    "Total Bungkus",
                    "Total Target SPG",
                    "Selisih Target",
                    "Total Konsumen Beli",
                    "Hari Berjadwal",
                ],
            ),
            state_key="view_tbl_lb_spg_ranking",
            title="Tabel Peringkat Leaderboard SPG",
            width="stretch",
            hide_index=True,
        )

    _render_all_spg_score_cards(full_ranking, ranking)

    if isinstance(detail_harian, pd.DataFrame) and not detail_harian.empty:
        if selected_spg_keys is not None:
            detail_harian = detail_harian[
                detail_harian["SPG_Key"].isin(selected_spg_keys)
            ]
        with st.expander("🔎 Rincian Target & Hari per SPG (untuk cek angka)"):
            st.caption(
                "Setiap baris = 1 hari SPG berjualan. Target hari = jumlah target grup/brand "
                "yang dijual hari itu. Total per SPG = jumlah baris di sini."
            )
            detail_view = detail_harian.copy()
            detail_view["Tanggal"] = detail_view["Tanggal"].apply(
                lambda d: d.strftime("%d-%m-%Y") if hasattr(d, "strftime") else d
            )
            st.dataframe(
                detail_view[["Nama_SPG", "Tanggal", "Brand_Dijual", "Bobot", "Target_Hari", "Bungkus"]],
                width="stretch",
                hide_index=True,
            )

    st.markdown("### Jumlah Shift SPG per Minggu")
    st.caption(
        "Satu shift dihitung satu kali per SPG per tanggal jadwal, meskipun "
        "SPG tercatat di beberapa sektor atau merek."
    )
    if weekly_shifts.empty:
        st.info("Belum ada shift SPG yang tercatat pada periode ini.")
    else:
        weekly_shifts = weekly_shifts.copy()
        weekly_shifts["Periode_Minggu"] = weekly_shifts["Minggu_Akhir"].apply(
            lambda week_end: (
                f"{(week_end - timedelta(days=6)).strftime('%d-%m-%Y')} – "
                f"{week_end.strftime('%d-%m-%Y')}"
            )
        )
        weekly_shifts = weekly_shifts.sort_values(
            ["Minggu_Akhir", "Jumlah_Shift", "Nama_SPG"],
            ascending=[False, False, True],
        ).reset_index(drop=True)
        render_toggleable_dataframe(
            format_sales_table(
                weekly_shifts[
                    ["Periode_Minggu", "Nama_SPG", "Jumlah_Shift"]
                ],
                columns=["Jumlah_Shift"],
            ),
            state_key="view_tbl_lb_spg_weekly_shifts",
            title="Tabel Jumlah Shift SPG per Minggu",
            width="stretch",
            hide_index=True,
        )

    if st.button("⬅️ Kembali ke Dashboard", key="btn_back_admin_spg_leaderboard"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()


def _render_today_team_sales(today: date) -> None:
    st.markdown("---")
    st.markdown("### 📊 Hasil Penjualan Team Hari Ini")
    st.caption(
        "Ringkasan ini hanya mencakup team yang memiliki jadwal aktif hari ini."
    )

    scheduled_slots = get_scheduled_slots_for_date(today)
    scheduled_teams = {}
    for slot in scheduled_slots:
        team_name = str(slot.get("team", "") or "").strip()
        team_key = " ".join(team_name.casefold().split())
        if team_key and team_key not in {"-", "nan", "none"}:
            scheduled_teams.setdefault(team_key, team_name)
    team_names = sorted(scheduled_teams.values(), key=str.casefold)
    if not team_names:
        st.info("Tidak ada team yang terjadwal hari ini.")
        return

    sales = load_admin_dashboard_sales()
    if sales.empty:
        today_sales = sales.copy()
    else:
        today_sales = sales[sales["Tanggal_Date"] == today].copy()
        today_sales["_Team_Key"] = (
            today_sales["Promotor"]
            .fillna("")
            .astype(str)
            .map(lambda name: " ".join(name.casefold().split()))
        )
        today_sales = today_sales[
            today_sales["_Team_Key"].isin(scheduled_teams)
        ].copy()
        today_sales["Team_Hari_Ini"] = today_sales["_Team_Key"].map(
            scheduled_teams
        )

    total_packs = int(today_sales["Jumlah_Bungkus"].sum())
    target_total = 0
    if not today_sales.empty:
        target_groups = (
            today_sales.groupby(
                ["Team_Hari_Ini", "Kota_Kab", "Brand_Rokok"],
                dropna=False,
            )
            .size()
            .reset_index(name="Jumlah_Entry")
        )
        target_groups["Brand_Rokok_Clean"] = target_groups[
            "Brand_Rokok"
        ].apply(clean_brand_target_name)
        target_groups = target_groups.drop_duplicates(
            ["Team_Hari_Ini", "Kota_Kab", "Brand_Rokok_Clean"]
        )
        target_total = int(
            target_groups["Brand_Rokok_Clean"]
            .apply(lambda brand: get_target_for_brand(brand, "target_team", 50))
            .sum()
        )
    achievement = int(total_packs / target_total * 100) if target_total else 0
    range_label = today.strftime("%d-%m-%Y")

    metric_columns = st.columns(4)
    metrics = [
        (f"{total_packs:,} bks", "Omset Hari Ini"),
        (f"{target_total:,} bks", "Target Team Hari Ini"),
        (f"{achievement}%", "Pencapaian Hari Ini"),
        (f"{len(today_sales):,}", "Konsumen Beli Hari Ini"),
    ]
    for column, (value, label) in zip(metric_columns, metrics):
        with column:
            render_dashboard_card(
                f"""
                <div>
                    <div class="card-value">{value}</div>
                    <div class="card-subtext">{range_label}</div>
                </div>""",
                label,
            )

    team_totals = (
        today_sales.groupby("Team_Hari_Ini", as_index=False)
        .agg(
            Jumlah_Bungkus=("Jumlah_Bungkus", "sum"),
            Transaksi=("Jumlah_Bungkus", "size"),
        )
        if not today_sales.empty
        else pd.DataFrame(
            columns=["Team_Hari_Ini", "Jumlah_Bungkus", "Transaksi"]
        )
    )
    team_summary = pd.DataFrame({"Team": team_names}).merge(
        team_totals,
        left_on="Team",
        right_on="Team_Hari_Ini",
        how="left",
    )
    team_summary[["Jumlah_Bungkus", "Transaksi"]] = (
        team_summary[["Jumlah_Bungkus", "Transaksi"]]
        .fillna(0)
        .astype(int)
    )
    st.markdown("#### Ringkasan Penjualan per Team")
    st.dataframe(
        team_summary[["Team", "Jumlah_Bungkus", "Transaksi"]],
        width="stretch",
        hide_index=True,
    )

    st.markdown("#### Grafik Penjualan per Team dan Merek")
    if today_sales.empty:
        st.info("Belum ada transaksi penjualan dari team terjadwal hari ini.")
    else:
        _render_sales_grouped_bar_chart(
            today_sales,
            category_column="Team_Hari_Ini",
            category_label="Team",
            category_order=team_names,
        )


def watch_schedule_files_for_auto_backup() -> None:
    """Backup hanya bila ada perubahan yang belum tersimpan di Supabase."""
    backup_if_files_changed()


def render_admin_today_schedule():
    today = (datetime.utcnow() + timedelta(hours=7)).date()
    st.markdown("## 📅 Jadwal Hari Ini")
    st.caption(f"Jadwal team dan detail penugasan untuk {today.strftime('%d-%m-%Y')}.")
    st.caption(schedule_last_updated_label())
    watch_schedule_files_for_auto_backup()
    render_today_schedule_editor(today)
    watch_schedule_files_for_auto_backup()
    _render_today_team_sales(today)

    if st.button("⬅️ Kembali ke Dashboard", key="btn_back_admin_today"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()

# ====================================================
# ADMIN: NAVIGASI SIDEBAR DAN PEMILIHAN HALAMAN
# ====================================================
# Source: pages/admin/sidebar.py
def _render_admin_sidebar_button(label: str, view: str, key: str) -> None:
    if st.button(
        label,
        key=key,
        width="stretch",
        type=(
            "primary"
            if st.session_state.get("admin_view", "Dashboard") == view
            else "secondary"
        ),
    ):
        _open_admin_view(view)


def render_admin_sidebar():
    with st.sidebar:
        st.markdown("### 🔐 Panel Admin & Supervisor")
        st.caption("Pusat kontrol data lapangan dan konfigurasi master.")

        if not st.session_state["admin_logged_in"]:
            with st.form("form_admin_login"):
                pass_input = st.text_input("Kata Sandi Admin", type="password", placeholder="••••••••")
                btn_pass = st.form_submit_button("Masuk Dashboard Admin", width="stretch")

                if btn_pass:
                    if verify_admin_password(pass_input):
                        st.session_state["admin_logged_in"] = True
                        st.session_state["admin_view"] = "Dashboard"
                        st.success("✅ Berhasil masuk sebagai Admin!")
                        st.rerun()
                    else:
                        st.error("❌ Password salah!")
        else:
            st.caption("🟢 Mode Admin aktif")
            view = st.session_state.get("admin_view", "Dashboard")
            nav_groups = [
                (
                    "📊 Monitoring",
                    {"Dashboard", "Hari_Ini", "Leaderboard_SPG", "Analitik", "Peta_Rute"},
                    [
                        ("🏠 Dashboard", "Dashboard", "admin_nav_dashboard"),
                        ("📅 Hari Ini", "Hari_Ini", "admin_nav_today"),
                        ("🏆 Leaderboard SPG", "Leaderboard_SPG", "admin_nav_leaderboard"),
                        ("📈 Market Attractiveness", "Analitik", "admin_nav_analytics"),
                        ("🗺️ Peta Rute & Poligon", "Peta_Rute", "admin_nav_map"),
                    ],
                ),
                (
                    "🧪 Evaluasi",
                    {
                        "Evaluasi_Personal",
                        "Evaluasi_Team",
                        "Evaluasi_Market",
                        "Evaluasi_Budget",
                    },
                    [
                        ("👤 Evaluasi Personal", "Evaluasi_Personal", "admin_nav_evaluation_personal"),
                        ("👥 Evaluasi Team", "Evaluasi_Team", "admin_nav_evaluation_team"),
                        ("📍 Evaluasi Market", "Evaluasi_Market", "admin_nav_evaluation_market"),
                        ("💰 Evaluasi Budget", "Evaluasi_Budget", "admin_nav_evaluation_budget"),
                    ],
                ),
                (
                    "🧾 Operasional",
                    {
                        "Master_Jadwal_Excel",
                        "Master_Laporan",
                        "Upload_Data",
                        "Cross_Check_Omset_SPG",
                        "Log_Perubahan_Jadwal",
                    },
                    [
                        ("📅 Jadwal & Shift", "Master_Jadwal_Excel", "admin_nav_schedule"),
                        ("🕘 Log Perubahan Jadwal", "Log_Perubahan_Jadwal", "admin_nav_schedule_audit"),
                        ("🧾 Laporan Masuk", "Master_Laporan", "admin_nav_records"),
                        ("📤 Upload Data", "Upload_Data", "admin_nav_upload_data"),
                        ("🔎 Cross-check Omset SPG", "Cross_Check_Omset_SPG", "admin_nav_spg_sales_crosscheck"),
                    ],
                ),
                (
                    "⚙️ Master Data",
                    {"Master_Akses", "Pengaturan_Geotag", "Master_Nama_Team", "Master_Team", "Master_SPG", "Master_Brand", "Master_Harga", "Master_Fee", "Master_Management_Fee", "Master_Plat", "Master_Lokasi"},
                    [
                        ("🔑 PIN & Hak Akses", "Master_Akses", "admin_nav_access"),
                        ("📍 Pengaturan Geotag", "Pengaturan_Geotag", "admin_nav_geotag"),
                        ("🏷️ Nama Team", "Master_Nama_Team", "admin_nav_team_names"),
                        ("👥 Team & Alokasi Brand", "Master_Team", "admin_nav_teams"),
                        ("👥 Nama SPG & Supervisi", "Master_SPG", "admin_nav_spgs"),
                        ("🚬 Merek Rokok & Target", "Master_Brand", "admin_nav_brands"),
                        ("💰 Harga Rokok", "Master_Harga", "admin_nav_prices"),
                        ("💸 Fee SPG & Supervisi", "Master_Fee", "admin_nav_fees"),
                        ("💼 Management Fee", "Master_Management_Fee", "admin_nav_management_fee"),
                        ("🚗 Plat Kendaraan", "Master_Plat", "admin_nav_vehicles"),
                        ("📍 Lokasi Warkop", "Master_Lokasi", "admin_nav_locations"),
                    ],
                ),
                (
                    "🧰 Data & Lanjutan",
                    {"Data_Backup", "Supabase_SQL"},
                    [
                        ("☁️ Backup & Unduh Data", "Data_Backup", "admin_nav_data_backup"),
                        ("🛠️ SQL Editor Supabase", "Supabase_SQL", "admin_nav_sql"),
                    ],
                ),
            ]
            for group_label, group_views, items in nav_groups:
                with st.expander(
                    group_label,
                    expanded=view in group_views,
                ):
                    for label, item_view, key in items:
                        _render_admin_sidebar_button(label, item_view, key)

            st.markdown("---")
            if st.button("🔒 Keluar Mode Admin", width="stretch"):
                st.session_state["admin_logged_in"] = False
                st.session_state["admin_view"] = "Dashboard"
                st.session_state["logged_in"] = False
                st.session_state["spg_authenticated_name"] = ""
                st.session_state["show_titik_lkk_spg"] = False
                st.session_state["login_mode"] = "SPG"
                del st.query_params["page"]
                st.rerun()

# ====================================================
# ADMIN: MASTER NAMA SPG DAN SUPERVISI
# ====================================================
# Source: pages/admin/spgs.py
def render_admin_spgs():
    st.markdown("## 👥 Master Data: Nama SPG & Supervisi")
    st.caption("Kelola daftar personel yang dapat dipilih pada entry dan upload jadwal.")

    current_spgs = load_master_spgs()
    current_supervisors = load_master_supervisors()

    spg_tab, photo_tab, supervisor_tab = st.tabs(
        ["Master Nama SPG", "Foto SPG", "Master Supervisi"]
    )
    with spg_tab:
        with st.form("form_tambah_spg"):
            new_spg_name = st.text_input("Nama SPG Baru", placeholder="Contoh: Siska")
            btn_add_spg = st.form_submit_button("➕ Tambah Nama SPG")
            if btn_add_spg:
                spg_clean = new_spg_name.strip()
                if spg_clean:
                    if spg_clean.casefold() not in {
                        name.casefold() for name in current_spgs
                    }:
                        current_spgs.append(spg_clean)
                        save_master_spgs(current_spgs)
                        st.success(f"✅ Nama SPG '{spg_clean}' berhasil ditambahkan!")
                        st.rerun()
                    else:
                        st.warning("Nama SPG tersebut sudah ada dalam daftar.")
                else:
                    st.warning("Mohon masukkan nama SPG.")

        st.markdown("#### 📋 Daftar Nama SPG Terdaftar")
        for idx, name in enumerate(current_spgs):
            col_name, col_delete = st.columns([0.8, 0.2])
            with col_name:
                st.write(f"**{idx + 1}.** {name}")
            with col_delete:
                if st.button("🗑️ Hapus", key=f"del_spg_{idx}"):
                    current_spgs.pop(idx)
                    save_master_spgs(current_spgs)
                    st.success("Nama SPG berhasil dihapus!")
                    st.rerun()

    with photo_tab:
        st.caption(
            "Unggah foto JPEG, PNG, atau WebP. Foto disimpan untuk podium "
            "leaderboard dan kartu SPG of The Month."
        )
        if not current_spgs:
            st.info("Tambahkan nama SPG terlebih dahulu.")
        else:
            selected_spg = st.selectbox(
                "Pilih nama SPG",
                options=current_spgs,
                key="master_spg_photo_name",
            )
            current_photo = get_spg_photo_bytes(selected_spg)
            if current_photo:
                st.image(current_photo, caption=selected_spg, width=220)
            else:
                st.info("Belum ada foto untuk SPG ini.")

            with st.form("form_master_spg_photo"):
                uploaded_photo = st.file_uploader(
                    "Pilih foto SPG",
                    type=["jpg", "jpeg", "png", "webp"],
                    key="master_spg_photo_upload",
                )
                save_photo_clicked = st.form_submit_button(
                    "💾 Simpan Foto SPG",
                    type="primary",
                )
            if save_photo_clicked:
                if uploaded_photo is None:
                    st.warning("Pilih file foto terlebih dahulu.")
                else:
                    try:
                        save_spg_photo(selected_spg, uploaded_photo)
                    except (OSError, ValueError) as exc:
                        st.error(f"Gagal menyimpan foto SPG: {exc}")
                    else:
                        st.success(f"Foto {selected_spg} berhasil disimpan.")
                        st.rerun()

            if current_photo and st.button(
                "🗑️ Hapus Foto SPG",
                key="delete_master_spg_photo",
            ):
                delete_spg_photo(selected_spg)
                st.success(f"Foto {selected_spg} berhasil dihapus.")
                st.rerun()

    with supervisor_tab:
        with st.form("form_tambah_supervisi"):
            new_supervisor_name = st.text_input(
                "Nama Supervisi Baru", placeholder="Contoh: Andi"
            )
            btn_add_supervisor = st.form_submit_button(
                "➕ Tambah Nama Supervisi"
            )
            if btn_add_supervisor:
                supervisor_clean = new_supervisor_name.strip()
                if supervisor_clean:
                    if supervisor_clean.casefold() not in {
                        name.casefold() for name in current_supervisors
                    }:
                        current_supervisors.append(supervisor_clean)
                        save_master_supervisors(current_supervisors)
                        st.success(
                            f"✅ Nama Supervisi '{supervisor_clean}' berhasil ditambahkan!"
                        )
                        st.rerun()
                    else:
                        st.warning("Nama Supervisi tersebut sudah ada dalam daftar.")
                else:
                    st.warning("Mohon masukkan nama Supervisi.")

        st.markdown("#### 📋 Daftar Nama Supervisi Terdaftar")
        for idx, name in enumerate(current_supervisors):
            col_name, col_delete = st.columns([0.8, 0.2])
            with col_name:
                st.write(f"**{idx + 1}.** {name}")
            with col_delete:
                if st.button("🗑️ Hapus", key=f"del_supervisor_{idx}"):
                    current_supervisors.pop(idx)
                    save_master_supervisors(current_supervisors)
                    st.success("Nama Supervisi berhasil dihapus!")
                    st.rerun()

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()

# ====================================================
# ADMIN: EDITOR SQL SUPABASE
# ====================================================
# Source: pages/admin/sql_editor.py

def _normalize_uuid_value(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return value

    if isinstance(value, uuid.UUID):
        return str(value)

    if isinstance(value, (bytes, bytearray)) and len(value) == 16:
        return str(uuid.UUID(bytes=bytes(value)))

    obj = None
    if isinstance(value, dict):
        obj = value
    elif isinstance(value, str):
        current = value.strip()
        # Coba decode hingga 2 lapis untuk menangani JSON string yang ter-encode ganda
        for _ in range(2):
            if not isinstance(current, str):
                break
            s = current.strip()
            if s.startswith("{") and s.endswith("}"):
                try:
                    parsed = json.loads(s)
                    current = parsed
                except json.JSONDecodeError:
                    break
            else:
                break
        if isinstance(current, dict):
            obj = current

    if isinstance(obj, dict) and len(obj) == 16 and all(str(i) in obj for i in range(16)):
        try:
            raw_bytes = bytes(int(obj[str(i)]) for i in range(16))
            return str(uuid.UUID(bytes=raw_bytes))
        except (ValueError, TypeError):
            return value

    return value


def _normalize_uuid_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    normalized = df.copy()
    for col in normalized.columns:
        normalized[col] = normalized[col].map(_normalize_uuid_value)
    return normalized


def _build_lkk_date_sql(nama_lkk, tanggal):
    """Susun query pencarian app_entries berdasarkan nama LKK/Warkop dan tanggal."""
    nama = (nama_lkk or "").strip()
    lines = [
        "SELECT id, entry_type, created_at, data",
        "FROM public.app_entries",
        f"WHERE created_at::date = DATE '{tanggal.isoformat()}'",
    ]
    if nama:
        # Escape agar aman di literal SQL; % dan _ diperlakukan sebagai teks biasa.
        pola = (
            nama.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
            .replace("'", "''")
        )
        lines.append(f" AND data->>'Warkop_LKK' ILIKE '{pola}'")
    lines += ["ORDER BY created_at DESC, id DESC", "LIMIT 100;"]
    return "\n".join(lines)


def _master_lkk_options():
    """Daftar nama LKK/Warkop unik dari master data, untuk quick search."""
    try:
        df = load_master_lokasi_excel()
    except Exception:
        return []
    if "Nama Warkop / LKK" not in df.columns:
        return []
    names = df["Nama Warkop / LKK"].astype(str).str.strip()
    return sorted({n for n in names if n}, key=str.casefold)


def _sync_sql_from_lkk_filter():
    tanggal = st.session_state.get("supabase_sql_filter_date")
    if not tanggal:
        return
    st.session_state["supabase_sql_query"] = _build_lkk_date_sql(
        st.session_state.get("supabase_sql_filter_lkk", ""),
        tanggal,
    )


def render_admin_sql_editor():
    st.markdown("## 🛠️ SQL Editor Supabase")
    st.caption("Jalankan query PostgreSQL langsung ke database Supabase.")
    st.warning(
        "Query dapat mengubah atau menghapus data permanen. Gunakan role database "
        "dengan hak akses minimum yang diperlukan."
    )
    st.info(
        "Untuk backup/restore snapshot lengkap aplikasi, gunakan **Dashboard Utama → "
        "Backup & Load Data**. Editor ini menjalankan SQL dan dapat memuat file `.sql`."
    )

    try:
        get_supabase_database_url()
    except RuntimeError as exc:
        st.error(str(exc))

    st.markdown("#### 🔎 Cari data berdasarkan LKK/Warkop & tanggal")
    col_lkk, col_tgl = st.columns([3, 2])
    with col_lkk:
        st.selectbox(
            "Nama LKK/Warkop (ketik untuk mencari)",
            options=_master_lkk_options(),
            index=None,
            placeholder="Ketik nama LKK/Warkop...",
            key="supabase_sql_filter_lkk",
            help="Daftar diambil dari Master Data LKK/Warkop. Kosongkan untuk semua LKK pada tanggal tersebut.",
            on_change=_sync_sql_from_lkk_filter,
        )
    with col_tgl:
        st.date_input(
            "Tanggal",
            value=datetime.now(WIB_TIMEZONE).date(),
            key="supabase_sql_filter_date",
            format="YYYY-MM-DD",
            on_change=_sync_sql_from_lkk_filter,
        )
    if "supabase_sql_query" not in st.session_state:
        _sync_sql_from_lkk_filter()

    uploaded_sql = st.file_uploader(
        "Unggah skrip SQL untuk dimuat ke editor",
        type=["sql"],
        key="supabase_sql_upload",
    )
    if uploaded_sql and st.button("Muat file SQL ke editor", key="supabase_sql_load_file"):
        try:
            st.session_state["supabase_sql_query"] = uploaded_sql.getvalue().decode("utf-8-sig")
        except UnicodeDecodeError:
            st.error("File SQL harus menggunakan encoding UTF-8.")

    with st.form("supabase_sql_editor_form"):
        query = st.text_area(
            "Query / skrip SQL",
            height=280,
            key="supabase_sql_query",
            placeholder="SELECT * FROM public.nama_tabel LIMIT 100;",
        )
        confirm_execution = st.checkbox(
            "Saya memahami query dapat mengubah atau menghapus data Supabase.",
            key="supabase_sql_confirm",
        )
        execute_clicked = st.form_submit_button("▶️ Jalankan SQL", type="primary")

    if execute_clicked:
        if not confirm_execution:
            st.error("Centang konfirmasi sebelum menjalankan SQL.")
        else:
            st.session_state.pop("supabase_sql_results", None)
            try:
                with st.spinner("Menjalankan SQL di Supabase..."):
                    st.session_state["supabase_sql_results"] = execute_supabase_sql(query)
            except (RuntimeError, ValueError) as exc:
                st.error(str(exc))

    results = st.session_state.get("supabase_sql_results", [])
    for index, result in enumerate(results, start=1):
        st.markdown(f"#### Hasil statement {index}")
        if result["columns"]:
            result_frame = pd.DataFrame(result["rows"], columns=result["columns"])
            result_frame = _normalize_uuid_dataframe(result_frame)  # <-- ditaruh di sini
            st.dataframe(result_frame, width="stretch")
            st.download_button(
                "⬇️ Unduh hasil sebagai CSV",
                data=result_frame.to_csv(index=False).encode("utf-8-sig"),
                file_name=f"supabase-query-{index}.csv",
                mime="text/csv",
                key=f"supabase_sql_download_{index}",
            )
            if result["truncated"]:
                st.warning("Hasil dibatasi hingga 1.000 baris.")
            with st.expander("✏️ Edit & upload hasil ini ke aplikasi (tanpa unduh CSV)"):
                render_import_supabase_frame(
                    result_frame,
                    key_prefix=f"sql_import_{index}",
                    truncated=bool(result["truncated"]),
                    sales_path=DB_FILE,
                    sales_columns=EXPECTED_COLUMNS,
                    supervisi_path=DB_SUPERVISI_KONTAK_FILE,
                    supervisi_columns=EXPECTED_SUPERVISI_COLUMNS,
                    import_atomic=import_transactions_atomic,
                    replace_atomic=replace_transactions_atomic,
                    parse_waktu=_parse_waktu_datetime,
                )
        else:
            st.success(f"Berhasil dijalankan. Baris terdampak: {result['rowcount']}.")

    st.stop()

# ====================================================
# ADMIN: MASTER TEAM DAN ALOKASI BRAND
# ====================================================
# Source: pages/admin/team_brands.py
def render_admin_team_brands():
    st.markdown("## 👥 Master Data: Team 1 - 20 & Alokasi Brand Rokok")
    st.caption(
        "Pilihan yang disimpan di sini menjadi brand yang diizinkan untuk tiap team. "
        "Pilihan kosong berarti tidak ada brand yang diizinkan; team yang belum pernah "
        "diatur mendapat saran awal berdasarkan nama team."
    )

    all_available_brands = load_master_brands()
    team_brands_dict = load_master_team_brands()
    team_name_mapping = load_master_team_names()
    active_team_slots = [
        (f"Team SPG {i}", team_name_mapping[f"Team SPG {i}"])
        for i in range(1, 21)
        if team_name_mapping[f"Team SPG {i}"]
    ]
    team_options = [team_name for _, team_name in active_team_slots]
    if not team_options:
        st.info("Belum ada nama team. Unggah jadwal SPG untuk mengisi daftar team.")
        if st.button("⬅️ Kembali ke Dashboard", key="btn_back_master_team_empty"):
            st.session_state["admin_view"] = "Dashboard"
            st.rerun()
        st.stop()

    selected_team_config = st.selectbox(
        "Pilih Team SPG untuk Konfigurasi Brand",
        options=team_options,
        key="sb_pilih_team_master",
    )

    normalized_selected_team = selected_team_config.casefold()
    is_event_team = (
        "event" in normalized_selected_team or "venue" in normalized_selected_team
    )
    current_assigned_brands = resolve_team_allowed_brands(
        team_name=selected_team_config,
        all_brands=all_available_brands,
        team_brands_map=team_brands_dict,
        team_names_map=team_name_mapping,
    )
    team_brand_options = list(all_available_brands)
    valid_defaults = [b for b in current_assigned_brands if b in team_brand_options]

    with st.form(key=f"form_config_{selected_team_config}"):
        st.markdown(f"#### Alokasi Merek untuk `{selected_team_config}`")
        if is_event_team:
            st.info(
                "Team Event/Venue mengikuti alokasi ini dan tidak otomatis "
                "mendapat seluruh brand aktif."
            )
        selected_brands_input = st.multiselect(
            "Pilih Brand Rokok yang Diizinkan",
            options=team_brand_options,
            default=valid_defaults,
            key=f"ms_brands_{selected_team_config}",
        )
        btn_save_team_brand = st.form_submit_button("💾 Simpan Alokasi Brand Team")

        if btn_save_team_brand:
            team_brands_dict[selected_team_config] = selected_brands_input
            if save_master_team_brands(team_brands_dict):
                st.success(f"✅ Alokasi brand rokok untuk **{selected_team_config}** berhasil disimpan!")
                st.rerun()

    st.markdown("---")
    st.markdown("#### 📋 Ringkasan Alokasi Brand Seluruh Team (1 - 20)")
    fresh_team_brands = load_master_team_brands()
    summary_list = []
    for t_key, t_name in active_team_slots:
        b_list = resolve_team_allowed_brands(
            team_name=t_name,
            all_brands=all_available_brands,
            team_brands_map=fresh_team_brands,
            team_names_map=team_name_mapping,
        )
        summary_list.append({
            "Team": t_name,
            "Brand Diizinkan": ", ".join(b_list) if b_list else "(Belum ada brand)",
        })

    st.dataframe(pd.DataFrame(summary_list), width="stretch")

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard", key="btn_back_master_team"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()

# ====================================================
# ADMIN: MASTER NAMA TEAM
# ====================================================
# Source: pages/admin/team_names.py
def render_admin_team_names():
    st.markdown("## 🏷️ Master Data: Nama Team (1 - 20)")
    st.caption("Ubah dan sesuaikan nama alias untuk Team SPG 1 sampai 20. Perubahan akan otomatis terhubung ke menu alokasi brand dan login.")

    team_names_map = load_master_team_names()

    with st.form("form_edit_nama_team"):
        st.markdown("#### Edit Nama Team")
        updated_names = {}

        for i in range(1, 21):
            key = f"Team SPG {i}"
            current_val = team_names_map.get(key, key)
            new_val = st.text_input(f"Nama untuk `{key}`", value=current_val, key=f"input_team_name_{i}")
            updated_names[key] = new_val.strip()

        btn_save_team_names = st.form_submit_button("💾 Simpan Perubahan Nama Team", type="primary")

        if btn_save_team_names:
            if save_master_team_names(updated_names):
                st.success("✅ Perubahan nama team berhasil disimpan dan langsung terhubung ke seluruh sistem!")
                st.rerun()

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()

# ====================================================
# ADMIN: MASTER KENDARAAN DAN PLAT NOMOR
# ====================================================
# Source: pages/admin/vehicles.py
def render_admin_vehicles():
    st.markdown("## 🚗 Master Data: Plat Nomor Kendaraan Operasional")
    st.caption("Tambah atau hapus daftar plat nomor kendaraan operasional secara fleksibel.")

    plat_list = load_master_plat_kendaraan()

    with st.form("form_tambah_plat"):
        st.markdown("#### Tambah Plat Nomor Kendaraan Baru")
        new_plat_input = st.text_input("Plat Nomor Kendaraan", placeholder="Contoh: L 1234 ABC")
        btn_add_plat = st.form_submit_button("➕ Tambah Plat Kendaraan")

        if btn_add_plat:
            p_clean = new_plat_input.strip().upper()
            if p_clean:
                if p_clean not in plat_list:
                    plat_list.append(p_clean)
                    save_master_plat_kendaraan(plat_list)
                    st.success(f"✅ Plat kendaraan '{p_clean}' berhasil ditambahkan!")
                    st.rerun()
                else:
                    st.warning("Plat nomor kendaraan tersebut sudah ada dalam daftar.")
            else:
                st.warning("Mohon masukkan nomor plat kendaraan.")

    st.markdown("---")
    st.markdown("#### 📋 Daftar Plat Kendaraan Terdaftar")
    for idx, p in enumerate(plat_list):
        col_p1, col_p2 = st.columns([0.8, 0.2])
        with col_p1:
            st.write(f"**{idx+1}.** `{p}`")
        with col_p2:
            if st.button("🗑️ Hapus", key=f"del_plat_{idx}"):
                plat_list.pop(idx)
                save_master_plat_kendaraan(plat_list)
                st.success("Plat kendaraan berhasil dihapus!")
                st.rerun()

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()


# ====================================================
# ADMIN: MASTER HARGA KONSUMEN
# ====================================================
def render_admin_prices():
    st.markdown("## 💰 Master Data: Harga Konsumen")
    st.caption("Atur harga konsumen per bungkus untuk setiap merek rokok.")

    brands = [
        str(brand).strip()
        for brand in load_master_brands()
        if str(brand or "").strip()
    ]
    if not brands:
        st.info("Belum ada merek rokok. Tambahkan merek melalui menu Master Brand terlebih dahulu.")
    else:
        current_prices = load_harga_konsumen()
        edited_prices = {}
        with st.form("form_harga_konsumen"):
            for index, brand in enumerate(brands):
                edited_prices[brand] = st.number_input(
                    f"Harga {brand} (Rp/bungkus)",
                    min_value=0,
                    value=get_harga_konsumen_brand(brand, current_prices),
                    step=500,
                    key=f"harga_konsumen_{index}",
                )
            if st.form_submit_button("💾 Simpan Harga", type="primary"):
                updated_prices = dict(current_prices)
                updated_prices.update(
                    {brand: int(price) for brand, price in edited_prices.items()}
                )
                try:
                    save_harga_konsumen(updated_prices)
                except (OSError, RuntimeError, TypeError, ValueError) as exc:
                    st.error(f"Gagal menyimpan harga konsumen: {exc}")
                else:
                    st.success("Harga konsumen berhasil disimpan.")
                    st.rerun()

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard", key="btn_back_master_prices"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()


# ====================================================
# ADMIN: MASTER FEE SPG & SUPERVISI
# ====================================================
def render_admin_fee_master():
    st.markdown("## 💸 Master Data: Fee SPG & Supervisi")
    st.caption(
        "Pilih tarif yang digunakan untuk perhitungan Budget dan tagihan. "
        "Tarif baru adalah contoh awal dan dapat diubah di master ini. "
        "Rumus Supervisi tetap 1 unit untuk setiap 2 SPG."
    )

    try:
        current_master = load_fee_master_config()
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        st.error(f"Gagal membaca master fee: {exc}")
        return

    fee_modes = [FEE_MASTER_MODE_OLD, FEE_MASTER_MODE_NEW]
    fee_mode_labels = {
        FEE_MASTER_MODE_OLD: "Fee Lama",
        FEE_MASTER_MODE_NEW: "Fee Baru",
    }
    with st.form("form_master_fee"):
        selected_mode = st.radio(
            "Pilih tarif yang digunakan",
            options=fee_modes,
            index=fee_modes.index(current_master["mode"]),
            format_func=lambda mode: fee_mode_labels[mode],
            key="master_fee_mode",
        )
        old_col, new_col = st.columns(2)
        with old_col:
            st.markdown("**Fee Lama**")
            old_fee_spg = st.number_input(
                "Fee SPG Lama (Rp/orang/hari)",
                min_value=0,
                step=10_000,
                value=current_master["fee_lama"]["fee_spg_per_hari"],
                key="master_fee_lama_spg",
            )
            old_fee_supervisi = st.number_input(
                "Fee Supervisi Lama (Rp/unit/hari)",
                min_value=0,
                step=10_000,
                value=current_master["fee_lama"]["fee_supervisi_per_hari"],
                key="master_fee_lama_supervisi",
            )
        with new_col:
            st.markdown("**Fee Baru**")
            new_fee_spg = st.number_input(
                "Fee SPG Baru (Rp/orang/hari)",
                min_value=0,
                step=10_000,
                value=current_master["fee_baru"]["fee_spg_per_hari"],
                key="master_fee_baru_spg",
            )
            new_fee_supervisi = st.number_input(
                "Fee Supervisi Baru (Rp/unit/hari)",
                min_value=0,
                step=10_000,
                value=current_master["fee_baru"]["fee_supervisi_per_hari"],
                key="master_fee_baru_supervisi",
            )
        save_clicked = st.form_submit_button("💾 Simpan Master Fee", type="primary")

    if save_clicked:
        try:
            save_fee_master(
                {
                    "mode": selected_mode,
                    "fee_lama": {
                        "fee_spg_per_hari": int(old_fee_spg),
                        "fee_supervisi_per_hari": int(old_fee_supervisi),
                    },
                    "fee_baru": {
                        "fee_spg_per_hari": int(new_fee_spg),
                        "fee_supervisi_per_hari": int(new_fee_supervisi),
                    },
                }
            )
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            st.error(f"Gagal menyimpan master fee: {exc}")
        else:
            trigger_auto_supabase_backup("Master Fee SPG & Supervisi")
            st.success("Master Fee SPG & Supervisi berhasil disimpan.")
            st.rerun()

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard", key="btn_back_master_fee"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()


def render_admin_management_fee_master():
    st.markdown("## 💼 Master Data: Management Fee")
    st.caption(
        "Pilih satu skema. Skema yang tersimpan digunakan pada perhitungan "
        "tagihan dan tetap berlaku setelah refresh atau aplikasi reboot."
    )

    try:
        current_master = load_management_fee_master()
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        st.error(f"Gagal membaca Master Management Fee: {exc}")
        return

    fee_modes = [
        MANAGEMENT_FEE_MODE_TARGET_BASED,
        MANAGEMENT_FEE_MODE_DEFAULT_10,
    ]
    mode_labels = {
        MANAGEMENT_FEE_MODE_TARGET_BASED:
            "Capai target 15% • Tidak capai target 10%",
        MANAGEMENT_FEE_MODE_DEFAULT_10:
            "Default Management Fee 10% (semua kondisi)",
    }
    with st.form("form_master_management_fee"):
        selected_mode = st.radio(
            "Pilih skema Management Fee",
            options=fee_modes,
            index=fee_modes.index(current_master["mode"]),
            format_func=lambda mode: mode_labels[mode],
            key="master_management_fee_mode",
        )
        save_clicked = st.form_submit_button(
            "💾 Simpan Master Management Fee",
            type="primary",
        )

    if save_clicked:
        try:
            save_management_fee_master({"mode": selected_mode})
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            st.error(f"Gagal menyimpan Master Management Fee: {exc}")
        else:
            trigger_auto_supabase_backup("Master Management Fee")
            st.success("Master Management Fee berhasil disimpan.")
            st.rerun()

    st.markdown("---")
    if st.button(
        "⬅️ Kembali ke Dashboard",
        key="btn_back_master_management_fee",
    ):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()
    st.stop()


# ====================================================
# DEFINISI FILE DATABASE LOKAL & KONFIGURASI GOOGLE SHEET
# ====================================================

def _stok_sup_key(tanggal_str: str, team_name: str, brand_name: str) -> str:
    return "|".join([
        str(tanggal_str or "").strip(),
        str(team_name or "").strip().casefold(),
        str(brand_name or "").strip().casefold(),
    ])


def load_stok_supervisi() -> dict:
    data = _read_json_safe(STOK_SUPERVISI_FILE)
    return data if isinstance(data, dict) else {}


def save_stok_supervisi(stok_map: dict) -> bool:
    cleaned = {}
    for k, v in (stok_map or {}).items():
        try:
            cleaned[str(k)] = max(0, int(float(v)))
        except (ValueError, TypeError):
            cleaned[str(k)] = 0
    write_json_atomic(STOK_SUPERVISI_FILE, cleaned)
    return True


def get_stok_awal_supervisi(tanggal_str: str, team_name: str, brand_name: str, stok_map: dict | None = None) -> int:
    smap = stok_map if isinstance(stok_map, dict) else load_stok_supervisi()
    key = _stok_sup_key(tanggal_str, team_name, brand_name)
    val = smap.get(key, 0)
    try:
        return max(0, int(float(val)))
    except (ValueError, TypeError):
        return 0


def load_harga_konsumen() -> dict:
    data = _read_json_safe(MASTER_HARGA_FILE)
    if isinstance(data, dict) and data:
        cleaned = {}
        for k, v in data.items():
            label = str(k or "").strip()
            if label:
                try:
                    cleaned[label] = max(0, int(float(v)))
                except (ValueError, TypeError):
                    cleaned[label] = 0
        if cleaned:
            return cleaned
    return dict(DEFAULT_HARGA_KONSUMEN)


def _validate_master_fee(value, key: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"Nilai `{key}` harus berupa nominal Rupiah non-negatif.")
    try:
        numeric_value = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Nilai `{key}` harus berupa nominal Rupiah non-negatif."
        ) from exc
    if (
        not math.isfinite(numeric_value)
        or numeric_value < 0
        or not numeric_value.is_integer()
    ):
        raise ValueError(f"Nilai `{key}` harus berupa bilangan bulat non-negatif.")
    return int(numeric_value)


def load_fee_master(path=None) -> dict[str, int]:
    master = load_fee_master_config(path)
    return dict(master[f"fee_{master['mode']}"])


def load_fee_master_config(path=None) -> dict:
    file_path = MASTER_FEE_FILE if path is None else path
    try:
        with open(file_path, encoding="utf-8") as fee_file:
            data = json.load(fee_file)
    except FileNotFoundError:
        return {
            "mode": FEE_MASTER_MODE_OLD,
            "fee_lama": dict(DEFAULT_FEE_MASTER),
            "fee_baru": dict(DEFAULT_FEE_MASTER_NEW),
        }
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"File master fee tidak dapat dibaca: {file_path}") from exc

    if not isinstance(data, dict):
        raise ValueError("Format master fee harus berupa object JSON.")

    if "fee_lama" not in data and "fee_baru" not in data:
        old_rates = {
            key: _validate_master_fee(data.get(key, default), key)
            for key, default in DEFAULT_FEE_MASTER.items()
        }
        return {
            "mode": FEE_MASTER_MODE_OLD,
            "fee_lama": old_rates,
            "fee_baru": dict(DEFAULT_FEE_MASTER_NEW),
        }

    mode = data.get("mode", FEE_MASTER_MODE_OLD)
    if not isinstance(mode, str) or mode not in {
        FEE_MASTER_MODE_OLD,
        FEE_MASTER_MODE_NEW,
    }:
        raise ValueError("Pilihan tarif Master Fee tidak dikenal.")

    defaults = {
        "fee_lama": DEFAULT_FEE_MASTER,
        "fee_baru": DEFAULT_FEE_MASTER_NEW,
    }
    cleaned = {"mode": mode}
    for fee_key, default_rates in defaults.items():
        rates = data.get(fee_key, default_rates)
        if not isinstance(rates, dict):
            raise ValueError(f"Data `{fee_key}` harus berupa object.")
        cleaned[fee_key] = {
            key: _validate_master_fee(rates.get(key, default), key)
            for key, default in default_rates.items()
        }
    return cleaned


def save_fee_master(fees: dict, path=None) -> dict[str, int]:
    if not isinstance(fees, dict):
        raise ValueError("Data master fee harus berupa object.")
    file_path = MASTER_FEE_FILE if path is None else path
    if "fee_lama" in fees or "fee_baru" in fees or "mode" in fees:
        current_master = load_fee_master_config(file_path)
        mode = fees.get("mode", current_master["mode"])
        if not isinstance(mode, str) or mode not in {
            FEE_MASTER_MODE_OLD,
            FEE_MASTER_MODE_NEW,
        }:
            raise ValueError("Pilihan tarif Master Fee tidak dikenal.")
        cleaned = {"mode": mode}
        defaults = {
            "fee_lama": DEFAULT_FEE_MASTER,
            "fee_baru": DEFAULT_FEE_MASTER_NEW,
        }
        for fee_key, default_rates in defaults.items():
            rates = fees.get(fee_key, current_master[fee_key])
            if not isinstance(rates, dict):
                raise ValueError(f"Data `{fee_key}` harus berupa object.")
            cleaned[fee_key] = {
                key: _validate_master_fee(rates.get(key, default), key)
                for key, default in default_rates.items()
            }
    else:
        old_rates = {
            key: _validate_master_fee(fees.get(key, default), key)
            for key, default in DEFAULT_FEE_MASTER.items()
        }
        current_master = load_fee_master_config(file_path)
        cleaned = {
            "mode": FEE_MASTER_MODE_OLD,
            "fee_lama": old_rates,
            "fee_baru": current_master["fee_baru"],
        }
    write_json_atomic(file_path, cleaned)
    return dict(cleaned[f"fee_{cleaned['mode']}"])


def load_management_fee_master(path=None) -> dict[str, str]:
    file_path = (
        MASTER_MANAGEMENT_FEE_FILE if path is None else path
    )
    try:
        with open(file_path, encoding="utf-8") as fee_file:
            data = json.load(fee_file)
    except FileNotFoundError:
        return dict(DEFAULT_MANAGEMENT_FEE_MASTER)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"File Master Management Fee tidak dapat dibaca: {file_path}"
        ) from exc

    if not isinstance(data, dict):
        raise ValueError("Format Master Management Fee harus berupa object JSON.")
    mode = data.get("mode", DEFAULT_MANAGEMENT_FEE_MASTER["mode"])
    if not isinstance(mode, str) or mode not in {
        MANAGEMENT_FEE_MODE_TARGET_BASED,
        MANAGEMENT_FEE_MODE_DEFAULT_10,
    }:
        raise ValueError("Skema Master Management Fee tidak dikenal.")
    return {"mode": mode}


def save_management_fee_master(master: dict, path=None) -> dict[str, str]:
    if not isinstance(master, dict):
        raise ValueError("Data Master Management Fee harus berupa object.")
    mode = master.get("mode", DEFAULT_MANAGEMENT_FEE_MASTER["mode"])
    if not isinstance(mode, str) or mode not in {
        MANAGEMENT_FEE_MODE_TARGET_BASED,
        MANAGEMENT_FEE_MODE_DEFAULT_10,
    }:
        raise ValueError("Skema Master Management Fee tidak dikenal.")
    cleaned = {"mode": mode}
    write_json_atomic(
        MASTER_MANAGEMENT_FEE_FILE if path is None else path,
        cleaned,
    )
    return cleaned


def save_harga_konsumen(harga_map: dict) -> bool:
    cleaned = {}
    for k, v in (harga_map or {}).items():
        label = str(k or "").strip()
        if label:
            try:
                cleaned[label] = max(0, int(float(v)))
            except (ValueError, TypeError):
                cleaned[label] = 0
    write_json_atomic(MASTER_HARGA_FILE, cleaned)
    trigger_auto_supabase_backup("Harga Konsumen")
    return True


def get_harga_konsumen_brand(brand: str, harga_map: dict | None = None) -> int:
    hmap = harga_map if isinstance(harga_map, dict) else load_harga_konsumen()
    b_key = normalize_brand_key(brand)
    if not b_key:
        return 0
    for k, v in hmap.items():
        if normalize_brand_key(k) == b_key:
            try:
                return max(0, int(float(v)))
            except (ValueError, TypeError):
                return 0
    return 0

def _warkop_status_key(kota: str, kecamatan: str, warkop: str) -> str:
    return "|".join([
        str(kota or "").strip().casefold(),
        str(kecamatan or "").strip().casefold(),
        str(warkop or "").strip().casefold(),
    ])


def load_warkop_visit_status_map() -> dict:
    data = _read_json_safe(WARKOP_VISIT_STATUS_FILE)
    return data if isinstance(data, dict) else {}


def save_warkop_visit_status_map(status_map: dict) -> bool:
    try:
        cleaned = {}
        for k, v in (status_map or {}).items():
            val = str(v or "").strip()
            if val in VISIT_STATUS_OPTIONS:
                cleaned[str(k)] = val
            elif "tidak" in val.casefold() or "opsional" in val.casefold():
                cleaned[str(k)] = VISIT_STATUS_TIDAK_WAJIB
            else:
                cleaned[str(k)] = VISIT_STATUS_WAJIB
        write_json_atomic(WARKOP_VISIT_STATUS_FILE, cleaned)
        return True
    except Exception as e:
        st.error(f"Gagal menyimpan status warkop wajib/tidak wajib: {e}")
        return False


def get_warkop_visit_status(kota: str, kecamatan: str, warkop: str, status_map: dict | None = None) -> str:
    smap = status_map if isinstance(status_map, dict) else load_warkop_visit_status_map()
    key = _warkop_status_key(kota, kecamatan, warkop)
    raw_val = smap.get(key)
    if raw_val in VISIT_STATUS_OPTIONS:
        return raw_val
    suffix = f"|{str(kecamatan or '').strip().casefold()}|{str(warkop or '').strip().casefold()}"
    for k, v in smap.items():
        if str(k).endswith(suffix) and v in VISIT_STATUS_OPTIONS:
            return v
    return VISIT_STATUS_TIDAK_WAJIB


def build_warkop_status_dataframe(df_lokasi: pd.DataFrame, status_map: dict | None = None) -> pd.DataFrame:
    smap = status_map if isinstance(status_map, dict) else load_warkop_visit_status_map()
    empty_cols = ["Kota", "Kecamatan", "Nama Warkop / LKK", "Alamat Warkop / LKK", "Status Kunjungan"]
    if df_lokasi is None or df_lokasi.empty:
        return pd.DataFrame(columns=empty_cols)

    c_kota = next((c for c in df_lokasi.columns if "kota" in str(c).lower()), None)
    c_kec = next((c for c in df_lokasi.columns if "kec" in str(c).lower() or "wilayah" in str(c).lower()), None)
    c_wrk = next((c for c in df_lokasi.columns if "warkop" in str(c).lower() or "lkk" in str(c).lower() or "nama" in str(c).lower()), None)
    c_alm = next((c for c in df_lokasi.columns if "alamat" in str(c).lower() or "address" in str(c).lower()), None)

    out = pd.DataFrame({
        "Kota": df_lokasi[c_kota].astype(str).str.strip().replace("", "Surabaya") if c_kota else "Surabaya",
        "Kecamatan": df_lokasi[c_kec].astype(str).str.strip() if c_kec else "",
        "Nama Warkop / LKK": df_lokasi[c_wrk].astype(str).str.strip() if c_wrk else "",
        "Alamat Warkop / LKK": (df_lokasi[c_alm].astype(str).str.strip().replace("", "-") if c_alm else "-"),
    })
    out = out[out["Nama Warkop / LKK"] != ""].reset_index(drop=True)

    out["Status Kunjungan"] = [
        get_warkop_visit_status(k, kc, w, smap)
        for k, kc, w in zip(out["Kota"], out["Kecamatan"], out["Nama Warkop / LKK"])
    ]
    return out[empty_cols]


def load_locked_lkk_points() -> dict:
    data = _read_json_safe(LOCKED_LKK_POINT_FILE)
    return data if isinstance(data, dict) else {}


def _valid_lkk_coordinates(latitude, longitude):
    """Validate optional WGS84 coordinates without accepting half a pair."""
    if latitude is None and longitude is None:
        return True
    try:
        lat, lon = float(latitude), float(longitude)
        return math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180
    except (TypeError, ValueError, OverflowError):
        return False


def _locked_lkk_file_guard():
    # Reuse the cross-process file guard introduced in phase 2.
    return _supabase_queue_guard(LOCKED_LKK_POINT_FILE)


def save_locked_lkk_point(team_name: str, point_info: dict) -> bool:
    key = str(team_name or "").strip().casefold()
    if not key or not isinstance(point_info, dict):
        st.error("Team dan informasi titik LKK wajib diisi.")
        return False
    if not str(point_info.get("warkop") or "").strip():
        st.error("Nama titik LKK tidak boleh kosong.")
        return False
    if not _valid_lkk_coordinates(point_info.get("latitude"), point_info.get("longitude")):
        st.error("Koordinat LKK tidak valid. Periksa latitude dan longitude GPS.")
        return False
    today_str = (datetime.utcnow() + timedelta(hours=7)).strftime("%Y-%m-%d")
    payload = dict(point_info)
    payload["team"] = str(team_name).strip()
    payload["status_kunjungan"] = str(payload.get("status_kunjungan") or VISIT_STATUS_WAJIB).strip()
    payload["tanggal"] = today_str
    payload["locked_at"] = _format_waktu_wib(datetime.utcnow() + timedelta(hours=7))
    try:
        with _locked_lkk_file_guard():
            all_locked = load_locked_lkk_points()
            history = all_locked.get(LOCKED_LKK_HISTORY_KEY)
            if not isinstance(history, list):
                history = []
            history.append({"team": str(team_name).strip(), **payload})
            all_locked[LOCKED_LKK_HISTORY_KEY] = history
            all_locked[key] = payload
            write_json_atomic(LOCKED_LKK_POINT_FILE, all_locked)
        return True
    except Exception as exc:
        st.error(f"Gagal menyimpan titik LKK aktif: {exc}")
        return False


def clear_locked_lkk_point(team_name: str) -> bool:
    """Clear one team's lock without overwriting changes from other sessions."""
    key = str(team_name or "").strip().casefold()
    if not key:
        return False
    try:
        with _locked_lkk_file_guard():
            all_locked = load_locked_lkk_points()
            if key in all_locked:
                all_locked.pop(key)
                write_json_atomic(LOCKED_LKK_POINT_FILE, all_locked)
        return True
    except Exception as exc:
        st.error(f"Gagal membuka kunci titik LKK: {exc}")
        return False


def get_active_locked_lkk_point_today(team_name: str, fallback_kota: str = "") -> dict | None:
    """Mengambil titik LKK yang sudah di-save / di-lock oleh Supervisi untuk team hari ini (WIB)."""
    today_str = (datetime.utcnow() + timedelta(hours=7)).strftime("%Y-%m-%d")
    all_locked = load_locked_lkk_points()
    key = str(team_name or "").strip().casefold()
    entry = all_locked.get(key)
    if not isinstance(entry, dict):
        return None
    if str(entry.get("tanggal", "")).strip() != today_str:
        return None
    warkop = str(entry.get("warkop", "") or "").strip()
    if not warkop:
        return None
    kota = str(entry.get("kota", fallback_kota) or fallback_kota).strip()
    if fallback_kota and kota and kota.casefold() != str(fallback_kota).strip().casefold():
        return None
    kec = str(entry.get("kecamatan", "") or "").strip()
    status_kunjungan = str(entry.get("status_kunjungan") or "").strip()
    if status_kunjungan not in VISIT_STATUS_OPTIONS:
        status_kunjungan = get_warkop_visit_status(kota, kec, warkop)
    return {
        "kota": kota,
        "kecamatan": kec,
        "warkop": warkop,
        "alamat": str(entry.get("alamat", "-") or "-").strip() or "-",
        "status_kunjungan": status_kunjungan,
        "nama_supervisi": str(entry.get("nama_supervisi", "") or "").strip(),
        "latitude": entry.get("latitude"),
        "longitude": entry.get("longitude"),
        "akurasi_meter": entry.get("akurasi_meter"),
        "locked_at": str(entry.get("locked_at", "") or "").strip(),
    }


@st.fragment(run_every="5s")
def _watch_for_spg_lkk_lock(team_name: str, fallback_kota: str = "") -> None:
    if get_active_locked_lkk_point_today(team_name, fallback_kota):
        st.rerun()
    st.caption("Menunggu titik LKK Supervisi — halaman diperiksa otomatis setiap 5 detik.")


def get_saved_contact_warkops_on_date(
    team_name: str,
    target_date_str: str,
    df_sup: pd.DataFrame | None = None,
) -> set[tuple[str, str]]:
    """Mengambil himpunan (kecamatan_casefold, warkop_casefold) yang sudah disimpan datanya lewat Save Jumlah Kontak Konsumen pada tanggal tertentu."""
    if df_sup is None:
        df_sup = load_supervisi_database()
    if df_sup is None or df_sup.empty:
        return set()

    mask = (
        df_sup["Promotor"].astype(str).str.strip().str.casefold()
        == str(team_name or "").strip().casefold()
    ) & (
        df_sup["Waktu"].astype(str).str.startswith(str(target_date_str or "").strip())
    )
    saved_pairs = set()
    for _, row in df_sup[mask].iterrows():
        w_val = str(row.get("Warkop_LKK", "") or "").strip().casefold()
        kc_val = str(row.get("Kecamatan", "") or "").strip().casefold()
        if w_val:
            saved_pairs.add((kc_val, w_val))
    return saved_pairs

def get_visit_count_warkop_in_week(
    target_date: date,
    df_sup: pd.DataFrame | None = None,
) -> dict[tuple[str, str, str], int]:
    """Hitung jumlah kunjungan (baris kontak tersimpan) per (kota, kecamatan, warkop)
    dalam minggu yang sama dengan target_date, lintas semua team/supervisi.

    Definisi minggu mengikuti _custom_week_ending (Minggu–Sabtu).
    """
    if df_sup is None:
        df_sup = load_supervisi_database()
    if df_sup is None or df_sup.empty:
        return {}

    week_end = _custom_week_ending(target_date)
    if week_end is None:
        return {}
    week_start = week_end - timedelta(days=6)

    df = df_sup.copy()
    df["_dt"] = _parse_waktu_series(df["Waktu"])
    df["_tgl"] = df["_dt"].dt.date
    df = df[df["_tgl"].between(week_start, week_end)]

    counts: dict[tuple[str, str, str], int] = {}
    for _, row in df.iterrows():
        kota = str(row.get("Kota_Kab", "") or "").strip().casefold()
        kec = str(row.get("Kecamatan", "") or "").strip().casefold()
        wrk = str(row.get("Warkop_LKK", "") or "").strip().casefold()
        if not wrk:
            continue
        key = (kota, kec, wrk)
        counts[key] = counts.get(key, 0) + 1
    return counts


def _sync_new_entry_to_supabase(entry_type, data, warning_key):
    try:
        flush_transaction_journal()
        flush_supabase_entry_queue()
        pending_count = pending_supabase_entry_count()
        if pending_count:
            st.session_state[warning_key] = (
                f"{pending_count} entry tersimpan lokal dan masih menunggu sinkronisasi Supabase."
            )
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        st.session_state[warning_key] = (
            f"Data tersimpan lokal, tetapi sinkronisasi Supabase tertunda: {exc}"
        )


def _snapshot_harga_transaksi(data: dict) -> dict:
    """Harga wajib valid dan disimpan saat transaksi baru dibuat."""
    data = dict(data)
    brand = str(data.get("Brand_Rokok") or "").strip()
    harga = get_harga_konsumen_brand(brand)
    if harga <= 0:
        raise ValueError(f"Harga brand {brand!r} belum tersedia/valid di Master Harga. Transaksi dibatalkan.")
    jumlah = int(float(data.get("Jumlah_Bungkus") or 0))
    if jumlah <= 0:
        raise ValueError("Jumlah bungkus harus lebih dari nol.")
    data["Harga_Konsumen"] = harga
    data["Omset_Rp"] = harga * jumlah
    rule = get_brand_target_rule(brand) or {}
    data["Target_Group_Snapshot"] = rule.get("group")
    data["Target_SPG_Snapshot"] = rule.get("target_spg")
    data["Target_Team_Snapshot"] = rule.get("target_team")
    # Snapshot fee hanya bila sumber master tersedia; tidak menebak target.
    fees = load_fee_master()
    data["Fee_SPG_Snapshot"] = fees.get("fee_spg_per_hari")
    data["Fee_Supervisi_Snapshot"] = fees.get("fee_supervisi_per_hari")
    data["Management_Fee_Mode_Snapshot"] = load_management_fee_master().get("mode")
    return data


def _apply_historical_price(frame: pd.DataFrame) -> pd.DataFrame:
    """Snapshot prioritas utama; data lama tanpa snapshot ditandai, bukan diberi harga sekarang."""
    frame = frame.copy()
    harga = pd.to_numeric(frame.get("Harga_Konsumen", pd.Series(index=frame.index, dtype=float)), errors="coerce")
    omset = pd.to_numeric(frame.get("Omset_Rp", pd.Series(index=frame.index, dtype=float)), errors="coerce")
    qty = pd.to_numeric(frame["Jumlah_Bungkus"], errors="coerce").fillna(0)
    frame["Harga_Konsumen"] = harga
    frame["Omset_Rp"] = omset.where(omset.notna(), qty * harga)
    frame["Harga_Historis_Belum_Verifikasi"] = harga.isna() | harga.le(0)
    return frame


def _transaction_journal():
    from ayu_transaction_integrity import TransactionJournal
    return TransactionJournal()


def _materialize_transaction(entry_type, data, path=None):
    target = path or (DB_FILE if entry_type == "spg_sale" else DB_SUPERVISI_KONTAK_FILE)
    columns = EXPECTED_COLUMNS if entry_type == "spg_sale" else EXPECTED_SUPERVISI_COLUMNS
    with _supabase_queue_guard(target):
        existing = pd.read_csv(target, dtype=str, keep_default_na=False) if os.path.exists(target) else pd.DataFrame(columns=columns)
        for column in columns:
            if column not in existing.columns:
                existing[column] = ""
        if str(data["Transaction_ID"]) not in set(existing["Transaction_ID"].astype(str)):
            incoming = pd.DataFrame([data]).reindex(columns=columns)
            existing = pd.concat([existing.reindex(columns=columns), incoming], ignore_index=True)
            write_dataframe_atomic(existing, target)
    st.cache_data.clear()


def recover_transaction_journal():
    journal = _transaction_journal()
    for record_id, entry_type, data in journal.pending_local():
        _materialize_transaction(entry_type, data)
        journal.mark_local(record_id)
    return journal


def flush_transaction_journal():
    journal = recover_transaction_journal()
    count = 0
    for record_id, entry_type, data in journal.pending_remote():
        entry = {"id": record_id, "record_id": record_id,
                 "entry_type": entry_type, "operation": "insert", "data": data}
        _post_supabase_entry(entry)
        journal.mark_remote(record_id)
        count += 1
    return count


def _save_new_transaction(entry_type, data, path=None):
    journal = _transaction_journal()
    record = journal.stage(entry_type, data)
    _materialize_transaction(entry_type, record, path)
    journal.mark_local(record["Transaction_ID"])
    return record


def append_spg_transaction_atomic(data: dict, db_path=None) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Transaksi SPG harus berupa dictionary.")
    return _save_new_transaction("spg_sale", _snapshot_harga_transaksi(data), db_path)

def import_transactions_atomic(incoming, mode, path, columns, dedupe_columns):
    """Read, merge and write while holding the same lock as live appends."""
    if mode not in ("Gabungkan & Hapus Duplikat", "Timpa Seluruh Data Lama"):
        raise ValueError("Mode impor tidak dikenal")
    if not isinstance(incoming, pd.DataFrame):
        raise ValueError("Data impor harus berupa DataFrame")
    # The same cross-process lock serializes import with live SPG appends.
    # Previously committed rows are backed up before replacement.
    with _supabase_queue_guard(path):
        existing = pd.read_csv(path) if os.path.exists(path) else pd.DataFrame(columns=columns)
        incoming = incoming.reindex(columns=columns)
        if mode == "Gabungkan & Hapus Duplikat":
            combined = pd.concat([existing.reindex(columns=columns), incoming], ignore_index=True)
            final = combined.drop_duplicates(subset=dedupe_columns, keep="last")
        else:
            final = incoming.copy()
        if os.path.exists(path):
            import shutil
            import datetime as _dt
            backup_path = (path + ".pre_import_" +
                           _dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f") +
                           "_" + uuid.uuid4().hex[:8] + ".bak")
            shutil.copy2(path, backup_path)
        write_dataframe_atomic(final, path)
    st.cache_data.clear()
    return final


def replace_transactions_atomic(incoming, path, columns, find_positions):
    """Hapus baris lama yang cocok lalu tambahkan baris baru dalam satu operasi terkunci.

    `find_positions(existing_raw, incoming)` dijalankan di dalam lock sehingga hasilnya
    selalu berdasarkan isi file terbaru. Backup CSV dibuat sebelum menulis.
    """
    if not isinstance(incoming, pd.DataFrame):
        raise ValueError("Data pengganti harus berupa DataFrame")
    with _supabase_queue_guard(path):
        if os.path.exists(path):
            existing = pd.read_csv(path)
            existing_raw = pd.read_csv(path, dtype=str, keep_default_na=False)
            if len(existing) != len(existing_raw):
                raise RuntimeError("Isi file berubah saat dibaca; ulangi penyimpanan.")
        else:
            existing = pd.DataFrame(columns=columns)
            existing_raw = pd.DataFrame(columns=columns)
        positions = set(find_positions(existing_raw, incoming))
        keep_mask = [pos not in positions for pos in range(len(existing))]
        kept = existing.reindex(columns=columns)[keep_mask]
        final = pd.concat([kept, incoming.reindex(columns=columns)], ignore_index=True)
        if os.path.exists(path):
            import shutil
            import datetime as _dt
            backup_path = (path + ".pre_import_" +
                           _dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f") +
                           "_" + uuid.uuid4().hex[:8] + ".bak")
            shutil.copy2(path, backup_path)
        write_dataframe_atomic(final, path)
    st.cache_data.clear()
    return len(positions)


def append_supervisi_transaction_atomic(data: dict, db_path=None) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Laporan Supervisi harus berupa dictionary.")
    return _save_new_transaction("supervisor_report", data, db_path)

def _save_spg_consumer_report(data: dict, form_nonce: int) -> None:
    data = _snapshot_harga_transaksi(data)
    data = append_spg_transaction_atomic(data)
    _sync_new_entry_to_supabase("spg_sale", data, "spg_sync_warning")

    st.session_state["draft_konsumen"] = ""
    st.session_state["draft_nohp"] = ""
    st.session_state["draft_ig"] = ""
    st.session_state["draft_bungkus"] = 0
    st.session_state["draft_bumo"] = ""
    st.session_state["draft_brand"] = ""
    st.session_state["draft_gender"] = "L"
    st.session_state["draft_range_umur"] = ""
    st.session_state["spg_form_nonce"] = form_nonce + 1
    st.session_state["spg_last_saved_msg"] = (
        f"✅ Data konsumen '{data['Nama_Konsumen']}' berhasil ditambahkan "
        f"({data['Jumlah_Bungkus']} bks {data['Brand_Rokok']})."
    )


def _backup_restore_preview(source: str, payload: dict, mode: str = "full_replace") -> pd.DataFrame:
    if mode not in RESTORE_MODE_LABELS:
        raise ValueError(f"Mode restore tidak dikenal: {mode}")
    dataset_labels = {
        "rekap_laporan": "Rekap laporan SPG",
        "rekap_supervisi": "Laporan supervisi",
        "jadwal_spg": "Jadwal SPG",
        "master_warkop": "Master Warkop/LKK",
    }
    is_full_snapshot = source in {"Supabase", "Google Sheet (Full)"}
    has_master_snapshot = is_full_snapshot or (
        source == "Google Sheet"
        and isinstance(payload.get("datasets"), dict)
        and isinstance(payload.get("master_data"), dict)
    )

    if is_full_snapshot:
        if source == "Supabase":
            validate_supabase_snapshot(payload)
        elif "snapshot_sha256" in payload:
            validate_supabase_snapshot(payload)
        datasets = payload.get("datasets")
        master_data = payload.get("master_data")
        if not isinstance(datasets, dict) or not isinstance(master_data, dict):
            raise RuntimeError("Struktur data backup tidak lengkap.")
        required_datasets = set(dataset_labels)
        if source == "Supabase":
            required_datasets.discard("master_warkop")  # backup lama belum memuatnya
        required_masters = {
            "nama_spg",
            "nama_team",
            "team_brand",
            "brand_rokok",
            "target_brand",
            "harga_konsumen",
            "plat_kendaraan",
            "jadwal_detail",
        }
        if not required_datasets.issubset(datasets) or not required_masters.issubset(master_data):
            raise RuntimeError("Ada bagian data wajib yang tidak tersedia pada backup.")
    elif source == "Google Sheet":
        datasets = payload
        master_data = {}
        if not isinstance(datasets, dict):
            raise RuntimeError("Data dari Google Sheet tidak valid.")
        if has_master_snapshot:
            datasets = payload["datasets"]
            master_data = payload["master_data"]
    else:
        raise RuntimeError("Sumber backup tidak dikenali.")

    preview_rows = []
    active_datasets = (
        set(dataset_labels)
        if mode in {"full_replace", "merge"}
        else RESTORE_MASTER_DATASETS
        if mode == "master_replace"
        else RESTORE_DATASETS
    )
    dataset_frames = {}
    for dataset_name, label in dataset_labels.items():
        if (source == "Supabase" and "snapshot_sha256" not in payload
                and dataset_name == "master_warkop"
                and len(datasets.get(dataset_name) or []) < 2):
            dataset_frames[dataset_name] = pd.DataFrame()
            preview_rows.append(
                {
                    "Data": label,
                    "Baris/item": 0,
                    "Tindakan": "Tidak ada di backup lama; data lokal dipertahankan",
                }
            )
            continue
        rows = datasets.get(dataset_name)
        if rows is None:
            if is_full_snapshot:
                raise RuntimeError(f"Data `{dataset_name}` tidak ditemukan pada backup.")
            dataframe = pd.DataFrame()
            row_count = 0
        elif isinstance(rows, list):
            try:
                dataframe = sheet_rows_to_df(rows)
            except (TypeError, ValueError) as exc:
                raise RuntimeError(
                    f"Format data `{dataset_name}` pada backup tidak valid."
                ) from exc
            row_count = len(dataframe)
        else:
            raise RuntimeError(f"Format data `{dataset_name}` pada backup tidak valid.")
        dataset_frames[dataset_name] = dataframe
        if source == "Google Sheet" and not rows:
            action = "Dilewati (tidak ada data)"
        elif row_count == 0:
            action = "Akan dikosongkan"
        else:
            action = "Akan diganti"
        if dataset_name in active_datasets and mode == "merge":
            action = "Akan digabung" if row_count else "Tidak ada data baru"
        preview_rows.append(
            {
                "Data": label,
                "Baris/item": row_count,
                "Tindakan": action if dataset_name in active_datasets else "Tidak diubah oleh mode ini",
            }
        )

    if source != "Supabase" and mode in {"full_replace", "master_replace", "merge"}:
        warkop_frame = dataset_frames["master_warkop"]
        latitude_column = next(
            (column for column in warkop_frame.columns if str(column).strip().casefold() == "latitude"),
            None,
        )
        longitude_column = next(
            (column for column in warkop_frame.columns if str(column).strip().casefold() == "longitude"),
            None,
        )
        if latitude_column is not None and longitude_column is not None:
            latitude = pd.to_numeric(warkop_frame[latitude_column], errors="coerce")
            longitude = pd.to_numeric(warkop_frame[longitude_column], errors="coerce")
            geotag_count = int((latitude.notna() & longitude.notna()).sum())
            geotag_action = (
                "Koordinat lengkap"
                if geotag_count == len(warkop_frame)
                else f"Geotag tersedia pada {geotag_count} dari {len(warkop_frame)} titik"
            )
        else:
            geotag_count = 0
            geotag_action = "Kolom koordinat tidak tersedia pada backup"
        preview_rows.append(
            {
                "Data": "Titik Warkop/LKK dengan geotag",
                "Baris/item": geotag_count,
                "Tindakan": geotag_action,
            }
        )

    if has_master_snapshot:
        master_labels = {
            "nama_spg": "Master nama SPG",
            "nama_supervisi": "Master nama Supervisi",
            "nama_team": "Master nama team",
            "team_brand": "Alokasi team & brand",
            "brand_rokok": "Master brand",
            "target_brand": "Target brand",
            "harga_konsumen": "Harga konsumen",
            "fee_master": "Master Fee SPG & Supervisi",
            "management_fee_master": "Master Management Fee",
            "plat_kendaraan": "Plat kendaraan",
            "jadwal_detail": "Detail jadwal",
            "jadwal_audit": "Log perubahan jadwal",
            "akses_user": "Akses user",
            "pengaturan_geotag": "Pengaturan geotag",
            "stok_supervisi": "Stok Supervisi",
            "titik_lkk_aktif": "Titik LKK aktif",
            "master_bumo": "Master BUMO",
            "geojson_index": "Indeks GeoJSON",
            "geojson_files": "File GeoJSON kecamatan",
            "data_event": "Event dan transaksi Event",
        }
        master_labels.update({
            "status_warkop": "Status kunjungan Warkop",
            "stok_supervisi": "Stok Supervisi",
            "titik_lkk_aktif": "Titik LKK aktif",
        })
        active_masters = (
            RESTORE_MASTER_KEYS | RESTORE_DATA_KEYS
            if mode in {"full_replace", "merge"}
            else RESTORE_MASTER_KEYS
            if mode == "master_replace"
            else RESTORE_DATA_KEYS
        )
        for master_name, label in master_labels.items():
            value = master_data.get(master_name)
            count = (
                len(value) if isinstance(value, (dict, list))
                else int(value is not None)
            )
            if master_name not in master_data:
                action = "Dipertahankan (tidak ada di Sheet)"
            elif value is None:
                action = "Dipertahankan (tidak ada di backup)"
            else:
                action = "Akan diganti"
            if master_name in active_masters and mode == "merge":
                action = (
                    "Akan digabung"
                    if value not in (None, {}, [])
                    else "Tidak ada item baru"
                )
            if master_name not in active_masters:
                action = "Tidak diubah oleh mode ini"
            preview_rows.append(
                {"Data": label, "Baris/item": count, "Tindakan": action}
            )
    return pd.DataFrame(preview_rows)


def _restore_google_sheet_data(data_gs: dict, mode: str = "full_replace"):
    if not isinstance(data_gs, dict):
        raise RuntimeError("Data dari Google Sheet tidak valid.")

    # Jika yang masuk ternyata snapshot penuh (datasets + master_data), arahkan ke restore snapshot penuh
    if isinstance(data_gs.get("datasets"), dict) and isinstance(data_gs.get("master_data"), dict):
        local_snapshot = load_supabase_backup_data()
        merged_snapshot = {
            **local_snapshot,
            **data_gs,
            "datasets": {**local_snapshot["datasets"], **data_gs["datasets"]},
            "master_data": {
                **local_snapshot["master_data"],
                **data_gs["master_data"],
            },
        }
        merged_snapshot.pop("snapshot_sha256", None)
        return restore_supabase_backup(merged_snapshot, mode=mode)

    local_snapshot = load_supabase_backup_data()
    merged_snapshot = {
        **local_snapshot,
        "datasets": {**local_snapshot["datasets"], **data_gs},
    }
    merged_snapshot.pop("snapshot_sha256", None)
    return restore_supabase_backup(merged_snapshot, mode=mode)


def render_google_sheet_backup_controls():
    pending_restore_key = "admin_pending_data_restore"
    with st.expander("☁️ Backup & Load Data", expanded=True):
        st.caption(
            "Snapshot Supabase mencakup data aplikasi, termasuk master Warkop/LKK, "
            "status kunjungan, data Event, dan GeoJSON. Google Sheets tetap mengikuti "
            "daftar tab backup yang dikonfigurasi."
        )

        try:
            pending_entries = pending_supabase_entry_count()
        except RuntimeError as exc:
            pending_entries = 0
            st.error(str(exc))
        if pending_entries:
            st.warning(f"Ada {pending_entries} entry yang belum tersinkron ke Supabase.")
            if st.button("🔁 Coba sinkronkan entry tertunda", key="retry_supabase_entries"):
                try:
                    with st.spinner("Menyinkronkan entry tertunda ke Supabase..."):
                        flush_transaction_journal()
                        flush_supabase_entry_queue()
                        remaining_entries = pending_supabase_entry_count()
                    if remaining_entries:
                        st.warning(f"{remaining_entries} entry masih menunggu sinkronisasi.")
                    else:
                        st.success("Semua entry tertunda berhasil disinkronkan.")
                except (OSError, RuntimeError) as exc:
                    st.error(f"Gagal menyinkronkan entry tertunda: {exc}")

        col_backup_gs, col_backup_supabase = st.columns(2)
        with col_backup_gs:
            btn_backup_gs = st.button(
                "⬆️ Backup ke Sheet",
                width="stretch",
                key="backup_google_sheet",
            )
        with col_backup_supabase:
            btn_backup_supabase = st.button(
                "⬆️ Backup ke Supabase",
                width="stretch",
                key="backup_supabase",
            )
        try:
            backup_choices = {
                item["id"]: _format_waktu_wib(
                    pd.Timestamp(item["created_at"]).tz_convert("Asia/Jakarta").tz_localize(None)
                )
                for item in list_supabase_backups()
            }
        except (RuntimeError, KeyError, TypeError, ValueError) as exc:
            backup_choices = {}
            st.caption(f"Daftar backup Supabase belum tersedia: {exc}")
        selected_backup_id = st.selectbox(
            "Versi backup Supabase yang akan dimuat (terbaru paling atas)",
            options=list(backup_choices),
            format_func=lambda value: backup_choices.get(value, str(value)),
            key="supabase_backup_version",
        )
        col_load_gs, col_load_supabase = st.columns(2)
        with col_load_gs:
            btn_load_gs = st.button(
                "⬇️ Load dari Sheet",
                width="stretch",
                key="load_google_sheet",
            )
        with col_load_supabase:
            btn_load_supabase = st.button(
                "⬇️ Load dari Supabase",
                width="stretch",
                key="load_supabase",
            )

        if btn_backup_gs:
            try:
                with st.spinner("Mem-backup data ke Google Sheet..."):
                    snapshot = load_supabase_backup_data()
                    payload = {
                        "action": "backup",
                        "backup_version": snapshot.get("backup_version", 1),
                        "datasets": snapshot["datasets"],
                        "master_data": snapshot["master_data"],
                    }
                    res_json = validate_google_sheet_backup_response(
                        post_google_sheet(payload)
                    )
                    if res_json.get("status") == "success":
                        st.success("✅ " + res_json.get("message", "Backup berhasil!"))
            except GoogleSheetBackupUnverifiedError as e:
                st.warning(str(e))
            except Exception as e:
                st.error(f"Error backup: {e}")

        if btn_backup_supabase:
            try:
                with st.spinner("Mem-backup data ke Supabase..."):
                    _post_full_backup()
                    os.environ[_AUTO_RESTORE_ENV_KEY] = json.dumps({"status": "restored"})
                    st.success("✅ Backup berhasil disimpan ke Supabase.")
            except Exception as e:
                st.error(f"Error backup Supabase: {e}")

        if btn_load_supabase:
            try:
                with st.spinner("Memuat backup terbaru dari Supabase..."):
                    backup = (
                        get_supabase_backup_by_id(selected_backup_id)
                        if selected_backup_id is not None
                        else get_latest_supabase_backup()
                    )
                    snapshot = backup["data"]
                    _backup_restore_preview("Supabase", snapshot)
                    st.session_state[pending_restore_key] = {
                        "source": "Supabase",
                        "payload": snapshot,
                        "created_at": backup.get("created_at", ""),
                        "is_latest": selected_backup_id in (None, next(iter(backup_choices), None)),
                    }
                    st.session_state["admin_restore_mode"] = "full_replace"
                    st.session_state["confirm_data_restore_understood"] = False
            except Exception as e:
                st.error(f"Error load Supabase: {e}")

        if btn_load_gs:
            try:
                with st.spinner("Memuat data dari Google Sheet..."):
                    res_json = post_google_sheet(
                        {"action": "load"}
                    )
                    if res_json.get("status") == "success" or res_json.get("ok") is True:
                        raw_data_gs = res_json.get("data", {})
                        has_full_snapshot = (
                            isinstance(raw_data_gs, dict)
                            and isinstance(raw_data_gs.get("datasets"), dict)
                            and isinstance(raw_data_gs.get("master_data"), dict)
                        )
                        if has_full_snapshot:
                            validate_google_sheet_load_response(raw_data_gs)
                            _backup_restore_preview("Google Sheet (Full)", raw_data_gs)
                            st.session_state[pending_restore_key] = {
                                "source": "Google Sheet (Full)",
                                "payload": raw_data_gs,
                                "created_at": raw_data_gs.get("restored_at", ""),
                            }
                        else:
                            data_gs = (
                                raw_data_gs.get("datasets", raw_data_gs)
                                if isinstance(raw_data_gs, dict)
                                else {}
                            )
                            _backup_restore_preview("Google Sheet", data_gs)
                            st.session_state[pending_restore_key] = {
                                "source": "Google Sheet",
                                "payload": data_gs,
                                "created_at": "",
                            }
                        st.session_state["admin_restore_mode"] = "full_replace"
                        st.session_state["confirm_data_restore_understood"] = False
                    else:
                        st.error("❌ " + res_json.get("message", "Gagal load."))
            except Exception as e:
                st.error(f"Error load: {e}")

        pending_restore = st.session_state.get(pending_restore_key)
        if pending_restore:
            source = pending_restore["source"]
            payload = pending_restore["payload"]
            selected_mode = st.selectbox(
                "Mode pemulihan",
                options=list(RESTORE_MODE_LABELS),
                format_func=lambda value: RESTORE_MODE_LABELS[value],
                key="admin_restore_mode",
            )
            try:
                preview = _backup_restore_preview(source, payload, selected_mode)
            except (RuntimeError, TypeError, ValueError) as exc:
                st.error(f"Pratinjau backup tidak dapat dibuat: {exc}")
                st.session_state.pop(pending_restore_key, None)
            else:
                is_full_backup_source = source in {"Supabase", "Google Sheet (Full)"}
                st.markdown("#### Pratinjau pemulihan")
                if is_full_backup_source:
                    created_at = pending_restore.get("created_at") or "tidak tersedia"
                    st.warning(
                        f"Backup {source} ({created_at}); mode **{RESTORE_MODE_LABELS[selected_mode]}**. "
                        "Pratinjau di bawah menunjukkan data yang akan berubah."
                    )
                else:
                    st.warning(
                        f"Mode **{RESTORE_MODE_LABELS[selected_mode]}**. "
                        "Dataset yang tidak tercantum di snapshot tidak diubah."
                    )
                st.dataframe(preview, hide_index=True, width="stretch")

                warkop_rows = preview.loc[
                    preview["Data"] == "Master Warkop/LKK",
                    "Baris/item"
                ]

                geotag_rows = preview.loc[
                    preview["Data"] == "Titik Warkop/LKK dengan geotag",
                    "Baris/item"
                ]

                warkop_count = (
                    int(warkop_rows.iloc[0])
                    if not warkop_rows.empty
                    else 0
                )

                geotag_count = (
                    int(geotag_rows.iloc[0])
                    if not geotag_rows.empty
                    else 0
                )

                if geotag_count < warkop_count:
                    st.warning(
                        f"Backup ini memiliki geotag untuk {geotag_count} dari "
                        f"{warkop_count} titik Warkop/LKK. Pemulihan dapat mengganti "
                        "master lokasi yang saat ini memiliki koordinat lebih lengkap."
                    )
                st.checkbox(
                    "Saya memahami bahwa pemulihan dapat mengganti data lokal.",
                    key="confirm_data_restore_understood",
                )
                confirm_col, cancel_col = st.columns(2)
                with confirm_col:
                    confirm_restore = st.button(
                        "Pulihkan data",
                        key="confirm_admin_data_restore",
                        type="primary",
                        width="stretch",
                        disabled=not st.session_state.get(
                            "confirm_data_restore_understood", False
                        ),
                    )
                with cancel_col:
                    cancel_restore = st.button(
                        "Batal",
                        key="cancel_admin_data_restore",
                        width="stretch",
                    )

                if cancel_restore:
                    st.session_state.pop(pending_restore_key, None)
                    st.rerun()
                if confirm_restore:
                    try:
                        with st.spinner(f"Memulihkan data dari {source}..."):
                            if is_full_backup_source:
                                restore_summary = restore_supabase_backup(
                                    payload, mode=selected_mode
                                )
                                if source == "Supabase":
                                    captured = payload.get("captured_at") or pending_restore.get("created_at")
                                    if (
                                        selected_mode in {"full_replace", "data_replace", "merge"}
                                        and pending_restore.get("is_latest")
                                    ):
                                        restore_newer_event_backup(pending_restore.get("created_at", ""))
                                    if selected_mode in {"full_replace", "data_replace", "merge"}:
                                        restore_summary["replay"] = replay_supabase_entries_into_local(captured)
                                    os.environ[_AUTO_RESTORE_ENV_KEY] = json.dumps({"status": "restored"})
                            else:
                                restore_summary = _restore_google_sheet_data(
                                    payload, mode=selected_mode
                                )
                    except Exception as e:
                        st.error(f"Gagal memulihkan data: {e}")
                    else:
                        st.session_state.pop(pending_restore_key, None)
                        dataset_summary = ", ".join(
                            f"{name}: {count} baris"
                            for name, count in restore_summary["datasets"].items()
                        ) or f"{restore_summary['files_written']} file"
                        replay = restore_summary.get("replay", {})
                        replay_counts = [
                            sum(replay.get(action, {}).values())
                            for action in ("inserted", "updated", "deleted")
                        ]
                        replay_text = (
                            f" Replay entry: {replay_counts[0]} insert, "
                            f"{replay_counts[1]} update, {replay_counts[2]} delete."
                            if replay
                            else ""
                        )
                        st.success(
                            f"✅ Data berhasil dipulihkan dari {source} "
                            f"dengan mode {RESTORE_MODE_LABELS[selected_mode]}. "
                            f"Hasil: {dataset_summary}; {restore_summary['files_written']} file. "
                            f"Safety snapshot: {restore_summary['safety_snapshot']}."
                            f"{replay_text}"
                        )
                        st.rerun()


def render_admin_data_backup():
    st.markdown("## ☁️ Backup & Unduh Data")
    st.caption("Kelola backup dan ekspor rekap. Pemulihan data menampilkan pratinjau sebelum diterapkan.")
    render_google_sheet_backup_controls()

    st.markdown("### 📥 Unduh Data Utama")
    st.caption(
        "File Excel berisi 2 sheet: **Rekap Laporan SPG** dan "
        "**Rekap Kontak Supervisi**."
    )

    @st.cache_data(show_spinner="Menyiapkan file Excel...")
    def _build_rekap_excel_bytes(laporan_signature: str, supervisi_signature: str) -> bytes:
        df_lap = load_database()
        df_sup = load_supervisi_database()

        if df_lap is None or df_lap.empty:
            df_lap = pd.DataFrame(columns=EXPECTED_COLUMNS)
        if df_sup is None or df_sup.empty:
            df_sup = pd.DataFrame(columns=EXPECTED_SUPERVISI_COLUMNS)

        buffer = BytesIO()
        with pd.ExcelWriter(buffer, engine="xlsxwriter") as writer:
            df_lap.to_excel(writer, sheet_name="Rekap_Laporan_SPG", index=False)
            df_sup.to_excel(writer, sheet_name="Rekap_Kontak_Supervisi", index=False)
        return buffer.getvalue()

    laporan = load_database()
    supervisi = load_supervisi_database()
    laporan_signature = f"{_file_mtime(DB_FILE)}_{len(laporan)}"
    supervisi_signature = (
        f"{_file_mtime(DB_SUPERVISI_KONTAK_FILE)}_{len(supervisi)}"
    )
    st.download_button(
        "⬇️ Download Semua Rekap (Excel, 2 Sheet)",
        data=_build_rekap_excel_bytes(laporan_signature, supervisi_signature),
        file_name="rekap_semua_data.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        width="stretch",
        key="download_rekap_all_excel_admin",
    )

    st.markdown("#### 🧹 Pembersihan Antrean Entry Supabase")
    st.caption(
        "Gunakan tombol ini jika antrean entry tertunda (`supabase_entry_sync_queue.json`) sudah ter-cover oleh backup penuh atau berisi data lama yang gagal disinkronkan."
    )

    if st.button("🗑️ Kosongkan Antrean Entry Tertunda", key="btn_clear_supabase_queue"):
        cleared = clear_supabase_entry_queue()
        st.cache_data.clear()
        st.success(f"✅ Antrean entry Supabase berhasil dikosongkan ({cleared:,} entry dibersihkan).")
        st.rerun()

# ====================================================
# FUNGSI BANTUAN UMUM
# ====================================================


def get_custom_week_info(dt):
    if pd.isna(dt):
        return "-", "-"
    from operational_calendar import operational_week
    _, _, year, number = operational_week(dt)
    return f"Minggu ke-{number} ({year})", (year, number)


def add_custom_week_columns(df, date_col="Waktu_Dt"):
    if df.empty or date_col not in df.columns:
        df["Periode_Minggu"] = "-"
        return df
    periods = []
    for val in df[date_col]:
        p_label, _ = get_custom_week_info(val)
        periods.append(p_label)
    df["Periode_Minggu"] = periods
    return df


@st.cache_data(show_spinner=False, max_entries=8)
def _cached_admin_dashboard_sales(path: str, mtime: int) -> pd.DataFrame:
    if not os.path.exists(path):
        sales = pd.DataFrame(columns=EXPECTED_COLUMNS)
    else:
        sales = _cached_load_db_transformed(path, mtime).copy()

    sales["Waktu_Dt"] = _parse_waktu_series(sales["Waktu"])
    sales["Tanggal_Date"] = sales["Waktu_Dt"].dt.date
    sales["Tanggal"] = sales["Waktu_Dt"].dt.strftime("%d-%m-%Y")
    sales = add_custom_week_columns(sales, "Waktu_Dt")
    sales["Minggu_Akhir"] = sales["Waktu_Dt"].map(_custom_week_ending)
    sales["Jumlah_Bungkus"] = pd.to_numeric(
        sales["Jumlah_Bungkus"], errors="coerce"
    ).fillna(0)
    sales["_Nama_SPG_Clean"] = sales["Nama_SPG"].fillna("").astype(str).str.strip()
    sales["SPG_Key"] = sales["_Nama_SPG_Clean"].map(
        lambda name: " ".join(name.casefold().split())
    )
    for column in ("Latitude", "Longitude"):
        if column in sales.columns:
            sales[f"_{column}_Num"] = pd.to_numeric(sales[column], errors="coerce")
    if "Brand_Rokok" in sales.columns:
        sales["_Brand_Rokok_Key"] = (
            sales["Brand_Rokok"].fillna("").map(normalize_brand_key)
        )
    return sales


def load_admin_dashboard_sales() -> pd.DataFrame:
    return _cached_admin_dashboard_sales(DB_FILE, _file_mtime(DB_FILE))


# ====================================================
# DATABASE TRANSAKSI & SUPERVISI
# ====================================================


def get_latest_supervisi_point_today(
    team_name: str,
    fallback_kota: str = "",
    fallback_kec: str = "",
    df_sup: pd.DataFrame | None = None,
) -> dict | None:
    """Mengambil titik LKK terbaru yang sudah diinput & disimpan oleh Supervisi hari ini untuk team tersebut."""
    today_str = (datetime.utcnow() + timedelta(hours=7)).strftime("%Y-%m-%d")
    if df_sup is None:
        df_sup = load_supervisi_database()
    if df_sup is None or df_sup.empty:
        return None

    mask = (
        df_sup["Promotor"].astype(str).str.strip().str.casefold()
        == str(team_name or "").strip().casefold()
    ) & (
        df_sup["Waktu"].astype(str).str.startswith(today_str)
    )
    if fallback_kota:
        mask = mask & (
            df_sup["Kota_Kab"].astype(str).str.strip().str.casefold()
            == str(fallback_kota).strip().casefold()
        )

    df_today = df_sup[mask].copy()
    if df_today.empty:
        return None

    parsed = _parse_waktu_series(df_today["Waktu"])
    if parsed.notna().any():
        df_today = df_today.assign(_dt=parsed).sort_values("_dt", ascending=False)
    else:
        df_today = df_today.iloc[::-1]

    for _, row in df_today.iterrows():
        warkop = str(row.get("Warkop_LKK", "") or "").strip()
        if warkop:
            return {
                "kota": str(row.get("Kota_Kab", fallback_kota) or fallback_kota).strip(),
                "kecamatan": str(row.get("Kecamatan", fallback_kec) or fallback_kec).strip(),
                "warkop": warkop,
                "alamat": str(row.get("Alamat_Warkop", "-") or "-").strip() or "-",
                "kontak": int(pd.to_numeric(row.get("Jumlah_Kontak_Manual", 0), errors="coerce") or 0),
                "waktu": str(row.get("Waktu", "") or "").strip(),
            }
    return None


def get_supervisi_points_today(
    team_name: str,
    fallback_kota: str = "",
    fallback_kec: str = "",
    df_sup: pd.DataFrame | None = None,
) -> list[dict]:
    """Mengambil daftar titik LKK unik yang sudah diinput Supervisi hari ini (terbaru di atas)."""
    today_str = (datetime.utcnow() + timedelta(hours=7)).strftime("%Y-%m-%d")
    if df_sup is None:
        df_sup = load_supervisi_database()
    if df_sup is None or df_sup.empty:
        return []

    mask = (
        df_sup["Promotor"].astype(str).str.strip().str.casefold()
        == str(team_name or "").strip().casefold()
    ) & (
        df_sup["Waktu"].astype(str).str.startswith(today_str)
    )
    if fallback_kota:
        mask = mask & (
            df_sup["Kota_Kab"].astype(str).str.strip().str.casefold()
            == str(fallback_kota).strip().casefold()
        )

    df_today = df_sup[mask].copy()
    if df_today.empty:
        return []

    parsed = _parse_waktu_series(df_today["Waktu"])
    if parsed.notna().any():
        df_today = df_today.assign(_dt=parsed).sort_values("_dt", ascending=False)
    else:
        df_today = df_today.iloc[::-1]

    points = []
    seen = set()
    for _, row in df_today.iterrows():
        warkop = str(row.get("Warkop_LKK", "") or "").strip()
        if not warkop:
            continue
        kec = str(row.get("Kecamatan", fallback_kec) or fallback_kec).strip()
        key = (kec.casefold(), warkop.casefold())
        if key in seen:
            continue
        seen.add(key)
        points.append({
            "kota": str(row.get("Kota_Kab", fallback_kota) or fallback_kota).strip(),
            "kecamatan": kec,
            "warkop": warkop,
            "alamat": str(row.get("Alamat_Warkop", "-") or "-").strip() or "-",
            "kontak": int(pd.to_numeric(row.get("Jumlah_Kontak_Manual", 0), errors="coerce") or 0),
            "waktu": str(row.get("Waktu", "") or "").strip(),
        })
    return points


# ====================================================
# MASTER WILAYAH / GEOJSON (ON-DEMAND PER KECAMATAN)
# ====================================================


# ====================================================
# MASTER BRAND / TARGET / TEAM / PLAT / NAMA TEAM (CACHED)
# ====================================================


def load_master_team_names():
    default_teams = {f"Team SPG {i}": f"Team SPG {i}" for i in range(1, 21)}
    data = _read_json_safe(MASTER_TEAM_NAME_FILE)
    uses_placeholder_names = not isinstance(data, dict) or all(
        str(data.get(key, key)).strip() == key for key in default_teams
    )
    scheduled_teams = get_schedule_team_names()[:20] if uses_placeholder_names else []
    if uses_placeholder_names and scheduled_teams:
        data = {
            f"Team SPG {i}": scheduled_teams[i - 1] if i <= len(scheduled_teams) else ""
            for i in range(1, 21)
        }
        save_master_team_names(data)
        return data
    if not isinstance(data, dict):
        save_master_team_names(default_teams)
        return default_teams
    for i in range(1, 21):
        key = f"Team SPG {i}"
        if key not in data:
            data[key] = key
        else:
            data[key] = str(data[key]).strip()
    return data


def save_master_team_names(team_names_dict):
    active_names = [str(name).strip() for name in team_names_dict.values() if str(name).strip()]
    if not active_names:
        st.error("Minimal satu nama team harus diisi. Unggah jadwal SPG untuk mengatur nama team otomatis.")
        return False
    if len({name.casefold() for name in active_names}) != len(active_names):
        st.error("Nama team tidak boleh duplikat.")
        return False
    try:
        write_json_atomic(
            MASTER_TEAM_NAME_FILE,
            {
                f"Team SPG {i}": str(team_names_dict.get(f"Team SPG {i}", "")).strip()
                for i in range(1, 21)
            },
        )
        trigger_auto_supabase_backup("Nama Team")
        return True
    except Exception as e:
        st.error(f"Gagal menyimpan master nama team: {e}")
        return False


def load_master_brands():
    data = _read_json_safe(MASTER_BRAND_FILE)
    return data if isinstance(data, list) else DEFAULT_BRANDS


def save_master_brands(brands):
    try:
        write_json_atomic(MASTER_BRAND_FILE, brands)
        return True
    except Exception as e:
        st.error(f"Gagal menyimpan file master_brand_rokok.json: {e}")
        return False


def load_master_team_brands():
    data = _read_json_safe(MASTER_TEAM_BRAND_FILE)
    return data if isinstance(data, dict) else {}


def save_master_team_brands(team_brands):
    try:
        cleaned_data = {
            str(team): [str(b).strip() for b in brands]
            for team, brands in team_brands.items()
        }
        write_json_atomic(MASTER_TEAM_BRAND_FILE, cleaned_data)
        trigger_auto_supabase_backup("Alokasi Brand Team")
        return True
    except Exception as e:
        st.error(f"❌ Gagal menyimpan ke `{MASTER_TEAM_BRAND_FILE}`: {e}")
        return False


def load_master_plat_kendaraan():
    data = _read_json_safe(MASTER_PLAT_FILE)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return list(data.values())
    return DEFAULT_PLATS


def save_master_plat_kendaraan(plat_list):
    write_json_atomic(MASTER_PLAT_FILE, plat_list)
    trigger_auto_supabase_backup("Plat Kendaraan")


def load_master_spgs():
    data = _read_json_safe(MASTER_SPG_FILE)
    return data if isinstance(data, list) else get_scheduled_spg_names() or DEFAULT_SPGS


def save_master_spgs(spgs):
    write_json_atomic(MASTER_SPG_FILE, spgs)
    persist_master_spg_names(spgs)
    trigger_auto_supabase_backup("Master Nama SPG")


def _spg_name_key(name: str) -> str:
    return " ".join(str(name or "").strip().casefold().split())


def load_spg_photos() -> dict:
    photos = _read_json_safe(MASTER_SPG_PHOTOS_FILE)
    if not isinstance(photos, dict):
        return {}
    return {
        _spg_name_key(name): photo
        for name, photo in photos.items()
        if _spg_name_key(name) and isinstance(photo, dict)
    }


def get_spg_photo_bytes(name: str, photos: dict | None = None) -> bytes | None:
    photo_map = photos if isinstance(photos, dict) else load_spg_photos()
    photo = photo_map.get(_spg_name_key(name))
    if not isinstance(photo, dict):
        return None
    encoded = photo.get("data")
    if not isinstance(encoded, str) or not encoded:
        return None
    try:
        return base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error):
        return None


def prepare_spg_photo(uploaded_file) -> dict:
    photo_bytes = uploaded_file.getvalue()
    if not photo_bytes:
        raise ValueError("File foto kosong.")
    if len(photo_bytes) > 8 * 1024 * 1024:
        raise ValueError("Ukuran foto maksimal 8 MB.")

    from PIL import Image, ImageOps

    try:
        with Image.open(BytesIO(photo_bytes)) as source_image:
            if source_image.format not in {"JPEG", "PNG", "WEBP"}:
                raise ValueError("Format foto harus JPEG, PNG, atau WebP.")
            if source_image.width * source_image.height > 25_000_000:
                raise ValueError("Resolusi foto terlalu besar.")
            image = ImageOps.exif_transpose(source_image).convert("RGB")
            image.thumbnail((600, 600))
            output = BytesIO()
            image.save(output, format="JPEG", quality=82, optimize=True)
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("File foto tidak dapat dibaca sebagai gambar.") from exc

    return {
        "mime_type": "image/jpeg",
        "data": base64.b64encode(output.getvalue()).decode("ascii"),
    }


def save_spg_photo(name: str, uploaded_file) -> None:
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("Pilih nama SPG terlebih dahulu.")
    photos = load_spg_photos()
    photos[_spg_name_key(clean_name)] = {
        "name": clean_name,
        **prepare_spg_photo(uploaded_file),
    }
    write_json_atomic(MASTER_SPG_PHOTOS_FILE, photos)
    trigger_auto_supabase_backup("Foto SPG")


def delete_spg_photo(name: str) -> None:
    photos = load_spg_photos()
    photos.pop(_spg_name_key(name), None)
    write_json_atomic(MASTER_SPG_PHOTOS_FILE, photos)
    trigger_auto_supabase_backup("Foto SPG")


def persist_master_spg_names(spgs):
    details = _read_json_safe(SCHEDULE_DETAIL_FILE)
    details = details if isinstance(details, dict) else {}
    details["master_spg_names"] = list(spgs) if isinstance(spgs, list) else []
    write_json_atomic(SCHEDULE_DETAIL_FILE, details)


def load_master_supervisors():
    data = _read_json_safe(MASTER_SUPERVISI_FILE)
    if not isinstance(data, list):
        access_data = _read_json_safe(MASTER_AKSES_FILE)
        supervisor_pins = (
            access_data.get("supervisi_pins", {})
            if isinstance(access_data, dict)
            else {}
        )
        data = list(supervisor_pins) if isinstance(supervisor_pins, dict) else []

    names = []
    seen = set()
    for value in data:
        name = str(value or "").strip()
        if name and name.casefold() not in seen:
            names.append(name)
            seen.add(name.casefold())
    return names


def save_master_supervisors(names):
    cleaned = []
    seen = set()
    for value in names if isinstance(names, list) else []:
        name = str(value or "").strip()
        if name and name.casefold() not in seen:
            cleaned.append(name)
            seen.add(name.casefold())
    write_json_atomic(MASTER_SUPERVISI_FILE, cleaned)
    trigger_auto_supabase_backup("Master Supervisi")


def load_master_bumo() -> list[str]:
    """Membaca daftar Merk / Brand dari Master_Bumo.xlsx untuk quick search BUMO."""
    if not os.path.exists(MASTER_BUMO_FILE):
        return []
    try:
        df_bumo = _cached_read_excel(MASTER_BUMO_FILE, _file_mtime(MASTER_BUMO_FILE))
        if df_bumo is None or df_bumo.empty:
            return []

        col_merk = next(
            (
                c
                for c in df_bumo.columns
                if "merk" in str(c).casefold() or "brand" in str(c).casefold()
            ),
            df_bumo.columns[1] if len(df_bumo.columns) > 1 else df_bumo.columns[0],
        )

        items = []
        seen = set()
        for val in df_bumo[col_merk].dropna().astype(str):
            clean_val = val.strip()
            if clean_val and clean_val.casefold() not in {"nan", "none", "-"}:
                if clean_val.casefold() not in seen:
                    seen.add(clean_val.casefold())
                    items.append(clean_val)
        return items
    except Exception:
        return []


# ====================================================
# JADWAL SPG
# ====================================================


# ====================================================
# TARGET BRAND PER SPG / TEAM
# ====================================================


# ====================================================
# FUNGSI REPORT REKAPITULASI PENJUALAN & KONTROL STOK ROKOK
# ====================================================
def render_rekapitulasi_penjualan_report(team_name: str, target_date_str: str, allow_edit_stok: bool = True):
    """Menampilkan komponen laporan:
    1. Rekap Penjualan 2 SPG & Kontrol Stok Rokok
    2. Breakdown Penjualan Per Nama SPG Hari Ini
    3. Rekap Stok Dibawa, Terjual 2 SPG & Sisa Stok Per Merk
    4. Rekap Kunjungan Warkop / LKK Hari Ini (4A Wajib Kunjung Belum Dikunjungi & 4B Semua Warkop Dikunjungi)
    """
    df_all_db = load_database()
    df_all_sup_db = load_supervisi_database()
    harga_konsumen_map = load_harga_konsumen()
    stok_sup_map = load_stok_supervisi()
    status_map_report = load_warkop_visit_status_map()
    df_warkop_master = build_warkop_status_dataframe(load_master_lokasi_excel(), status_map_report)

    df_team_spg_today = pd.DataFrame()
    if not df_all_db.empty and "Promotor" in df_all_db.columns:
        df_team_spg_today = df_all_db[
            (df_all_db["Promotor"].astype(str).str.strip().str.casefold() == str(team_name).strip().casefold())
            & (df_all_db["Waktu"].astype(str).str.startswith(str(target_date_str).strip()))
        ].copy()

    if not df_team_spg_today.empty:
        df_team_spg_today["Jumlah_Bungkus"] = pd.to_numeric(
            df_team_spg_today["Jumlah_Bungkus"], errors="coerce"
        ).fillna(0)
        df_team_spg_today = _apply_historical_price(df_team_spg_today)
        df_team_spg_today["Total_Uang_Rp"] = (
            df_team_spg_today["Jumlah_Bungkus"] * df_team_spg_today["Harga_Konsumen"]
        ).astype(int)

    df_team_sup_today = pd.DataFrame()
    if not df_all_sup_db.empty and "Promotor" in df_all_sup_db.columns:
        df_team_sup_today = df_all_sup_db[
            (df_all_sup_db["Promotor"].astype(str).str.strip().str.casefold() == str(team_name).strip().casefold())
            & (df_all_sup_db["Waktu"].astype(str).str.startswith(str(target_date_str).strip()))
        ].copy()
        if not df_team_sup_today.empty:
            df_team_sup_today["Jumlah_Kontak_Manual"] = pd.to_numeric(
                df_team_sup_today["Jumlah_Kontak_Manual"], errors="coerce"
            ).fillna(0).astype(int)

    all_brands_sup = load_master_brands()
    team_brands_sup_map = load_master_team_brands()
    team_names_sup_map = load_master_team_names()
    allowed_brands_sup = resolve_team_allowed_brands(
        team_name=team_name,
        all_brands=all_brands_sup,
        team_brands_map=team_brands_sup_map,
        team_names_map=team_names_sup_map,
        prefer_keyword_match=True,
    )

    sold_brands_today = (
        df_team_spg_today["Brand_Rokok"].dropna().astype(str).str.strip().unique().tolist()
        if not df_team_spg_today.empty
        else []
    )
    brand_list_sup_stok = list(
        dict.fromkeys([b for b in allowed_brands_sup if b] + [b for b in sold_brands_today if b])
    )

    try:
        parsed_target_date = datetime.strptime(str(target_date_str).strip(), "%Y-%m-%d").date()
    except ValueError:
        parsed_target_date = (datetime.utcnow() + timedelta(hours=7)).date()

    locked_point_today = get_active_locked_lkk_point_today(team_name=team_name)
    sched_spg_today = get_scheduled_personnel_for_team(
        team_name,
        parsed_target_date,
        selected_kecamatan=locked_point_today["kecamatan"] if locked_point_today else "",
    ).get("spg_all", [])
    tx_spg_today = (
        df_team_spg_today["Nama_SPG"].dropna().astype(str).str.strip().unique().tolist()
        if not df_team_spg_today.empty
        else []
    )
    spg_2_list = list(dict.fromkeys([s for s in sched_spg_today if s] + [s for s in tx_spg_today if s]))
    if not spg_2_list:
        spg_2_list = ["SPG 1", "SPG 2"]

    total_bks_2spg_today = int(df_team_spg_today["Jumlah_Bungkus"].sum()) if not df_team_spg_today.empty else 0
    total_uang_2spg_today = int(df_team_spg_today["Total_Uang_Rp"].sum()) if not df_team_spg_today.empty else 0

    # --- 1. REKAP PENJUALAN 2 SPG & KONTROL STOK ROKOK ---
    st.markdown(f"### 1️⃣ Rekap Penjualan 2 SPG & Kontrol Stok Rokok ({team_name})")
    st.caption("Dashboard Monitoring")

    st.info(
        f"💵 **Jumlah Uang Terkumpul ({target_date_str}) — Penjualan 2 SPG:** "
        f"**Rp {total_uang_2spg_today:,}** ({total_bks_2spg_today:,} bungkus • "
        f"SPG: {', '.join(tx_spg_today) if tx_spg_today else 'Belum ada penjualan'})"
    )

    today_wib_str = (datetime.utcnow() + timedelta(hours=7)).strftime("%Y-%m-%d")
    is_today_for_stok = (str(target_date_str).strip() == today_wib_str)

    if allow_edit_stok and is_today_for_stok:
        stok_sudah_diisi = any(
            get_stok_awal_supervisi(target_date_str, team_name, b, stok_sup_map) > 0
            for b in brand_list_sup_stok
        )
        edit_mode_key = f"edit_stok_mode_{team_name}_{target_date_str}"
        if edit_mode_key not in st.session_state:
            st.session_state[edit_mode_key] = False

        if not stok_sudah_diisi:
            # Mode input awal (sekali isi)
            with st.form(f"form_input_stok_supervisi_{team_name}_{target_date_str}"):
                st.markdown("#### 📥 Input Jumlah Stok Rokok yang Dibawa (Per Merk)")
                st.caption(
                    f"Tanggal: **{target_date_str}** • Team: **{team_name}** — "
                    "diisi satu kali per hari. Gunakan tombol koreksi jika ada kesalahan."
                )
                stok_input_dict = {}
                if not brand_list_sup_stok:
                    st.info("Belum ada daftar merk rokok untuk tim ini.")
                else:
                    for idx_b, b_name in enumerate(brand_list_sup_stok):
                        existing_stok = get_stok_awal_supervisi(target_date_str, team_name, b_name, stok_sup_map)
                        col_sb1, col_sb2 = st.columns([0.6, 0.4])
                        with col_sb1:
                            st.markdown(f"**🚬 {b_name}**")
                            st.caption(f"Harga konsumen: Rp {get_harga_konsumen_brand(b_name, harga_konsumen_map):,} / bks")
                        with col_sb2:
                            stok_input_dict[b_name] = st.number_input(
                                f"Stok dibawa {b_name}",
                                min_value=0,
                                step=1,
                                value=int(existing_stok),
                                label_visibility="collapsed",
                                key=f"inp_stok_sup_{team_name}_{target_date_str}_{idx_b}_{b_name}",
                            )
                btn_save_stok_sup = st.form_submit_button("💾 Simpan Stok Dibawa Supervisi", type="primary", width="stretch")
                if btn_save_stok_sup:
                    for b_name, qty_val in stok_input_dict.items():
                        k_stok = _stok_sup_key(target_date_str, team_name, b_name)
                        stok_sup_map[k_stok] = int(qty_val)
                    if save_stok_supervisi(stok_sup_map):
                        st.success("✅ Jumlah stok rokok yang dibawa Supervisi berhasil disimpan!")
                        st.rerun()
        else:
            if not st.session_state[edit_mode_key]:
                # Mode tampilan + tombol koreksi
                st.markdown("#### 📥 Stok Rokok yang Dibawa (Sudah Diisi)")
                st.caption(
                    f"Tanggal: **{target_date_str}** • Team: **{team_name}** — "
                    "stok sudah disimpan. Klik **✏️ Koreksi Stok** jika ada kesalahan input."
                )
                ringkasan_stok = [
                    {
                        "Merk_Rokok": b,
                        "Stok_Dibawa": get_stok_awal_supervisi(target_date_str, team_name, b, stok_sup_map),
                    }
                    for b in brand_list_sup_stok
                ]
                if ringkasan_stok:
                    render_toggleable_dataframe(
                        pd.DataFrame(ringkasan_stok),
                        state_key="view_tbl_stok_ringkas_sup",
                        title="Ringkasan Stok Dibawa",
                        width="stretch",
                        hide_index=True,
                    )
                if st.button(
                    "✏️ Koreksi Stok",
                    key=f"btn_edit_stok_{team_name}_{target_date_str}",
                    width="stretch",
                ):
                    st.session_state[edit_mode_key] = True
                    st.rerun()
            else:
                # Mode edit / koreksi
                with st.form(f"form_edit_stok_supervisi_{team_name}_{target_date_str}"):
                    st.markdown("#### ✏️ Koreksi Stok Rokok yang Dibawa")
                    st.caption(
                        f"Tanggal: **{target_date_str}** • Team: **{team_name}** — "
                        "ubah nilai yang salah, lalu simpan."
                    )
                    stok_input_dict = {}
                    for idx_b, b_name in enumerate(brand_list_sup_stok):
                        existing_stok = get_stok_awal_supervisi(target_date_str, team_name, b_name, stok_sup_map)
                        col_sb1, col_sb2 = st.columns([0.6, 0.4])
                        with col_sb1:
                            st.markdown(f"**🚬 {b_name}**")
                            st.caption(f"Harga konsumen: Rp {get_harga_konsumen_brand(b_name, harga_konsumen_map):,} / bks")
                        with col_sb2:
                            stok_input_dict[b_name] = st.number_input(
                                f"Stok dibawa {b_name}",
                                min_value=0,
                                step=1,
                                value=int(existing_stok),
                                label_visibility="collapsed",
                                key=f"inp_edit_stok_sup_{team_name}_{target_date_str}_{idx_b}_{b_name}",
                            )
                    col_btn_save, col_btn_cancel = st.columns(2)
                    with col_btn_save:
                        btn_save_edit = st.form_submit_button("💾 Simpan Koreksi Stok", type="primary", width="stretch")
                    with col_btn_cancel:
                        btn_cancel_edit = st.form_submit_button("↩️ Batal Koreksi", width="stretch")
                    if btn_save_edit:
                        for b_name, qty_val in stok_input_dict.items():
                            k_stok = _stok_sup_key(target_date_str, team_name, b_name)
                            stok_sup_map[k_stok] = int(qty_val)
                        if save_stok_supervisi(stok_sup_map):
                            st.session_state[edit_mode_key] = False
                            st.success("✅ Koreksi stok berhasil disimpan!")
                            st.rerun()
                    if btn_cancel_edit:
                        st.session_state[edit_mode_key] = False
                        st.rerun()

    st.markdown("---")
    # --- 2. BREAKDOWN PENJUALAN PER NAMA SPG HARI INI ---
    st.markdown("### 2️⃣ Breakdown Penjualan Per Nama SPG Hari Ini")
    spg_cols = st.columns(min(2, len(spg_2_list)) if spg_2_list else 1)
    for idx_s, spg_nm in enumerate(spg_2_list[:2]):
        df_s = (
            df_team_spg_today[
                df_team_spg_today["Nama_SPG"].astype(str).str.strip().str.casefold() == spg_nm.strip().casefold()
            ]
            if not df_team_spg_today.empty
            else pd.DataFrame()
        )
        bks_s = int(df_s["Jumlah_Bungkus"].sum()) if not df_s.empty else 0
        uang_s = int(df_s["Total_Uang_Rp"].sum()) if not df_s.empty else 0
        trx_s = int(len(df_s)) if not df_s.empty else 0
        with spg_cols[idx_s % len(spg_cols)]:
            render_dashboard_card(
                f"""
                <div>
                    <div class="card-person-name" style="font-size:0.85rem;font-weight:700;">👩‍💼 {spg_nm}</div>
                    <div class="card-value" style="margin-top:6px;">{bks_s:,} bks</div>
                    <div class="card-subtext">Rp {uang_s:,} • {trx_s} transaksi</div>
                </div>
                """,
                f"Penjualan SPG #{idx_s + 1} Hari Ini",
            )

    if not df_team_spg_today.empty:
        df_breakdown_spg_merk = (
            df_team_spg_today.groupby(["Nama_SPG", "Brand_Rokok"])
            .agg(
                Transaksi=("Nama_Konsumen", "count"),
                Terjual_Bungkus=("Jumlah_Bungkus", "sum"),
                Total_Uang_Rp=("Total_Uang_Rp", "sum"),
            )
            .reset_index()
        )
        df_breakdown_spg_merk["Terjual_Bungkus"] = df_breakdown_spg_merk["Terjual_Bungkus"].astype(int)
        df_breakdown_spg_merk["Total_Uang_Rp"] = df_breakdown_spg_merk["Total_Uang_Rp"].astype(int)
        render_toggleable_dataframe(
            format_sales_table(df_breakdown_spg_merk),
            state_key="view_tbl_rep_breakdown_spg_merk",
            title="Tabel Breakdown Penjualan Per SPG & Merk",
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("Belum ada penjualan SPG tercatat pada tanggal ini.")

    st.markdown("---")
    # --- 3. REKAP STOK DIBAWA, TERJUAL 2 SPG & SISA STOK PER MERK ---
    st.markdown("### 3️⃣ Rekap Stok Dibawa, Terjual 2 SPG & Sisa Stok Per Merk")
    rows_stok_rekap = []
    for b_name in brand_list_sup_stok:
        stok_dibawa = get_stok_awal_supervisi(target_date_str, team_name, b_name, stok_sup_map)
        df_b = (
            df_team_spg_today[
                df_team_spg_today["Brand_Rokok"].astype(str).str.strip().str.casefold() == b_name.strip().casefold()
            ]
            if not df_team_spg_today.empty
            else pd.DataFrame()
        )
        terjual_spg_b = int(df_b["Jumlah_Bungkus"].sum()) if not df_b.empty else 0
        sisa_stok_b = stok_dibawa - terjual_spg_b
        uang_b = int(df_b["Total_Uang_Rp"].sum()) if not df_b.empty else 0

        r_detail = {"Merk_Rokok": b_name, "Stok_Dibawa": stok_dibawa}
        for spg_nm in spg_2_list[:2]:
            col_key = f"Terjual_{spg_nm}"
            if not df_b.empty:
                val_spg_b = int(
                    df_b[df_b["Nama_SPG"].astype(str).str.strip().str.casefold() == spg_nm.strip().casefold()][
                        "Jumlah_Bungkus"
                    ].sum()
                )
            else:
                val_spg_b = 0
            r_detail[col_key] = val_spg_b

        r_detail["Total_Terjual_SPG"] = terjual_spg_b
        r_detail["Sisa_Stok"] = sisa_stok_b
        r_detail["Uang_Merk_Rp"] = uang_b
        rows_stok_rekap.append(r_detail)

    df_stok_rekap = pd.DataFrame(rows_stok_rekap) if rows_stok_rekap else pd.DataFrame()

    if not df_stok_rekap.empty:
        render_toggleable_dataframe(
            format_sales_table(df_stok_rekap),
            state_key="view_tbl_rep_stok_rekap",
            title="Tabel Rekap Stok Dibawa, Terjual & Sisa Stok",
            width="stretch",
            hide_index=True,
        )

        total_stok_dibawa_all = int(df_stok_rekap["Stok_Dibawa"].sum())
        total_terjual_all = int(df_stok_rekap["Total_Terjual_SPG"].sum())
        total_sisa_stok_all = int(df_stok_rekap["Sisa_Stok"].sum())
        st.info(
            f"📦 **Ringkasan Stok ({target_date_str}):** Stok Dibawa: **{total_stok_dibawa_all:,} bks** • "
            f"Terjual 2 SPG: **{total_terjual_all:,} bks** • "
            f"**Sisa Stok: {total_sisa_stok_all:,} bks**"
        )
    else:
        st.info("Belum ada data stok atau merk untuk direkap.")

# --- TOMBOL REVIEW VERTIKAL (MOBILE-FRIENDLY) + GRAND TOTAL UANG ---
    review_vert_key = f"review_vert_stok_{team_name}_{target_date_str}"
    is_vert_open = bool(st.session_state.get(review_vert_key, False))
    btn_vert_label = (
        "🙈 Tutup Review Vertikal"
        if is_vert_open
        else "📱 Review Hasil Vertikal & Grand Total Uang"
    )
    if st.button(
        btn_vert_label,
        key=f"btn_{review_vert_key}",
        width="stretch",
    ):
        st.session_state[review_vert_key] = not is_vert_open
        st.rerun()

    if st.session_state.get(review_vert_key, False):
        grand_total_uang = (
            int(df_stok_rekap["Uang_Merk_Rp"].sum())
            if not df_stok_rekap.empty and "Uang_Merk_Rp" in df_stok_rekap.columns
            else 0
        )
        st.success(
            f"**{escape(str(team_name))}** • 💵 **GRAND TOTAL UANG ({target_date_str}):** "
            f"**Rp {format_indonesian_number(grand_total_uang)}**"
        )
        if rows_stok_rekap:
            for r_item in rows_stok_rekap:
                with st.container(border=True):
                    st.markdown(
                        f"• **Merk Rokok:** {escape(str(r_item['Merk_Rokok']))}<br/>"
                        f"• **Stok Dibawa:** {format_indonesian_number(r_item['Stok_Dibawa'])}<br/>"
                        f"• **Total Terjual:** {format_indonesian_number(r_item['Total_Terjual_SPG'])}<br/>"
                        f"• **Sisa Stok:** {format_indonesian_number(r_item['Sisa_Stok'])}",
                        unsafe_allow_html=True,
                    )
        else:
            st.caption("Belum ada data rekap untuk ditampilkan.")

    st.markdown("---")
    # --- 4. REKAP KUNJUNGAN WARKOP / LKK HARI INI ---
    st.markdown(f"### 4️⃣ Rekap Kunjungan Warkop / LKK ({target_date_str})")

    # Kumpulkan data kunjungan dari log Supervisi dan transaksi SPG pada tanggal tersebut
    visited_records_map = {}

    if not df_team_sup_today.empty:
        for _, r_sup in df_team_sup_today.iterrows():
            w_nm = str(r_sup.get("Warkop_LKK", "") or "").strip()
            if not w_nm:
                continue
            kc_nm = str(r_sup.get("Kecamatan", "") or "").strip()
            kt_nm = str(r_sup.get("Kota_Kab", "Surabaya") or "Surabaya").strip()
            alm_nm = str(r_sup.get("Alamat_Warkop", "-") or "-").strip() or "-"
            wkt_nm = str(r_sup.get("Waktu", "") or "").strip()
            knt_val = int(pd.to_numeric(r_sup.get("Jumlah_Kontak_Manual", 0), errors="coerce") or 0)
            key_pair = (kc_nm.casefold(), w_nm.casefold())
            if key_pair not in visited_records_map:
                visited_records_map[key_pair] = {
                    "Kota": kt_nm,
                    "Kecamatan": kc_nm,
                    "Warkop_LKK": w_nm,
                    "Alamat_Warkop": alm_nm,
                    "Status_Kunjungan": get_warkop_visit_status(kt_nm, kc_nm, w_nm, status_map_report),
                    "Waktu_Kunjungan": wkt_nm,
                    "Jumlah_Kontak_Tim": knt_val,
                    "Jumlah_Konsumen_Beli": 0,
                    "Total_Bungkus_Terjual": 0,
                }
            else:
                visited_records_map[key_pair]["Jumlah_Kontak_Tim"] += knt_val
                if wkt_nm and (
                    not visited_records_map[key_pair]["Waktu_Kunjungan"]
                    or wkt_nm > visited_records_map[key_pair]["Waktu_Kunjungan"]
                ):
                    visited_records_map[key_pair]["Waktu_Kunjungan"] = wkt_nm

    if not df_team_spg_today.empty:
        for _, r_spg in df_team_spg_today.iterrows():
            w_nm = str(r_spg.get("Warkop_LKK", "") or "").strip()
            if not w_nm:
                continue
            kc_nm = str(r_spg.get("Kecamatan", "") or "").strip()
            kt_nm = str(r_spg.get("Kota_Kab", "Surabaya") or "Surabaya").strip()
            alm_nm = str(r_spg.get("Alamat_Warkop", "-") or "-").strip() or "-"
            wkt_nm = str(r_spg.get("Waktu", "") or "").strip()
            bks_val = int(pd.to_numeric(r_spg.get("Jumlah_Bungkus", 0), errors="coerce") or 0)
            key_pair = (kc_nm.casefold(), w_nm.casefold())
            if key_pair not in visited_records_map:
                visited_records_map[key_pair] = {
                    "Kota": kt_nm,
                    "Kecamatan": kc_nm,
                    "Warkop_LKK": w_nm,
                    "Alamat_Warkop": alm_nm,
                    "Status_Kunjungan": get_warkop_visit_status(kt_nm, kc_nm, w_nm, status_map_report),
                    "Waktu_Kunjungan": wkt_nm,
                    "Jumlah_Kontak_Tim": 0,
                    "Jumlah_Konsumen_Beli": 1,
                    "Total_Bungkus_Terjual": bks_val,
                }
            else:
                visited_records_map[key_pair]["Jumlah_Konsumen_Beli"] += 1
                visited_records_map[key_pair]["Total_Bungkus_Terjual"] += bks_val
                if wkt_nm and (
                    not visited_records_map[key_pair]["Waktu_Kunjungan"]
                    or wkt_nm > visited_records_map[key_pair]["Waktu_Kunjungan"]
                ):
                    visited_records_map[key_pair]["Waktu_Kunjungan"] = wkt_nm

    visited_keys_set = set(visited_records_map.keys())
    visited_warkop_names_only = {w for _, w in visited_keys_set}

    # Tentukan kecamatan yang relevan pada tanggal tersebut (jadwal tanggal tsb + warkop yang sudah dikunjungi)
    slots_for_date = get_scheduled_slots_for_date(parsed_target_date)
    active_kec_set = {
        str(s.get("kecamatan", "") or "").strip().casefold()
        for s in slots_for_date
        if str(s.get("team", "") or "").strip().casefold() == str(team_name or "").strip().casefold()
        and str(s.get("kecamatan", "") or "").strip()
    }
    for kc_k, _ in visited_keys_set:
        if kc_k:
            active_kec_set.add(kc_k)

    # --- 4A. DAFTAR WARKOP WAJIB KUNJUNG YANG BELUM DIKUNJUNGI ---
    st.markdown("#### 4A. Daftar Warkop Wajib Kunjung yang Belum Dikunjungi")
    unvisited_wajib_rows = []
    if not df_warkop_master.empty:
        wajib_df = df_warkop_master[df_warkop_master["Status Kunjungan"] == VISIT_STATUS_WAJIB].copy()
        if active_kec_set:
            wajib_df = wajib_df[
                wajib_df["Kecamatan"].astype(str).str.strip().str.casefold().isin(active_kec_set)
            ]
        for _, rw in wajib_df.iterrows():
            kt_w = str(rw.get("Kota", "") or "").strip()
            kc_w = str(rw.get("Kecamatan", "") or "").strip()
            nm_w = str(rw.get("Nama Warkop / LKK", "") or "").strip()
            alm_w = str(rw.get("Alamat Warkop / LKK", "-") or "-").strip() or "-"
            pair_w = (kc_w.casefold(), nm_w.casefold())
            if pair_w not in visited_keys_set and nm_w.casefold() not in visited_warkop_names_only:
                unvisited_wajib_rows.append({
                    "Kota": kt_w,
                    "Kecamatan": kc_w,
                    "Nama Warkop / LKK": nm_w,
                    "Alamat Warkop / LKK": alm_w,
                    "Status Kunjungan": VISIT_STATUS_WAJIB,
                })

    if unvisited_wajib_rows:
        df_4a = pd.DataFrame(unvisited_wajib_rows).sort_values(
            by=["Kecamatan", "Nama Warkop / LKK"]
        ).reset_index(drop=True)
        render_toggleable_dataframe(
            df_4a,
            state_key="view_tbl_rep_unvisited_wajib",
            title="Tabel Warkop Wajib Kunjung Belum Dikunjungi",
            width="stretch",
            hide_index=True,
        )
        st.warning(f"⚠️ Terdapat **{len(df_4a)}** warkop **Wajib Kunjung** yang belum dikunjungi pada {target_date_str}.")
    else:
        st.success(f"✅ Seluruh warkop **Wajib Kunjung** pada wilayah aktif ({target_date_str}) sudah dikunjungi!")

    # --- 4B. SEMUA WARKOP YANG DIKUNJUNGI HARI INI ---
    st.markdown("#### 4B. Semua Warkop yang Dikunjungi Hari Ini")
    if visited_records_map:
        df_4b = pd.DataFrame(list(visited_records_map.values())).sort_values(
            by=["Waktu_Kunjungan", "Kecamatan", "Warkop_LKK"],
            ascending=[False, True, True],
        ).reset_index(drop=True)
        render_toggleable_dataframe(
            format_sales_table(df_4b),
            state_key="view_tbl_rep_visited_warkop",
            title="Tabel Semua Warkop Dikunjungi Hari Ini",
            width="stretch",
            hide_index=True,
        )
        st.info(
            f"📍 **Ringkasan Kunjungan ({target_date_str}):** **{len(df_4b)}** warkop dikunjungi • "
            f"Total Kontak Tim: **{int(df_4b['Jumlah_Kontak_Tim'].sum()):,}** • "
            f"Konsumen Beli: **{int(df_4b['Jumlah_Konsumen_Beli'].sum()):,}** • "
            f"Terjual: **{int(df_4b['Total_Bungkus_Terjual'].sum()):,} bks**"
        )
    else:
        st.info(f"Belum ada warkop yang tercatat dikunjungi pada tanggal {target_date_str}.")


# ====================================================
# ENTRY POINT DAN ALUR UTAMA APLIKASI
# ====================================================
def run_app():
    try:
        _run_app_body()
    finally:
        # Juga berjalan saat st.rerun()/st.stop() setelah admin menyimpan.
        backup_if_files_changed()


def _run_app_body():
    # Terapkan tema dan jalankan pemulihan data saat aplikasi mulai.
    render_global_styles()
    _schedule_entry.recover_schedule_pair()
    restore_status = auto_restore_from_supabase_on_startup()
    try:
        _schedule_entry.freeze_past_schedule_details()
    except (OSError, TypeError, ValueError) as exc:
        st.warning(f"Detail jadwal lampau belum dapat dikunci: {exc}")
    if restore_status.get("status") == "error":
        st.warning(
            "Pemulihan data otomatis dari Supabase gagal. Data yang hanya tersimpan "
            "di penyimpanan sementara Streamlit dapat hilang setelah restart. "
            "Periksa konfigurasi/koneksi Supabase dan jalankan restore dari menu Backup & Restore."
            f"\n\nPenyebab: {restore_status.get('message') or 'tidak diketahui'}"
        )


    # ====================================================
    # INISIALISASI SESSION STATE
    # ====================================================

    if "logged_in" not in st.session_state:
        st.session_state["logged_in"] = False
    if "user_spg" not in st.session_state:
        st.session_state["user_spg"] = ""
    if "plat_mobil" not in st.session_state:
        st.session_state["plat_mobil"] = ""
    if "kota_kab" not in st.session_state:
        st.session_state["kota_kab"] = ""
    if "nama_supervisi_aktif" not in st.session_state:
        st.session_state["nama_supervisi_aktif"] = ""
    if "spg_terjadwal_list" not in st.session_state:
        st.session_state["spg_terjadwal_list"] = []
    if "sektor_terjadwal_login" not in st.session_state:
        st.session_state["sektor_terjadwal_login"] = ""
    if "spg_authenticated_name" not in st.session_state:
        st.session_state["spg_authenticated_name"] = ""
    if "show_titik_lkk_spg" not in st.session_state:
        st.session_state["show_titik_lkk_spg"] = False
    if "login_mode" not in st.session_state:
        st.session_state["login_mode"] = "SPG"
    if "admin_logged_in" not in st.session_state:
        st.session_state["admin_logged_in"] = False
    if "admin_view" not in st.session_state:
        st.session_state["admin_view"] = "Dashboard"
    if "draft_konsumen" not in st.session_state:
        st.session_state["draft_konsumen"] = ""
    if "draft_nohp" not in st.session_state:
        st.session_state["draft_nohp"] = ""
    if "draft_ig" not in st.session_state:
        st.session_state["draft_ig"] = ""
    if "draft_bungkus" not in st.session_state:
        st.session_state["draft_bungkus"] = 0
    if "draft_bumo" not in st.session_state:
        st.session_state["draft_bumo"] = ""
    if "draft_brand" not in st.session_state:
        st.session_state["draft_brand"] = ""
    if "draft_gender" not in st.session_state:
        st.session_state["draft_gender"] = "L"
    if "draft_range_umur" not in st.session_state:
        st.session_state["draft_range_umur"] = ""
    if "spg_form_nonce" not in st.session_state:
        st.session_state["spg_form_nonce"] = 0
    if "sup_kontak_nonce" not in st.session_state:
        st.session_state["sup_kontak_nonce"] = 0

    # ====================================================
    # AKSES TERPISAH HALAMAN ADMIN VIA QUERY PARAM (?page=admin)
    # ====================================================
    _qp_page = str(st.query_params.get("page", "")).strip().lower()
    _admin_portal_requested = (_qp_page == "admin")

    if not _admin_portal_requested:
        with st.sidebar:
            if st.button(
                "🔐 Masuk Panel Admin",
                key="open_admin_portal",
                width="stretch",
            ):
                st.query_params["page"] = "admin"
                st.rerun()

    if not _admin_portal_requested and st.session_state.get("admin_logged_in"):
        st.session_state["admin_logged_in"] = False

    # ====================================================
    # SIDEBAR ADMIN (HANYA TAMPIL SAAT ?page=admin AKTIF)
    # ====================================================
    if _admin_portal_requested and st.session_state["admin_logged_in"]:
        render_admin_sidebar()

    # ====================================================
    # HALAMAN ADMIN
    # ====================================================
    if _admin_portal_requested:
        if st.session_state["admin_logged_in"]:
            render_admin_page(st.session_state.get("admin_view", "Dashboard"))
        else:
            render_admin_login()
        st.stop()

    # ====================================================
    # HALAMAN LOGIN UTAMA (SPG, SUPERVISI & REKAPITULASI PENJUALAN)
    # ====================================================
    if not st.session_state["logged_in"]:
        st.markdown(
            """
            <div class="login-header">
                <div style="font-size: 2.2rem; margin-bottom: 4px;">📝</div>
                <span class="login-kicker">YC Agency</span>
                <h1>APLIKASI LAPORAN &amp; MONITORING SPG</h1>
                <p>Pantau aktivitas lapangan, jadwal tim, dan laporan penjualan dalam satu ruang kerja.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        render_spg_of_the_month_banner()

        st.markdown('<div class="section-title">1️⃣ Pilih Peran Masuk</div>', unsafe_allow_html=True)
        col_btn_mode1, col_btn_mode2, col_btn_mode3 = st.columns(3)
        with col_btn_mode1:
            if st.button(
                "📝 Masuk sebagai SPG",
                width="stretch",
                type="primary" if st.session_state["login_mode"] == "SPG" else "secondary",
            ):
                st.session_state["login_mode"] = "SPG"
                st.session_state["spg_authenticated_name"] = ""
                st.session_state["show_titik_lkk_spg"] = False
                st.rerun()

        with col_btn_mode2:
            if st.button(
                "👀 Masuk sebagai Supervisi",
                width="stretch",
                type="primary" if st.session_state["login_mode"] == "Supervisi" else "secondary",
            ):
                st.session_state["login_mode"] = "Supervisi"
                st.session_state["spg_authenticated_name"] = ""
                st.rerun()

        with col_btn_mode3:
            if st.button(
                "📊 Rekapitulasi Penjualan",
                width="stretch",
                type="primary" if st.session_state["login_mode"] == "Rekapitulasi" else "secondary",
            ):
                st.session_state["login_mode"] = "Rekapitulasi"
                st.session_state["spg_authenticated_name"] = ""
                st.rerun()

        today_wib = (datetime.utcnow() + timedelta(hours=7)).date()
        list_team_login = _scheduled_team_choices(
            get_scheduled_slots_for_date(today_wib)
        )
        akses_cfg_login = load_master_akses()

        if st.session_state["login_mode"] == "Rekapitulasi":
            st.markdown('<div class="section-title">2️⃣ Pilih Tim &amp; Tanggal Rekapitulasi</div>', unsafe_allow_html=True)
            with st.container(border=True):
                today_wib_rek = (datetime.utcnow() + timedelta(hours=7)).date()
                c_rek1, c_rek2 = st.columns([0.65, 0.35])
                with c_rek2:
                    tgl_rekap_input = st.date_input(
                        "📅 Tanggal Laporan",
                        value=today_wib_rek,
                        key="selected_date_rekapitulasi",
                    )
                list_team_rekap = _scheduled_team_choices(
                    get_scheduled_slots_for_date(tgl_rekap_input)
                )
                if not list_team_rekap:
                    st.info(
                        "Tidak ada team yang terjadwal pada tanggal "
                        f"{tgl_rekap_input.strftime('%d-%m-%Y')}."
                    )
                    st.stop()
                if (
                    st.session_state.get("selected_team_rekapitulasi")
                    not in list_team_rekap
                ):
                    st.session_state["selected_team_rekapitulasi"] = (
                        list_team_rekap[0]
                    )
                with c_rek1:
                    pilihan_user_rek = st.selectbox(
                        "👤 Nama Team Operasional",
                        list_team_rekap,
                        key="selected_team_rekapitulasi",
                    )

            apply_team_theme_css(pilihan_user_rek)
            st.markdown("---")
            render_rekapitulasi_penjualan_report(
                team_name=pilihan_user_rek,
                target_date_str=tgl_rekap_input.strftime("%Y-%m-%d"),
                allow_edit_stok=False,
            )

            st.markdown(
                """
                <div class="footer-note">
                    © 2026 Tumarso Monitoring System
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.stop()

        if not list_team_login:
            st.info("Tidak ada team yang terjadwal untuk hari ini.")
            st.stop()

        if st.session_state.get("selected_team_login") not in list_team_login:
            st.session_state["selected_team_login"] = list_team_login[0]

        st.markdown('<div class="section-title">2️⃣ Pilih Tim, Identitas &amp; Verifikasi Jadwal</div>', unsafe_allow_html=True)
        with st.container(border=True):
            pilihan_user = st.selectbox(
                "👤 Nama Team Operasional",
                list_team_login,
                key="selected_team_login",
                on_change=reset_session_on_user_change,
            )

            schedule_ok, schedule_warning_msg, auto_detected_kota, auto_kecamatan_list, matched_schedule_rows = get_schedule_info_for_team(pilihan_user)

            selected_sektor_login = ""
            if schedule_ok and len(auto_kecamatan_list) > 1:
                selected_sektor_login = st.selectbox(
                    "📍 Pilih Sektor / Kecamatan Terjadwal Hari Ini",
                    options=auto_kecamatan_list,
                    key="login_select_sektor_team",
                )
            elif schedule_ok and len(auto_kecamatan_list) == 1:
                selected_sektor_login = auto_kecamatan_list[0]

            personnel_info = (
                get_scheduled_personnel_for_team(pilihan_user, today_wib, selected_kecamatan=selected_sektor_login)
                if schedule_ok
                else {"found": False, "supervisi": [], "spg_1": [], "spg_2": [], "spg_all": [], "vehicles": [], "records": []}
            )

            if schedule_ok and personnel_info.get("records"):
                auto_detected_kota = personnel_info["records"][0].get("kota") or auto_detected_kota

            scheduled_vehicles = personnel_info.get("vehicles", []) if personnel_info.get("found") else []
            if schedule_ok and not scheduled_vehicles:
                scheduled_vehicles = get_scheduled_vehicles(matched_schedule_rows, today_wib)

            spv_names = personnel_info.get("supervisi", [])
            spg1_names = personnel_info.get("spg_1", [])
            spg2_names = personnel_info.get("spg_2", [])
            spg_all_names = personnel_info.get("spg_all", [])

            spg_login_selected = ""
            pin_login_input = ""

            if not schedule_ok:
                st.error("⚠️ **Tidak Ada Jadwal Team Tersebut Untuk Hari Ini**")
            else:
                spv_label = ", ".join(spv_names) if spv_names else "Belum diatur di jadwal"
                spg1_label = ", ".join(spg1_names) if spg1_names else "-"
                spg2_label = ", ".join(spg2_names) if spg2_names else "-"
                sektor_tampil = selected_sektor_login or (", ".join(auto_kecamatan_list) if auto_kecamatan_list else "-")
                st.success(
                    f"✅ **Jadwal Aktif Ditemukan**\n\n"
                    f"- **Wilayah / Sektor:** {auto_detected_kota} — **{sektor_tampil}**\n"
                    f"- **Supervisi:** **{spv_label}**\n"
                    f"- **SPG 1:** **{spg1_label}** | **SPG 2:** **{spg2_label}**"
                )
                if st.session_state["login_mode"] == "Supervisi":
                    if len(scheduled_vehicles) == 1:
                        st.info(f"🚗 Plat Kendaraan Terjadwal: **{scheduled_vehicles[0]}**")
                    elif not scheduled_vehicles:
                        st.warning("Plat kendaraan belum diatur pada jadwal team hari ini.")
                    else:
                        st.error(f"Terdapat lebih dari satu plat kendaraan ({', '.join(scheduled_vehicles)}). Samakan plat pada jadwal.")

                    pin_login_input = st.text_input(
                        f"🔐 PIN Supervisi ({spv_label})",
                        type="password",
                        placeholder="Masukkan PIN Supervisi",
                        key="login_pin_supervisi",
                    )
                else:
                    opsi_spg_login = spg_all_names if spg_all_names else load_master_spgs()
                    if opsi_spg_login:
                        spg_login_selected = st.selectbox(
                            "👩‍💼 Pilih Identitas Nama SPG Anda (Terkunci Selama Sesi)",
                            options=opsi_spg_login,
                            key="login_select_spg_identity",
                        )
                    if akses_cfg_login.get("require_spg_pin", False):
                        pin_login_input = st.text_input(
                            f"🔐 PIN SPG ({spg_login_selected or 'SPG'})",
                            type="password",
                            placeholder="Masukkan PIN SPG",
                            key="login_pin_spg",
                        )

            st.markdown("")
            btn_login = st.button(f"🚀 Lanjut Masuk ({st.session_state['login_mode']})", type="primary", width="stretch")

            if btn_login:
                if not schedule_ok:
                    st.error("❌ Akses ditolak: Tidak Ada Jadwal Team Tersebut Untuk Hari Ini.")
                elif st.session_state["login_mode"] == "Supervisi" and len(scheduled_vehicles) != 1:
                    st.error("❌ Akses Supervisi ditolak: plat kendaraan pada jadwal belum tersedia atau tidak konsisten.")
                elif st.session_state["login_mode"] == "Supervisi" and not verify_user_pin(
                    "Supervisi", spv_names[0] if spv_names else pilihan_user, pin_login_input, akses_cfg_login
                ):
                    st.error("❌ PIN Supervisi salah! Masukkan PIN yang sesuai agar data Supervisi tidak tertukar.")
                elif (
                    st.session_state["login_mode"] == "SPG"
                    and akses_cfg_login.get("require_spg_pin", False)
                    and not verify_user_pin("SPG", spg_login_selected, pin_login_input, akses_cfg_login)
                ):
                    st.error("❌ PIN SPG salah! Masukkan PIN SPG yang sesuai.")
                else:
                    st.session_state["logged_in"] = True
                    st.session_state["user_spg"] = pilihan_user
                    st.session_state["plat_mobil"] = scheduled_vehicles[0] if len(scheduled_vehicles) == 1 else "-"
                    st.session_state["kota_kab"] = auto_detected_kota
                    st.session_state["nama_supervisi_aktif"] = spv_names[0] if spv_names else ""
                    st.session_state["spg_terjadwal_list"] = spg_all_names
                    st.session_state["sektor_terjadwal_login"] = selected_sektor_login
                    st.session_state["spg_authenticated_name"] = spg_login_selected
                    st.session_state["show_titik_lkk_spg"] = False
                    st.rerun()

        st.markdown(
            """
            <div class="footer-note">
                © 2026 Tumarso Monitoring System
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.stop()

    # ====================================================
    # APLIKASI UTAMA SETELAH LOGIN (TEMA DINAMIS PER TEAM)
    # ====================================================
    apply_team_theme_css(st.session_state["user_spg"])

    # ====================================================
    # GPS, GEOFENCING, DAN KONTEKS JADWAL PENGGUNA
    # ====================================================
    daftar_kecamatan = get_geo_districts(st.session_state["kota_kab"]) or ["Kecamatan Default"]
    schedule_ok, _, _, daftar_kecamatan_terjadwal, _ = get_schedule_info_for_team(
        st.session_state["user_spg"]
    )
    from streamlit_js_eval import get_geolocation

    loc = get_geolocation()
    geotag_mode = load_geo_tag_mode()
    coords = loc.get("coords") if isinstance(loc, dict) else None
    gps_available = isinstance(coords, dict)
    city_geofence_result = None
    user_lat = None
    user_lon = None
    akurasi_meter = 0.0

    if gps_available:
        try:
            user_lat = float(coords["latitude"])
            user_lon = float(coords["longitude"])
            akurasi_meter = round(float(coords.get("accuracy", 0)), 1)
            if (
                not math.isfinite(user_lat)
                or not math.isfinite(user_lon)
                or not -90 <= user_lat <= 90
                or not -180 <= user_lon <= 180
            ):
                raise ValueError("GPS coordinates are outside valid ranges")
        except (KeyError, TypeError, ValueError):
            gps_available = False
            user_lat = None
            user_lon = None

    if gps_available:
        from shapely.geometry import Point

        point_user = Point(user_lon, user_lat)
        city_geofence_result = is_point_within_city(
            st.session_state["kota_kab"], point_user
        )

    is_inside_geofence = city_geofence_result is True
    can_submit_sale = can_submit_spg_sale(
        geotag_mode, gps_available, is_inside_geofence
    )

    # --- JADWAL & TITIK KUNJUNGAN TERKUNCI ---
    if not schedule_ok:
        daftar_kecamatan_terjadwal = daftar_kecamatan if daftar_kecamatan else ["Kecamatan Umum"]
    else:
        daftar_kecamatan_terjadwal = sorted(set(daftar_kecamatan_terjadwal))

    df_sup_today_all = load_supervisi_database()
    locked_point_today = get_active_locked_lkk_point_today(
        team_name=st.session_state["user_spg"],
        fallback_kota=st.session_state.get("kota_kab", ""),
    )
    latest_sup_contact = get_latest_supervisi_point_today(
        team_name=st.session_state["user_spg"],
        fallback_kota=st.session_state.get("kota_kab", ""),
        df_sup=df_sup_today_all,
    )

    df_master_excel = load_master_lokasi_excel()
    col_kec_excel = next(
        (c for c in df_master_excel.columns if "kec" in c.lower() or "wilayah" in c.lower()),
        None,
    ) if not df_master_excel.empty else None
    col_warkop_excel = next(
        (c for c in df_master_excel.columns if "warkop" in c.lower() or "lkk" in c.lower() or "nama" in c.lower()),
        None,
    ) if not df_master_excel.empty else None
    col_alamat_excel = next(
        (c for c in df_master_excel.columns if "alamat" in c.lower() or "address" in c.lower()),
        None,
    ) if not df_master_excel.empty else None

    # ====================================================
    # MODE SUPERVISI (2 MENU SAVE: SAVE TITIK LKK & SAVE JUMLAH KONTAK)
    # ====================================================
    if st.session_state["login_mode"] == "Supervisi":
        today_str_sup_hdr = (datetime.utcnow() + timedelta(hours=7)).strftime("%Y-%m-%d")
        saved_contact_pairs_today = get_saved_contact_warkops_on_date(
            team_name=st.session_state["user_spg"],
            target_date_str=today_str_sup_hdr,
            df_sup=df_sup_today_all,
        )
        saved_contact_warkops_names = {w_n for _, w_n in saved_contact_pairs_today}

        week_visit_counts = get_visit_count_warkop_in_week(
            target_date=(datetime.utcnow() + timedelta(hours=7)).date(),
            df_sup=df_sup_today_all,
        )
        kota_cf_sup = str(st.session_state.get("kota_kab", "")).strip().casefold()

        # Jika titik yang sedang di-lock sudah disimpan kontaknya hari ini, lepas lock-nya agar tidak mengunci warkop yang sudah selesai
        if locked_point_today:
            lp_kc = str(locked_point_today.get("kecamatan", "") or "").strip().casefold()
            lp_w = str(locked_point_today.get("warkop", "") or "").strip().casefold()
            if (lp_kc, lp_w) in saved_contact_pairs_today or lp_w in saved_contact_warkops_names:
                clear_locked_lkk_point(st.session_state["user_spg"])
                locked_point_today = None

        col_banner, col_logout = st.columns([0.8, 0.2])
        with col_banner:
            spv_aktif = st.session_state.get("nama_supervisi_aktif", "").strip()
            st.markdown(
                f"""
                <div class="user-banner">
                    <div class="user-banner-title">
                        <span>👤 {st.session_state['user_spg']}</span>
                        <span class="badge-mode">👀 Supervisi</span>
                    </div>
                    <div class="user-banner-sub">
                        🚗 Plat: <b>{st.session_state['plat_mobil']}</b> &nbsp;•&nbsp; 🏙️ Wilayah: <b>{st.session_state['kota_kab']}</b> &nbsp;•&nbsp; 🧑‍💼 SPV: <b>{spv_aktif or '-'}</b>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with col_logout:
            st.markdown("<div style='height: 12px;'></div>", unsafe_allow_html=True)
            if st.button("🚪 Keluar", width="stretch"):
                st.session_state["logged_in"] = False
                st.session_state["spg_authenticated_name"] = ""
                st.rerun()

        if not gps_available:
            st.warning("⚠️ **Info GPS:** Lokasi belum tersedia dari perangkat ini.")
        elif city_geofence_result is None:
            st.warning("⚠️ **Info GPS:** Batas poligon wilayah tidak dapat diverifikasi.")
        elif is_inside_geofence:
            st.success(
                f"📍 **GPS Aktif:** `{user_lat:.6f}`, `{user_lon:.6f}` (±{akurasi_meter}m) — **{st.session_state['kota_kab']}**"
            )
        else:
            st.warning(
                f"⚠️ **Info GPS:** Posisi Anda terdeteksi di luar poligon zona "
                f"{st.session_state['kota_kab']} (Lat: `{user_lat:.6f}`, Lon: `{user_lon:.6f}`)."
            )

        # Pilih atau kunci titik LKK, termasuk verifikasi koordinat dan duplikasi.
        st.markdown('<div class="section-title">📍 Titik Kunjungan Lapangan</div>', unsafe_allow_html=True)
        with st.container(border=True):
            col_sync_1, col_sync_2 = st.columns([0.78, 0.22])
            status_map_sup = load_warkop_visit_status_map()
            with col_sync_1:
                if locked_point_today:
                    st_lock = locked_point_today.get("status_kunjungan", VISIT_STATUS_WAJIB)
                    st.success(
                        f"🔒 **Titik LKK Terkunci Hari Ini:** **{locked_point_today['warkop']}** "
                        f"({locked_point_today['kecamatan']}) • **{st_lock}** • SPG sudah diizinkan menginput di titik ini."
                    )
                else:
                    st.warning(
                        "⚠️ **Titik LKK Belum Di-Save / Di-Lock.** Pilih Kecamatan & Warkop/LKK di bawah, "
                        "lalu klik **🔒 Save Titik LKK** agar SPG dapat mulai menginput."
                    )
            with col_sync_2:
                st.markdown("<div style='height: 18px;'></div>", unsafe_allow_html=True)
                if st.button("🔄 Refresh", key="btn_refresh_sup_points", width="stretch"):
                    st.rerun()

            default_kec_idx = 0
            if locked_point_today and locked_point_today.get("kecamatan") in daftar_kecamatan_terjadwal:
                default_kec_idx = daftar_kecamatan_terjadwal.index(locked_point_today["kecamatan"])

            kecamatan_pilihan = st.selectbox(
                f"Kecamatan Tujuan ({st.session_state['kota_kab']})",
                options=daftar_kecamatan_terjadwal,
                index=default_kec_idx,
                help="Kecamatan difilter otomatis sesuai penugasan jadwal hari ini yang dikelola di menu admin.",
            )

            filter_kategori_w = st.radio(
                "Filter Kategori Warkop",
                options=["Semua", VISIT_STATUS_WAJIB, VISIT_STATUS_TIDAK_WAJIB],
                horizontal=True,
                key="sup_filter_kategori_warkop",
            )

            filtered_warkop_list = []
            if not df_master_excel.empty and col_kec_excel and col_warkop_excel:
                mask = (
                    df_master_excel[col_kec_excel].astype(str).map(_normalize_district_key)
                    == _normalize_district_key(kecamatan_pilihan)
                )
                filtered_df_warkop = df_master_excel[mask]
                if filtered_df_warkop.empty:
                    filtered_df_warkop = df_master_excel.copy()
                raw_wrk_names = filtered_df_warkop[col_warkop_excel].dropna().astype(str).str.strip().tolist()
                seen_w = set()
                kc_cf = str(kecamatan_pilihan).strip().casefold()
                for w_item in raw_wrk_names:
                    w_cf = w_item.casefold()
                    if not w_item or w_cf in seen_w:
                        continue
                    seen_w.add(w_cf)
                    # Hilangkan warkop yang sudah disimpan datanya lewat Save Jumlah Kontak Konsumen hari ini
                    if (kc_cf, w_cf) in saved_contact_pairs_today or w_cf in saved_contact_warkops_names:
                        continue
                    # Hilangkan warkop yang sudah mencapai batas kunjungan mingguan
                    if week_visit_counts.get((kota_cf_sup, kc_cf, w_cf), 0) >= MAX_KUNJUNGAN_LKK_PER_MINGGU:
                        continue
                    st_item = get_warkop_visit_status(st.session_state["kota_kab"], kecamatan_pilihan, w_item, status_map_sup)
                    if filter_kategori_w != "Semua" and st_item != filter_kategori_w:
                        continue
                    filtered_warkop_list.append(w_item)

            # Inisialisasi awal: variabel ini dipakai setelah cabang if/else
            # (mis. render_address_box) sehingga harus selalu terdefinisi.
            is_manual_lkk = False
            manual_lkk_nama = ""
            manual_lkk_alamat = ""
            manual_lkk_status = VISIT_STATUS_WAJIB
            similar_lkk_matches = []
            nearby_lkk_matches = []
            exact_lkk_duplicate = None
            manual_lkk_polygon_result = None
            nama_warkop_efektif = ""

            if not filtered_warkop_list:
                st.info(
                    f"ℹ️ Semua warkop pada kategori **{filter_kategori_w}** di **{kecamatan_pilihan}** "
                    "sudah disimpan kontaknya hari ini, sudah mencapai batas "
                    f"{MAX_KUNJUNGAN_LKK_PER_MINGGU}x kunjungan minggu ini, atau belum ada titik tersisa. "
                    "Ubah filter kategori, atau pilih **Tambah LKK baru** di bawah."
                )


            default_w_idx = 0
            if locked_point_today and locked_point_today.get("warkop") in filtered_warkop_list:
                default_w_idx = filtered_warkop_list.index(locked_point_today["warkop"])

            opsi_warkop_dengan_manual = filtered_warkop_list + [MANUAL_LKK_SENTINEL] 
            nama_warkop_manual = st.selectbox(
                f"Warkop / LKK di {kecamatan_pilihan}",
                options=opsi_warkop_dengan_manual,
                index=default_w_idx,
                format_func=lambda w_name: (
                    MANUAL_LKK_SENTINEL
                    if w_name == MANUAL_LKK_SENTINEL
                    else f"[{'WAJIB' if get_warkop_visit_status(st.session_state['kota_kab'], kecamatan_pilihan, w_name, status_map_sup) == VISIT_STATUS_WAJIB else 'OPSI'}] {w_name}"
                ),
                help="Pilih warkop yang ada, atau tambah LKK baru jika belum terdaftar.",
            )


            is_manual_lkk = (nama_warkop_manual == MANUAL_LKK_SENTINEL)
            manual_lkk_nama = ""
            manual_lkk_alamat = ""
            manual_lkk_status = VISIT_STATUS_WAJIB
            similar_lkk_matches = []
            nearby_lkk_matches = []
            exact_lkk_duplicate = None
            manual_lkk_polygon_result = None

            if is_manual_lkk:
                st.markdown("##### ➕ Input LKK Baru")
                st.caption(
                    f"LKK baru akan ditambahkan ke Master Warkop pada kecamatan "
                    f"**{kecamatan_pilihan}** ({st.session_state['kota_kab']}). "
                    "Nama/alamat akan dicek dari master; GPS harus berada dalam poligon "
                    "kecamatan. Titik dalam radius "
                    f"{LKK_DUPLICATE_DISTANCE_WARNING_METERS} m dari master meminta konfirmasi."
                )
                manual_lkk_nama = st.text_input(
                    "Nama Warkop / LKK Baru",
                    placeholder="Contoh: Warkop Barokah Jaya",
                    key="sup_manual_lkk_nama",
                ).strip()
                manual_lkk_alamat = st.text_input(
                    "Alamat Warkop / LKK Baru",
                    placeholder="Contoh: Jl. Ngagel Tirto No. 10",
                    key="sup_manual_lkk_alamat",
                ).strip()
                manual_lkk_status = st.radio(
                    "Status Kunjungan LKK Baru",
                    options=VISIT_STATUS_OPTIONS,
                    index=0,
                    horizontal=True,
                    key="sup_manual_lkk_status",
                )
                if gps_available:
                    st.caption(
                        "Koordinat GPS saat ini: "
                        f"{user_lat:.6f}, {user_lon:.6f} "
                        f"(akurasi ±{akurasi_meter:.1f} m)."
                    )
                    manual_lkk_polygon_result = is_point_within_kecamatan(
                        str(kecamatan_pilihan),
                        user_lat,
                        user_lon,
                    )
                    if manual_lkk_polygon_result is True:
                        st.success(
                            f"✅ Koordinat berada di dalam poligon {kecamatan_pilihan}."
                        )
                    elif manual_lkk_polygon_result is False:
                        st.error(
                            f"❌ Koordinat GPS berada di luar poligon {kecamatan_pilihan}. "
                            "LKK baru tidak dapat disimpan untuk sektor ini."
                        )
                    else:
                        st.error(
                            f"❌ Poligon {kecamatan_pilihan} tidak tersedia untuk verifikasi. "
                            "LKK baru tidak dapat disimpan."
                        )
                else:
                    st.warning(
                        "Aktifkan izin lokasi/GPS pada browser dan tunggu "
                        "sampai lokasi tersedia sebelum menyimpan LKK baru."
                    )
                if manual_lkk_nama:
                    exact_lkk_duplicate = find_exact_lkk_master_duplicate(
                        df_master_excel,
                        st.session_state["kota_kab"],
                        str(kecamatan_pilihan),
                        manual_lkk_nama,
                        manual_lkk_alamat,
                    )
                    similar_lkk_matches = find_similar_lkk_master_names(
                        df_master_excel,
                        manual_lkk_nama,
                        st.session_state["kota_kab"],
                        str(kecamatan_pilihan),
                    )
                    if gps_available:
                        nearby_lkk_matches = find_nearby_lkk_master_points(
                            df_master_excel,
                            user_lat,
                            user_lon,
                        )
                if exact_lkk_duplicate:
                    st.error(
                        f"❌ **{exact_lkk_duplicate[0]}** dengan alamat yang sama sudah "
                        "terdaftar pada master untuk kecamatan ini. Gunakan titik yang "
                        "sudah terdaftar, jangan tambahkan ulang."
                    )
                if similar_lkk_matches:
                    matched_names = ", ".join(
                        f"**{name}** ({similarity:.0%})"
                        for name, similarity in similar_lkk_matches[:5]
                    )
                    st.warning(
                        f"Nama **{manual_lkk_nama}** sama atau mirip dengan nama di master "
                        f"untuk kecamatan ini: {matched_names}. Simpan hanya jika titik ini "
                        "memang lokasi yang berbeda."
                    )
                if nearby_lkk_matches:
                    nearby_names = "; ".join(
                        f"**{name}** ({distance:.0f} m"
                        + (f", {address}" if address else "")
                        + ")"
                        for name, address, distance in nearby_lkk_matches[:5]
                    )
                    st.warning(
                        "Koordinat GPS berjarak kurang dari "
                        f"{LKK_DUPLICATE_DISTANCE_WARNING_METERS} m dari titik master: "
                        f"{nearby_names}. Pastikan lokasi ini bukan warkop/LKK yang sama "
                        "sebelum melanjutkan."
                    )
            else:
                status_warkop_terpilih = get_warkop_visit_status(
                    st.session_state["kota_kab"], kecamatan_pilihan, nama_warkop_manual, status_map_sup
                )
                alamat_warkop_terpilih = "-"
                if not df_master_excel.empty and col_warkop_excel and col_alamat_excel:
                    match_row = df_master_excel[
                        df_master_excel[col_warkop_excel].astype(str).str.strip() == str(nama_warkop_manual).strip()
                    ]
                    if not match_row.empty:
                        alamat_warkop_terpilih = str(match_row.iloc[0][col_alamat_excel])

            if is_manual_lkk:
                status_warkop_terpilih = manual_lkk_status
                alamat_warkop_terpilih = manual_lkk_alamat or "-"
                nama_warkop_efektif = manual_lkk_nama
            else:
                nama_warkop_efektif = nama_warkop_manual

            _sisa_kuota = MAX_KUNJUNGAN_LKK_PER_MINGGU - week_visit_counts.get(
                (
                    kota_cf_sup,
                    str(kecamatan_pilihan).strip().casefold(),
                    str(nama_warkop_efektif).strip().casefold(),
                ),
                0,
            )
            st.caption(
                f"ℹ️ Sisa kuota kunjungan minggu ini untuk titik ini: **{max(_sisa_kuota, 0)}x** "
                f"(batas {MAX_KUNJUNGAN_LKK_PER_MINGGU}x per minggu, lintas semua supervisi)."
            )

            confirmation_state_key = "pending_lkk_duplicate_confirmation"
            similarity_signature = None
            duplicate_warning_present = bool(
                similar_lkk_matches or nearby_lkk_matches
            )
            if duplicate_warning_present:
                similarity_signature = _build_lkk_duplicate_confirmation_signature(
                    st.session_state["kota_kab"],
                    str(kecamatan_pilihan),
                    manual_lkk_nama,
                    manual_lkk_alamat,
                    similar_lkk_matches,
                    nearby_lkk_matches,
                )
            pending_similarity_signature = st.session_state.get(
                confirmation_state_key
            )
            if pending_similarity_signature and (
                pending_similarity_signature != similarity_signature
            ):
                st.session_state.pop(confirmation_state_key, None)
                pending_similarity_signature = None
            confirmation_pending = (
                duplicate_warning_present
                and pending_similarity_signature == similarity_signature
            )

            if confirmation_pending:
                st.warning(
                    "Ada indikasi nama mirip atau koordinat berdekatan dengan titik master. "
                    "Pastikan lokasi ini memang berbeda sebelum melanjutkan."
                )
                confirm_col, cancel_col = st.columns(2)
                with confirm_col:
                    save_requested = st.button(
                        "✅ Ya, tetap tambahkan",
                        type="primary",
                        width="stretch",
                        key="btn_confirm_similar_lkk",
                    )
                with cancel_col:
                    cancel_confirmation = st.button(
                        "Batal",
                        width="stretch",
                        key="btn_cancel_similar_lkk",
                    )
                if cancel_confirmation:
                    st.session_state.pop(confirmation_state_key, None)
                    st.rerun()
            else:
                save_requested = st.button(
                    "🔒 Save Titik LKK (Buka Akses Input SPG)",
                    type="primary",
                    width="stretch",
                    key="btn_save_lock_lkk",
                )

            if save_requested:
                if nama_warkop_manual == MANUAL_LKK_SENTINEL and not manual_lkk_nama:
                    st.error("❌ Nama LKK baru wajib diisi sebelum Save.")
                elif is_manual_lkk and not gps_available:
                    st.error(
                        "❌ Titik LKK baru belum disimpan karena lokasi GPS tidak tersedia. "
                        "Izinkan akses lokasi lalu coba lagi."
                    )
                elif is_manual_lkk and manual_lkk_polygon_result is not True:
                    st.error(
                        "❌ LKK baru hanya dapat disimpan jika koordinat GPS terverifikasi "
                        f"di dalam poligon {kecamatan_pilihan}."
                    )
                elif is_manual_lkk and exact_lkk_duplicate:
                    st.error(
                        "❌ LKK dengan nama dan alamat tersebut sudah terdaftar. "
                        "Pilih titik master yang ada, jangan menambahkannya ulang."
                    )
                elif duplicate_warning_present and not confirmation_pending:
                    st.session_state[confirmation_state_key] = similarity_signature
                    st.rerun()
                else:
                    st.session_state.pop(confirmation_state_key, None)
                    lock_key = (
                        str(st.session_state.get("kota_kab", "")).strip().casefold(),
                        str(kecamatan_pilihan).strip().casefold(),
                        str(nama_warkop_efektif).strip().casefold(),
                    )
                    # Baca ulang CSV tepat sebelum save untuk memperkecil race condition antar-sesi
                    fresh_counts = get_visit_count_warkop_in_week(
                        target_date=(datetime.utcnow() + timedelta(hours=7)).date(),
                    )
                    if fresh_counts.get(lock_key, 0) >= MAX_KUNJUNGAN_LKK_PER_MINGGU:
                        st.error(
                            f"❌ Warkop **{str(nama_warkop_efektif).strip()}** sudah dikunjungi "
                            f"**{MAX_KUNJUNGAN_LKK_PER_MINGGU}x** pada minggu ini. "
                            "Pilih titik LKK lain atau tunggu minggu berikutnya."
                        )
                    else:
                        if is_manual_lkk:
                            appended = append_new_lkk_to_master(
                                kota=st.session_state["kota_kab"],
                                kecamatan=str(kecamatan_pilihan).strip(),
                                nama_warkop=manual_lkk_nama,
                                alamat=manual_lkk_alamat,
                                latitude=user_lat,
                                longitude=user_lon,
                                allow_duplicate=confirmation_pending,
                            )
                            if not appended:
                                st.error(
                                    f"❌ Gagal menambahkan LKK baru. Kemungkinan nama "
                                    f"**{manual_lkk_nama}**, GPS tidak valid, atau file "
                                    "master tidak dapat disimpan."
                                )
                                st.stop()
                        saved_lock = save_locked_lkk_point(
                            team_name=st.session_state["user_spg"],
                            point_info={
                                "kota": st.session_state["kota_kab"],
                                "kecamatan": str(kecamatan_pilihan).strip(),
                                "warkop": str(nama_warkop_efektif).strip(),
                                "alamat": alamat_warkop_terpilih,
                                "status_kunjungan": status_warkop_terpilih,
                                "nama_supervisi": st.session_state.get(
                                    "nama_supervisi_aktif", ""
                                ),
                                "latitude": user_lat if gps_available else None,
                                "longitude": user_lon if gps_available else None,
                                "akurasi_meter": (
                                    akurasi_meter if gps_available else None
                                ),
                            },
                        )
                        if saved_lock:
                            # Verifikasi baca-ulang: pastikan lock benar-benar terbaca,
                            # supaya kegagalan tidak diam-diam (banner kembali "Belum Di-Save").
                            _verify_lock = get_active_locked_lkk_point_today(
                                team_name=st.session_state["user_spg"],
                                fallback_kota=st.session_state.get("kota_kab", ""),
                            )
                            if _verify_lock is None:
                                _lock_file_abs = os.path.abspath(LOCKED_LKK_POINT_FILE)
                                _raw_lock = load_locked_lkk_points()
                                _team_key = str(st.session_state["user_spg"]).strip().casefold()
                                _entry = _raw_lock.get(_team_key)
                                st.error(
                                    "❌ Titik tersimpan ke file tetapi tidak terbaca kembali sebagai lock aktif. "
                                    "Kirim detail ini ke developer:"
                                )
                                st.code(
                                    f"file        : {_lock_file_abs} (ada={os.path.exists(_lock_file_abs)})\n"
                                    f"kunci tim   : {_team_key!r}\n"
                                    f"kunci di file: {[k for k in _raw_lock.keys() if k != LOCKED_LKK_HISTORY_KEY]}\n"
                                    f"entri tim   : {_entry}\n"
                                    f"tanggal WIB : {(datetime.utcnow() + timedelta(hours=7)).strftime('%Y-%m-%d')}\n"
                                    f"kota sesi   : {st.session_state.get('kota_kab', '')!r}",
                                    language="text",
                                )
                                st.stop()
                            if is_manual_lkk:
                                st.success(
                                    f"✅ LKK baru **{manual_lkk_nama}** ({kecamatan_pilihan}) "
                                    f"berhasil ditambahkan ke Master Warkop & di-lock untuk SPG!"
                                )
                            else:
                                st.success(
                                    f"✅ Titik LKK **{str(nama_warkop_manual).strip()}** "
                                    f"({kecamatan_pilihan} • **{status_warkop_terpilih}**) "
                                    "berhasil di-save & di-lock!"
                                )
                            st.rerun()

            render_address_box(
                kecamatan_pilihan,
                nama_warkop_efektif if not is_manual_lkk or manual_lkk_nama else "(LKK baru — isi nama di atas)",
                status_warkop_terpilih,
                alamat_warkop_terpilih,
                "(Tidak ada warkop tersisa / belum dipilih)",
            )
        # Simpan jumlah kontak tim setelah kegiatan penjualan di titik LKK.
        st.markdown("---")
        st.markdown(f"### 👀 Dashboard Monitoring & Entry Supervisi: {st.session_state['user_spg']} (Plat Mobil: {st.session_state['plat_mobil']})")

        sup_nonce = st.session_state.get("sup_kontak_nonce", 0)
        with st.form(f"form_entry_kontak_supervisi_{sup_nonce}"):
            st.markdown("#### 📝 Save Jumlah Kontak Konsumen Tim (Setelah SPG Selesai Jualan)")
            if not str(nama_warkop_manual).strip():
                st.warning("Pilih dan save Titik LKK terlebih dahulu sebelum menyimpan jumlah kontak konsumen.")
            jumlah_kontak_input = st.number_input(
                f"Jumlah Kontak Konsumen Tim di {nama_warkop_manual or 'Titik LKK'}",
                min_value=0,
                step=1,
                value=0,
                key=f"input_jumlah_kontak_sup_{sup_nonce}",
                help="Masukkan jumlah total kontak konsumen tim di titik LKK ini setelah SPG selesai jualan (bersifat tim, tidak dipecah per SPG/brand).",
            )
            btn_simpan_kontak = st.form_submit_button("💾 Save Jumlah Kontak Konsumen", type="primary")

            if btn_simpan_kontak:
                if not str(nama_warkop_manual).strip():
                    st.error("❌ Gagal menyimpan kontak: Titik LKK belum dipilih/disimpan.")
                else:
                    df_sup_db = load_supervisi_database()
                    waktu_wib = datetime.utcnow() + timedelta(hours=7)
                    warkop_saved_clean = str(nama_warkop_manual).strip()
                    saved_point = locked_point_today or {}
                    saved_supervisi_name = str(
                        saved_point.get("nama_supervisi") or ""
                    ).strip()
                    if saved_supervisi_name.casefold() in {"", "-", "nan", "none"}:
                        saved_supervisi_name = str(
                            st.session_state.get("nama_supervisi_aktif", "")
                        ).strip()
                    saved_latitude = _normalize_map_coordinate(
                        saved_point.get("latitude"),
                        "latitude",
                    )
                    saved_longitude = _normalize_map_coordinate(
                        saved_point.get("longitude"),
                        "longitude",
                    )
                    if (
                        not math.isfinite(saved_latitude)
                        or not math.isfinite(saved_longitude)
                        or (saved_latitude == 0 and saved_longitude == 0)
                    ):
                        saved_latitude = user_lat if gps_available else None
                        saved_longitude = user_lon if gps_available else None
                    new_sup_row = {
                        "Waktu": _format_waktu_wib(waktu_wib),
                        "Promotor": st.session_state["user_spg"],
                        "Nama_Supervisi": saved_supervisi_name,
                        "Plat_Mobil": st.session_state["plat_mobil"],
                        "Kota_Kab": st.session_state["kota_kab"],
                        "Kecamatan": kecamatan_pilihan,
                        "Warkop_LKK": warkop_saved_clean,
                        "Alamat_Warkop": alamat_warkop_terpilih,
                        "Jumlah_Kontak_Manual": int(jumlah_kontak_input),
                        "Latitude": saved_latitude,
                        "Longitude": saved_longitude,
                    }
                    append_supervisi_transaction_atomic(new_sup_row)
                    _sync_new_entry_to_supabase(
                        "supervisor_report",
                        new_sup_row,
                        "sup_sync_warning",
                    )
                    clear_locked_lkk_point(st.session_state["user_spg"])
                    st.session_state["sup_kontak_nonce"] = sup_nonce + 1
                    st.session_state["sup_last_saved_msg"] = (
                        f"✅ Berhasil menyimpan **{jumlah_kontak_input} kontak tim** untuk titik "
                        f"**{warkop_saved_clean}**! Warkop otomatis dihapus dari daftar pilihan hari ini."
                    )
                    st.rerun()

        if st.session_state.get("sup_last_saved_msg"):
            st.success(st.session_state.pop("sup_last_saved_msg"))
        if st.session_state.get("sup_sync_warning"):
            st.warning(st.session_state.pop("sup_sync_warning"))
        # Tampilkan titik wajib yang belum selesai, lalu hitung ringkasan kinerja tim.
        # --- LIST WARKOP WAJIB KUNJUNG YANG BELUM DIKUNJUNGI DI BAWAH DASHBOARD SUPERVISI ---
        st.markdown("#### 📌 List Warkop Wajib Kunjung yang Belum Dikunjungi Hari Ini")
        df_wrk_all_sup = build_warkop_status_dataframe(df_master_excel, status_map_sup)
        unvisited_wajib_sup_rows = []
        if not df_wrk_all_sup.empty:
            wajib_sup_df = df_wrk_all_sup[
                (df_wrk_all_sup["Status Kunjungan"] == VISIT_STATUS_WAJIB)
                & (
                    df_wrk_all_sup["Kecamatan"].astype(str).str.strip().str.casefold()
                    == str(kecamatan_pilihan).strip().casefold()
                )
            ]
            for _, rw in wajib_sup_df.iterrows():
                nm_w = str(rw.get("Nama Warkop / LKK", "") or "").strip()
                kc_w = str(rw.get("Kecamatan", "") or "").strip()
                if (kc_w.casefold(), nm_w.casefold()) in saved_contact_pairs_today or nm_w.casefold() in saved_contact_warkops_names:
                    continue
                unvisited_wajib_sup_rows.append({
                    "Kota": rw.get("Kota", ""),
                    "Kecamatan": kc_w,
                    "Nama Warkop / LKK": nm_w,
                    "Alamat Warkop / LKK": rw.get("Alamat Warkop / LKK", "-"),
                    "Status Kunjungan": VISIT_STATUS_WAJIB,
                })

        if unvisited_wajib_sup_rows:
            render_toggleable_dataframe(
                pd.DataFrame(unvisited_wajib_sup_rows),
                state_key="view_tbl_sup_unvisited_wajib",
                title="Tabel Warkop Wajib Kunjung Belum Dikunjungi",
                width="stretch",
                hide_index=True,
            )
        else:
            st.success(f"✅ Semua warkop **Wajib Kunjung** di **{kecamatan_pilihan}** hari ini sudah dikunjungi & disimpan kontaknya.")

        st.markdown("---")

        # Muat transaksi dan supervisi untuk ringkasan tim pada hari ini.
        df_all_db = load_database()
        df_sup_db = load_supervisi_database()

        df_current_team_spg = pd.DataFrame()
        if not df_all_db.empty and "Promotor" in df_all_db.columns:
            df_current_team_spg = df_all_db[df_all_db["Promotor"] == st.session_state["user_spg"]].copy()

        df_current_team_sup = pd.DataFrame()
        if not df_sup_db.empty and "Promotor" in df_sup_db.columns:
            df_current_team_sup = df_sup_db[df_sup_db["Promotor"] == st.session_state["user_spg"]].copy()

        today_str_sup = (datetime.utcnow() + timedelta(hours=7)).strftime("%Y-%m-%d")
        harga_konsumen_map = load_harga_konsumen()

        df_team_spg_today = pd.DataFrame()
        if not df_current_team_spg.empty:
            df_current_team_spg["Jumlah_Bungkus"] = pd.to_numeric(
                df_current_team_spg["Jumlah_Bungkus"], errors="coerce"
            ).fillna(0)
            df_current_team_spg = _apply_historical_price(df_current_team_spg)
            df_current_team_spg["Total_Uang_Rp"] = (
                df_current_team_spg["Jumlah_Bungkus"] * df_current_team_spg["Harga_Konsumen"]
            ).astype(int)
            df_team_spg_today = df_current_team_spg[
                df_current_team_spg["Waktu"].astype(str).str.startswith(today_str_sup)
            ].copy()

        df_lkk_active_spg = pd.DataFrame()
        if not df_team_spg_today.empty and str(nama_warkop_manual).strip():
            df_lkk_active_spg = df_team_spg_today[
                df_team_spg_today["Warkop_LKK"].astype(str).str.strip() == str(nama_warkop_manual).strip()
            ]

        kontak_supervisi_team_lkk = 0
        if not df_current_team_sup.empty and str(nama_warkop_manual).strip():
            df_lkk_active_sup = df_current_team_sup[
                (df_current_team_sup["Warkop_LKK"].astype(str).str.strip() == str(nama_warkop_manual).strip())
                & (df_current_team_sup["Waktu"].astype(str).str.startswith(today_str_sup))
            ]
            if not df_lkk_active_sup.empty:
                kontak_supervisi_team_lkk = int(
                    pd.to_numeric(df_lkk_active_sup["Jumlah_Kontak_Manual"], errors="coerce").fillna(0).sum()
                )

        total_bks_2spg_today = int(df_team_spg_today["Jumlah_Bungkus"].sum()) if not df_team_spg_today.empty else 0
        total_uang_2spg_today = int(df_team_spg_today["Total_Uang_Rp"].sum()) if not df_team_spg_today.empty else 0
        spg_2spg_today_list = (
            df_team_spg_today["Nama_SPG"].dropna().astype(str).str.strip().unique().tolist()
            if not df_team_spg_today.empty else []
        )

        st.info(
            f"💵 **Jumlah Uang Terkumpul Hari Ini ({today_str_sup}) — Penjualan 2 SPG:** "
            f"**Rp {total_uang_2spg_today:,}** ({total_bks_2spg_today:,} bungkus • "
            f"SPG: {', '.join(spg_2spg_today_list) if spg_2spg_today_list else 'Belum ada penjualan'})"
        )

        col_mon1, col_mon2, col_mon3, col_mon4 = st.columns(4)
        with col_mon1:
            render_dashboard_card(f'<div class="card-value">{kontak_supervisi_team_lkk}</div>', "Kontak Supervisi Team")
        with col_mon2:
            total_konsumen_beli = len(df_lkk_active_spg)
            render_dashboard_card(f'<div class="card-value">{total_konsumen_beli}</div>', "Konsumen Beli (LKK Ini)")
        with col_mon3:
            render_dashboard_card(
                f'<div class="card-value-green">Rp {total_uang_2spg_today:,}</div>',
                "Uang Terkumpul 2 SPG Hari Ini",
            )
        with col_mon4:
            spg_list_str = ", ".join(spg_2spg_today_list) if spg_2spg_today_list else "Belum ada SPG"
            render_dashboard_card(
                f'<div class="card-value" style="font-size: 1.05rem; padding-top: 6px;">{spg_list_str}</div>',
                "SPG Bertugas Hari Ini",
            )

        st.markdown("---")
        render_rekapitulasi_penjualan_report(
            team_name=st.session_state["user_spg"],
            target_date_str=today_str_sup,
            allow_edit_stok=True,
        )

        st.markdown("---")
        st.markdown(f"#### 📊 Rekapitulasi Combine Per Titik LKK ({st.session_state['user_spg']})")

        df_rekap_sup = pd.DataFrame(columns=["Kecamatan", "Warkop_LKK", "Kontak_Supervisi_Team"])
        if not df_current_team_sup.empty:
            df_current_team_sup["Jumlah_Kontak_Manual"] = pd.to_numeric(df_current_team_sup["Jumlah_Kontak_Manual"], errors="coerce").fillna(0).astype(int)
            df_rekap_sup = (
                df_current_team_sup.groupby(["Kecamatan", "Warkop_LKK"])
                .agg(Kontak_Supervisi_Team=("Jumlah_Kontak_Manual", "sum"))
                .reset_index()
            )

        df_rekap_spg = pd.DataFrame(columns=["Kecamatan", "Warkop_LKK", "Alamat_Warkop", "Jumlah_SPG_Bertugas", "Konsumen_Beli", "Total_Omset_Bungkus", "Total_Uang_Rp"])
        if not df_current_team_spg.empty:
            if "Total_Uang_Rp" not in df_current_team_spg.columns:
                hmap_rekap = load_harga_konsumen()
                df_current_team_spg["Jumlah_Bungkus"] = pd.to_numeric(df_current_team_spg["Jumlah_Bungkus"], errors="coerce").fillna(0)
                df_current_team_spg["Total_Uang_Rp"] = (
                    df_current_team_spg["Jumlah_Bungkus"]
                    * df_current_team_spg["Brand_Rokok"].apply(lambda b: get_harga_konsumen_brand(b, hmap_rekap))
                ).astype(int)
            df_rekap_spg = (
                df_current_team_spg.groupby(["Kecamatan", "Warkop_LKK", "Alamat_Warkop"])
                .agg(
                    Jumlah_SPG_Bertugas=("Nama_SPG", lambda x: ", ".join(x.dropna().unique())),
                    Konsumen_Beli=("Nama_Konsumen", "count"),
                    Total_Omset_Bungkus=("Jumlah_Bungkus", "sum"),
                    Total_Uang_Rp=("Total_Uang_Rp", "sum"),
                )
                .reset_index()
            )

        if not df_rekap_sup.empty:
            if df_rekap_spg.empty:
                df_combine_rekap = df_rekap_sup.copy()
                df_combine_rekap["Jumlah_SPG_Bertugas"] = "-"
                df_combine_rekap["Konsumen_Beli"] = 0
                df_combine_rekap["Total_Omset_Bungkus"] = 0
                df_combine_rekap["Total_Uang_Rp"] = 0
                df_combine_rekap["Alamat_Warkop"] = "-"
            else:
                df_combine_rekap = pd.merge(df_rekap_sup, df_rekap_spg, on=["Kecamatan", "Warkop_LKK"], how="left").fillna({
                    "Kontak_Supervisi_Team": 0,
                    "Konsumen_Beli": 0,
                    "Total_Omset_Bungkus": 0,
                    "Total_Uang_Rp": 0,
                    "Jumlah_SPG_Bertugas": "-",
                    "Alamat_Warkop": "-",
                })

            df_combine_rekap["Kontak_Supervisi_Team"] = df_combine_rekap["Kontak_Supervisi_Team"].astype(int)
            df_combine_rekap["Konsumen_Beli"] = df_combine_rekap["Konsumen_Beli"].astype(int)
            df_combine_rekap["Total_Omset_Bungkus"] = df_combine_rekap["Total_Omset_Bungkus"].astype(int)
            df_combine_rekap["Total_Uang_Rp"] = df_combine_rekap["Total_Uang_Rp"].astype(int)
            df_combine_rekap = df_combine_rekap[
                ["Kecamatan", "Warkop_LKK", "Alamat_Warkop", "Jumlah_SPG_Bertugas", "Kontak_Supervisi_Team", "Konsumen_Beli", "Total_Omset_Bungkus", "Total_Uang_Rp"]
            ].sort_values(by="Total_Omset_Bungkus", ascending=False)
            render_toggleable_dataframe(
                format_sales_table(df_combine_rekap),
                state_key="view_tbl_sup_combine_rekap",
                title="Tabel Rekapitulasi Combine Per Titik LKK",
                width="stretch",
            )
        else:
            st.info("Titik LKK akan tampil di rekap setelah Supervisi menginput jumlah kontak.")

        st.markdown("#### 📑 Log Detail Transaksi Konsumen Beli (SPG) di Warkop Ini")
        if not df_lkk_active_spg.empty:
            render_toggleable_dataframe(
                format_sales_table(df_lkk_active_spg.drop(columns=["Waktu", "Promotor", "Plat_Mobil"], errors="ignore")),
                state_key="view_tbl_sup_log_detail_lkk",
                title="Tabel Log Detail Transaksi Konsumen Beli",
                width="stretch",
            )
        else:
            st.info(f"Belum ada data konsumen beli masuk untuk titik Warkop / LKK '{nama_warkop_manual or '-'}'.")

        st.stop()

    # ====================================================
    # MODE SPG (HEADER DI ATAS SENDIRI, FORM INPUT, TITIK LKK HIDE/UNHIDE DEFAULT HIDE)
    # ====================================================
    today_wib_spg = (datetime.utcnow() + timedelta(hours=7)).date()
    today_str_spg = today_wib_spg.strftime("%Y-%m-%d")
    sektor_aktif_spg = locked_point_today["kecamatan"] if locked_point_today else st.session_state.get("sektor_terjadwal_login", "")
    personnel_spg_today = get_scheduled_personnel_for_team(
        st.session_state["user_spg"],
        today_wib_spg,
        selected_kecamatan=sektor_aktif_spg,
    )
    daftar_spg_terjadwal = personnel_spg_today.get("spg_all", []) or st.session_state.get("spg_terjadwal_list", [])
    spg_locked_session = str(st.session_state.get("spg_authenticated_name") or "").strip()

    if spg_locked_session:
        nama_spg_manual = spg_locked_session
    elif daftar_spg_terjadwal:
        nama_spg_manual = daftar_spg_terjadwal[0]
    else:
        daftar_master_spg = load_master_spgs()
        nama_spg_manual = daftar_master_spg[0] if daftar_master_spg else "SPG"

    if locked_point_today:
        kecamatan_pilihan = locked_point_today["kecamatan"] or "-"
        nama_warkop_manual = locked_point_today["warkop"]
        alamat_warkop_terpilih = locked_point_today["alamat"]
        status_warkop_terpilih = locked_point_today.get("status_kunjungan", VISIT_STATUS_WAJIB)
    else:
        kecamatan_pilihan = "-"
        nama_warkop_manual = ""
        alamat_warkop_terpilih = "-"
        status_warkop_terpilih = "-"

    has_locked_lkk = locked_point_today is not None and str(nama_warkop_manual).strip() != ""

    # --- 1. HEADER TETAP DI ATAS SENDIRI ---
    col_banner, col_logout = st.columns([0.8, 0.2])
    with col_banner:
        spg_sesi_aktif = st.session_state.get("spg_authenticated_name", "").strip()
        spg_list_aktif = st.session_state.get("spg_terjadwal_list", [])
        personel_badge = f" &nbsp;•&nbsp; 👩‍💼 SPG Terkunci: <b>{spg_sesi_aktif or (', '.join(spg_list_aktif) if spg_list_aktif else nama_spg_manual)}</b>"
        st.markdown(
            f"""
            <div class="user-banner">
                <div class="user-banner-title">
                    <span>👤 {st.session_state['user_spg']}</span>
                    <span class="badge-mode">📝 SPG</span>
                </div>
                <div class="user-banner-sub">
                    🚗 Plat: <b>{st.session_state['plat_mobil']}</b> &nbsp;•&nbsp; 🏙️ Wilayah: <b>{st.session_state['kota_kab']}</b>{personel_badge}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col_logout:
        st.markdown("<div style='height: 12px;'></div>", unsafe_allow_html=True)
        if st.button("🚪 Keluar", width="stretch"):
            st.session_state["logged_in"] = False
            st.session_state["spg_authenticated_name"] = ""
            st.session_state["show_titik_lkk_spg"] = False
            st.session_state.pop("spg_pending_consumer_report", None)
            st.rerun()

    if st.session_state.get("spg_sync_warning"):
        st.warning(st.session_state.pop("spg_sync_warning"))

    # --- 2. FORM INPUT KONSUMEN ---
    if not has_locked_lkk:
        _watch_for_spg_lkk_lock(
            team_name=st.session_state["user_spg"],
            fallback_kota=st.session_state.get("kota_kab", ""),
        )
        st.error(
            "🔒 **Form Input SPG Terkunci:** Supervisi belum memilih dan menyimpan (**Save Titik LKK**) titik lokasi LKK hari ini. "
            "Setelah Supervisi menyimpan titik, halaman akan terbuka otomatis. Tombol refresh manual tetap tersedia di bagian **📍 Titik Kunjungan Lapangan**."
        )
    elif can_submit_sale and str(nama_spg_manual).strip() != "":
        if city_geofence_result is False:
            st.warning(
                f"Posisi GPS berada di luar poligon {st.session_state['kota_kab']}. "
                "Laporan tetap dapat dikirim sesuai pengaturan admin."
            )
        elif city_geofence_result is None:
            st.warning(
                "Batas poligon tidak dapat diverifikasi. Laporan tetap dapat dikirim "
                "sesuai pengaturan admin."
            )
        if st.session_state.get("spg_last_saved_msg"):
            st.balloons()
            st.success(st.session_state.pop("spg_last_saved_msg"))

        spg_nonce = st.session_state.get("spg_form_nonce", 0)
        pending_consumer_report = st.session_state.get(
            "spg_pending_consumer_report"
        )
        with st.form(f"form_laporan_spg_{spg_nonce}"):
            st.markdown("### 📝 Form Input Laporan Konsumen")
            st.caption(
                f"Team: **{st.session_state['user_spg']}** • SPG: **{str(nama_spg_manual).strip()}** • "
                f"Titik Terkunci: **{str(nama_warkop_manual).strip()}**"
            )

            all_master_brands = load_master_brands()
            team_brands_map = load_master_team_brands()
            team_names_map = load_master_team_names()
            allowed_brands_for_team = resolve_team_allowed_brands(
                team_name=st.session_state["user_spg"],
                all_brands=all_master_brands,
                team_brands_map=team_brands_map,
                team_names_map=team_names_map,
                prefer_keyword_match=True,
            )
            scheduled_brands = personnel_spg_today.get("brands", [])
            if isinstance(scheduled_brands, list) and scheduled_brands:
                scheduled_brand_keys = {
                    str(brand).strip().casefold()
                    for brand in scheduled_brands
                    if str(brand).strip()
                }
                allowed_brands_for_team = [
                    brand
                    for brand in allowed_brands_for_team
                    if brand.casefold() in scheduled_brand_keys
                ]

            default_brand_idx = (
                allowed_brands_for_team.index(st.session_state["draft_brand"])
                if st.session_state.get("draft_brand") in allowed_brands_for_team
                else (0 if allowed_brands_for_team else None)
            )
            if not allowed_brands_for_team:
                st.warning(
                    "Belum ada brand yang dialokasikan untuk team ini pada jadwal hari ini. "
                    "Minta admin memeriksa alokasi brand team."
                )
            gender_options = ["L", "P"]
            default_gender_idx = (
                gender_options.index(st.session_state["draft_gender"])
                if st.session_state.get("draft_gender") in gender_options
                else 0
            )
            age_options = ["", "18-24", "25-30", "31-35", "36-44", "45+"]
            default_age_idx = (
                age_options.index(st.session_state["draft_range_umur"])
                if st.session_state.get("draft_range_umur") in age_options
                else 0
            )

            col_f1, col_f2 = st.columns([1.3, 0.7])
            with col_f1:
                brand_entry = st.selectbox(
                    "🚬 Brand Rokok",
                    options=allowed_brands_for_team,
                    index=default_brand_idx,
                    key=f"spg_brand_{spg_nonce}",
                    help="Daftar merek rokok disesuaikan dengan alokasi Master Team Admin",
                )
            with col_f2:
                jumlah_bungkus = st.number_input(
                    "📦 Jumlah Bungkus",
                    min_value=0,
                    step=1,
                    value=int(st.session_state.get("draft_bungkus", 0) or 0),
                    key=f"spg_bungkus_{spg_nonce}",
                )

            nama_konsumen = st.text_input(
                "👤 Nama Konsumen",
                value=st.session_state["draft_konsumen"],
                placeholder="Masukkan nama konsumen",
                key=f"spg_konsumen_{spg_nonce}",
            )

            col_g1, col_g2 = st.columns(2)
            with col_g1:
                gender_entry = st.radio(
                    "⚧️ Gender",
                    gender_options,
                    index=default_gender_idx,
                    horizontal=True,
                    key=f"spg_gender_{spg_nonce}",
                )
            with col_g2:
                range_umur_entry = st.selectbox(
                    "🎂 Range Umur",
                    options=age_options,
                    index=default_age_idx,
                    format_func=lambda x: "-- Pilih Range Umur --" if x == "" else x,
                    key=f"spg_umur_{spg_nonce}",
                )

            col_c1, col_c2 = st.columns(2)
            with col_c1:
                nohp_entry = st.text_input(
                    "📱 No HP",
                    value=st.session_state["draft_nohp"],
                    placeholder="081234567890",
                    key=f"spg_nohp_{spg_nonce}",
                )
            with col_c2:
                instagram_input = st.text_input(
                    "📸 Instagram",
                    value=st.session_state["draft_ig"],
                    placeholder="username_ig",
                    key=f"spg_ig_{spg_nonce}",
                )

            master_bumo_list = load_master_bumo()
            opsi_bumo = [""] + master_bumo_list + [BUMO_MANUAL_SENTINEL]

            draft_bumo_val = str(st.session_state.get("draft_bumo", "") or "").strip()
            if draft_bumo_val in opsi_bumo:
                default_bumo_idx = opsi_bumo.index(draft_bumo_val)
                default_bumo_manual = ""
            elif draft_bumo_val:
                default_bumo_idx = opsi_bumo.index(BUMO_MANUAL_SENTINEL)
                default_bumo_manual = draft_bumo_val
            else:
                default_bumo_idx = 0
                default_bumo_manual = ""

            bumo_selected = st.selectbox(
                "🔄 Rokok Asal (BUMO) — Ketik untuk mencari",
                options=opsi_bumo,
                index=default_bumo_idx,
                format_func=lambda x: (
                    "-- Ketik atau pilih rokok asal konsumen --" if x == "" else x
                ),
                key=f"spg_bumo_select_{spg_nonce}",
                help="Klik kotak ini lalu langsung ketik kata kunci merek rokok (misal: Surya, 76, Mild, Vape).",
            )

            # Di dalam st.form widget tidak memicu rerun sebelum submit, sehingga
            # input manual harus selalu tampil (bukan bergantung pada pilihan selectbox).
            rokok_asal_bumo_manual = st.text_input(
                "✍️ Rokok Asal tidak ada di daftar? Ketik manual di sini",
                value=default_bumo_manual,
                placeholder="Contoh: Rokok Lokal / Merek Baru (kosongkan jika memilih dari daftar)",
                key=f"spg_bumo_manual_{spg_nonce}",
            )

            if bumo_selected == BUMO_MANUAL_SENTINEL or (
                not str(bumo_selected or "").strip() and rokok_asal_bumo_manual.strip()
            ):
                rokok_asal_bumo = rokok_asal_bumo_manual.strip()
            else:
                rokok_asal_bumo = str(bumo_selected or "").strip()

            col_btn1, col_btn2 = st.columns(2)
            with col_btn1:
                btn_save_draft = st.form_submit_button(
                    "💾 Simpan Draft",
                    type="secondary",
                    width="stretch",
                    disabled=pending_consumer_report is not None,
                )
            with col_btn2:
                btn_kirim = st.form_submit_button(
                    "🚀 Kirim Laporan",
                    type="primary",
                    width="stretch",
                    disabled=pending_consumer_report is not None,
                )

            if btn_save_draft:
                if not allowed_brands_for_team:
                    st.error("Draft tidak dapat disimpan karena belum ada brand yang dialokasikan.")
                else:
                    st.session_state["draft_brand"] = brand_entry
                    st.session_state["draft_gender"] = gender_entry
                    st.session_state["draft_range_umur"] = range_umur_entry
                    st.session_state["draft_konsumen"] = nama_konsumen
                    st.session_state["draft_nohp"] = nohp_entry
                    st.session_state["draft_ig"] = instagram_input
                    st.session_state["draft_bungkus"] = jumlah_bungkus
                    st.session_state["draft_bumo"] = rokok_asal_bumo
                    st.info("💾 Draft laporan berhasil diamankan ke memori sesi sementara!")

            if btn_kirim:
                if not allowed_brands_for_team:
                    st.error("Laporan tidak dapat dikirim karena belum ada brand yang dialokasikan.")
                elif not nama_konsumen.strip():
                    st.warning("Mohon isi nama konsumen.")
                elif int(jumlah_bungkus) <= 0:
                    st.warning("Jumlah bungkus harus lebih dari 0.")
                else:
                    ig_formatted = f"@{instagram_input.strip().lstrip('@')}" if instagram_input.strip() else "-"
                    waktu_wib = datetime.utcnow() + timedelta(hours=7)
                    data_baru = {
                        "Waktu": _format_waktu_wib(waktu_wib),
                        "Promotor": st.session_state["user_spg"],
                        "Plat_Mobil": st.session_state["plat_mobil"],
                        "Nama_SPG": str(nama_spg_manual).strip(),
                        "Kota_Kab": st.session_state["kota_kab"],
                        "Kecamatan": kecamatan_pilihan,
                        "Warkop_LKK": str(nama_warkop_manual).strip(),
                        "Alamat_Warkop": alamat_warkop_terpilih,
                        "Brand_Rokok": brand_entry,
                        "Nama_Konsumen": nama_konsumen.strip(),
                        "Gender": gender_entry,
                        "Range_Umur": range_umur_entry,
                        "No_HP": nohp_entry.strip(),
                        "Instagram": ig_formatted,
                        "Jumlah_Bungkus": int(jumlah_bungkus),
                        "Rokok_Asal_BUMO": rokok_asal_bumo.strip(),
                        "Latitude": user_lat,
                        "Longitude": user_lon,
                    }
                    df_all = load_database()
                    previous_record = find_consecutive_consumer_duplicate(
                        df_all,
                        data_baru,
                    )
                    if previous_record is not None:
                        st.session_state["spg_pending_consumer_report"] = {
                            "data": data_baru,
                            "previous": {
                                "Waktu": str(previous_record.get("Waktu", "")),
                                "Brand_Rokok": str(
                                    previous_record.get("Brand_Rokok", "")
                                ),
                            },
                        }
                        st.rerun()
                    else:
                        _save_spg_consumer_report(data_baru, spg_nonce)
                        st.rerun()

        pending_consumer_report = st.session_state.get(
            "spg_pending_consumer_report"
        )
        if pending_consumer_report is not None:
            pending_data = pending_consumer_report["data"]
            previous_data = pending_consumer_report["previous"]
            st.warning(
                f"Nama konsumen **{pending_data['Nama_Konsumen']}** sama dengan "
                "entri terakhir team ini di titik yang sama hari ini. "
                "Apakah ini konsumen yang berbeda dan memang ingin ditambahkan?"
            )
            st.caption(
                f"Entri sebelumnya: {previous_data['Waktu']} · "
                f"{previous_data['Brand_Rokok']}"
            )
            confirm_col, cancel_col = st.columns(2)
            with confirm_col:
                confirm_duplicate = st.button(
                    "✅ Ya, ini konsumen berbeda",
                    type="primary",
                    key="confirm_duplicate_consumer",
                    width="stretch",
                )
            with cancel_col:
                cancel_duplicate = st.button(
                    "↩️ Batalkan entri",
                    key="cancel_duplicate_consumer",
                    width="stretch",
                )
            if confirm_duplicate:
                st.session_state.pop("spg_pending_consumer_report", None)
                _save_spg_consumer_report(pending_data, spg_nonce)
                st.rerun()
            if cancel_duplicate:
                st.session_state.pop("spg_pending_consumer_report", None)
                st.info("Entri duplikat dibatalkan dan belum disimpan.")
                st.rerun()
    elif not gps_available:
        st.warning(
            "⚠️ **Form laporan terkunci:** GPS perangkat belum tersedia. "
            "Aktifkan izin lokasi untuk mengirim laporan."
        )
    elif city_geofence_result is None:
        st.warning(
            "⚠️ **Form laporan terkunci:** Batas poligon wilayah tidak dapat diverifikasi. "
            "Hubungi admin untuk memeriksa data poligon."
        )
    elif not is_inside_geofence:
        st.warning(
            f"⚠️ **Form laporan terkunci:** GPS mendeteksi posisi di luar poligon zona "
            f"{st.session_state['kota_kab']} sesuai pengaturan admin."
        )

    # --- 3. BLOK TITIK KUNJUNGAN LAPANGAN (DEFAULT HIDE / UNHIDE) ---
    st.markdown("---")
    col_titik_hdr, col_titik_toggle = st.columns([0.65, 0.35])
    with col_titik_hdr:
        st.markdown('<div class="section-title" style="margin:0;">📍 Titik Kunjungan Lapangan</div>', unsafe_allow_html=True)
    with col_titik_toggle:
        is_titik_shown = bool(st.session_state.get("show_titik_lkk_spg", False))
        toggle_label = "🙈 Hide Titik LKK" if is_titik_shown else "👁️ Unhide Titik LKK"
        if st.button(toggle_label, key="btn_toggle_titik_lkk_spg", width="stretch"):
            st.session_state["show_titik_lkk_spg"] = not is_titik_shown
            st.rerun()

    if st.session_state.get("show_titik_lkk_spg", False):
        with st.container(border=True):
            col_spg_ref1, col_spg_ref2 = st.columns([0.78, 0.22])
            with col_spg_ref1:
                if has_locked_lkk:
                    st.success(
                        f"🔒 **Titik LKK Terkunci oleh Supervisi:** **{nama_warkop_manual}** "
                        f"({kecamatan_pilihan} • **{status_warkop_terpilih}**)"
                    )
                else:
                    st.warning(
                        "⚠️ **Belum ada Titik LKK yang di-save / di-lock Supervisi hari ini.** "
                        "Klik **🔄 Refresh** setelah Supervisi menyimpan Titik LKK."
                    )
            with col_spg_ref2:
                st.markdown("<div style='height: 18px;'></div>", unsafe_allow_html=True)
                if st.button("🔄 Refresh", key="btn_refresh_spg_locked_lkk", width="stretch"):
                    st.rerun()

            render_address_box(
                kecamatan_pilihan,
                nama_warkop_manual,
                status_warkop_terpilih,
                alamat_warkop_terpilih,
                "(Belum di-lock Supervisi)",
            )

    # --- 4. RINGKASAN PERFORMA ---
    st.markdown("---")
    st.markdown(f"### 📈 Ringkasan Performa: {st.session_state['user_spg']} ({nama_spg_manual or 'Semua SPG'})")

    df_all = load_admin_dashboard_sales()
    if not df_all.empty and "Promotor" in df_all.columns:
        df_team_user = df_all[df_all["Promotor"] == st.session_state["user_spg"]].copy()
    else:
        df_team_user = pd.DataFrame(columns=EXPECTED_COLUMNS)

    df_user = df_team_user.copy()
    active_spg_name = str(nama_spg_manual or "").strip()
    if active_spg_name and "Nama_SPG" in df_user.columns:
        df_user = df_user[
            df_user["Nama_SPG"].astype(str).str.strip() == active_spg_name
        ].copy()

    if not df_user.empty or not df_team_user.empty:
        today_dt = datetime.utcnow() + timedelta(hours=7)
        today_str = today_dt.strftime("%d-%m-%Y")
        current_week_label, _ = get_custom_week_info(today_dt)
        current_month_str = today_dt.strftime("%m-%Y")

        df_today_u = df_user[df_user["Tanggal"] == today_str].copy()
        omset_hari_ini_u = int(df_today_u["Jumlah_Bungkus"].sum())
        konsumen_hari_ini_u = len(df_today_u)

        if not df_today_u.empty:
            df_today_u_lb = (
                df_today_u.groupby(["Tanggal", "Periode_Minggu", "Promotor", "Kota_Kab", "Brand_Rokok"])
                .agg(Total_Omset_Team=("Jumlah_Bungkus", "sum"))
                .reset_index()
            )
            df_today_u_lb["Brand_Rokok_Clean"] = df_today_u_lb["Brand_Rokok"].apply(clean_brand_target_name)
            df_today_u_lb = (
                df_today_u_lb.groupby(["Tanggal", "Periode_Minggu", "Promotor", "Kota_Kab", "Brand_Rokok_Clean"])
                .agg(Total_Omset_Team=("Total_Omset_Team", "sum"))
                .reset_index()
                .rename(columns={"Brand_Rokok_Clean": "Brand_Rokok"})
            )
            df_today_u_lb["Target_SPG"] = df_today_u_lb["Brand_Rokok"].apply(
                lambda brand: get_target_for_brand(brand, "target_spg", 25)
            )
            target_hari_ini_u = int(df_today_u_lb["Target_SPG"].sum())
        else:
            target_hari_ini_u = 100

        if target_hari_ini_u <= 0:
            target_hari_ini_u = 100

        persen_pencapaian_u = int((omset_hari_ini_u / target_hari_ini_u) * 100) if target_hari_ini_u > 0 else 0
        status_target_spg_u = (
            "Achieved"
            if omset_hari_ini_u >= target_hari_ini_u
            else "Not Achieved"
        )
        status_target_spg_style_u = style_status_target(status_target_spg_u)

        df_week_u = df_user[df_user["Periode_Minggu"] == current_week_label]
        omset_minggu_ini_u = int(df_week_u["Jumlah_Bungkus"].sum())
        konsumen_minggu_ini_u = len(df_week_u)

        df_user["Bulan_Tahun"] = df_user["Waktu_Dt"].dt.strftime("%m-%Y")
        df_month_u = df_user[df_user["Bulan_Tahun"] == current_month_str]
        omset_bulan_ini_u = int(df_month_u["Jumlah_Bungkus"].sum())
        konsumen_bulan_ini_u = len(df_month_u)

        kpi_u1, kpi_u2, kpi_u3 = st.columns(3)
        with kpi_u1:
            render_dashboard_card(
                f"""
                <div>
                    <div class="card-value">{omset_hari_ini_u:,} bks</div>
                    <div class="card-subtext">dari {target_hari_ini_u} target SPG bks</div>
                    <div style="{status_target_spg_style_u}">{status_target_spg_u}</div>
                </div>""",
                "Omset Hari Ini",
            )
        with kpi_u2:
            bar_w_u = min(persen_pencapaian_u, 100)
            render_dashboard_card(
                f"""
                <div>
                    <div class="card-value-green">{persen_pencapaian_u}%</div>
                    <div class="progress-bar-container">
                        <div class="progress-bar-fill" style="width: {bar_w_u}%;"></div>
                    </div>
                </div>""",
                "Pencapaian Omset Hari Ini",
            )
        with kpi_u3:
            render_dashboard_card(
                f"""
                <div>
                    <div class="card-value">{konsumen_hari_ini_u:,}</div>
                    <div class="card-subtext" style="opacity: 0;">-</div>
                </div>""",
                "Konsumen Beli Hari Ini",
            )

        kpi_u4, kpi_u5, kpi_u6 = st.columns(3)
        with kpi_u4:
            render_dashboard_card(
                f"""
                <div>
                    <div class="card-value">{omset_minggu_ini_u:,} bks</div>
                    <div class="card-subtext">{konsumen_minggu_ini_u:,} Konsumen Minggu Ini</div>
                </div>""",
                "Omset Minggu Ini",
            )
        with kpi_u5:
            render_dashboard_card(
                f"""
                <div>
                    <div class="card-value">{omset_bulan_ini_u:,} bks</div>
                    <div class="card-subtext" style="opacity: 0;">-</div>
                </div>""",
                "Omset Bulan Ini",
            )
        with kpi_u6:
            render_dashboard_card(
                f"""
                <div>
                    <div class="card-value">{konsumen_bulan_ini_u:,}</div>
                    <div class="card-subtext" style="opacity: 0;">-</div>
                </div>""",
                "Konsumen Beli Bulan Ini",
            )

        harga_konsumen_u = load_harga_konsumen()
        df_user = _apply_historical_price(df_user)
        df_user["Total_Uang_Rp"] = (
            df_user["Jumlah_Bungkus"] * df_user["Harga_Konsumen"]
        ).astype(int)

        df_today_u = df_today_u.copy()
        if not df_today_u.empty:
            df_today_u = _apply_historical_price(df_today_u)
            df_today_u["Total_Uang_Rp"] = (
                df_today_u["Jumlah_Bungkus"] * df_today_u["Harga_Konsumen"]
            ).astype(int)

        spg_breakdown_names = []
        for s_name in (
            ([active_spg_name] if active_spg_name else [])
            + (
                df_today_u["Nama_SPG"].dropna().astype(str).str.strip().unique().tolist()
                if not df_today_u.empty and "Nama_SPG" in df_today_u.columns
                else []
            )
        ):
            clean_s = str(s_name or "").strip()
            if clean_s and clean_s.casefold() not in {x.casefold() for x in spg_breakdown_names}:
                spg_breakdown_names.append(clean_s)
        if not spg_breakdown_names:
            spg_breakdown_names = [active_spg_name or "SPG"]

        st.markdown("---")
        st.markdown("### 2️⃣ Breakdown Penjualan Per Nama SPG Hari Ini")
        spg_cols = st.columns(min(2, len(spg_breakdown_names)))
        for idx_s, spg_nm in enumerate(spg_breakdown_names[:2]):
            df_s = (
                df_today_u[
                    df_today_u["Nama_SPG"].astype(str).str.strip().str.casefold()
                    == spg_nm.strip().casefold()
                ]
                if not df_today_u.empty and "Nama_SPG" in df_today_u.columns
                else pd.DataFrame()
            )
            bks_s = int(df_s["Jumlah_Bungkus"].sum()) if not df_s.empty else 0
            uang_s = int(df_s["Total_Uang_Rp"].sum()) if not df_s.empty else 0
            trx_s = int(len(df_s)) if not df_s.empty else 0
            with spg_cols[idx_s % len(spg_cols)]:
                render_dashboard_card(
                    f"""
                    <div>
                        <div class="card-person-name" style="font-size:0.85rem;font-weight:700;">👩‍💼 {spg_nm}</div>
                        <div class="card-value" style="margin-top:6px;">{bks_s:,} bks</div>
                        <div class="card-subtext">Rp {uang_s:,} • {trx_s} transaksi</div>
                    </div>
                    """,
                    f"Penjualan SPG #{idx_s + 1} Hari Ini",
                )

        if not df_today_u.empty:
            df_breakdown_spg_merk = (
                df_today_u.groupby(["Nama_SPG", "Brand_Rokok"])
                .agg(
                    Transaksi=("Nama_Konsumen", "count"),
                    Terjual_Bungkus=("Jumlah_Bungkus", "sum"),
                    Total_Uang_Rp=("Total_Uang_Rp", "sum"),
                )
                .reset_index()
            )
            df_breakdown_spg_merk["Terjual_Bungkus"] = df_breakdown_spg_merk["Terjual_Bungkus"].astype(int)
            df_breakdown_spg_merk["Total_Uang_Rp"] = df_breakdown_spg_merk["Total_Uang_Rp"].astype(int)
            render_toggleable_dataframe(
                format_sales_table(df_breakdown_spg_merk),
                state_key="view_tbl_spg_breakdown_hari_ini",
                title="Tabel Penjualan Per SPG & Merk Hari Ini",
                width="stretch",
                hide_index=True,
            )
        else:
            st.info("Belum ada penjualan SPG tercatat pada hari ini.")

        st.markdown("---")
        st.markdown("### 📑 Riwayat Laporan Anda")
        df_riwayat_hari_ini = df_today_u.drop(
            columns=["Waktu_Dt", "Periode_Minggu", "Tanggal", "Bulan_Tahun", "Harga_Konsumen", "Total_Uang_Rp"],
            errors="ignore",
        )
        if not df_riwayat_hari_ini.empty:
            render_toggleable_dataframe(
                format_sales_table(df_riwayat_hari_ini),
                state_key="view_tbl_spg_riwayat_hari_ini",
                title="Tabel Riwayat Laporan Hari Ini",
                width="stretch",
            )
        else:
            st.info("Belum ada riwayat laporan untuk hari ini.")
    else:
        st.info("Belum ada data laporan untuk akun ini.")

    st.markdown("""
    <div class="footer-note">
        © 2026 Tumarso Monitoring System
    </div>
    """, unsafe_allow_html=True)

def render_admin_upload_data():
    st.markdown("## 📤 Upload Data Penjualan & Supervisi")
    rekap_tab, supabase_tab, sales_tab, supervisi_tab = st.tabs(
        [
            "📦 Rekap Lengkap (Excel)",
            "☁️ Upload CSV from Supabase",
            "📊 Penjualan",
            "🧾 Supervisi",
        ]
    )
    import_kwargs = dict(
        sales_path=DB_FILE,
        sales_columns=EXPECTED_COLUMNS,
        supervisi_path=DB_SUPERVISI_KONTAK_FILE,
        supervisi_columns=EXPECTED_SUPERVISI_COLUMNS,
        import_atomic=import_transactions_atomic,
        parse_waktu=_parse_waktu_datetime,
    )
    with rekap_tab:
        render_import_rekap_excel(**import_kwargs)
    with supabase_tab:
        render_import_supabase_csv_with_mode(**import_kwargs)
    with sales_tab:
        render_admin_upload_sales()
    with supervisi_tab:
        render_admin_upload_supervisi()


BUDGET_MONTH_NAMES = (
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)
BUDGET_REPORT_COLUMNS = [
    "Tahun",
    "Bulan",
    "Nama_Team",
    "Hari_Team_Aktif",
    "SPG_Hari",
    "Fee_SPG",
    "Fee_Supervisi",
    "Management_Fee",
    "Total_Biaya",
    "Omset_Rp",
    "Cost_Ratio",
]
SPG_COST_RATIO_COLUMNS = [
    "Peringkat",
    "Nama_SPG",
    "Hari_SPG_Aktif",
    "Fee_SPG",
    "Omset_Rp",
    "Cost_Ratio",
]
BUDGET_EVALUATION_TABS = (
    "Total Biaya SPG",
    "Cost Ratio Team",
    "Cost Ratio per SPG",
)


def build_monthly_budget_report(
    sales_df: pd.DataFrame,
) -> pd.DataFrame:
    if sales_df is None or sales_df.empty:
        return pd.DataFrame(columns=BUDGET_REPORT_COLUMNS)

    required_columns = {"Promotor", "Jumlah_Bungkus", "Harga_Konsumen"}
    missing_columns = required_columns - set(sales_df.columns)
    if missing_columns:
        raise ValueError(
            "Data penjualan tidak memiliki kolom yang diperlukan: "
            + ", ".join(sorted(missing_columns))
        )

    work = sales_df.copy()
    if "Tanggal_Date" in work.columns:
        work["Tanggal"] = pd.to_datetime(work["Tanggal_Date"], errors="coerce")
    else:
        work["Tanggal"] = pd.Series(pd.NaT, index=work.index, dtype="datetime64[ns]")

    if "Waktu" in work.columns:
        timestamps = work["Waktu"].astype(str).str.replace(
            r"\s*\(WIB\)$", "", case=False, regex=True
        )
        parsed_times = pd.to_datetime(timestamps, errors="coerce")
        work["Tanggal"] = work["Tanggal"].fillna(parsed_times)
    work["Tanggal"] = work["Tanggal"].dt.normalize()
    work["Tanggal_Date"] = work["Tanggal"].dt.date
    work["Nama_Team"] = work["Promotor"].fillna("").astype(str).str.strip()
    work["_Team_Key"] = work["Nama_Team"].str.casefold().str.split().str.join(" ")
    work = work[
        work["Tanggal"].notna()
        & work["_Team_Key"].ne("")
        & ~work["_Team_Key"].isin({"-", "nan", "none"})
    ].copy()
    if work.empty:
        return pd.DataFrame(columns=BUDGET_REPORT_COLUMNS)

    spg_column = (
        "_Nama_SPG_Clean"
        if "_Nama_SPG_Clean" in work.columns
        else "Nama_SPG"
    )
    if spg_column in work.columns:
        work["_SPG_Key"] = (
            work[spg_column]
            .fillna("")
            .astype(str)
            .str.strip()
            .str.casefold()
            .str.split()
            .str.join(" ")
        )
    else:
        work["_SPG_Key"] = ""
    work["Nama_SPG"] = work["_SPG_Key"]
    if "Nama_Konsumen" not in work.columns:
        work["Nama_Konsumen"] = ""

    work["Jumlah_Bungkus"] = pd.to_numeric(
        work["Jumlah_Bungkus"], errors="coerce"
    ).fillna(0)
    work["Harga_Konsumen"] = pd.to_numeric(
        work["Harga_Konsumen"], errors="coerce"
    ).fillna(0)
    work["Omset_Rp"] = pd.to_numeric(work.get("Omset_Rp"), errors="coerce").fillna(work["Jumlah_Bungkus"] * work["Harga_Konsumen"])

    team_names = work.groupby("_Team_Key", sort=False)["Nama_Team"].first().to_dict()
    daily_sales = work.groupby(
        ["Tanggal", "_Team_Key"], as_index=False
    ).agg(Omset_Rp=("Omset_Rp", "sum"))

    daily_cost = pd.DataFrame(
        columns=[
            "Tanggal",
            "_Team_Key",
            "Jumlah_SPG",
            "Fee_SPG",
            "Fee_Supervisi",
            "Management_Fee",
            "Total_Tagihan_Harian",
        ]
    )
    spg_rows = work[
        work["_SPG_Key"].ne("")
        & ~work["_SPG_Key"].isin({"-", "nan", "none"})
    ].copy()
    if not spg_rows.empty:
        spg_rows["Promotor"] = spg_rows["_Team_Key"]
        from pages.admin.evaluation_advanced import (
            build_daily_team_billing_df,
            build_daily_team_target_report,
        )

        daily_targets, _ = build_daily_team_target_report(spg_rows)
        if not daily_targets.empty:
              # Snapshot berasal dari SEMUA transaksi harian, bukan baris pertama.
            # build_daily_team_target_report sudah menyiapkan snapshot per team/hari.
            daily_targets["Tanggal"] = pd.to_datetime(daily_targets["Tanggal"], errors="coerce").dt.normalize()
            daily_billing = build_daily_team_billing_df(daily_targets)
            daily_billing["Tanggal"] = pd.to_datetime(
                daily_billing["Tanggal"],
                errors="coerce",
            ).dt.normalize()
            daily_billing = daily_billing[daily_billing["Tanggal"].notna()].copy()
            daily_billing["_Team_Key"] = (
                daily_billing["Nama_Team"]
                .fillna("")
                .astype(str)
                .str.strip()
                .str.casefold()
                .str.split()
                .str.join(" ")
            )
            daily_cost = daily_billing[
                [
                    "Tanggal",
                    "_Team_Key",
                    "Jumlah_SPG",
                    "Fee_SPG",
                    "Fee_Supervisi",
                    "Management_Fee",
                    "Total_Tagihan_Harian",
                ]
            ]

    daily = daily_sales.merge(
        daily_cost,
        on=["Tanggal", "_Team_Key"],
        how="outer",
    )
    cost_columns = [
        "Jumlah_SPG",
        "Fee_SPG",
        "Fee_Supervisi",
        "Management_Fee",
        "Total_Tagihan_Harian",
    ]
    daily[cost_columns] = daily[cost_columns].apply(
        pd.to_numeric,
        errors="coerce",
    )
    daily["Omset_Rp"] = pd.to_numeric(
        daily["Omset_Rp"],
        errors="coerce",
    ).fillna(0)
    daily["Nama_Team"] = daily["_Team_Key"].map(team_names)
    daily["Tahun"] = daily["Tanggal"].dt.year
    daily["Bulan"] = daily["Tanggal"].dt.month

    monthly = (
        daily.groupby(["Tahun", "Bulan", "Nama_Team"], as_index=False)
        .agg(
            Hari_Team_Aktif=("Tanggal", "nunique"),
            SPG_Hari=("Jumlah_SPG", "sum"),
            Fee_SPG=("Fee_SPG", lambda x: x.sum(min_count=len(x))),
            Fee_Supervisi=("Fee_Supervisi", lambda x: x.sum(min_count=len(x))),
            Management_Fee=("Management_Fee", lambda x: x.sum(min_count=len(x))),
            Total_Biaya=("Total_Tagihan_Harian", lambda x: x.sum(min_count=len(x))),
            Omset_Rp=("Omset_Rp", "sum"),
        )
        .sort_values(["Tahun", "Bulan", "Nama_Team"])
        .reset_index(drop=True)
    )
    monthly["Cost_Ratio"] = (
        monthly["Total_Biaya"] / monthly["Omset_Rp"]
    ).where(monthly["Omset_Rp"] > 0)
    return monthly[BUDGET_REPORT_COLUMNS]


def build_spg_cost_ratio_report(
    sales_df: pd.DataFrame,
    fee_spg_per_day: int,
    year: int | None = None,
    month: int | None = None,
    team: str | None = None,
) -> pd.DataFrame:
    """Cost Ratio SPG: satu snapshot per SPG/team/tanggal, tidak membaca master aktif."""
    if sales_df is None or sales_df.empty:
        return pd.DataFrame(columns=SPG_COST_RATIO_COLUMNS)
    required = {"Promotor", "Nama_SPG", "Jumlah_Bungkus", "Fee_SPG_Snapshot"}
    missing = required - set(sales_df.columns)
    if missing:
        raise ValueError("Kolom laporan SPG tidak tersedia: " + ", ".join(sorted(missing)))
    work = sales_df.copy()
    if "Tanggal_Date" in work.columns:
        dates = pd.to_datetime(work["Tanggal_Date"], errors="coerce")
    else:
        dates = pd.Series(pd.NaT, index=work.index, dtype="datetime64[ns]")
    if "Waktu" in work.columns:
        fallback = pd.to_datetime(work["Waktu"].astype(str).str.replace(r"\s*\(WIB\)$", "", case=False, regex=True), errors="coerce")
        dates = dates.fillna(fallback)
    work["Tanggal"] = dates.dt.normalize()
    work["_Team_Key"] = work["Promotor"].fillna("").astype(str).str.strip().str.casefold().str.split().str.join(" ")
    work["Nama_SPG"] = work["Nama_SPG"].fillna("").astype(str).str.strip()
    work["_SPG_Key"] = work["Nama_SPG"].str.casefold().str.split().str.join(" ")
    work = work.loc[work["Tanggal"].notna() & ~work["_Team_Key"].isin(["", "-", "nan", "none"]) & ~work["_SPG_Key"].isin(["", "-", "nan", "none"])].copy()
    if year is not None:
        work = work.loc[work["Tanggal"].dt.year == year]
    if month is not None:
        work = work.loc[work["Tanggal"].dt.month == month]
    if team is not None:
        work = work.loc[work["_Team_Key"] == " ".join(str(team).casefold().split())]
    if work.empty:
        return pd.DataFrame(columns=SPG_COST_RATIO_COLUMNS)
    work["Jumlah_Bungkus"] = pd.to_numeric(work["Jumlah_Bungkus"], errors="coerce").fillna(0)
    price = pd.to_numeric(work.get("Harga_Konsumen", pd.Series(index=work.index, dtype=float)), errors="coerce")
    revenue = pd.to_numeric(work.get("Omset_Rp", pd.Series(index=work.index, dtype=float)), errors="coerce")
    work["Omset_Rp"] = revenue.fillna(work["Jumlah_Bungkus"] * price)
    rate = pd.to_numeric(work["Fee_SPG_Snapshot"], errors="coerce")
    if rate.isna().any() or rate.lt(0).any() or not rate.mod(1).eq(0).all():
        raise ValueError("Fee SPG historis kosong atau tidak valid. Verifikasi snapshot transaksi.")
    work["_Rate"] = rate
    keys = ["Tanggal", "_Team_Key", "_SPG_Key"]
    grouped = work.groupby(keys, dropna=False)["_Rate"]
    if grouped.nunique(dropna=False).gt(1).any():
        raise ValueError("Fee SPG berbeda pada SPG/team/tanggal yang sama. Verifikasi snapshot.")
    daily = grouped.first().reset_index()
    fees = daily.groupby("_SPG_Key").agg(Hari_SPG_Aktif=("Tanggal", "size"), Fee_SPG=("_Rate", "sum")).reset_index()
    report = work.groupby("_SPG_Key", as_index=False).agg(Nama_SPG=("Nama_SPG", "first"), Omset_Rp=("Omset_Rp", lambda x: x.sum(min_count=len(x))))
    report = report.merge(fees, on="_SPG_Key", how="left", validate="one_to_one")
    report["Cost_Ratio"] = (report["Fee_SPG"] / report["Omset_Rp"]).where(report["Omset_Rp"] > 0)
    report["Peringkat"] = report["Cost_Ratio"].rank(method="min", ascending=True).astype("Int64")
    return report.sort_values(["Cost_Ratio", "Omset_Rp", "Nama_SPG"], ascending=[True, False, True], na_position="last")[SPG_COST_RATIO_COLUMNS].reset_index(drop=True)


def filter_budget_report(
    report: pd.DataFrame,
    year: int | None = None,
    month: int | None = None,
    team: str | None = None,
) -> pd.DataFrame:
    filtered = report.copy()
    if year is not None:
        filtered = filtered[filtered["Tahun"] == year]
    if month is not None:
        filtered = filtered[filtered["Bulan"] == month]
    if team is not None:
        filtered = filtered[filtered["Nama_Team"] == team]
    return filtered.reset_index(drop=True)


def _normalize_cost_ratio_team_name(name) -> str:
    team_name = "" if pd.isna(name) else str(name).strip()
    team_name = re.sub(
        r"(?:\s+(?:AA(?:\s*-\s*|\s*)\d*|[A-Z](?:(?:\s*-\s*|\s*)\d+)?|\d+)|[-_/]\s*(?:AA(?:\s*-\s*|\s*)\d*|[A-Z](?:(?:\s*-\s*|\s*)\d+)?|\d+))$",
        "",
        team_name,
        flags=re.IGNORECASE,
    )
    return re.sub(r"\s*[-_/]\s*$", "", team_name).strip()


def build_team_cost_ratio_report(
    report: pd.DataFrame,
    year: int | None = None,
    month: int | None = None,
    team: str | None = None,
) -> pd.DataFrame:
    if report is None or report.empty:
        return pd.DataFrame(columns=BUDGET_REPORT_COLUMNS)

    filtered = report.copy()
    if year is not None:
        filtered = filtered[filtered["Tahun"] == year]
    if month is not None:
        filtered = filtered[filtered["Bulan"] == month]
    filtered["_Nama_Team_Canonical"] = filtered["Nama_Team"].map(
        _normalize_cost_ratio_team_name
    )
    if team is not None:
        canonical_team = _normalize_cost_ratio_team_name(team).casefold()
        filtered = filtered[
            filtered["_Nama_Team_Canonical"].str.casefold() == canonical_team
        ]
    if filtered.empty:
        return pd.DataFrame(columns=BUDGET_REPORT_COLUMNS)

    additive_columns = [
        "Hari_Team_Aktif",
        "SPG_Hari",
        "Fee_SPG",
        "Fee_Supervisi",
        "Management_Fee",
        "Total_Biaya",
        "Omset_Rp",
    ]
    grouped = (
        filtered.groupby(
            ["Tahun", "Bulan", "_Nama_Team_Canonical"],
            as_index=False,
            sort=False,
        )[additive_columns]
        .sum(min_count=1)
        .rename(columns={"_Nama_Team_Canonical": "Nama_Team"})
    )
    grouped["Cost_Ratio"] = (
        grouped["Total_Biaya"] / grouped["Omset_Rp"]
    ).where(grouped["Omset_Rp"] > 0)
    return (
        grouped[BUDGET_REPORT_COLUMNS]
        .sort_values(["Tahun", "Bulan", "Nama_Team"])
        .reset_index(drop=True)
    )


def _format_budget_month(month: int) -> str:
    return BUDGET_MONTH_NAMES[int(month) - 1]


def _format_budget_rupiah(value) -> str:
    """Format rupiah without coercing missing historical costs into zero."""
    if pd.isna(value):
        return "Belum terverifikasi"
    try:
        amount = float(value)
        if not math.isfinite(amount):
            return "Belum terverifikasi"
        return f"Rp {int(round(amount)):,}".replace(",", ".")
    except (TypeError, ValueError, OverflowError):
        return "Belum terverifikasi"


def _prepare_budget_display_table(
    report: pd.DataFrame,
    include_ratio: bool,
) -> pd.DataFrame:
    table = report.copy()
    table["Bulan"] = table["Bulan"].map(_format_budget_month)
    currency_columns = [
        "Fee_SPG",
        "Fee_Supervisi",
        "Management_Fee",
        "Total_Biaya",
    ]
    for column in currency_columns:
        table[column] = table[column].map(_format_budget_rupiah)
    if include_ratio:
        table["Omset_Rp"] = table["Omset_Rp"].map(_format_budget_rupiah)
        table["Cost_Ratio"] = table["Cost_Ratio"].map(
            lambda value: "—" if pd.isna(value) else f"{value * 100:.2f}%"
        )
        table = table.rename(
            columns={
                "Nama_Team": "Nama Team",
                "Hari_Team_Aktif": "Hari Aktif",
                "SPG_Hari": "SPG-Hari",
                "Fee_SPG": "Fee SPG",
                "Fee_Supervisi": "Fee Supervisi",
                "Management_Fee": "Management Fee",
                "Total_Biaya": "Total Biaya",
                "Omset_Rp": "Omzet Penjualan",
                "Cost_Ratio": "Cost Ratio",
            }
        )
        return table[
            [
                "Tahun",
                "Bulan",
                "Nama Team",
                "Hari Aktif",
                "SPG-Hari",
                "Fee SPG",
                "Fee Supervisi",
                "Management Fee",
                "Total Biaya",
                "Omzet Penjualan",
                "Cost Ratio",
            ]
        ]

    table = table.rename(
        columns={
            "Nama_Team": "Nama Team",
            "Hari_Team_Aktif": "Hari Aktif",
            "SPG_Hari": "SPG-Hari",
            "Fee_SPG": "Fee SPG",
            "Fee_Supervisi": "Fee Supervisi",
            "Management_Fee": "Management Fee",
            "Total_Biaya": "Total Biaya",
        }
    )
    return table[
        [
            "Tahun",
            "Bulan",
            "Nama Team",
            "Hari Aktif",
            "SPG-Hari",
            "Fee SPG",
            "Fee Supervisi",
            "Management Fee",
            "Total Biaya",
        ]
    ]


def _prepare_spg_cost_ratio_display(report: pd.DataFrame) -> pd.DataFrame:
    table = report.rename(
        columns={
            "Peringkat": "Peringkat",
            "Nama_SPG": "Nama SPG",
            "Hari_SPG_Aktif": "Hari Aktif",
            "Fee_SPG": "Fee SPG",
            "Omset_Rp": "Omzet SPG",
            "Cost_Ratio": "Cost Ratio",
        }
    ).copy()
    table["Peringkat"] = table["Peringkat"].map(
        lambda value: "—" if pd.isna(value) else str(int(value))
    )
    for column in ("Fee SPG", "Omzet SPG"):
        table[column] = table[column].map(_format_budget_rupiah)
    table["Cost Ratio"] = table["Cost Ratio"].map(
        lambda value: "—" if pd.isna(value) else f"{value * 100:.2f}%"
    )
    return table[
        [
            "Peringkat",
            "Nama SPG",
            "Hari Aktif",
            "Fee SPG",
            "Omzet SPG",
            "Cost Ratio",
        ]
    ]


def _render_admin_budget_evaluation():
    st.markdown("## 📊 Evaluasi Budget")
    st.caption(
        "Total biaya mencakup Fee SPG, Fee Supervisi (1 unit per 2 SPG), dan "
        "Management Fee sesuai skema Master Management Fee aktif. Omzet "
        "dihitung dari jumlah bungkus × harga konsumen pada Master Harga."
    )

    try:
        fees = load_fee_master()
        management_fee_mode = load_management_fee_master()["mode"]
        management_fee_description = (
            "Management Fee memakai Default 10% untuk semua kondisi."
            if management_fee_mode == MANAGEMENT_FEE_MODE_DEFAULT_10
            else "Management Fee 15% jika target tercapai dan 10% jika belum."
        )
        st.caption(
            "Tarif Master untuk transaksi baru (bukan untuk laporan historis): "
            f"SPG {_format_budget_rupiah(fees['fee_spg_per_hari'])}/orang/hari • "
            f"Supervisi {_format_budget_rupiah(fees['fee_supervisi_per_hari'])}/unit/hari. "
            f"{management_fee_description}"
        )
        sales = load_admin_dashboard_sales()
        # Filter tanggal berlaku SEBELUM agregasi agar hari parsial dihitung tepat.
        if sales is not None and not sales.empty:
            if "Tanggal_Date" in sales.columns:
                _budget_dates = pd.to_datetime(sales["Tanggal_Date"], errors="coerce")
            else:
                _budget_dates = pd.Series(pd.NaT, index=sales.index, dtype="datetime64[ns]")
            if "Waktu" in sales.columns:
                _waktu = sales["Waktu"].astype(str).str.replace(
                    r"\s*\(WIB\)$", "", case=False, regex=True
                )
                _budget_dates = _budget_dates.fillna(pd.to_datetime(_waktu, errors="coerce"))
            _budget_dates = _budget_dates.dt.date
            _available_dates = _budget_dates.dropna()
            if not _available_dates.empty:
                _first, _last = _available_dates.min(), _available_dates.max()
                _start_default = max(_first, _last - timedelta(days=29))
                st.session_state.setdefault("budget_start_date_v2", _start_default)
                st.session_state.setdefault("budget_end_date_v2", _last)
                _date_col1, _date_col2 = st.columns(2)
                with _date_col1:
                    _budget_start = st.date_input("Dari Tanggal", key="budget_start_date_v2")
                with _date_col2:
                    _budget_end = st.date_input("Sampai Tanggal", key="budget_end_date_v2")
                if _budget_start > _budget_end:
                    st.warning("Tanggal awal tidak boleh melewati tanggal akhir.")
                    return
                sales = sales.loc[_budget_dates.between(_budget_start, _budget_end)].copy()
                st.caption(f"Periode Evaluasi Budget: {_budget_start:%d-%m-%Y} s.d. {_budget_end:%d-%m-%Y} (termasuk kedua tanggal)")
            else:
                st.warning("Tanggal transaksi tidak tersedia untuk filter tanggal.")
        report = build_monthly_budget_report(sales)
    except (OSError, RuntimeError, TypeError, ValueError, KeyError) as exc:
        st.error(f"Gagal memuat evaluasi budget: {exc}")
        return

    filter_year, filter_month, filter_team = st.columns(3)
    year_options = [None, *sorted(int(year) for year in report["Tahun"].unique())]
    month_options = [None, *sorted(int(month) for month in report["Bulan"].unique())]
    team_options = [None, *sorted(report["Nama_Team"].unique())]
    with filter_year:
        selected_year = st.selectbox(
            "Tahun",
            options=year_options,
            format_func=lambda value: "Semua Tahun" if value is None else str(value),
            key="budget_filter_year",
        )
    with filter_month:
        selected_month = st.selectbox(
            "Bulan",
            options=month_options,
            format_func=lambda value: (
                "Semua Bulan"
                if value is None
                else _format_budget_month(value)
            ),
            key="budget_filter_month",
        )
    with filter_team:
        selected_team = st.selectbox(
            "Nama Team",
            options=team_options,
            format_func=lambda value: "Semua Team" if value is None else value,
            key="budget_filter_team",
        )

    st.caption(
        "Filter rentang tanggal, Tahun, Bulan, dan Nama Team berlaku untuk semua tab. "
        "Pada Cost Ratio Team, pilihan team mencakup varian suffix dalam "
        "keluarga brand yang sama."
    )
    filtered = filter_budget_report(
        report,
        year=selected_year,
        month=selected_month,
        team=selected_team,
    )
    team_cost_ratio = build_team_cost_ratio_report(
        report,
        year=selected_year,
        month=selected_month,
        team=selected_team,
    )
    try:
        spg_cost_ratio = build_spg_cost_ratio_report(
            sales,
            fee_spg_per_day=fees["fee_spg_per_hari"],
            year=selected_year,
            month=selected_month,
            team=selected_team,
        )
        spg_fee_warning = None
    except ValueError as exc:
        # Data tidak valid tetap perlu diverifikasi; jangan isi tarif master.
        spg_cost_ratio = pd.DataFrame(columns=SPG_COST_RATIO_COLUMNS)
        spg_fee_warning = str(exc)
    total_cost = (int(filtered["Total_Biaya"].sum()) if not filtered.empty and filtered["Total_Biaya"].notna().all() else None)
    total_spg_days = int(filtered["SPG_Hari"].sum()) if not filtered.empty else 0
    tabs = st.tabs(list(BUDGET_EVALUATION_TABS))

    with tabs[0]:
        metric_cost, metric_spg_days = st.columns(2)
        metric_cost.metric("Total Biaya", _format_budget_rupiah(total_cost) if total_cost is not None else "Belum terverifikasi")
        metric_spg_days.metric(
            "SPG-Hari",
            f"{total_spg_days:,}".replace(",", "."),
        )
        if filtered.empty:
            st.info("Belum ada data penjualan untuk filter yang dipilih.")
        else:
            st.dataframe(
                _prepare_budget_display_table(filtered, include_ratio=False),
                width="stretch",
                hide_index=True,
            )

    with tabs[1]:
        st.caption(
            "Team dengan nama brand yang sama digabungkan meskipun memiliki "
            "akhiran kode varian seperti AA1, AA 1, atau nomor team."
        )
        metric_cost, metric_revenue, metric_ratio = st.columns(3)
        team_total_cost = (
            int(team_cost_ratio["Total_Biaya"].sum())
            if not team_cost_ratio.empty and team_cost_ratio["Total_Biaya"].notna().all()
            else None
        )
        team_total_revenue = (
            int(team_cost_ratio["Omset_Rp"].sum())
            if not team_cost_ratio.empty
            else 0
        )
        metric_cost.metric("Total Biaya", _format_budget_rupiah(team_total_cost) if team_total_cost is not None else "Belum terverifikasi")
        metric_revenue.metric(
            "Omzet Penjualan",
            _format_budget_rupiah(team_total_revenue),
        )
        ratio = (
            team_total_cost / team_total_revenue
            if team_total_cost is not None and team_total_revenue > 0
            else None
        )
        metric_ratio.metric(
            "Cost Ratio",
            "—" if ratio is None else f"{ratio * 100:.2f}%",
        )
        if team_cost_ratio.empty:
            st.info("Belum ada data penjualan untuk filter yang dipilih.")
        else:
            st.dataframe(
                _prepare_budget_display_table(
                    team_cost_ratio,
                    include_ratio=True,
                ),
                width="stretch",
                hide_index=True,
            )
    with tabs[2]:
        if spg_fee_warning:
            st.warning("Cost Ratio per SPG belum dapat dihitung: " + spg_fee_warning)
        st.caption(
            "Cost Ratio = jumlah snapshot Fee SPG harian ÷ omzet historis SPG. "
            "Peringkat 1 adalah rasio "
            "terendah dan paling efisien; fee supervisi dan management fee "
            "tidak termasuk. SPG tanpa omzet ditampilkan tanpa peringkat."
        )
        if spg_cost_ratio.empty:
            st.info("Tidak ada data SPG pada filter yang dipilih.")
        else:
            st.dataframe(
                _prepare_spg_cost_ratio_display(spg_cost_ratio),
                width="stretch",
                hide_index=True,
            )


ADMIN_PAGES = {
    "Master_Akses": lambda: render_admin_access(),
    "Log_Perubahan_Jadwal": lambda: render_schedule_audit(),
    "Hari_Ini": lambda: render_admin_today_schedule(),
    "Leaderboard_SPG": lambda: render_admin_spg_leaderboard(),
    "Pengaturan_Geotag": lambda: render_admin_geotag(),
    "Master_Nama_Team": lambda: render_admin_team_names(),
    "Master_Plat": lambda: render_admin_vehicles(),
    "Master_Team": lambda: render_admin_team_brands(),
    "Master_SPG": lambda: render_admin_spgs(),
    "Master_Brand": lambda: render_admin_brands_targets(),
    "Master_Harga": lambda: render_admin_prices(),
    "Master_Fee": lambda: render_admin_fee_master(),
    "Master_Management_Fee": lambda: render_admin_management_fee_master(),
    "Master_Lokasi": lambda: render_admin_locations(),
    "Master_Jadwal_Excel": lambda: render_admin_schedule(),
    "Cross_Check_Omset_SPG": lambda: render_admin_spg_sales_schedule_crosscheck(),
    "Analitik": lambda: render_admin_analytics(),
    "Peta_Rute": lambda: render_admin_map(),
    "Master_Laporan": lambda: render_admin_records(),
    "Supabase_SQL": lambda: render_admin_sql_editor(),
    "Upload_Penjualan": lambda: render_admin_upload_sales(),
    "Upload_Supervisi": lambda: render_admin_upload_supervisi(),
    "Upload_Data": lambda: render_admin_upload_data(),
    "Data_Backup": lambda: render_admin_data_backup(),
    "Evaluasi_Budget": lambda: _render_admin_budget_evaluation(),
}

ADMIN_EVALUATION_CATEGORIES = {
    "Evaluasi_Personal": ("personal", "Evaluasi Personal"),
    "Evaluasi_Team": ("team", "Evaluasi Team"),
    "Evaluasi_Market": ("market", "Evaluasi Market"),
}


def _render_admin_evaluation_category(category: str, title: str):
    st.markdown(f"## 🧪 {title}")
    st.caption("Pilih periode yang sama untuk seluruh laporan pada kategori ini.")

    today = (datetime.utcnow() + timedelta(hours=7)).date()
    st.session_state.setdefault("evaluation_category_start", today - timedelta(days=29))
    st.session_state.setdefault("evaluation_category_end", today)
    col_start, col_end = st.columns(2)
    with col_start:
        start_date = st.date_input(
            "Dari",
            key="evaluation_category_start",
        )
    with col_end:
        end_date = st.date_input(
            "Sampai",
            key="evaluation_category_end",
        )

    if start_date > end_date:
        st.warning("Tanggal mulai harus ≤ tanggal akhir.")
        return

    from pages.admin.evaluation import (
        EVALUATION_TAB_CATEGORIES,
        render_evaluation,
    )
    from pages.admin.evaluation_advanced import (
        EVALUATION_ADVANCED_TAB_CATEGORIES,
        render_evaluation_advanced,
    )

    all_tab_categories = {
        **EVALUATION_TAB_CATEGORIES,
        **EVALUATION_ADVANCED_TAB_CATEGORIES,
    }
    selected_tabs = [
        tab_name
        for tab_name, tab_category in all_tab_categories.items()
        if tab_category == category
    ]
    tab_labels = {
        "Compliance Report": "📋 Compliance Report",
        "Success Rate LKK": "🎯 Success Rate LKK",
        "Jam Efektif SPG": "⏰ Jam Efektif SPG",
        "Data Integrity Report": "🔍 Data Integrity Report",
        "Productivity": "⚡ Productivity",
        "Target per SPG": "🎯 Target per SPG",
        "Target Harian per Team": "📅 Target Harian per Team",
        "Kesesuaian Lokasi SPG": "📍 Kesesuaian Lokasi SPG",
        "Kesesuaian Lokasi Supervisi": "📍 Kesesuaian Lokasi Supervisi",
        "Heatmap": "🗺️ Heatmap",
        "Tren": "📈 Tren",
        "Demografi × Brand": "👥 Demografi × Brand",
        "Brand Performance": "🚬 Brand Performance",
        "Export Excel": "📥 Export Excel",
    }
    tabs = st.tabs([tab_labels[tab_name] for tab_name in selected_tabs])
    tab_containers = dict(zip(selected_tabs, tabs))

    render_evaluation(
        category,
        start_date,
        end_date,
        tab_containers=tab_containers,
    )
    render_evaluation_advanced(
        category,
        start_date,
        end_date,
        tab_containers=tab_containers,
    )


def render_admin_page(admin_view: str):
    evaluation_category = ADMIN_EVALUATION_CATEGORIES.get(admin_view)
    if evaluation_category is not None:
        category, title = evaluation_category
        _render_admin_evaluation_category(category, title)
        return
    if admin_view == "Evaluasi":
        from pages.admin.evaluation import render_evaluation

        render_evaluation()
        return
    if admin_view == "Evaluasi_Lanjutan":
        from pages.admin.evaluation_advanced import render_evaluation_advanced

        render_evaluation_advanced()
        return
    ADMIN_PAGES.get(admin_view, lambda: render_admin_dashboard())()


# ====================================================
# ROUTING HALAMAN STREAMLIT SAAT FILE DIJALANKAN LANGSUNG
# ====================================================
if __name__ == "__main__":
    page = st.navigation(
        [
            st.Page(
                "pages/SPG_Reguler.py",
                title="SPG Reguler",
                icon="📝",
                default=True,
            ),
            st.Page(
                "pages/Penjualan_Event.py",
                title="Penjualan Event",
                icon="🎪",
            ),
        ],
        position="sidebar",
    )
    page.run()
