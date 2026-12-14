"""
Menu Evaluasi Lanjutan — Productivity, Target per SPG, Target Harian per Team,
Heatmap, Tren, Cross-tab Demografi, Brand Performance, Export Excel & Tagihan.
"""

from datetime import datetime, timedelta
from io import BytesIO
import json
import math
import os
from pathlib import Path

import pandas as pd
import streamlit as st

WIB_OFFSET = timedelta(hours=7)
MAX_MAP_POINTS = 2000
GEOTAG_DISTANCE_TOLERANCE_METERS = 100

EMBEDDED_MASTER_TARGET_BRAND: dict = {
  "D.Super 12": {
    "target_spg": 40,
    "target_team": 80,
    "group": "D_Super"
  },
  "D.Super Kretek 12": {
    "target_spg": 40,
    "target_team": 80,
    "group": "D_Super"
  },
  "MLD Fresh Cola 16": {
    "target_spg": 40,
    "target_team": 80
  },
  "D.76 Apel Royal 12": {
    "target_spg": 50,
    "target_team": 100,
    "group": "D_76_Apel"
  },
  "D.76 Apel 12": {
    "target_spg": 50,
    "target_team": 100,
    "group": "D_76_Apel"
  },
  "Djarum 76 Aksara 12": {
    "target_spg": 50,
    "target_team": 100
  },
  "Black Matcha K12": {
    "target_spg": 40,
    "target_team": 80,
    "group": "Black_Matcha"
  },
  "Black Matcha Siro 16": {
    "target_spg": 40,
    "target_team": 80,
    "group": "Black_Matcha"
  },
  "Black Matcha Kuro 16": {
    "target_spg": 40,
    "target_team": 80,
    "group": "Black_Matcha"
  },
  "Forte Fuji Apple 20": {
    "target_spg": 30,
    "target_team": 60,
    "group": "Forte"
  },
  "Forte Hokkaido Melon 20": {
    "target_spg": 30,
    "target_team": 60,
    "group": "Forte"
  },
  "LA Lights 16": {
    "target_spg": 40,
    "target_team": 80
  },
  "LA Ice 16": {
    "target_spg": 40,
    "target_team": 80,
    "group": "LA_Family"
  },
  "LA Ice Purple Boost 16": {
    "target_spg": 40,
    "target_team": 80,
    "group": "LA_Family"
  },
  "LA Ice Mangoboost 16": {
    "target_spg": 40,
    "target_team": 80,
    "group": "LA_Family"
  },
  "LA Bold 16": {
    "target_spg": 40,
    "target_team": 80,
    "group": "Bold_Family"
  },
  "LA Bold 20": {
    "target_spg": 40,
    "target_team": 80,
    "group": "Bold_Family"
  },
  "LA Bold 16 - Venue Shamrock": {
    "target_spg": 25,
    "target_team": 50,
    "group": "Venue_Shamrock"
  },
  "LA Bold 20 - Venue Shamrock": {
    "target_spg": 25,
    "target_team": 50,
    "group": "Venue_Shamrock"
  }
}


# ---------------------------------------------------------------------------
# Helper umum & Master Target JSON
# ---------------------------------------------------------------------------
def _normalize_name(value) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def _normalize_brand(value) -> str:
    return "".join(str(value or "").casefold().split())


def _render_toggle_table(data, state_key: str, title: str, **kwargs) -> None:
    is_visible = bool(st.session_state.get(state_key, False))
    col_lbl, col_btn = st.columns([0.72, 0.28])
    with col_lbl:
        st.caption(f"📋 {title}")
    with col_btn:
        label = "🙈 Unview Tabel" if is_visible else "👁️ View Tabel"
        if st.button(label, key=f"btn_toggle_{state_key}", width="stretch"):
            st.session_state[state_key] = not is_visible
            st.rerun()
    if st.session_state.get(state_key, False):
        from reportspg import format_dataframe_dates_for_display

        st.dataframe(
            format_dataframe_dates_for_display(data),
            **kwargs,
        )


def _prepare_period(df_sales: pd.DataFrame, start_date, end_date) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    work = df_sales.copy()
    timestamps = work["Waktu"].astype(str).str.replace(
        r"\s*\(WIB\)$", "", case=False, regex=True
    )
    work["Waktu_Dt"] = pd.to_datetime(timestamps, errors="coerce")
    work["Tanggal_Date"] = work["Waktu_Dt"].dt.date
    start_key = pd.Timestamp(start_date).strftime("%Y-%m-%d")
    end_key = pd.Timestamp(end_date).strftime("%Y-%m-%d")
    date_keys = work["Waktu_Dt"].dt.strftime("%Y-%m-%d")
    work = work[date_keys.between(start_key, end_key)].copy()
    if "Jumlah_Bungkus" in work.columns:
        work["Jumlah_Bungkus"] = pd.to_numeric(
            work["Jumlah_Bungkus"], errors="coerce"
        ).fillna(0)
    return work


def _geo_text(value, *, compact: bool = False) -> str:
    if value is None or pd.isna(value):
        return ""
    text = " ".join(str(value).strip().casefold().split())
    return "".join(text.split()) if compact else text


def _geo_display(value) -> str:
    if value is None or pd.isna(value):
        return "-"
    text = str(value).strip()
    return text if text else "-"


def _parse_geotag_timestamp(value):
    if value is None or pd.isna(value):
        return pd.NaT
    text = str(value).strip()
    if text.casefold().endswith("(wib)"):
        text = text[:-5].strip()
    iso_date = len(text) >= 10 and text[:4].isdigit() and text[4] == "-"
    return pd.to_datetime(text, errors="coerce", dayfirst=not iso_date)


def _geo_coordinate(value, axis: str) -> float | None:
    try:
        coordinate = float(value)
    except (TypeError, ValueError):
        return None
    limit = 90 if axis == "latitude" else 180
    if not math.isfinite(coordinate) or abs(coordinate) > limit:
        return None
    return coordinate


def _haversine_distance_meters(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    lat1_rad, lat2_rad = math.radians(lat1), math.radians(lat2)
    lat_delta = math.radians(lat2 - lat1)
    lon_delta = math.radians(lon2 - lon1)
    haversine = (
        math.sin(lat_delta / 2) ** 2
        + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(lon_delta / 2) ** 2
    )
    return 6_371_000 * 2 * math.atan2(
        math.sqrt(haversine),
        math.sqrt(max(0, 1 - haversine)),
    )


def _build_geotag_master_index(df_master: pd.DataFrame) -> dict:
    if df_master is None or df_master.empty:
        return {}
    columns = {str(column).strip().casefold(): column for column in df_master.columns}
    city_col = columns.get("kota")
    district_col = columns.get("kecamatan")
    name_col = columns.get("nama warkop / lkk") or columns.get("nama")
    latitude_col = columns.get("latitude")
    longitude_col = columns.get("longitude")
    if not all((city_col, district_col, name_col)):
        return {}

    buckets = {}
    for _, row in df_master.iterrows():
        key = (
            _geo_text(row.get(city_col)),
            _geo_text(row.get(district_col), compact=True),
            _geo_text(row.get(name_col)),
        )
        if not all(key):
            continue
        latitude = (
            _geo_coordinate(row.get(latitude_col), "latitude")
            if latitude_col
            else None
        )
        longitude = (
            _geo_coordinate(row.get(longitude_col), "longitude")
            if longitude_col
            else None
        )
        point = (
            (latitude, longitude)
            if latitude is not None
            and longitude is not None
            and (latitude != 0 or longitude != 0)
            else None
        )
        buckets.setdefault(key, set()).add(point)

    index = {}
    for key, points in buckets.items():
        valid_points = {point for point in points if point is not None}
        if len(valid_points) > 1:
            index[key] = {"status": "Titik master ambigu", "point": None}
        elif valid_points:
            index[key] = {"status": "", "point": next(iter(valid_points))}
        else:
            index[key] = {"status": "Koordinat master tidak tersedia", "point": None}
    return index


def _measure_geotag_compliance(
    source_latitude,
    source_longitude,
    city,
    district,
    warkop,
    master_index: dict,
    *,
    map_falls_back_to_master: bool = False,
) -> dict:
    latitude = _geo_coordinate(source_latitude, "latitude")
    longitude = _geo_coordinate(source_longitude, "longitude")
    result = {
        "Koordinat Aktual": (
            f"{latitude:.6f}, {longitude:.6f}"
            if latitude is not None
            and longitude is not None
            and (latitude != 0 or longitude != 0)
            else "-"
        ),
        "Koordinat Master": "-",
        "Sumber Koordinat Peta": "GPS perangkat",
        "Jarak (meter)": None,
    }
    key = (
        _geo_text(city),
        _geo_text(district, compact=True),
        _geo_text(warkop),
    )
    master = master_index.get(key) if all(key) else None
    if master is not None and master["point"] is not None:
        master_latitude, master_longitude = master["point"]
        result["Koordinat Master"] = (
            f"{master_latitude:.6f}, {master_longitude:.6f}"
        )

    has_actual_gps = (
        latitude is not None
        and longitude is not None
        and (latitude != 0 or longitude != 0)
    )
    if not has_actual_gps:
        if map_falls_back_to_master and master is not None and master["point"] is not None:
            result["Sumber Koordinat Peta"] = "Geotag master (fallback peta)"
            result["Status"] = (
                "GPS aktual tidak tersimpan; peta memakai geotag master"
            )
        else:
            result["Sumber Koordinat Peta"] = "GPS aktual tidak tersedia"
            result["Status"] = "Koordinat GPS tidak tersedia atau tidak valid"
        return result

    if not all(key):
        result["Status"] = "Data lokasi laporan tidak lengkap"
        return result
    if master is None:
        result["Status"] = "Titik tidak ditemukan di master"
        return result
    if master["point"] is None:
        result["Status"] = master["status"]
        return result

    master_latitude, master_longitude = master["point"]
    distance = _haversine_distance_meters(
        latitude,
        longitude,
        master_latitude,
        master_longitude,
    )
    result["Jarak (meter)"] = distance
    result["Status"] = "Patuh" if distance <= GEOTAG_DISTANCE_TOLERANCE_METERS else "Tidak Patuh"
    return result


def _build_spg_geotag_compliance(
    df_sales: pd.DataFrame,
    master_index: dict,
) -> pd.DataFrame:
    columns = [
        "Tanggal",
        "Nama SPG",
        "Team",
        "Warkop / LKK",
        "Jarak (meter)",
        "Status",
        "Koordinat Aktual",
        "Koordinat Master",
        "Sumber Koordinat Peta",
    ]
    if df_sales is None or df_sales.empty:
        return pd.DataFrame(columns=columns)

    rows = []
    for _, sale in df_sales.iterrows():
        timestamp = _parse_geotag_timestamp(sale.get("Waktu", ""))
        compliance = _measure_geotag_compliance(
            sale.get("Latitude"),
            sale.get("Longitude"),
            sale.get("Kota_Kab"),
            sale.get("Kecamatan"),
            sale.get("Warkop_LKK"),
            master_index,
        )
        rows.append(
            {
                "Tanggal": timestamp.strftime("%Y-%m-%d")
                if pd.notna(timestamp)
                else str(sale.get("Waktu", "")),
                "Nama SPG": _geo_display(sale.get("Nama_SPG")),
                "Team": _geo_display(sale.get("Promotor")),
                "Warkop / LKK": _geo_display(sale.get("Warkop_LKK")),
                **compliance,
            }
        )
    return pd.DataFrame(rows, columns=columns).sort_values(
        ["Status", "Tanggal"],
        ascending=[True, False],
    ).reset_index(drop=True)


def _build_supervisi_geotag_compliance(
    locked_points,
    master_index: dict,
    start_date,
    end_date,
    history_key: str,
    supervisor_reports: pd.DataFrame | None = None,
) -> pd.DataFrame:
    columns = [
        "Tanggal",
        "Nama Supervisi",
        "Team",
        "Warkop / LKK",
        "Jarak (meter)",
        "Status",
        "Koordinat Aktual",
        "Koordinat Master",
        "Sumber Koordinat Peta",
    ]
    if isinstance(locked_points, dict):
        history = locked_points.get(history_key)
        if isinstance(history, dict):
            entries = list(history.values())
        elif isinstance(history, list):
            entries = list(history)
        else:
            entries = []

        seen_points = {
            _locked_point_signature(entry)
            for entry in entries
            if isinstance(entry, dict)
        }
        for key, value in locked_points.items():
            if key == history_key or not isinstance(value, dict):
                continue
            active_entry = dict(value, team=value.get("team") or key)
            signature = _locked_point_signature(active_entry)
            if signature not in seen_points:
                entries.append(active_entry)
                seen_points.add(signature)
    elif isinstance(locked_points, list):
        entries = locked_points
    else:
        entries = []

    entries_by_location = {}
    for entry in entries:
        if isinstance(entry, dict):
            entries_by_location.setdefault(
                _locked_point_location_signature(entry),
                entry,
            )

    if isinstance(supervisor_reports, pd.DataFrame):
        for _, report_row in supervisor_reports.iterrows():
            timestamp = _parse_geotag_timestamp(report_row.get("Waktu", ""))
            if pd.isna(timestamp):
                continue
            report_entry = {
                "tanggal": timestamp.strftime("%Y-%m-%d"),
                "team": report_row.get("Promotor"),
                "nama_supervisi": report_row.get("Nama_Supervisi"),
                "kota": report_row.get("Kota_Kab"),
                "kecamatan": report_row.get("Kecamatan"),
                "warkop": report_row.get("Warkop_LKK"),
                "latitude": report_row.get("Latitude"),
                "longitude": report_row.get("Longitude"),
            }
            location_signature = _locked_point_location_signature(report_entry)
            existing_entry = entries_by_location.get(location_signature)
            if existing_entry is None:
                entries.append(report_entry)
                entries_by_location[location_signature] = report_entry
                continue

            if not _has_geotag_point(existing_entry):
                existing_entry["latitude"] = report_entry["latitude"]
                existing_entry["longitude"] = report_entry["longitude"]
            if _geo_text(existing_entry.get("nama_supervisi")) in {"", "-", "nan", "none"}:
                existing_entry["nama_supervisi"] = report_entry["nama_supervisi"]

    rows = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        raw_date = entry.get("tanggal") or entry.get("locked_at", "")
        timestamp = _parse_geotag_timestamp(raw_date)
        if pd.isna(timestamp):
            continue
        if not (
            pd.Timestamp(start_date)
            <= timestamp.normalize()
            <= pd.Timestamp(end_date)
        ):
            continue
        compliance = _measure_geotag_compliance(
            entry.get("latitude"),
            entry.get("longitude"),
            entry.get("kota"),
            entry.get("kecamatan"),
            entry.get("warkop"),
            master_index,
            map_falls_back_to_master=True,
        )
        rows.append(
            {
                "Tanggal": timestamp.strftime("%Y-%m-%d"),
                "Nama Supervisi": _geo_display(entry.get("nama_supervisi")),
                "Team": _geo_display(entry.get("team")),
                "Warkop / LKK": _geo_display(entry.get("warkop")),
                **compliance,
            }
        )
    if not rows:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(rows, columns=columns).sort_values(
        ["Status", "Tanggal"],
        ascending=[True, False],
    ).reset_index(drop=True)


def _locked_point_signature(entry: dict) -> tuple[str, ...]:
    return (
        _geo_text(entry.get("team")),
        _geo_text(entry.get("tanggal") or entry.get("locked_at", ""))[:10],
        _geo_text(entry.get("kota")),
        _geo_text(entry.get("kecamatan"), compact=True),
        _geo_text(entry.get("warkop")),
        _geo_text(entry.get("latitude")),
        _geo_text(entry.get("longitude")),
    )


def _locked_point_location_signature(entry: dict) -> tuple[str, ...]:
    raw_date = entry.get("tanggal") or entry.get("locked_at", "")
    timestamp = _parse_geotag_timestamp(raw_date)
    date_key = timestamp.strftime("%Y-%m-%d") if pd.notna(timestamp) else ""
    return (
        _geo_text(entry.get("team")),
        date_key,
        _geo_text(entry.get("kota")),
        _geo_text(entry.get("kecamatan"), compact=True),
        _geo_text(entry.get("warkop")),
    )


def _has_geotag_point(entry: dict) -> bool:
    latitude = _geo_coordinate(entry.get("latitude"), "latitude")
    longitude = _geo_coordinate(entry.get("longitude"), "longitude")
    return (
        latitude is not None
        and longitude is not None
        and (latitude != 0 or longitude != 0)
    )


def _render_geotag_compliance_table(
    dataframe: pd.DataFrame,
    *,
    entity_label: str,
    help_text: str,
    filter_key: str,
    summary_person_column: str,
    summary_state_key: str,
    summary_title: str,
    summary_filter_key: str | None = None,
) -> None:
    st.caption(
        f"{help_text} Toleransi jarak: ≤ {GEOTAG_DISTANCE_TOLERANCE_METERS} meter "
        "dinilai patuh; jarak di atasnya dinilai tidak patuh."
    )
    if dataframe.empty:
        st.info(f"Belum ada data {entity_label} pada rentang tanggal ini.")
        return

    status_filter = st.radio(
        "Filter kepatuhan",
        options=["Semua", "Patuh", "Tidak Patuh", "Tidak Terverifikasi"],
        horizontal=True,
        key=filter_key,
    )
    if status_filter == "Semua":
        filtered = dataframe
    elif status_filter == "Tidak Terverifikasi":
        filtered = dataframe.loc[
            ~dataframe["Status"].isin(["Patuh", "Tidak Patuh"])
        ]
    else:
        filtered = dataframe.loc[dataframe["Status"].eq(status_filter)]
    st.caption(f"Menampilkan {len(filtered):,} dari {len(dataframe):,} catatan.")

    compliant = int(filtered["Status"].eq("Patuh").sum())
    noncompliant = int(filtered["Status"].eq("Tidak Patuh").sum())
    unverified = len(filtered) - compliant - noncompliant
    metric_columns = st.columns(3)
    metric_columns[0].metric("Patuh", f"{compliant:,}")
    metric_columns[1].metric("Tidak Patuh", f"{noncompliant:,}")
    metric_columns[2].metric("Tidak Terverifikasi", f"{unverified:,}")

    display = filtered.copy()
    display["Tanggal"] = pd.to_datetime(
        display["Tanggal"], errors="coerce"
    ).dt.strftime("%d-%m-%Y").fillna(display["Tanggal"])
    display["Jarak (meter)"] = display["Jarak (meter)"].map(
        lambda value: f"{value:.1f}" if pd.notna(value) else "-"
    )
    st.dataframe(display, width="stretch", hide_index=True)
    summary = _build_noncompliance_summary(
        dataframe,
        summary_person_column,
    )
    st.subheader(summary_title)
    if summary_filter_key:
        summary_status_filter = st.radio(
            "Filter kepatuhan ringkasan",
            options=["Semua", "Patuh", "Tidak Patuh", "Tidak Terverifikasi"],
            horizontal=True,
            key=summary_filter_key,
        )
        summary = _filter_noncompliance_summary(summary, summary_status_filter)
        st.caption(
            "Filter memilih SPG yang memiliki catatan dengan status tersebut; "
            "jumlah tiap status tetap dihitung dari seluruh data pada rentang tanggal terpilih."
        )
    else:
        st.caption(
            "Ringkasan dihitung dari seluruh data pada rentang tanggal terpilih, "
            "tidak terpengaruh filter status di atas."
        )
    if summary_filter_key:
        if summary_status_filter == "Semua":
            summary_columns = summary.columns.tolist()
        else:
            status_column = {
                "Patuh": "Jumlah Patuh",
                "Tidak Patuh": "Jumlah Tidak Patuh",
                "Tidak Terverifikasi": "Jumlah Tidak Terverifikasi",
            }[summary_status_filter]
            summary_columns = [summary_person_column, "Team", status_column]
        st.dataframe(
            summary[summary_columns],
            width="stretch",
            hide_index=True,
        )
    else:
        _render_toggle_table(
            summary,
            state_key=summary_state_key,
            title=summary_title,
            width="stretch",
            hide_index=True,
        )


def _build_noncompliance_summary(
    dataframe: pd.DataFrame,
    person_column: str,
) -> pd.DataFrame:
    columns = [
        person_column,
        "Team",
        "Jumlah Patuh",
        "Jumlah Tidak Patuh",
        "Jumlah Tidak Terverifikasi",
    ]
    if dataframe is None or dataframe.empty:
        return pd.DataFrame(columns=columns)

    work = dataframe.copy()
    work[person_column] = work[person_column].fillna("-").astype(str).str.strip()
    work["Team"] = work["Team"].fillna("-").astype(str).str.strip()
    work.loc[work[person_column].eq(""), person_column] = "-"
    work.loc[work["Team"].eq(""), "Team"] = "-"
    unverified = ~work["Status"].isin(["Patuh", "Tidak Patuh"])
    work["_Patuh"] = work["Status"].eq("Patuh").astype(int)
    work["_Tidak_Patuh"] = work["Status"].eq("Tidak Patuh").astype(int)
    work["_Tidak_Terverifikasi"] = unverified.astype(int)
    summary = (
        work.groupby([person_column, "Team"], dropna=False, as_index=False)[
            ["_Patuh", "_Tidak_Patuh", "_Tidak_Terverifikasi"]
        ]
        .sum()
        .rename(
            columns={
                "_Patuh": "Jumlah Patuh",
                "_Tidak_Patuh": "Jumlah Tidak Patuh",
                "_Tidak_Terverifikasi": "Jumlah Tidak Terverifikasi",
            }
        )
    )
    return summary.sort_values(
        [
            "Jumlah Tidak Patuh",
            "Jumlah Patuh",
            "Jumlah Tidak Terverifikasi",
            person_column,
            "Team",
        ],
        ascending=[False, False, False, True, True],
    ).reset_index(drop=True)


def _filter_noncompliance_summary(
    summary: pd.DataFrame,
    status_filter: str,
) -> pd.DataFrame:
    status_columns = {
        "Patuh": "Jumlah Patuh",
        "Tidak Patuh": "Jumlah Tidak Patuh",
        "Tidak Terverifikasi": "Jumlah Tidak Terverifikasi",
    }
    status_column = status_columns.get(status_filter)
    if status_column is None or summary.empty:
        return summary
    filtered = summary.loc[summary[status_column].gt(0)].copy()
    for column in status_columns.values():
        if column != status_column:
            filtered[column] = 0
    return filtered.reset_index(drop=True)


def _render_spg_geotag_compliance(
    df_sales: pd.DataFrame,
) -> None:
    from reportspg import load_master_lokasi_excel

    master_locations = load_master_lokasi_excel()
    master_index = _build_geotag_master_index(master_locations)
    report = _build_spg_geotag_compliance(df_sales, master_index)
    _render_geotag_compliance_table(
        report,
        entity_label="penjualan SPG",
        filter_key="eval_geotag_spg_status_filter",
        summary_person_column="Nama SPG",
        summary_state_key="eval_geotag_spg_noncompliance_summary",
        summary_title="Ringkasan ketidakpatuhan per SPG",
        summary_filter_key="eval_geotag_spg_summary_status_filter",
        help_text=(
            "Mengukur jarak GPS saat transaksi penjualan terhadap koordinat "
            "geotag Warkop/LKK pada master."
        ),
    )


def _render_supervisi_geotag_compliance(
    start_date,
    end_date,
) -> None:
    from reportspg import (
        LOCKED_LKK_HISTORY_KEY,
        load_locked_lkk_points,
        load_master_lokasi_excel,
        load_supervisi_database,
    )

    master_locations = load_master_lokasi_excel()
    master_index = _build_geotag_master_index(master_locations)
    report = _build_supervisi_geotag_compliance(
        load_locked_lkk_points(),
        master_index,
        start_date,
        end_date,
        LOCKED_LKK_HISTORY_KEY,
        supervisor_reports=load_supervisi_database(),
    )
    _render_geotag_compliance_table(
        report,
        entity_label="titik Supervisi",
        filter_key="eval_geotag_supervisi_status_filter",
        summary_person_column="Nama Supervisi",
        summary_state_key="eval_geotag_supervisi_noncompliance_summary",
        summary_title="Ringkasan ketidakpatuhan per Supervisi",
        summary_filter_key="eval_geotag_supervisi_summary_status_filter",
        help_text=(
            "Mengukur GPS saat Supervisi mengunci/memilih Warkop/LKK terhadap "
            "koordinat geotag Warkop/LKK pada master. Jika GPS perangkat tidak "
            "tersimpan, titik peta dapat berasal dari geotag master dan tidak "
            "dihitung patuh/tidak patuh."
        ),
    )


FALLBACK_TARGET_SPG = 40


def _try_import_reportspg():
    """Import fungsi dari reportspg secara aman (hindari circular import di top-level)."""
    try:
        from reportspg import (
            clean_brand_target_name,
            get_target_for_brand,
            normalize_brand_key,
        )
        return {
            "clean_brand_target_name": clean_brand_target_name,
            "get_target_for_brand": get_target_for_brand,
            "normalize_brand_key": normalize_brand_key,
        }
    except Exception:
        return {}


def _load_master_target_brand() -> dict:
    """Membaca target master. Sumber utama: TARGET_RULES milik reportspg (yang
    di-refresh setelah simpan/restore), agar angka sama dengan halaman lain.
    Fallback: file master_target_brand.json, lalu data master bawaan."""
    try:
        import reportspg
        live_rules = getattr(reportspg, "TARGET_RULES", None)
        if isinstance(live_rules, dict) and live_rules:
            return dict(live_rules)
    except Exception:
        pass
    candidate_paths = [
        Path("master_target_brand.json"),
        Path("data/master_target_brand.json"),
        Path(__file__).resolve().parent / "master_target_brand.json",
        Path(__file__).resolve().parent.parent / "master_target_brand.json",
        Path(__file__).resolve().parent.parent.parent / "master_target_brand.json",
    ]
    for path in candidate_paths:
        if path.exists():
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and data:
                    return data
            except Exception:
                pass
    return dict(EMBEDDED_MASTER_TARGET_BRAND)


def _get_brand_target_entry(master_data: dict, name_or_brand: str) -> dict | None:
    """Mencari entri dict brand/group/tim di master_target_brand."""
    if not master_data or not name_or_brand:
        return None

    target_norm = " ".join(str(name_or_brand).strip().lower().split())
    target_alnum = "".join(ch for ch in target_norm if ch.isalnum())

    # 1. Cocok langsung nama brand
    for k, v in master_data.items():
        if not isinstance(v, dict):
            continue
        k_norm = " ".join(str(k).strip().lower().split())
        if k_norm == target_norm:
            return v

    # 2. Cocok nama group (misal D_Super, D_76_Apel, Black_Matcha, Forte, LA_Family, Bold_Family, Venue_Shamrock)
    for k, v in master_data.items():
        if not isinstance(v, dict):
            continue
        grp_raw = str(v.get("group") or "").strip().lower()
        grp_alnum = "".join(ch for ch in grp_raw if ch.isalnum())
        if grp_alnum and (grp_alnum == target_alnum or grp_alnum in target_alnum):
            return v

    # 3. Cocok alfanumerik / substring nama brand
    for k, v in master_data.items():
        if not isinstance(v, dict):
            continue
        k_norm = " ".join(str(k).strip().lower().split())
        k_alnum = "".join(ch for ch in k_norm if ch.isalnum())
        if (k_norm and (k_norm in target_norm or target_norm in k_norm)) or (
            k_alnum and (k_alnum in target_alnum or target_alnum in k_alnum)
        ):
            return v

    return None


def _resolve_targets_for_team(
    team_name: str,
    team_rows: pd.DataFrame | None = None,
    jumlah_spg: int | None = None,
    fallback_spg: int = 40,
) -> tuple[int, int]:
    """
    Mengembalikan (target_spg, target_team) untuk sebuah tim berdasarkan master_target_brand.json.
    """
    master_data = _load_master_target_brand()
    helpers = _try_import_reportspg()
    clean_brand = helpers.get("clean_brand_target_name")

    spg_targets: list[int] = []
    team_targets: list[int] = []

    if master_data and team_rows is not None and not team_rows.empty and "Brand_Rokok" in team_rows.columns:
        brands = [
            str(b).strip()
            for b in team_rows["Brand_Rokok"].dropna().astype(str).unique()
            if str(b).strip() and str(b).strip() != "-"
        ]
        for b in brands:
            entry = _get_brand_target_entry(master_data, b)
            if entry is None and callable(clean_brand):
                cleaned = str(clean_brand(b)).strip()
                if cleaned and cleaned != "-":
                    entry = _get_brand_target_entry(master_data, cleaned)
            if entry is not None:
                if entry.get("target_spg") is not None:
                    spg_targets.append(int(entry["target_spg"]))
                if entry.get("target_team") is not None:
                    team_targets.append(int(entry["target_team"]))

    if not spg_targets and not team_targets and master_data and team_name:
        entry = _get_brand_target_entry(master_data, team_name)
        if entry is not None:
            if entry.get("target_spg") is not None:
                spg_targets.append(int(entry["target_spg"]))
            if entry.get("target_team") is not None:
                team_targets.append(int(entry["target_team"]))

    resolved_spg = int(round(sum(spg_targets) / len(spg_targets))) if spg_targets else int(fallback_spg)
    if team_targets:
        resolved_team = int(round(sum(team_targets) / len(team_targets)))
    elif jumlah_spg is not None and jumlah_spg > 0:
        resolved_team = int(jumlah_spg * resolved_spg)
    else:
        resolved_team = int(resolved_spg * 2)

    return resolved_spg, resolved_team


# ---------------------------------------------------------------------------
# POIN 3 — PRODUCTIVITY / EFFICIENCY REPORT
# ---------------------------------------------------------------------------
def build_productivity_report(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Rata-rata bungkus per kunjungan, per konsumen, conversion rate per SPG."""
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()

    work = df_sales.copy()
    # A visit is a distinct date + location per SPG, not a location across all dates.
    work["_visit_key"] = (
        work["Tanggal_Date"].astype("string").fillna("") + "|" +
        work["Warkop_LKK"].astype("string").fillna("").str.strip().str.casefold()
    )
    work.loc[work["Warkop_LKK"].isna() | work["Warkop_LKK"].astype(str).str.strip().eq(""), "_visit_key"] = pd.NA
    grouped = (
        work.groupby(["Promotor", "Nama_SPG"], dropna=False)
        .agg(
            Total_Bungkus=("Jumlah_Bungkus", "sum"),
            Total_Transaksi=("Nama_Konsumen", "size"),
            Warkop_Unik=("_visit_key", "nunique"),
            Hari_Aktif=("Tanggal_Date", "nunique"),
        )
        .reset_index()
    )
    grouped["Kunjungan_Tercatat"] = grouped["Warkop_Unik"]
    grouped["Rata2_Bungkus_per_Kunjungan"] = (
        grouped["Total_Bungkus"] / grouped["Warkop_Unik"].replace(0, pd.NA)
    ).round(2)
    grouped["Rata2_Bungkus_per_Konsumen"] = (
        grouped["Total_Bungkus"] / grouped["Total_Transaksi"].replace(0, pd.NA)
    ).round(2)
    grouped["Rata2_Konsumen_per_Kunjungan"] = (
        grouped["Total_Transaksi"] / grouped["Warkop_Unik"].replace(0, pd.NA)
    ).round(2)
    grouped["Rata2_Bungkus_per_Hari"] = (
        grouped["Total_Bungkus"] / grouped["Hari_Aktif"].replace(0, pd.NA)
    ).round(2)

    grouped["Skor_Efisiensi"] = (
        grouped["Rata2_Bungkus_per_Hari"].fillna(0)
        * grouped["Rata2_Bungkus_per_Konsumen"].fillna(1)
    ).round(2)

    return grouped.sort_values("Skor_Efisiensi", ascending=False)


def render_productivity_report(df_sales: pd.DataFrame) -> None:
    st.markdown("### ⚡ Productivity & Efficiency Report")
    st.caption(
        "Mengukur efektivitas SPG: rata-rata bungkus per kunjungan, per konsumen, "
        "dan per hari kerja. Skor efisiensi tinggi = produktif tanpa harus kerja lama."
    )

    df_prod = build_productivity_report(df_sales)
    if df_prod.empty:
        st.info("Tidak ada data untuk menghitung produktivitas.")
        return

    total_bks = int(df_prod["Total_Bungkus"].sum())
    total_spg = len(df_prod)
    rata_bks_spg = round(total_bks / total_spg, 1) if total_spg else 0
    c1, c2, c3 = st.columns(3)
    c1.metric("Total Bungkus", f"{total_bks:,}")
    c2.metric("SPG Aktif", total_spg)
    c3.metric("Rata2 Bungkus/SPG", rata_bks_spg)

    st.markdown("#### 🏆 Top 5 SPG Paling Efisien")
    _render_toggle_table(
        df_prod.head(5)[[
            "Nama_SPG", "Promotor", "Total_Bungkus",
            "Skor_Efisiensi", "Rata2_Bungkus_per_Hari",
        ]],
        "eval_adv_tbl_top_efisiensi",
        "Top 5 Efisiensi", width="stretch", hide_index=True,
    )

    st.markdown("#### 🔻 Bottom 5 SPG (Perlu Coaching)")
    _render_toggle_table(
        df_prod.tail(5)[[
            "Nama_SPG", "Promotor", "Total_Bungkus",
            "Skor_Efisiensi", "Rata2_Bungkus_per_Hari",
        ]],
        "eval_adv_tbl_bottom_efisiensi",
        "Bottom 5 Efisiensi", width="stretch", hide_index=True,
    )

    st.markdown("#### 📊 Tabel Lengkap Produktivitas")
    _render_toggle_table(
        df_prod, "eval_adv_tbl_produktivitas",
        "Tabel Productivity per SPG",
        width="stretch", hide_index=True,
    )


# ---------------------------------------------------------------------------
# POIN 4 — TARGET VS REALISASI PER SPG
# ---------------------------------------------------------------------------
def build_target_per_spg(df_sales: pd.DataFrame, start_date, end_date) -> pd.DataFrame:
    """Target vs realisasi per SPG per brand berdasarkan master_target_brand.json."""
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()

    master_data = _load_master_target_brand()
    helpers = _try_import_reportspg()
    clean_brand = helpers.get("clean_brand_target_name")

    work = df_sales.copy()
    if callable(clean_brand):
        work["Brand_Target"] = work["Brand_Rokok"].apply(clean_brand)
    else:
        work["Brand_Target"] = work["Brand_Rokok"].astype(str)

    def _lookup_spg_target(b_val: str) -> int:
        entry = _get_brand_target_entry(master_data, str(b_val))
        if entry and entry.get("target_spg") is not None:
            return int(entry["target_spg"])
        return 40

    grouped = (
        work.groupby(["Nama_SPG", "Promotor", "Brand_Target"], dropna=False)
        .agg(
            Realisasi_Bungkus=("Jumlah_Bungkus", "sum"),
            Hari_Aktif=("Tanggal_Date", "nunique"),
        )
        .reset_index()
    )
    grouped["Target_Harian"] = grouped["Brand_Target"].apply(_lookup_spg_target)
    grouped["Target_Periode"] = grouped["Target_Harian"] * grouped["Hari_Aktif"]
    grouped["Pencapaian_%"] = (
        grouped["Realisasi_Bungkus"]
        / grouped["Target_Periode"].replace(0, pd.NA) * 100
    ).round(1)
    grouped["Status"] = grouped.apply(
        lambda r: "✅ Achieved"
        if pd.notna(r["Pencapaian_%"]) and r["Pencapaian_%"] >= 100
        else "❌ Not Achieved",
        axis=1,
    )
    return grouped.sort_values(
        ["Pencapaian_%", "Realisasi_Bungkus"], ascending=[False, False]
    )


def build_target_per_spg_murni(df_sales: pd.DataFrame, start_date, end_date) -> pd.DataFrame:
    """Target vs realisasi murni per SPG (tanpa kolom team & brand).

    Target per hari = jumlah target_spg dari brand/grup unik yang dijual SPG
    hari itu (brand satu grup dihitung sekali); target periode = jumlah target
    harian pada hari SPG berjualan. Berbasis penjualan, bukan jadwal.
    """
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()

    master_data = _load_master_target_brand()

    work = df_sales.dropna(subset=["Tanggal_Date", "Nama_SPG"]).copy()
    if work.empty:
        return pd.DataFrame()
    work["Jumlah_Bungkus"] = pd.to_numeric(work["Jumlah_Bungkus"], errors="coerce").fillna(0)

    def _group_and_target(brand: str) -> tuple[str, int]:
        entry = _get_brand_target_entry(master_data, str(brand)) or {}
        group = str(entry.get("group") or "").strip()
        if group == "Black_Siro_Kuro":
            group = "Black_Matcha"
        key = f"GRP::{group}" if group else f"BRD::{str(brand).strip().casefold()}"
        target = entry.get("target_spg")
        return key, int(target) if target is not None else FALLBACK_TARGET_SPG

    brands = work["Brand_Rokok"].dropna().astype(str).str.strip().unique()
    lookup = {b: _group_and_target(b) for b in brands}
    work = work[work["Brand_Rokok"].astype(str).str.strip().isin(lookup)].copy()
    work["_gkey"] = work["Brand_Rokok"].astype(str).str.strip().map(lambda b: lookup[b][0])
    work["_gtarget"] = work["Brand_Rokok"].astype(str).str.strip().map(lambda b: lookup[b][1])

    # Target per SPG per hari = jumlah target dari grup/brand unik yang dijual hari itu
    # (brand satu grup dihitung sekali; bila target anggota grup berbeda, dipakai yang tertinggi).
    per_day = (
        work.groupby(["Nama_SPG", "Tanggal_Date", "_gkey"], dropna=False)["_gtarget"]
        .max().reset_index()
    )
    target_by_day = per_day.groupby(["Nama_SPG", "Tanggal_Date"], as_index=False)["_gtarget"].sum()
    target_by_day = target_by_day.rename(columns={"_gtarget": "Target_Harian"})

    grouped = (
        work.groupby("Nama_SPG", dropna=False)
        .agg(
            Realisasi_Bungkus=("Jumlah_Bungkus", "sum"),
            Hari_Aktif=("Tanggal_Date", "nunique"),
        )
        .reset_index()
    )
    target_total = target_by_day.groupby("Nama_SPG", as_index=False)["Target_Harian"].sum().rename(
        columns={"Target_Harian": "Target_Periode"}
    )
    grouped = grouped.merge(target_total, on="Nama_SPG", how="left")
    grouped["Target_Periode"] = grouped["Target_Periode"].fillna(0).astype(int)
    grouped["Pencapaian_%"] = (
        grouped["Realisasi_Bungkus"] / grouped["Target_Periode"].replace(0, pd.NA) * 100
    ).round(1)
    grouped["Status"] = grouped["Pencapaian_%"].apply(
        lambda v: "✅ Achieved" if pd.notna(v) and v >= 100 else "❌ Not Achieved"
    )
    return grouped.sort_values(["Pencapaian_%", "Realisasi_Bungkus"], ascending=[False, False])


def render_target_per_spg(df_sales, start_date, end_date) -> None:
    st.markdown("### 🎯 Target vs Realisasi per SPG")
    st.caption(
        "Breakdown target per individu SPG, bukan hanya tim. Memakai aturan target "
        "dari `master_target_brand.json`."
    )

    df_target = build_target_per_spg(df_sales, start_date, end_date)
    if df_target.empty:
        st.info("Tidak dapat menghitung target per SPG (master target atau brand tidak tersedia).")
        return

    n_achieved = int((df_target["Status"].str.startswith("✅")).sum())
    n_total = len(df_target)
    c1, c2, c3 = st.columns(3)
    c1.metric("Total SPG-Brand", n_total)
    c2.metric("✅ Achieved", n_achieved)
    c3.metric("❌ Not Achieved", n_total - n_achieved)

    st.markdown("#### 📊 Tabel Target vs Realisasi (detail Team)")
    _render_toggle_table(
        df_target, "eval_adv_tbl_target_spg",
        "Tabel Target vs Realisasi (detail Team)",
        width="stretch", hide_index=True,
    )

    st.markdown("#### 👤 Tabel Target vs Realisasi Per SPG")
    st.caption(
        "Murni per SPG: semua team dan brand yang dijual digabung. Target = jumlah target "
        "harian (brand satu grup dihitung sekali per hari) pada hari SPG berjualan."
    )
    df_target_spg = build_target_per_spg_murni(df_sales, start_date, end_date)
    if df_target_spg.empty:
        st.info("Belum ada data untuk tabel Target vs Realisasi per SPG.")
    else:
        _render_toggle_table(
            df_target_spg, "eval_adv_tbl_target_spg_murni",
            "Tabel Target vs Realisasi Per SPG",
            width="stretch", hide_index=True,
        )

    st.markdown("#### ⚠️ SPG yang Belum Mencapai Target")
    df_below = df_target[df_target["Status"].str.startswith("❌")]
    if df_below.empty:
        st.success("✅ Semua SPG mencapai target.")
    else:
        _render_toggle_table(
            df_below, "eval_adv_tbl_target_below",
            "Tabel SPG Belum Achieved",
            width="stretch", hide_index=True,
        )


# ---------------------------------------------------------------------------
# POIN 5 — TARGET HARIAN PER TEAM & EXPORT EXCEL TAGIHAN
# ---------------------------------------------------------------------------
def _add_week_columns(df: pd.DataFrame, date_col: str = "Tanggal_Date", mode: str = "calendar") -> pd.DataFrame:
    """Menambahkan kolom `Minggu_Ke` dan `_minggu_sort` berdasarkan tanggal."""
    work = df.copy()
    dates = pd.to_datetime(work[date_col], errors="coerce").dt.date
    work["_dt_tmp"] = dates

    if mode == "block7":
        valid_dates = sorted(d for d in dates.dropna().unique())
        start_anchor = valid_dates[0] if valid_dates else datetime.utcnow().date()
        week_num = work["_dt_tmp"].apply(
            lambda d: ((d - start_anchor).days // 7) + 1 if pd.notna(d) else 0
        )
        work["_minggu_sort"] = week_num
        work["Minggu_Ke"] = week_num.apply(lambda w: f"Minggu ke-{int(w)}" if int(w) > 0 else "-")
    else:
        iso_cal = pd.to_datetime(work["_dt_tmp"], errors="coerce").dt.isocalendar()
        iso_year = iso_cal["year"].fillna(0).astype(int)
        iso_week = iso_cal["week"].fillna(0).astype(int)
        work["_minggu_sort"] = iso_year * 100 + iso_week
        work["Minggu_Ke"] = iso_week.apply(lambda w: f"Minggu ke-{int(w)}" if int(w) > 0 else "-")

    return work.drop(columns=["_dt_tmp"], errors="ignore")


def build_daily_team_target_report(
    df_sales: pd.DataFrame,
    start_date=None,
    end_date=None,
    week_mode: str = "calendar",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Kembalikan (rekap_tim_harian, detail_spg_harian) berdasarkan master_target_brand.json.
    """
    if df_sales is None or df_sales.empty:
        return pd.DataFrame(), pd.DataFrame()

    work = df_sales.dropna(subset=["Tanggal_Date", "Promotor", "Nama_SPG"]).copy()
    if work.empty:
        return pd.DataFrame(), pd.DataFrame()

    report_dates = pd.to_datetime(work["Tanggal_Date"], errors="coerce").dt.date
    date_filter = report_dates.notna()
    if start_date is not None:
        date_filter &= report_dates >= pd.Timestamp(start_date).date()
    if end_date is not None:
        date_filter &= report_dates <= pd.Timestamp(end_date).date()
    work = work.loc[date_filter].copy()
    if work.empty:
        return pd.DataFrame(), pd.DataFrame()

    work = _add_week_columns(work, date_col="Tanggal_Date", mode=week_mode)

    daily_spg = (
        work.groupby(
            ["Minggu_Ke", "_minggu_sort", "Tanggal_Date", "Promotor", "Nama_SPG"],
            dropna=False,
        )
        .agg(
            Realisasi_Bks=("Jumlah_Bungkus", "sum"),
            Total_Transaksi=("Nama_Konsumen", "count"),
        )
        .reset_index()
    )

    team_target_lookup: dict[tuple, tuple[int, int]] = {}
    for (m_ke, m_sort, tgl, prom), grp in daily_spg.groupby(
        ["Minggu_Ke", "_minggu_sort", "Tanggal_Date", "Promotor"],
        dropna=False,
    ):
        team_rows_sub = work[
            (work["Minggu_Ke"] == m_ke)
            & (work["Tanggal_Date"] == tgl)
            & (work["Promotor"] == prom)
        ]
        spg_t, team_t = _resolve_targets_for_team(
            team_name=str(prom),
            team_rows=team_rows_sub,
            jumlah_spg=len(grp),
        )
        team_target_lookup[(m_ke, tgl, prom)] = (spg_t, team_t)

    daily_spg["Target_Harian_SPG"] = daily_spg.apply(
        lambda r: team_target_lookup.get((r["Minggu_Ke"], r["Tanggal_Date"], r["Promotor"]), (40, 80))[0],
        axis=1,
    )
    daily_spg["Selisih_Bks"] = daily_spg["Realisasi_Bks"] - daily_spg["Target_Harian_SPG"]
    daily_spg["Pencapaian_%"] = (
        (daily_spg["Realisasi_Bks"] / daily_spg["Target_Harian_SPG"].replace(0, pd.NA)) * 100
    ).round(1)
    daily_spg["Status_Target"] = daily_spg.apply(
        lambda r: "✅ Capai Target"
        if r["Realisasi_Bks"] >= r["Target_Harian_SPG"]
        else "❌ Tidak Capai",
        axis=1,
    )

    team_rows = []
    for (m_ke, m_sort, tgl, prom), grp in daily_spg.groupby(
        ["Minggu_Ke", "_minggu_sort", "Tanggal_Date", "Promotor"],
        dropna=False,
    ):
        jml_spg = len(grp)
        target_spg_unit, target_tim = team_target_lookup.get((m_ke, tgl, prom), (40, jml_spg * 40))
        realisasi_tim = int(grp["Realisasi_Bks"].sum())
        selisih_tim = int(realisasi_tim - target_tim)
        capaian_pct = round((realisasi_tim / target_tim) * 100, 1) if target_tim else 0.0

        # Ambil snapshot dari transaksi asli pada tanggal dan team yang sama.
        # Jangan menggunakan master fee saat ini untuk transaksi historis.
        source_rows = work.loc[
            (work["Minggu_Ke"] == m_ke)
            & (work["Tanggal_Date"] == tgl)
            & (work["Promotor"] == prom)
        ]
        snapshot_values = {}
        for snapshot_col in (
            "Fee_SPG_Snapshot", "Fee_Supervisi_Snapshot",
            "Management_Fee_Mode_Snapshot",
        ):
            if snapshot_col not in source_rows.columns or source_rows.empty:
                snapshot_values[snapshot_col] = pd.NA
                continue
            vals = source_rows[snapshot_col].dropna()
            if snapshot_col == "Management_Fee_Mode_Snapshot":
                vals = vals.astype(str).str.strip()
                vals = vals[vals.ne("")]
            else:
                vals = pd.to_numeric(vals, errors="coerce").dropna()
            unique_vals = vals.unique()
            # Missing or conflicting tariffs must be reviewed, not guessed.
            snapshot_values[snapshot_col] = unique_vals[0] if len(unique_vals) == 1 and len(vals) == len(source_rows) else pd.NA

        team_rows.append(
            {
                "_minggu_sort": m_sort,
                "Minggu_Ke": m_ke,
                "Tanggal": tgl,
                "Nama_Team": prom,
                "Jumlah_SPG": jml_spg,
                "Target_SPG": int(target_spg_unit),
                "Realisasi_Tim": realisasi_tim,
                "Target_Tim": int(target_tim),
                "Selisih_Tim": selisih_tim,
                "Capaian_Tim_%": capaian_pct,
                "Status_Tim": "✅ Capai Target" if realisasi_tim >= target_tim else "❌ Tidak Capai",
                **snapshot_values,
            }
        )

    rekap_tim = pd.DataFrame(team_rows)
    if not rekap_tim.empty:
        rekap_tim = rekap_tim.sort_values(
            ["_minggu_sort", "Tanggal", "Nama_Team"]
        ).reset_index(drop=True)

    detail_spg = daily_spg.sort_values(
        ["_minggu_sort", "Tanggal_Date", "Promotor", "Realisasi_Bks"],
        ascending=[True, True, True, False],
    ).reset_index(drop=True)

    return rekap_tim, detail_spg


def _round_rupiah(value) -> int:
    """Round to whole rupiah using ROUND_HALF_UP (not banker's rounding)."""
    from decimal import Decimal, ROUND_HALF_UP
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def build_daily_team_billing_df(harian_df: pd.DataFrame) -> pd.DataFrame:
    """
    Membangun DataFrame tagihan harian per team:
    - Kolom dasar sama seperti tabel Rekap Pencapaian Target Harian per Team
    - Fee_SPG = Jumlah_SPG * fee harian Master Fee
    - Fee_Supervisi = ceil(Jumlah_SPG / 2) * fee harian Master Fee
    - Management_Fee mengikuti skema Master Management Fee dari (Fee_SPG + Fee_Supervisi)
    - Total_Tagihan_Harian = Fee_SPG + Fee_Supervisi + Management_Fee
    - Baris terakhir = GRAND TOTAL TAGIHAN
    """

    base_cols = [
        "Minggu_Ke",
        "Tanggal",
        "Nama_Team",
        "Jumlah_SPG",
        "Target_SPG",
        "Realisasi_Tim",
        "Target_Tim",
        "Capaian_Tim_%",
        "Status_Tim",
        "Fee_SPG_Snapshot",
        "Fee_Supervisi_Snapshot",
        "Management_Fee_Mode_Snapshot",
    ]
    available_cols = [c for c in base_cols if c in harian_df.columns]
    df_bill = harian_df[available_cols].copy()

    # Fail closed: historical billing must never use today's master fees.
    required = ("Fee_SPG_Snapshot", "Fee_Supervisi_Snapshot", "Management_Fee_Mode_Snapshot")
    missing_columns = [col for col in required if col not in df_bill]
    if missing_columns:
        # Older sales have no snapshot; show evaluation, but never invent billing amounts.
        for col in missing_columns:
            df_bill[col] = pd.NA
    if df_bill.empty:
        return df_bill
    invalid_snapshot = bool(missing_columns)
    if not invalid_snapshot:
        rate_spg = pd.to_numeric(df_bill["Fee_SPG_Snapshot"], errors="coerce")
        rate_spv = pd.to_numeric(df_bill["Fee_Supervisi_Snapshot"], errors="coerce")
        modes_check = df_bill["Management_Fee_Mode_Snapshot"].astype("string")
        invalid_snapshot = bool(rate_spg.isna().any() or rate_spv.isna().any() or rate_spg.lt(0).any() or rate_spv.lt(0).any() or not modes_check.isin(["default_10", "target_based"]).all())
    if invalid_snapshot:
        for col in ("Fee_SPG", "Fee_Supervisi", "Management_Fee", "Total_Tagihan_Harian"):
            df_bill[col] = pd.Series(pd.NA, index=df_bill.index, dtype="Int64")
        df_bill["Status_Verifikasi_Fee"] = "BELUM TERVERIFIKASI - snapshot tarif historis tidak tersedia"
        # Do not append a misleading grand total when some fees are unknown.
        return df_bill
    spg_rate = pd.to_numeric(df_bill["Fee_SPG_Snapshot"], errors="coerce")
    spv_rate = pd.to_numeric(df_bill["Fee_Supervisi_Snapshot"], errors="coerce")
    modes = df_bill["Management_Fee_Mode_Snapshot"].astype("string")
    if spg_rate.isna().any() or spv_rate.isna().any() or spg_rate.lt(0).any() or spv_rate.lt(0).any() or not modes.isin(["default_10", "target_based"]).all():
        raise ValueError("Snapshot fee/mode belum valid. Tagihan dibatalkan agar tidak memakai master terkini.")
    jml_spg_series = pd.to_numeric(df_bill["Jumlah_SPG"], errors="coerce").fillna(0).astype(int)
    df_bill["Fee_SPG"] = jml_spg_series * spg_rate
    jml_spv_series = jml_spg_series.map(lambda n: math.ceil(n / 2) if n > 0 else 0)
    df_bill["Fee_Supervisi"] = jml_spv_series * spv_rate

    target_bill = pd.to_numeric(df_bill["Target_Tim"], errors="coerce")
    realisasi_bill = pd.to_numeric(df_bill["Realisasi_Tim"], errors="coerce")
    # A missing/zero target cannot qualify for the achievement-based higher fee.
    is_capai = target_bill.gt(0) & realisasi_bill.ge(target_bill)
    mgmt_rate = pd.Series([0.10 if mode == "default_10" else (0.15 if hit else 0.10) for mode, hit in zip(modes, is_capai)], index=df_bill.index)
    df_bill["Management_Fee"] = (
        (df_bill["Fee_SPG"] + df_bill["Fee_Supervisi"]) * mgmt_rate
    ).map(_round_rupiah).astype(int)
    df_bill["Total_Tagihan_Harian"] = (
        df_bill["Fee_SPG"] + df_bill["Fee_Supervisi"] + df_bill["Management_Fee"]
    ).astype(int)

    grand_row = {col: "" for col in df_bill.columns}
    grand_row["Minggu_Ke"] = "GRAND TOTAL TAGIHAN"
    if "Jumlah_SPG" in grand_row:
        grand_row["Jumlah_SPG"] = int(df_bill["Jumlah_SPG"].sum())
    if "Realisasi_Tim" in grand_row:
        grand_row["Realisasi_Tim"] = int(df_bill["Realisasi_Tim"].sum())
    if "Target_Tim" in grand_row:
        grand_row["Target_Tim"] = int(df_bill["Target_Tim"].sum())
    grand_row["Fee_SPG"] = int(df_bill["Fee_SPG"].sum())
    grand_row["Fee_Supervisi"] = int(df_bill["Fee_Supervisi"].sum())
    grand_row["Management_Fee"] = int(df_bill["Management_Fee"].sum())
    grand_row["Total_Tagihan_Harian"] = int(df_bill["Total_Tagihan_Harian"].sum())

    return pd.concat([df_bill, pd.DataFrame([grand_row])], ignore_index=True)


def _format_idr(amount) -> str:
    try:
        val = _round_rupiah(amount)
    except Exception:
        return "-"
    return f"Rp {val:,}".replace(",", ".")


def _billing_fee_rule_line(
    fees: dict[str, int],
    management_fee_mode: str,
) -> str:
    management_fee_rule = (
        "Management Fee: Default 10% (semua kondisi)"
        if management_fee_mode == "default_10"
        else "Management Fee: 15% (capai target) / 10% (tidak capai)"
    )
    return (
        f"Tarif: SPG {_format_idr(fees['fee_spg_per_hari'])}/org/hari  •  "
        f"Supervisi {_format_idr(fees['fee_supervisi_per_hari'])}/unit/hari "
        f"(1 SPV = 2 SPG)  •  {management_fee_rule}"
    )


def _build_billing_invoice_png_bytes(
    df_bill: pd.DataFrame,
    selected_team: str = "Semua Team",
    selected_week: str = "Semua Minggu",
) -> bytes:
    """
    Merender gambar struk/invoice PNG resolusi tinggi untuk pop-up preview tagihan
    menggunakan Pillow (PIL) dengan fallback matplotlib jika PIL tidak tersedia.
    """
    if df_bill is None or df_bill.empty:
        return b""

    from reportspg import load_fee_master, load_management_fee_master

    fee_rule_line = _billing_fee_rule_line(
        load_fee_master(),
        load_management_fee_master()["mode"],
    )
    generated_ts = (datetime.utcnow() + WIB_OFFSET).strftime("%d-%m-%Y %H:%M:%S WIB")
    data_rows = df_bill.iloc[:-1].copy() if len(df_bill) > 1 else df_bill.copy()
    grand_row = df_bill.iloc[-1] if len(df_bill) > 0 else None

    total_spg_all = int(pd.to_numeric(data_rows.get("Jumlah_SPG", 0), errors="coerce").fillna(0).sum())
    total_spv_all = int(
        pd.to_numeric(data_rows.get("Jumlah_SPG", 0), errors="coerce")
        .fillna(0)
        .map(lambda n: math.ceil(int(n) / 2) if int(n) > 0 else 0)
        .sum()
    )
    def _safe_invoice_total(row, column):
        """Treat missing invoice amounts as zero, without evaluating pd.NA as bool."""
        if row is None or column not in row:
            return 0
        value = row[column]
        try:
            if value is None or bool(pd.isna(value)):
                return 0
        except (TypeError, ValueError):
            return 0
        if isinstance(value, str) and not value.strip():
            return 0
        try:
            amount = float(value)
            return int(amount) if math.isfinite(amount) else 0
        except (TypeError, ValueError, OverflowError):
            return 0

    total_fee_spg = _safe_invoice_total(grand_row, "Fee_SPG")
    total_fee_spv = _safe_invoice_total(grand_row, "Fee_Supervisi")
    total_mgmt = _safe_invoice_total(grand_row, "Management_Fee")
    grand_total = _safe_invoice_total(grand_row, "Total_Tagihan_Harian")

    try:
        from PIL import Image, ImageDraw, ImageFont

        def _load_font(size: int, bold: bool = False):
            candidates = (
                [
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                    "/Library/Fonts/Arial Bold.ttf",
                ]
                if bold
                else [
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                    "/System/Library/Fonts/Supplemental/Arial.ttf",
                    "/Library/Fonts/Arial.ttf",
                ]
            )
            for p in candidates:
                if os.path.exists(p):
                    try:
                        return ImageFont.truetype(p, size=size)
                    except Exception:
                        pass
            return ImageFont.load_default()

        f_title = _load_font(28, bold=True)
        f_sub = _load_font(15, bold=False)
        f_card_lbl = _load_font(13, bold=False)
        f_card_val = _load_font(20, bold=True)
        f_th = _load_font(13, bold=True)
        f_td = _load_font(13, bold=False)
        f_td_bold = _load_font(13, bold=True)
        f_foot = _load_font(12, bold=False)

        # Kolom yang ditampilkan di kartu invoice PNG
        headers = [
            "Minggu",
            "Tanggal",
            "Nama Team",
            "SPG",
            "SPV",
            "Real / Tgt",
            "Status",
            "Fee SPG",
            "Fee SPV",
            "Mgmt Fee",
            "Total Tagihan",
        ]
        col_widths = [115, 110, 175, 55, 55, 115, 130, 135, 130, 130, 160]
        col_aligns = ["L", "C", "L", "C", "C", "C", "C", "R", "R", "R", "R"]

        pad_x = 36
        table_w = sum(col_widths)
        width = table_w + pad_x * 2

        header_banner_h = 128
        cards_h = 94
        table_top = header_banner_h + cards_h + 24
        th_h = 42
        row_h = 36
        n_data = len(data_rows)
        grand_h = 44
        footer_h = 68

        height = table_top + th_h + (n_data * row_h) + grand_h + footer_h

        img = Image.new("RGB", (width, height), "#F8FAFC")
        draw = ImageDraw.Draw(img)

        # Top Banner (Dark Navy Gradient-like solid + accent bar)
        draw.rectangle([0, 0, width, header_banner_h], fill="#0F172A")
        draw.rectangle([0, header_banner_h - 5, width, header_banner_h], fill="#F59E0B")

        draw.text((pad_x, 24), "INVOICE TAGIHAN HARIAN PER TEAM", fill="#FFFFFF", font=f_title)
        meta_line = (
            f"Filter Team: {selected_team}   |   Filter Minggu: {selected_week}   |   "
            f"Dicetak: {generated_ts}"
        )
        draw.text((pad_x, 66), meta_line, fill="#CBD5E1", font=f_sub)
        draw.text((pad_x, 92), fee_rule_line, fill="#FDE68A", font=f_foot)

        # Summary KPI Cards (4 kartu)
        card_y0 = header_banner_h + 16
        card_y1 = card_y0 + 74
        gap = 16
        card_w = (table_w - gap * 3) // 4
        cards_info = [
            ("TOTAL FEE SPG", f"{_format_idr(total_fee_spg)} ({total_spg_all} SPG)", "#1E293B", "#FFFFFF"),
            ("TOTAL FEE SUPERVISI", f"{_format_idr(total_fee_spv)} ({total_spv_all} SPV)", "#1E293B", "#FFFFFF"),
            ("TOTAL MANAGEMENT FEE", _format_idr(total_mgmt), "#1E293B", "#FFFFFF"),
            ("GRAND TOTAL TAGIHAN", _format_idr(grand_total), "#000000", "#FEF3C7"),
        ]
        for idx_c, (c_lbl, c_val, val_col, bg_col) in enumerate(cards_info):
            cx0 = pad_x + idx_c * (card_w + gap)
            cx1 = cx0 + card_w
            border_col = "#F59E0B" if idx_c == 3 else "#CBD5E1"
            draw.rounded_rectangle(
                [cx0, card_y0, cx1, card_y1],
                radius=10,
                fill=bg_col,
                outline=border_col,
                width=2 if idx_c == 3 else 1,
            )
            draw.text((cx0 + 14, card_y0 + 12), c_lbl, fill="#64748B", font=f_card_lbl)
            draw.text((cx0 + 14, card_y0 + 36), c_val, fill=val_col, font=f_card_val)

        # Table Header
        y = table_top
        draw.rectangle([pad_x, y, pad_x + table_w, y + th_h], fill="#1E293B")
        x = pad_x
        for h_txt, cw, align in zip(headers, col_widths, col_aligns):
            bbox = draw.textbbox((0, 0), h_txt, font=f_th)
            tw = bbox[2] - bbox[0]
            if align == "R":
                tx = x + cw - tw - 10
            elif align == "C":
                tx = x + (cw - tw) // 2
            else:
                tx = x + 10
            draw.text((tx, y + 13), h_txt, fill="#FFFFFF", font=f_th)
            x += cw

        y += th_h

        # Data Rows
        for r_i, (_, row) in enumerate(data_rows.iterrows()):
            bg = "#FFFFFF" if r_i % 2 == 0 else "#F1F5F9"
            draw.rectangle([pad_x, y, pad_x + table_w, y + row_h], fill=bg)
            draw.line([pad_x, y + row_h, pad_x + table_w, y + row_h], fill="#E2E8F0", width=1)

            jml_spg_val = int(pd.to_numeric(row.get("Jumlah_SPG", 0), errors="coerce") or 0)
            jml_spv_val = math.ceil(jml_spg_val / 2) if jml_spg_val > 0 else 0
            real_v = int(pd.to_numeric(row.get("Realisasi_Tim", 0), errors="coerce") or 0)
            tgt_v = int(pd.to_numeric(row.get("Target_Tim", 0), errors="coerce") or 0)
            status_raw = str(row.get("Status_Tim", ""))
            is_ok = "Capai Target" in status_raw and "Tidak" not in status_raw
            status_clean = "CAPAI TARGET" if is_ok else "TIDAK CAPAI"

            cells = [
                str(row.get("Minggu_Ke", "-")),
                str(row.get("Tanggal", "-")),
                str(row.get("Nama_Team", "-"))[:22],
                str(jml_spg_val),
                str(jml_spv_val),
                f"{real_v:,} / {tgt_v:,}".replace(",", "."),
                status_clean,
                _format_idr(row.get("Fee_SPG", 0)),
                _format_idr(row.get("Fee_Supervisi", 0)),
                _format_idr(row.get("Management_Fee", 0)),
                _format_idr(row.get("Total_Tagihan_Harian", 0)),
            ]

            x = pad_x
            for c_idx, (val_txt, cw, align) in enumerate(zip(cells, col_widths, col_aligns)):
                font_use = f_td_bold if c_idx in (2, 6, 10) else f_td
                txt_col = "#0F172A"
                if c_idx == 6:
                    badge_bg = "#DCFCE7" if is_ok else "#FEE2E2"
                    txt_col = "#166534" if is_ok else "#991B1B"
                    draw.rounded_rectangle(
                        [x + 8, y + 6, x + cw - 8, y + row_h - 6],
                        radius=6,
                        fill=badge_bg,
                    )
                bbox = draw.textbbox((0, 0), val_txt, font=font_use)
                tw = bbox[2] - bbox[0]
                if align == "R":
                    tx = x + cw - tw - 10
                elif align == "C":
                    tx = x + (cw - tw) // 2
                else:
                    tx = x + 10
                draw.text((tx, y + 10), val_txt, fill=txt_col, font=font_use)
                x += cw
            y += row_h

        # Grand Total Row
        draw.rectangle([pad_x, y, pad_x + table_w, y + grand_h], fill="#FEF3C7")
        draw.line([pad_x, y, pad_x + table_w, y], fill="#F59E0B", width=2)
        draw.line([pad_x, y + grand_h, pad_x + table_w, y + grand_h], fill="#F59E0B", width=2)

        grand_cells = [
            "GRAND TOTAL",
            "",
            f"{len(data_rows)} Baris Transaksi",
            str(total_spg_all),
            str(total_spv_all),
            "",
            "",
            _format_idr(total_fee_spg),
            _format_idr(total_fee_spv),
            _format_idr(total_mgmt),
            _format_idr(grand_total),
        ]
        x = pad_x
        for val_txt, cw, align in zip(grand_cells, col_widths, col_aligns):
            if val_txt:
                bbox = draw.textbbox((0, 0), val_txt, font=f_td_bold)
                tw = bbox[2] - bbox[0]
                if align == "R":
                    tx = x + cw - tw - 10
                elif align == "C":
                    tx = x + (cw - tw) // 2
                else:
                    tx = x + 10
                draw.text((tx, y + 14), val_txt, fill="#000000", font=f_td_bold)
            x += cw

        y += grand_h

        # Outer border tabel
        draw.rectangle([pad_x, table_top, pad_x + table_w, y], outline="#CBD5E1", width=1)

        # Footer catatan
        draw.text(
            (pad_x, y + 18),
            "Dokumen Preview Tagihan Otomatis • Pastikan angka sudah sesuai sebelum melakukan export/penagihan resmi.",
            fill="#64748B",
            font=f_foot,
        )

        buf = BytesIO()
        img.save(buf, format="PNG", optimize=True)
        return buf.getvalue()
    except Exception:
        return b""


def _open_billing_preview_modal(
    png_bytes: bytes,
    df_bill: pd.DataFrame,
    selected_team: str,
    selected_week: str,
) -> None:
    """Menampilkan pop-up dialog berisi gambar PNG invoice tagihan + tombol download PNG."""
    safe_team_tag = (
        "semua_team"
        if selected_team == "Semua Team"
        else "".join(ch if ch.isalnum() else "_" for ch in str(selected_team).lower()).strip("_")
    )
    safe_week_tag = (
        "semua_minggu"
        if selected_week == "Semua Minggu"
        else "".join(ch if ch.isalnum() else "_" for ch in str(selected_week).lower()).strip("_")
    )

    if hasattr(st, "dialog"):
        @st.dialog("🧾 Preview Invoice Tagihan Harian per Team", width="large")
        def _billing_dialog():
            if png_bytes:
                st.image(
                    png_bytes,
                    caption=f"Preview Tagihan • {selected_team} ({selected_week})",
                    width="stretch",
                )
                st.download_button(
                    label="🖼️ Simpan Gambar Preview (.png)",
                    data=png_bytes,
                    file_name=f"preview_tagihan_{safe_team_tag}_{safe_week_tag}.png",
                    mime="image/png",
                    width="stretch",
                    key="eval_adv_btn_dl_png_modal",
                )
            else:
                st.warning("Gagal merender gambar PNG (library Pillow belum terpasang).")
                from reportspg import format_dataframe_dates_for_display

                st.dataframe(
                    format_dataframe_dates_for_display(df_bill),
                    width="stretch",
                    hide_index=True,
                )

        _billing_dialog()
    else:
        # Fallback jika versi Streamlit lama belum mendukung st.dialog
        if png_bytes:
            st.image(
                png_bytes,
                caption=f"Preview Tagihan • {selected_team} ({selected_week})",
                width="stretch",
            )
            st.download_button(
                label="🖼️ Simpan Gambar Preview (.png)",
                data=png_bytes,
                file_name=f"preview_tagihan_{safe_team_tag}_{safe_week_tag}.png",
                mime="image/png",
                width="stretch",
                key="eval_adv_btn_dl_png_fallback",
            )


def _build_billing_excel_bytes(harian_filt: pd.DataFrame) -> bytes:
    """Ekspor tagihan dengan penulisan sel eksplisit dan aman terhadap NaN/float.

    Perhitungan dan aturan snapshot tetap di build_daily_team_billing_df().
    """
    df_out = build_daily_team_billing_df(harian_filt)
    buffer = BytesIO()

    currency_cols = {"Fee_SPG", "Fee_Supervisi", "Management_Fee", "Total_Tagihan_Harian", "Fee_SPG_Snapshot", "Fee_Supervisi_Snapshot"}
    numeric_cols = currency_cols | {"Jumlah_SPG", "Target_SPG", "Realisasi_Tim", "Target_Tim", "Capaian_Tim_%", "Fee_SPG_Snapshot", "Fee_Supervisi_Snapshot"}
    # All quantitative columns, including future additions, use integer display.
    numeric_cols |= {col for col in df_out.columns if pd.api.types.is_numeric_dtype(df_out[col])}

    with pd.ExcelWriter(buffer, engine="xlsxwriter") as writer:
        wb = writer.book
        ws = wb.add_worksheet("Tagihan_Harian_Team")
        writer.sheets["Tagihan_Harian_Team"] = ws
        fmt_header = wb.add_format({"bold": True, "bg_color": "#1F2937", "font_color": "#FFFFFF", "border": 1, "align": "center", "valign": "vcenter"})
        fmt_text = wb.add_format({"border": 1})
        fmt_number = wb.add_format({"num_format": "@", "border": 1})
        fmt_currency = wb.add_format({"num_format": '@', "border": 1})
        fmt_total_lbl = wb.add_format({"bold": True, "bg_color": "#FEF3C7", "border": 1})
        fmt_total_num = wb.add_format({"bold": True, "bg_color": "#FEF3C7", "num_format": "@", "border": 1})
        fmt_total_currency = wb.add_format({"bold": True, "bg_color": "#FEF3C7", "num_format": '@', "border": 1})

        for col_idx, col_name in enumerate(df_out.columns):
            ws.write_string(0, col_idx, str(col_name), fmt_header)
            lengths = [len(str(col_name))]
            for row_idx, value in enumerate(df_out[col_name].tolist(), start=1):
                is_grand = str(df_out.iloc[row_idx - 1].get("Minggu_Ke", "")).strip() == "GRAND TOTAL TAGIHAN"
                is_numeric = col_name in numeric_cols
                fmt = (fmt_total_currency if col_name in currency_cols else fmt_total_num if is_numeric else fmt_total_lbl) if is_grand else (fmt_currency if col_name in currency_cols else fmt_number if is_numeric else fmt_text)
                try:
                    missing = value is None or bool(pd.isna(value))
                except (TypeError, ValueError):
                    missing = False
                if missing or (isinstance(value, str) and not value.strip()):
                    ws.write_blank(row_idx, col_idx, None, fmt)
                    continue
                if is_numeric:
                    try:
                        number = float(value)
                        if math.isfinite(number):
                            rounded = math.floor(number + 0.5) if number >= 0 else math.ceil(number - 0.5)
                            if col_name in currency_cols:
                                rupiah_text = "Rp " + f"{rounded:,}".replace(",", ".")
                                ws.write_string(row_idx, col_idx, rupiah_text, fmt)
                                lengths.append(len(rupiah_text))
                            else:
                                ws.write_string(row_idx, col_idx, str(rounded), fmt)
                                lengths.append(len(str(rounded)))
                            continue
                    except (TypeError, ValueError, OverflowError):
                        pass
                text = str(value)
                ws.write_string(row_idx, col_idx, text, fmt)
                lengths.append(len(text))
            ws.set_column(col_idx, col_idx, min(max(max(lengths) + 4, 13), 36))
        ws.freeze_panes(1, 0)
        ws.set_row(0, 28)
    return buffer.getvalue()


def render_daily_team_target_report(
    df_sales: pd.DataFrame,
    start_date=None,
    end_date=None,
) -> None:
    st.markdown("### 📅 Laporan Harian per Team — Pencapaian Target")
    st.caption(
        "Menampilkan pencapaian target harian per team sesuai `master_target_brand.json` "
        "dengan filter rentang tanggal, **Minggu Ke-**, dan **Nama Team**."
    )

    if df_sales is None or df_sales.empty:
        st.info("Tidak ada data penjualan untuk menghitung target harian per team.")
        return

    available_dates = pd.to_datetime(
        df_sales["Tanggal_Date"], errors="coerce"
    ).dt.date.dropna()
    if available_dates.empty:
        st.info("Data tanggal tidak tersedia untuk laporan harian per team.")
        return

    min_date = min(available_dates)
    max_date = max(available_dates)
    date_filter_defaults = (
        ("eval_adv_daily_team_date_start", min_date),
        ("eval_adv_daily_team_date_end", max_date),
    )
    for state_key, default_date in date_filter_defaults:
        if state_key in st.session_state:
            current_date = pd.to_datetime(
                st.session_state[state_key], errors="coerce"
            )
            if (
                pd.isna(current_date)
                or current_date.date() < min_date
                or current_date.date() > max_date
            ):
                st.session_state[state_key] = default_date

    date_col1, date_col2 = st.columns(2)
    with date_col1:
        selected_start_date = st.date_input(
            "Tanggal Mulai",
            value=min_date,
            min_value=min_date,
            max_value=max_date,
            key="eval_adv_daily_team_date_start",
        )
    with date_col2:
        selected_end_date = st.date_input(
            "Tanggal Akhir",
            value=max_date,
            min_value=min_date,
            max_value=max_date,
            key="eval_adv_daily_team_date_end",
        )

    if selected_start_date > selected_end_date:
        st.warning("Tanggal mulai harus sama dengan atau sebelum tanggal akhir.")
        return

    mode_label = st.selectbox(
        "Aturan Pengelompokan Minggu",
        options=[
            "Minggu Kalender (Senin–Minggu)",
            "Blok 7 Hari Sejak Tanggal Awal",
        ],
        index=0,
        key="eval_adv_daily_team_week_mode",
    )
    week_mode = "block7" if "7 Hari" in mode_label else "calendar"

    rekap_harian, _ = build_daily_team_target_report(
        df_sales,
        start_date=selected_start_date,
        end_date=selected_end_date,
        week_mode=week_mode,
    )
    if rekap_harian.empty:
        st.info("Data tanggal/tim/SPG tidak lengkap untuk laporan harian per team.")
        return

    minggu_list = (
        rekap_harian[["Minggu_Ke", "_minggu_sort"]]
        .drop_duplicates()
        .sort_values("_minggu_sort")["Minggu_Ke"]
        .tolist()
    )
    team_list = sorted(rekap_harian["Nama_Team"].astype(str).unique().tolist())

    minggu_opts = ["Semua Minggu"] + minggu_list
    team_opts = ["Semua Team"] + team_list

    f1, f2 = st.columns(2)
    with f1:
        selected_week = st.selectbox(
            "Filter Minggu Ke-",
            options=minggu_opts,
            index=0,
            key="eval_adv_daily_team_filter_minggu",
        )
    with f2:
        selected_team = st.selectbox(
            "Filter Nama Team",
            options=team_opts,
            index=0,
            key="eval_adv_daily_team_filter_team",
        )

    harian_filt = rekap_harian.copy()
    if selected_week != "Semua Minggu":
        harian_filt = harian_filt[harian_filt["Minggu_Ke"] == selected_week]
    if selected_team != "Semua Team":
        harian_filt = harian_filt[harian_filt["Nama_Team"] == selected_team]

    harian_filt = harian_filt.drop(columns=["_minggu_sort", "Selisih_Tim"], errors="ignore").reset_index(drop=True)

    if harian_filt.empty:
        st.info("Tidak ada data yang cocok dengan filter yang dipilih.")
        return

    n_capai = int((harian_filt["Realisasi_Tim"] >= harian_filt["Target_Tim"]).sum())
    n_tidak_capai = len(harian_filt) - n_capai
    total_real = int(harian_filt["Realisasi_Tim"].sum())
    total_tgt = int(harian_filt["Target_Tim"].sum())
    pct_total = round((total_real / total_tgt) * 100, 1) if total_tgt else 0.0

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total Hari-Team", len(harian_filt))
    k2.metric("✅ Capai Target", n_capai)
    k3.metric("❌ Tidak Capai", n_tidak_capai)
    k4.metric("Total Capaian", f"{total_real:,} / {total_tgt:,} ({pct_total}%)")

    st.markdown("#### 📊 Rekap Pencapaian Target Harian per Team")
    _render_toggle_table(
        harian_filt,
        "eval_adv_tbl_harian_per_team",
        "Tabel Pencapaian Target Harian per Team",
        width="stretch",
        hide_index=True,
    )

    df_billing_preview = build_daily_team_billing_df(harian_filt)
    try:
        billing_bytes = _build_billing_excel_bytes(harian_filt)
    except (TypeError, ValueError, OverflowError) as exc:
        st.warning(f"Ekspor Excel tagihan belum dapat dibuat: {exc}")
        billing_bytes = None
    safe_team_tag = (
        "semua_team"
        if selected_team == "Semua Team"
        else "".join(ch if ch.isalnum() else "_" for ch in str(selected_team).lower()).strip("_")
    )
    safe_week_tag = (
        "semua_minggu"
        if selected_week == "Semua Minggu"
        else "".join(ch if ch.isalnum() else "_" for ch in str(selected_week).lower()).strip("_")
    )

    col_prev, col_dl = st.columns(2)
    with col_prev:
        clicked_preview = st.button(
            "🧾 Preview Tagihan",
            key="eval_adv_btn_preview_tagihan",
            width="stretch",
        )
    with col_dl:
        if billing_bytes is not None:
            st.download_button(
                label="⬇️ Download Excel Tagihan Harian per Team (.xlsx)",
            data=billing_bytes,
            file_name=f"tagihan_harian_{safe_team_tag}_{safe_week_tag}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width="stretch",
            key="eval_adv_btn_download_tagihan_harian_team",
        )

    if clicked_preview:
        png_bytes = _build_billing_invoice_png_bytes(
            df_billing_preview,
            selected_team=selected_team,
            selected_week=selected_week,
        )
        _open_billing_preview_modal(
            png_bytes=png_bytes,
            df_bill=df_billing_preview,
            selected_team=selected_team,
            selected_week=selected_week,
        )


# ---------------------------------------------------------------------------
# POIN 6 — HEATMAP DENSITAS PENJUALAN
# ---------------------------------------------------------------------------
def render_heatmap(df_sales: pd.DataFrame) -> None:
    st.markdown("### 🗺️ Heatmap Densitas Penjualan")
    st.caption(
        "Visualisasi spasial sebaran penjualan. Titik disampling otomatis jika "
        f"melebihi {MAX_MAP_POINTS} titik agar tetap responsif."
    )

    if df_sales is None or df_sales.empty:
        st.info("Tidak ada data penjualan untuk dipetakan.")
        return

    work = df_sales.dropna(subset=["Latitude", "Longitude"]).copy()
    try:
        work["Latitude"] = pd.to_numeric(work["Latitude"], errors="coerce")
        work["Longitude"] = pd.to_numeric(work["Longitude"], errors="coerce")
    except Exception:
        st.error("Kolom Latitude/Longitude tidak valid.")
        return
    work = work.dropna(subset=["Latitude", "Longitude"])
    work = work[(work["Latitude"] != 0) | (work["Longitude"] != 0)]

    if work.empty:
        st.warning("Semua koordinat kosong / (0,0) — tidak bisa dipetakan.")
        return

    n_total = len(work)
    if n_total > MAX_MAP_POINTS:
        work = work.sample(MAX_MAP_POINTS, random_state=42)
        st.caption(f"⚠️ Menampilkan {MAX_MAP_POINTS:,} dari {n_total:,} titik (sampling).")
    else:
        st.caption(f"Menampilkan seluruh {n_total:,} titik.")

    df_agg = (
        work.groupby(["Latitude", "Longitude"], dropna=False)
        .agg(
            Total_Bungkus=("Jumlah_Bungkus", "sum"),
            Jumlah_Transaksi=("Nama_Konsumen", "count"),
            Warkop_Unik=("Warkop_LKK", "nunique"),
        )
        .reset_index()
    )

    try:
        import pydeck as pdk
    except Exception:
        st.error("PyDeck tidak terpasang. Jalankan: pip install pydeck")
        return

    max_bks = float(df_agg["Total_Bungkus"].max() or 1)
    df_agg["Radius"] = (df_agg["Total_Bungkus"] / max_bks * 200 + 50).round(0)

    layer = pdk.Layer(
        "ScatterplotLayer",
        data=df_agg,
        get_position=["Longitude", "Latitude"],
        get_radius="Radius",
        get_fill_color=[220, 38, 38, 160],
        pickable=True,
        auto_highlight=True,
    )
    view = pdk.ViewState(
        latitude=float(df_agg["Latitude"].mean()),
        longitude=float(df_agg["Longitude"].mean()),
        zoom=11,
        pitch=0,
    )
    st.pydeck_chart(pdk.Deck(
        layers=[layer], initial_view_state=view,
        tooltip={"text": "Total: {Total_Bungkus} bks\nTransaksi: {Jumlah_Transaksi}\nWarkop: {Warkop_Unik}"},
    ))

    st.markdown("#### 📍 Top 10 Titik dengan Penjualan Tertinggi")
    _render_toggle_table(
        df_agg.sort_values("Total_Bungkus", ascending=False).head(10),
        "eval_adv_tbl_heatmap_top",
        "Top 10 Titik", width="stretch", hide_index=True,
    )


# ---------------------------------------------------------------------------
# POIN 7 — PERBANDINGAN PERIODE & TREN
# ---------------------------------------------------------------------------
def build_trend_daily(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Aggregate valid transactions by calendar date and team, safely."""
    columns = ["Tanggal_Date", "Promotor", "Total_Bungkus"]
    if df_sales is None or df_sales.empty or not {"Tanggal_Date", "Promotor", "Jumlah_Bungkus"}.issubset(df_sales.columns):
        return pd.DataFrame(columns=columns)
    work = df_sales[["Tanggal_Date", "Promotor", "Jumlah_Bungkus"]].copy()
    work["Tanggal_Date"] = pd.to_datetime(work["Tanggal_Date"], errors="coerce").dt.normalize()
    work["Promotor"] = work["Promotor"].astype("string").str.strip().fillna("(Tanpa Tim)")
    work.loc[work["Promotor"].eq(""), "Promotor"] = "(Tanpa Tim)"
    work["Jumlah_Bungkus"] = pd.to_numeric(work["Jumlah_Bungkus"], errors="coerce").fillna(0)
    work = work.dropna(subset=["Tanggal_Date"])
    if work.empty:
        return pd.DataFrame(columns=columns)
    return (work.groupby(["Tanggal_Date", "Promotor"], as_index=False, dropna=False)
            .agg(Total_Bungkus=("Jumlah_Bungkus", "sum"))
            .sort_values(["Tanggal_Date", "Promotor"]).reset_index(drop=True))


def build_trend_calendar(df_trend: pd.DataFrame) -> pd.DataFrame:
    """Daily series including zero-sales days; 3-day MA means 3 calendar days."""
    if df_trend is None or df_trend.empty:
        return pd.DataFrame(columns=["Total_Bungkus", "MA_3_Hari"])
    dates = pd.date_range(df_trend["Tanggal_Date"].min(), df_trend["Tanggal_Date"].max(), freq="D")
    totals = df_trend.groupby("Tanggal_Date")["Total_Bungkus"].sum().reindex(dates, fill_value=0)
    result = pd.DataFrame({"Total_Bungkus": totals})
    result["MA_3_Hari"] = totals.rolling(window=3, min_periods=3).mean()
    return result


def build_period_comparison(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Compare two equally long calendar windows, not counts of sales dates.

    For an odd-length calendar span, omit the oldest day so both windows
    contain the same number of days. The Hari column reports calendar days.
    """
    if df_sales is None or df_sales.empty or "Tanggal_Date" not in df_sales.columns:
        return pd.DataFrame()

    work = df_sales.copy()
    work["Tanggal_Date"] = pd.to_datetime(work["Tanggal_Date"], errors="coerce").dt.normalize()
    work = work.dropna(subset=["Tanggal_Date"])
    if work.empty:
        return pd.DataFrame()

    end = work["Tanggal_Date"].max()
    start = work["Tanggal_Date"].min()
    days_per_period = ((end - start).days + 1) // 2
    if days_per_period < 1:
        return pd.DataFrame()
    second_start = end - pd.Timedelta(days=days_per_period - 1)
    first_end = second_start - pd.Timedelta(days=1)
    first_start = first_end - pd.Timedelta(days=days_per_period - 1)
    first = work.loc[work["Tanggal_Date"].between(first_start, first_end)]
    second = work.loc[work["Tanggal_Date"].between(second_start, end)]

    rows = []
    for label, subset in [("Periode Awal", first), ("Periode Akhir", second)]:
        qty = pd.to_numeric(subset["Jumlah_Bungkus"], errors="coerce").fillna(0)
        rows.append({
            "Periode": label,
            "Total_Bungkus": int(qty.sum()),
            "Total_Transaksi": len(subset),
            "SPG_Aktif": subset["Nama_SPG"].nunique() if "Nama_SPG" in subset.columns else 0,
            "Hari": days_per_period,
        })
    df = pd.DataFrame(rows)
    df.loc[2] = {
        "Periode": "Pertumbuhan",
        "Total_Bungkus": df.loc[1, "Total_Bungkus"] - df.loc[0, "Total_Bungkus"],
        "Total_Transaksi": df.loc[1, "Total_Transaksi"] - df.loc[0, "Total_Transaksi"],
        "SPG_Aktif": df.loc[1, "SPG_Aktif"] - df.loc[0, "SPG_Aktif"],
        "Hari": 0,
    }
    return df


def render_trend_comparison(df_sales: pd.DataFrame) -> None:
    st.markdown("### 📈 Perbandingan Periode & Tren")
    st.caption("Tren berdasarkan hari kalender; minggu operasional Minggu–Sabtu (7 hari). Moving Average menggunakan 3 hari kalender termasuk hari tanpa penjualan.")
    df_trend = build_trend_daily(df_sales)
    if df_trend.empty:
        st.info("Tidak ada data penjualan valid untuk tren pada periode ini.")
        return
    st.markdown("#### 📊 Tren Harian per Tim")
    pivot = df_trend.pivot_table(index="Tanggal_Date", columns="Promotor", values="Total_Bungkus", aggfunc="sum", fill_value=0)
    dates = pd.date_range(pivot.index.min(), pivot.index.max(), freq="D")
    pivot = pivot.reindex(dates, fill_value=0)
    st.line_chart(pivot, width="stretch")
    st.markdown("#### 〰️ Moving Average 3 Hari (semua tim)")
    calendar = build_trend_calendar(df_trend)
    if len(calendar) < 3:
        st.info("Moving Average 3 hari membutuhkan minimal 3 hari kalender.")
    else:
        st.line_chart(calendar[["Total_Bungkus", "MA_3_Hari"]], width="stretch")
    st.markdown("#### ⚖️ Perbandingan Periode Awal vs Akhir")
    df_cmp = build_period_comparison(df_sales)
    if df_cmp.empty:
        st.info("Periode terlalu pendek untuk perbandingan.")
    else:
        _render_toggle_table(df_cmp, "eval_adv_tbl_perbandingan", "Tabel Perbandingan Periode", width="stretch", hide_index=True)


# ---------------------------------------------------------------------------
# POIN 8 — CROSS-TAB DEMOGRAFI × BRAND
# ---------------------------------------------------------------------------
def _find_col(df: pd.DataFrame, candidates: list[str]) -> str | None:
    cols_map = {str(c).strip().casefold(): c for c in df.columns}
    for cand in candidates:
        found = cols_map.get(cand.strip().casefold())
        if found is not None:
            return found
    return None


def build_demografi_crosstab(df_sales: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Kembalikan 3 cross-tab: Gender × Brand, Umur × Brand, Kota × Brand."""
    if df_sales is None or df_sales.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    work = df_sales.copy()
    qty_col = _find_col(work, ["Jumlah_Bungkus", "Qty", "Jumlah"])
    if qty_col:
        work["Jumlah_Bungkus"] = pd.to_numeric(work[qty_col], errors="coerce").fillna(0)
    else:
        work["Jumlah_Bungkus"] = 1

    def _clean_col(series, fallback="(Tidak Diisi)"):
        s = series.astype(str).str.strip()
        mask = s.str.casefold().isin({"", "nan", "none", "-", "null", "<na>"})
        return s.mask(mask, fallback)

    col_map = {
        "Gender": _find_col(work, ["Gender", "Jenis_Kelamin", "JK"]),
        "Brand_Rokok": _find_col(work, ["Brand_Rokok", "Brand", "Merek"]),
        "Range_Umur": _find_col(work, ["Range_Umur", "Umur", "Kelompok_Umur", "Usia"]),
        "Kota_Kab": _find_col(work, ["Kota_Kab", "Kota", "Kabupaten", "Kab_Kota"]),
    }

    for target_col, src_col in col_map.items():
        if src_col:
            work[target_col] = _clean_col(work[src_col])
        else:
            work[target_col] = "(Tidak Diisi)"

    def _safe_crosstab(index_col: str, columns_col: str, values_col: str) -> pd.DataFrame:
        try:
            sub = work[[index_col, columns_col, values_col]].copy()
            sub[index_col] = sub[index_col].astype(str)
            sub[columns_col] = sub[columns_col].astype(str)
            sub[values_col] = pd.to_numeric(sub[values_col], errors="coerce").fillna(0)
            if sub.empty:
                return pd.DataFrame()
            return pd.pivot_table(
                sub,
                index=index_col,
                columns=columns_col,
                values=values_col,
                aggfunc="sum",
                fill_value=0,
            )
        except Exception:
            return pd.DataFrame()

    gender_brand = _safe_crosstab("Gender", "Brand_Rokok", "Jumlah_Bungkus")
    umur_brand = _safe_crosstab("Range_Umur", "Brand_Rokok", "Jumlah_Bungkus")
    kota_brand = _safe_crosstab("Kota_Kab", "Brand_Rokok", "Jumlah_Bungkus")

    return gender_brand, umur_brand, kota_brand


def render_demografi_crosstab(df_sales: pd.DataFrame) -> None:
    st.markdown("### 👥 Cross-Tab Demografi × Brand")
    st.caption(
        "Brand mana disukai pria/wanita? Brand mana untuk segmen umur tertentu? "
        "Brand mana kuat di wilayah mana?"
    )

    gender_brand, umur_brand, kota_brand = build_demografi_crosstab(df_sales)
    if gender_brand.empty and umur_brand.empty and kota_brand.empty:
        st.info("Tidak ada data demografi yang bisa di-cross-tab.")
        if df_sales is not None and not df_sales.empty:
            st.caption(
                f"Debug baris: {len(df_sales)} | Kolom: {', '.join(map(str, df_sales.columns))}"
            )
        return

    st.markdown("#### 👫 Gender × Brand (Jumlah Bungkus)")
    if not gender_brand.empty:
        st.dataframe(gender_brand, width="stretch")
        st.bar_chart(gender_brand.T, width="stretch")

    st.markdown("#### 🎂 Range Umur × Brand (Jumlah Bungkus)")
    if not umur_brand.empty:
        st.dataframe(umur_brand, width="stretch")
        st.bar_chart(umur_brand.T, width="stretch")

    st.markdown("#### 🏙️ Kota × Brand (Jumlah Bungkus)")
    if not kota_brand.empty:
        st.dataframe(kota_brand, width="stretch")
        st.bar_chart(kota_brand.T, width="stretch")


# ---------------------------------------------------------------------------
# POIN 9 — BRAND PERFORMANCE
# ---------------------------------------------------------------------------
def build_brand_performance(df_sales: pd.DataFrame) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()

    grouped = (
        df_sales.groupby("Brand_Rokok", dropna=False)
        .agg(
            Total_Bungkus=("Jumlah_Bungkus", "sum"),
            Total_Transaksi=("Nama_Konsumen", "count"),
            SPG_Aktif=("Nama_SPG", "nunique"),
            Warkop_Unik=("Warkop_LKK", "nunique"),
            Hari_Aktif=("Tanggal_Date", "nunique"),
        )
        .reset_index()
    )
    total_bks = int(grouped["Total_Bungkus"].sum()) or 1
    grouped["Market_Share_%"] = (
        grouped["Total_Bungkus"] / total_bks * 100
    ).round(2)
    grouped["Rata2_Bungkus_per_Hari"] = (
        grouped["Total_Bungkus"] / grouped["Hari_Aktif"].replace(0, pd.NA)
    ).round(2)
    grouped = grouped.sort_values("Total_Bungkus", ascending=False)
    grouped["Peringkat"] = range(1, len(grouped) + 1)
    return grouped[[
        "Peringkat", "Brand_Rokok", "Total_Bungkus", "Market_Share_%",
        "Total_Transaksi", "SPG_Aktif", "Warkop_Unik",
        "Hari_Aktif", "Rata2_Bungkus_per_Hari",
    ]]


def build_bumo_analysis(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Analisis Rokok_Asal_BUMO — insight kompetitif."""
    if df_sales is None or df_sales.empty or "Rokok_Asal_BUMO" not in df_sales.columns:
        return pd.DataFrame()
    work = df_sales.copy()
    work["Rokok_Asal_BUMO"] = work["Rokok_Asal_BUMO"].astype(str).str.strip()
    work = work[~work["Rokok_Asal_BUMO"].str.casefold().isin({"", "nan", "-", "none"})]
    if work.empty:
        return pd.DataFrame()
    grouped = (
        work.groupby(["Rokok_Asal_BUMO", "Brand_Rokok"], dropna=False)
        .agg(
            Total_Bungkus=("Jumlah_Bungkus", "sum"),
            Total_Transaksi=("Nama_Konsumen", "count"),
        )
        .reset_index()
        .sort_values("Total_Bungkus", ascending=False)
    )
    return grouped


def render_brand_performance(df_sales: pd.DataFrame) -> None:
    st.markdown("### 🚬 Brand Performance")
    st.caption(
        "Peringkat brand berdasarkan volume & market share internal, plus analisis "
        "`Rokok_Asal_BUMO` untuk insight kompetitif."
    )

    df_brand = build_brand_performance(df_sales)
    if df_brand.empty:
        st.info("Tidak ada data brand.")
        return

    st.markdown("#### 🏆 Peringkat Brand")
    _render_toggle_table(
        df_brand, "eval_adv_tbl_brand_perf",
        "Tabel Brand Performance",
        width="stretch", hide_index=True,
    )

    st.markdown("#### 📊 Market Share Internal (%)")
    chart_data = df_brand.set_index("Brand_Rokok")["Market_Share_%"]
    st.bar_chart(chart_data, width="stretch")

    st.markdown("#### 💀 Brand Tidak Pernah Terjual / Sangat Rendah")
    df_dead = df_brand[df_brand["Total_Bungkus"] <= 5]
    if df_dead.empty:
        st.success("✅ Semua brand terjual dalam jumlah wajar.")
    else:
        _render_toggle_table(
            df_dead, "eval_adv_tbl_dead_brand",
            "Tabel Brand Dead Stock",
            width="stretch", hide_index=True,
        )

    st.markdown("#### 🔄 Analisis Rokok Asal BUMO")
    df_bumo = build_bumo_analysis(df_sales)
    if df_bumo.empty:
        st.info("Kolom `Rokok_Asal_BUMO` kosong / tidak tersedia.")
    else:
        _render_toggle_table(
            df_bumo, "eval_adv_tbl_bumo",
            "Tabel Analisis BUMO",
            width="stretch", hide_index=True,
        )


# ---------------------------------------------------------------------------
# POIN 10 — EXPORT EXCEL MULTI-SHEET
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner="Menyiapkan file Excel...")
def _build_excel_bytes(
    df_sales_signature: str,
    start_date_str: str,
    end_date_str: str,
    week_mode: str = "calendar",
) -> bytes:
    """Build Excel multi-sheet dari data termasuk Target_Harian_Team & Tagihan_Harian_Team."""
    from reportspg import load_database

    df_raw = load_database()
    start = pd.to_datetime(start_date_str).date()
    end = pd.to_datetime(end_date_str).date()
    df_sales = _prepare_period(df_raw, start, end)

    if df_sales.empty:
        return b""

    sheets: dict[str, pd.DataFrame] = {}
    sheets["Raw_Penjualan"] = df_sales.drop(
        columns=["Waktu_Dt", "Tanggal_Date"], errors="ignore",
    )

    rekap_harian_team, _ = build_daily_team_target_report(
        df_sales, start_date=start, end_date=end, week_mode=week_mode
    )
    if not rekap_harian_team.empty:
        rekap_clean = rekap_harian_team.drop(
            columns=["_minggu_sort", "Selisih_Tim"], errors="ignore"
        )
        sheets["Target_Harian_Team"] = rekap_clean
        sheets["Tagihan_Harian_Team"] = build_daily_team_billing_df(rekap_clean)

    df_prod = build_productivity_report(df_sales)
    if not df_prod.empty:
        sheets["Productivity"] = df_prod

    df_target = build_target_per_spg(df_sales, start, end)
    if not df_target.empty:
        sheets["Target_per_SPG"] = df_target

    df_trend = build_trend_daily(df_sales)
    if not df_trend.empty:
        sheets["Trend_Harian"] = df_trend

    df_brand = build_brand_performance(df_sales)
    if not df_brand.empty:
        sheets["Brand_Performance"] = df_brand

    df_bumo = build_bumo_analysis(df_sales)
    if not df_bumo.empty:
        sheets["Analisis_BUMO"] = df_bumo

    gb, ub, kb = build_demografi_crosstab(df_sales)
    if not gb.empty:
        sheets["Gender_x_Brand"] = gb.reset_index()
    if not ub.empty:
        sheets["Umur_x_Brand"] = ub.reset_index()
    if not kb.empty:
        sheets["Kota_x_Brand"] = kb.reset_index()

    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="xlsxwriter") as writer:
        for name, df in sheets.items():
            df.to_excel(writer, sheet_name=name[:31], index=False)
    return buffer.getvalue()


def render_export_excel(df_sales: pd.DataFrame, start_date, end_date) -> None:
    st.markdown("### 📥 Export Excel Multi-Sheet")
    st.caption(
        "Unduh seluruh laporan evaluasi dalam satu file Excel dengan beberapa sheet: "
        "Raw, Target_Harian_Team, Tagihan_Harian_Team, Productivity, Target, Trend, Brand, BUMO, dan Cross-tab demografi."
    )

    if df_sales is None or df_sales.empty:
        st.info("Tidak ada data untuk diexport pada rentang tanggal ini.")
        return

    mode_label = st.session_state.get(
        "eval_adv_daily_team_week_mode",
        "Minggu Kalender (Senin–Minggu)",
    )
    week_mode = "block7" if "7 Hari" in str(mode_label) else "calendar"

    try:
        from reportspg import DB_FILE
        mtime = os.stat(DB_FILE).st_mtime_ns if os.path.exists(DB_FILE) else 0
    except Exception:
        mtime = 0
    signature = f"{mtime}_{len(df_sales)}_{start_date}_{end_date}_{week_mode}"

    if st.button("🛠️ Siapkan File Excel", key="btn_prepare_excel_adv"):
        with st.spinner("Membangun file Excel..."):
            excel_bytes = _build_excel_bytes(signature, str(start_date), str(end_date), week_mode)
        if not excel_bytes:
            st.error("Gagal membangun Excel — data kosong.")
            return
        st.session_state["excel_adv_bytes"] = excel_bytes
        st.success(f"✅ File siap ({len(excel_bytes) / 1024:.1f} KB). Klik tombol download.")

    if st.session_state.get("excel_adv_bytes"):
        st.download_button(
            "⬇️ Download Excel Evaluasi Lengkap",
            data=st.session_state["excel_adv_bytes"],
            file_name=f"evaluasi_{start_date}_{end_date}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width="stretch",
            key="btn_download_excel_adv",
        )


# ---------------------------------------------------------------------------
# ENTRY POINT
# ---------------------------------------------------------------------------
EVALUATION_ADVANCED_TAB_CATEGORIES = {
    "Productivity": "personal",
    "Target per SPG": "personal",
    "Target Harian per Team": "team",
    "Kesesuaian Lokasi SPG": "team",
    "Kesesuaian Lokasi Supervisi": "team",
    "Heatmap": "market",
    "Tren": "team",
    "Demografi × Brand": "market",
    "Brand Performance": "market",
    "Export Excel": "market",
}


def render_evaluation_advanced(
    category=None,
    start_date=None,
    end_date=None,
    tab_containers=None,
):
    if category is not None and category not in {"personal", "team", "market"}:
        raise ValueError(f"Kategori evaluasi tidak dikenal: {category}")

    selected_tabs = [
        (tab_name, tab_category)
        for tab_name, tab_category in EVALUATION_ADVANCED_TAB_CATEGORIES.items()
        if category is None or tab_category == category
    ]
    if category is not None and not selected_tabs:
        return

    if category is None:
        st.markdown("## 📊 Evaluasi Lanjutan")
        st.caption(
            "Report lanjutan: Productivity, Target per SPG, Target Harian per Team, "
            "Kesesuaian Lokasi SPG/Supervisi, Heatmap, Tren, Cross-tab Demografi, "
            "Brand Performance, dan Export Excel."
        )
    elif tab_containers is None:
        st.markdown("### Evaluasi lanjutan")

    if start_date is None and end_date is None:
        today = (datetime.utcnow() + WIB_OFFSET).date()
        st.session_state.setdefault("eval_adv_start", today - timedelta(days=29))
        st.session_state.setdefault("eval_adv_end", today)
        c1, c2 = st.columns(2)
        with c1:
            start_date = st.date_input("Dari", key="eval_adv_start")
        with c2:
            end_date = st.date_input("Sampai", key="eval_adv_end")
    elif start_date is None or end_date is None:
        raise ValueError("Tanggal mulai dan akhir evaluasi harus diisi bersama.")

    if start_date > end_date:
        st.warning("Tanggal mulai harus ≤ tanggal akhir.")
        return

    try:
        from reportspg import load_database
        df_raw = load_database()
    except Exception as exc:
        st.error(f"Gagal memuat database: {exc}")
        return

    no_sales_database = df_raw is None or df_raw.empty
    if no_sales_database:
        df_raw = pd.DataFrame()
    df_sales = _prepare_period(df_raw, start_date, end_date)

    tab_labels = {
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
    tabs = (
        [tab_containers[name] for name, _ in selected_tabs]
        if tab_containers is not None
        else st.tabs([tab_labels[name] for name, _ in selected_tabs])
    )
    for (tab_name, _), tab in zip(selected_tabs, tabs):
        with tab:
            if tab_name == "Kesesuaian Lokasi SPG":
                _render_spg_geotag_compliance(df_sales)
            elif tab_name == "Kesesuaian Lokasi Supervisi":
                _render_supervisi_geotag_compliance(start_date, end_date)
            elif no_sales_database:
                st.info("Belum ada data penjualan di database untuk laporan ini.")
            elif tab_name == "Productivity":
                render_productivity_report(df_sales)
            elif tab_name == "Target per SPG":
                render_target_per_spg(df_sales, start_date, end_date)
            elif tab_name == "Target Harian per Team":
                render_daily_team_target_report(df_sales, start_date, end_date)
            elif tab_name == "Heatmap":
                render_heatmap(df_sales)
            elif tab_name == "Tren":
                render_trend_comparison(df_sales)
            elif tab_name == "Demografi × Brand":
                render_demografi_crosstab(df_sales)
            elif tab_name == "Brand Performance":
                render_brand_performance(df_sales)
            else:
                render_export_excel(df_sales, start_date, end_date)

    if category is None:
        st.markdown("---")
        if st.button("⬅️ Kembali ke Dashboard", key="btn_back_eval_adv"):
            st.session_state["admin_view"] = "Dashboard"
            st.rerun()


if __name__ == "__main__":
    render_evaluation_advanced()
