# Source: pages/admin/evaluation.py
"""
Menu Evaluasi — Compliance Report & Data Integrity Report.

Berisi dua tab utama:
- Tab 1: Compliance Report  → kepatuhan SPG terhadap jadwal, jam kerja, kunjungan warkop.
- Tab 2: Data Integrity Report → anomali data (GPS, duplikat, jam tidak wajar, referensi master).
"""

import re
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

from schedule_entry import get_scheduled_slots_for_date
from team_brand_sync import match_brands_by_team_name  # noqa: F401 (dipakai opsional)


# ---------------------------------------------------------------------------
# Helper umum
# ---------------------------------------------------------------------------
WIB_OFFSET = timedelta(hours=7)


def _today_wib() -> datetime:
    return datetime.utcnow() + WIB_OFFSET


def _parse_waktu(series: pd.Series) -> pd.Series:
    """Parse kolom Waktu ke datetime, toleran terhadap format campuran."""
    return pd.to_datetime(series, errors="coerce")


def _normalize_name(value) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def _normalize_brand(value) -> str:
    return "".join(str(value or "").casefold().split())


def _safe_int(value, default=0) -> int:
    try:
        if pd.isna(value):
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _render_toggle_table(data, state_key: str, title: str, **kwargs) -> None:
    """Toggle view tabel (konsisten dengan pola reportspg.py)."""
    is_visible = bool(st.session_state.get(state_key, False))
    col_lbl, col_btn = st.columns([0.72, 0.28])
    with col_lbl:
        st.caption(f"📋 {title}")
    with col_btn:
        label = "🙈 Unview Tabel" if is_visible else "👁️ View Tabel"
        if st.button(label, key=f"btn_toggle_{state_key}", use_container_width=True):
            st.session_state[state_key] = not is_visible
            st.rerun()
    if st.session_state.get(state_key, False):
        st.dataframe(data, **kwargs)


# ---------------------------------------------------------------------------
# COMPLIANCE REPORT
# ---------------------------------------------------------------------------
def _build_schedule_lookup(target_date) -> pd.DataFrame:
    """Ambil slot jadwal untuk tanggal tertentu → DataFrame (team, kota, kecamatan)."""
    slots = get_scheduled_slots_for_date(target_date) or []
    if not slots:
        return pd.DataFrame(columns=["Team", "Kota", "Kecamatan"])
    df = pd.DataFrame(slots)
    df = df.rename(columns={"team": "Team", "kota": "Kota", "kecamatan": "Kecamatan"})
    return df[["Team", "Kota", "Kecamatan"]].drop_duplicates()


def _compliance_kehadiran(df_sales: pd.DataFrame, df_schedule: pd.DataFrame) -> pd.DataFrame:
    """
    Bandingkan SPG yang dijadwalkan vs SPG yang benar-benar input laporan.

    Asumsi: kolom 'Promotor' di rekap = nama team (sama dengan slot jadwal 'Team').
    Output: satu baris per (Team, Kota, Kecamatan) per tanggal.
    """
    if df_schedule.empty:
        return pd.DataFrame(
            columns=["Tanggal", "Team", "Kota", "Kecamatan",
                     "Jadwal_Ada", "Jumlah_SPG_Aktif", "Status_Kehadiran"]
        )

    rows = []
    for _, sched in df_schedule.iterrows():
        team_norm = _normalize_name(sched["Team"])
        kota_norm = _normalize_name(sched["Kota"])
        kec_norm = _normalize_name(sched["Kecamatan"])

        if df_sales.empty:
            aktif = 0
        else:
            mask = (
                df_sales["Promotor"].apply(_normalize_name).eq(team_norm)
                & df_sales["Kota_Kab"].apply(_normalize_name).eq(kota_norm)
                & df_sales["Kecamatan"].apply(_normalize_name).eq(kec_norm)
            )
            aktif = int(df_sales.loc[mask, "Nama_SPG"].nunique())

        rows.append({
            "Tanggal": df_sales["Tanggal_Date"].iloc[0] if not df_sales.empty else "-",
            "Team": sched["Team"],
            "Kota": sched["Kota"],
            "Kecamatan": sched["Kecamatan"],
            "Jadwal_Ada": "✅ Ya",
            "Jumlah_SPG_Aktif": aktif,
            "Status_Kehadiran": "✅ Ada aktivitas" if aktif > 0 else "❌ Tidak ada input",
        })
    return pd.DataFrame(rows)


def _compliance_jam_kerja(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Jam mulai, jam selesai, durasi kerja per (Tanggal, Nama_SPG)."""
    if df_sales.empty:
        return pd.DataFrame(
            columns=["Tanggal", "Nama_SPG", "Promotor",
                     "Jam_Mulai", "Jam_Selesai", "Durasi_Jam",
                     "Jumlah_Entry", "Flag"]
        )

    work = df_sales.dropna(subset=["Waktu_Dt"]).copy()
    if work.empty:
        return pd.DataFrame()

    grouped = (
        work.groupby(["Tanggal_Date", "Nama_SPG", "Promotor"], dropna=False)
        .agg(
            Jam_Mulai=("Waktu_Dt", "min"),
            Jam_Selesai=("Waktu_Dt", "max"),
            Jumlah_Entry=("Waktu_Dt", "size"),
        )
        .reset_index()
    )
    grouped["Durasi_Jam"] = (
        (grouped["Jam_Selesai"] - grouped["Jam_Mulai"]).dt.total_seconds() / 3600
    ).round(2)
    grouped["Jam_Mulai"] = grouped["Jam_Mulai"].dt.strftime("%H:%M")
    grouped["Jam_Selesai"] = grouped["Jam_Selesai"].dt.strftime("%H:%M")

    def _flag(row):
        flags = []
        try:
            start_h = int(str(row["Jam_Mulai"]).split(":")[0])
            end_h = int(str(row["Jam_Selesai"]).split(":")[0])
        except (ValueError, IndexError):
            return ""
        if start_h >= 12:
            flags.append("Mulai siang")
        if end_h < 12 and start_h < 12:
            flags.append("Selesai sebelum siang")
        if row["Durasi_Jam"] < 2:
            flags.append("Durasi < 2 jam")
        if row["Jumlah_Entry"] <= 1:
            flags.append("Hanya 1 entry")
        return "; ".join(flags)

    grouped["Flag"] = grouped.apply(_flag, axis=1)
    grouped = grouped.rename(columns={"Tanggal_Date": "Tanggal"})
    return grouped[
        ["Tanggal", "Nama_SPG", "Promotor", "Jam_Mulai", "Jam_Selesai",
         "Durasi_Jam", "Jumlah_Entry", "Flag"]
    ].sort_values(["Tanggal", "Nama_SPG"])


def _compliance_durasi_kunjungan(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Selisih waktu antar-entry di warkop yang sama per SPG per hari."""
    if df_sales.empty:
        return pd.DataFrame(
            columns=["Tanggal", "Nama_SPG", "Warkop_LKK",
                     "Waktu_Pertama", "Waktu_Terakhir", "Jumlah_Entry",
                     "Durasi_Menit", "Flag"]
        )

    work = df_sales.dropna(subset=["Waktu_Dt"]).copy()
    if work.empty:
        return pd.DataFrame()

    grouped = (
        work.groupby(["Tanggal_Date", "Nama_SPG", "Warkop_LKK"], dropna=False)
        .agg(
            Waktu_Pertama=("Waktu_Dt", "min"),
            Waktu_Terakhir=("Waktu_Dt", "max"),
            Jumlah_Entry=("Waktu_Dt", "size"),
        )
        .reset_index()
    )
    grouped["Durasi_Menit"] = (
        (grouped["Waktu_Terakhir"] - grouped["Waktu_Pertama"]).dt.total_seconds() / 60
    ).round(1)

    def _flag(row):
        flags = []
        if row["Jumlah_Entry"] > 1 and row["Durasi_Menit"] < 2:
            flags.append("Entry bertumpuk < 2 menit")
        if row["Jumlah_Entry"] > 1 and row["Durasi_Menit"] > 240:
            flags.append("Durasi > 4 jam di 1 warkop")
        return "; ".join(flags)

    grouped["Flag"] = grouped.apply(_flag, axis=1)
    grouped["Waktu_Pertama"] = grouped["Waktu_Pertama"].dt.strftime("%H:%M")
    grouped["Waktu_Terakhir"] = grouped["Waktu_Terakhir"].dt.strftime("%H:%M")
    grouped = grouped.rename(columns={"Tanggal_Date": "Tanggal"})
    return grouped[
        ["Tanggal", "Nama_SPG", "Warkop_LKK", "Waktu_Pertama",
         "Waktu_Terakhir", "Jumlah_Entry", "Durasi_Menit", "Flag"]
    ].sort_values(["Tanggal", "Nama_SPG"])


def _compliance_rasio_wajib_opsional(df_sales: pd.DataFrame, status_map: dict) -> pd.DataFrame:
    """Rasio kunjungan warkop Wajib Kunjung vs Opsional per SPG per hari."""
    if df_sales.empty:
        return pd.DataFrame(
            columns=["Tanggal", "Nama_SPG", "Promotor",
                     "Kunjungan_Wajib", "Kunjungan_Opsional", "Total_Kunjungan"]
        )

    def _status_for(row):
        key = (
            f"{str(row.get('Kota_Kab','')).strip().casefold()}|"
            f"{str(row.get('Kecamatan','')).strip().casefold()}|"
            f"{str(row.get('Warkop_LKK','')).strip().casefold()}"
        )
        return status_map.get(key, "Opsional")

    work = df_sales.copy()
    work["Status_Warkop"] = work.apply(_status_for, axis=1)
    grouped = (
        work.groupby(["Tanggal_Date", "Nama_SPG", "Promotor"], dropna=False)
        .agg(
            Kunjungan_Wajib=("Status_Warkop", lambda s: int((s == "Wajib Kunjung").sum())),
            Kunjungan_Opsional=("Status_Warkop", lambda s: int((s == "Opsional").sum())),
        )
        .reset_index()
    )
    grouped["Total_Kunjungan"] = grouped["Kunjungan_Wajib"] + grouped["Kunjungan_Opsional"]
    grouped = grouped.rename(columns={"Tanggal_Date": "Tanggal"})
    return grouped.sort_values(["Tanggal", "Nama_SPG"])


def _compliance_batas_kunjungan_lkk(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Deteksi warkop yang dikunjungi > MAX_KUNJUNGAN_LKK_PER_MINGGU kali per minggu."""
    if df_sales.empty:
        return pd.DataFrame(
            columns=["Nama_SPG", "Warkop_LKK", "Periode_Minggu",
                     "Jumlah_Kunjungan", "Batas", "Status"]
        )

    work = df_sales.dropna(subset=["Periode_Minggu"]).copy()
    if work.empty:
        return pd.DataFrame()

    grouped = (
        work.groupby(["Periode_Minggu", "Nama_SPG", "Warkop_LKK"], dropna=False)
        .size()
        .reset_index(name="Jumlah_Kunjungan")
    )
    batas = 2  # MAX_KUNJUNGAN_LKK_PER_MINGGU
    grouped["Batas"] = batas
    grouped["Status"] = grouped["Jumlah_Kunjungan"].apply(
        lambda x: "⚠️ Melebihi batas" if x > batas else "✅ Normal"
    )
    return grouped.sort_values("Jumlah_Kunjungan", ascending=False)


def render_compliance_report(df_sales: pd.DataFrame, start_date, end_date) -> None:
    st.markdown("### 📋 Compliance Report — Kepatuhan Kerja SPG")
    st.caption(
        "Membandingkan jadwal vs aktivitas aktual untuk mendeteksi SPG yang tidak "
        "bekerja sesuai jadwal, jam kerja tidak wajar, atau melanggar aturan kunjungan."
    )

    if df_sales.empty:
        st.info("Tidak ada data penjualan pada rentang tanggal yang dipilih.")
        return

    # ---- 1. Kehadiran vs Jadwal ----
    st.markdown("#### 1️⃣ Kehadiran SPG vs Jadwal Harian")
    st.caption("Bandingkan tim yang dijadwalkan vs tim yang benar-benar input laporan.")
    date_range = pd.date_range(start_date, end_date, freq="D")
    frames = []
    for d in date_range:
        sched = _build_schedule_lookup(d.date())
        if sched.empty:
            continue
        day_sales = df_sales[df_sales["Tanggal_Date"] == d.date()]
        frames.append(_compliance_kehadiran(day_sales, sched))
    if frames:
        df_hadir = pd.concat(frames, ignore_index=True)
        if not df_hadir.empty:
            n_tidak = int((df_hadir["Status_Kehadiran"].str.startswith("❌")).sum())
            c1, c2, c3 = st.columns(3)
            c1.metric("Slot Jadwal", len(df_hadir))
            c2.metric("Ada Aktivitas", len(df_hadir) - n_tidak)
            c3.metric("❌ Tidak Ada Input", n_tidak)
            _render_toggle_table(
                df_hadir, "eval_tbl_kehadiran",
                "Tabel Kehadiran vs Jadwal", use_container_width=True, hide_index=True,
            )
    else:
        st.info("Tidak ada data jadwal pada rentang tanggal ini.")

    # ---- 2. Jam Kerja ----
    st.markdown("#### 2️⃣ Jam Mulai, Jam Selesai & Durasi Kerja per SPG")
    st.caption("Deteksi SPG yang mulai siang, selesai terlalu awal, atau durasi kerja < 2 jam.")
    df_jam = _compliance_jam_kerja(df_sales)
    if df_jam.empty:
        st.info("Tidak ada data jam kerja yang dapat dihitung.")
    else:
        n_flag = int((df_jam["Flag"] != "").sum())
        c1, c2 = st.columns(2)
        c1.metric("Total Baris SPG-Hari", len(df_jam))
        c2.metric("⚠️ Ada Flag", n_flag)
        _render_toggle_table(
            df_jam.style.apply(
                lambda row: ["background-color: #FEF3C7" if row["Flag"] else "" for _ in row],
                axis=1,
            ),
            "eval_tbl_jam_kerja",
            "Tabel Jam Kerja SPG", use_container_width=True, hide_index=True,
        )

    # ---- 3. Durasi Kunjungan per Warkop ----
    st.markdown("#### 3️⃣ Durasi Kunjungan per Warkop")
    st.caption("Deteksi entry bertumpuk (< 2 menit) atau terlalu lama (> 4 jam) di warkop yang sama.")
    df_durasi = _compliance_durasi_kunjungan(df_sales)
    if df_durasi.empty:
        st.info("Tidak ada data durasi kunjungan yang dapat dihitung.")
    else:
        n_flag = int((df_durasi["Flag"] != "").sum())
        st.metric("⚠️ Kunjungan dengan Flag", n_flag)
        _render_toggle_table(
            df_durasi.style.apply(
                lambda row: ["background-color: #FEF3C7" if row["Flag"] else "" for _ in row],
                axis=1,
            ),
            "eval_tbl_durasi",
            "Tabel Durasi Kunjungan", use_container_width=True, hide_index=True,
        )

    # ---- 4. Rasio Wajib vs Opsional ----
    st.markdown("#### 4️⃣ Rasio Kunjungan Warkop Wajib vs Opsional")
    st.caption("SPG seharusnya memprioritaskan warkop Wajib Kunjung.")
    try:
        from reportspg import load_warkop_visit_status_map
        status_map = load_warkop_visit_status_map() or {}
    except Exception:
        status_map = {}
    df_rasio = _compliance_rasio_wajib_opsional(df_sales, status_map)
    if df_rasio.empty:
        st.info("Tidak ada data rasio kunjungan.")
    else:
        _render_toggle_table(
            df_rasio, "eval_tbl_rasio",
            "Tabel Rasio Wajib vs Opsional", use_container_width=True, hide_index=True,
        )

    # ---- 5. Batas Kunjungan LKK per Minggu ----
    st.markdown("#### 5️⃣ Pelanggaran Batas Kunjungan LKK per Minggu")
    st.caption("Batas maksimal 2 kunjungan per warkop per minggu per SPG.")
    df_lkk = _compliance_batas_kunjungan_lkk(df_sales)
    if df_lkk.empty:
        st.info("Tidak ada data kunjungan LKK.")
    else:
        n_lebih = int((df_lkk["Status"].str.startswith("⚠️")).sum())
        st.metric("⚠️ Warkop Melebihi Batas", n_lebih)
        _render_toggle_table(
            df_lkk.style.apply(
                lambda row: ["background-color: #FEE2E2" if row["Status"].startswith("⚠️") else "" for _ in row],
                axis=1,
            ),
            "eval_tbl_lkk",
            "Tabel Batas Kunjungan LKK", use_container_width=True, hide_index=True,
        )


# ---------------------------------------------------------------------------
# DATA INTEGRITY REPORT
# ---------------------------------------------------------------------------
def _integrity_gps_di_luar_geofence(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Deteksi laporan dengan koordinat di luar poligon kota (jika mode allow_outside)."""
    if df_sales.empty:
        return pd.DataFrame(columns=["Tanggal", "Nama_SPG", "Warkop_LKK",
                                     "Latitude", "Longitude", "Status"])
    try:
        from reportspg import is_point_within_city
        from shapely.geometry import Point
    except Exception:
        return pd.DataFrame()

    work = df_sales.dropna(subset=["Latitude", "Longitude"]).copy()
    if work.empty:
        return pd.DataFrame()

    def _check(row):
        try:
            lat = float(row["Latitude"])
            lon = float(row["Longitude"])
        except (TypeError, ValueError):
            return "❓ Koordinat invalid"
        if lat == 0 and lon == 0:
            return "❌ Koordinat (0,0)"
        inside = is_point_within_city(row.get("Kota_Kab", ""), Point(lon, lat))
        if inside is None:
            return "❓ Tidak dapat diverifikasi"
        return "✅ Di dalam" if inside else "❌ Di luar poligon"

    work["Status_Geofence"] = work.apply(_check, axis=1)
    out = work[work["Status_Geofence"].str.startswith(("❌", "❓"))].copy()
    out["Tanggal"] = out["Tanggal_Date"]
    return out[["Tanggal", "Nama_SPG", "Warkop_LKK",
                "Latitude", "Longitude", "Status_Geofence"]].rename(
        columns={"Status_Geofence": "Status"}
    )


def _integrity_gps_kosong(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Deteksi laporan dengan GPS kosong / tidak valid / (0,0)."""
    if df_sales.empty:
        return pd.DataFrame(columns=["Tanggal", "Nama_SPG", "Warkop_LKK",
                                     "Latitude", "Longitude", "Status"])
    work = df_sales.copy()

    def _check(row):
        lat_raw = row.get("Latitude")
        lon_raw = row.get("Longitude")
        try:
            lat = float(lat_raw)
            lon = float(lon_raw)
        except (TypeError, ValueError):
            return "❌ Kosong / invalid"
        if pd.isna(lat) or pd.isna(lon):
            return "❌ Kosong / invalid"
        if lat == 0 and lon == 0:
            return "❌ (0,0) default"
        return ""

    work["Status_GPS"] = work.apply(_check, axis=1)
    out = work[work["Status_GPS"] != ""].copy()
    out["Tanggal"] = out["Tanggal_Date"]
    return out[["Tanggal", "Nama_SPG", "Warkop_LKK",
                "Latitude", "Longitude", "Status_GPS"]].rename(
        columns={"Status_GPS": "Status"}
    )


def _integrity_entry_luar_jam(df_sales: pd.DataFrame,
                              jam_mulai: int = 6,
                              jam_selesai: int = 21) -> pd.DataFrame:
    """Deteksi entry di luar jam kerja wajar."""
    if df_sales.empty:
        return pd.DataFrame(columns=["Tanggal", "Nama_SPG", "Waktu", "Jam", "Warkop_LKK"])
    work = df_sales.dropna(subset=["Waktu_Dt"]).copy()
    if work.empty:
        return pd.DataFrame()
    work["Jam"] = work["Waktu_Dt"].dt.hour
    out = work[(work["Jam"] < jam_mulai) | (work["Jam"] >= jam_selesai)].copy()
    out["Tanggal"] = out["Tanggal_Date"]
    out["Waktu"] = out["Waktu_Dt"].dt.strftime("%Y-%m-%d %H:%M")
    return out[["Tanggal", "Nama_SPG", "Waktu", "Jam", "Warkop_LKK"]]


def _integrity_duplikat_konsumen(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Deteksi No_HP sama diinput > 1x di hari yang sama oleh SPG yang sama."""
    if df_sales.empty:
        return pd.DataFrame(columns=["Tanggal", "Nama_SPG", "No_HP",
                                     "Jumlah_Entry", "Warkop_Unik"])
    work = df_sales.copy()
    work["No_HP_Clean"] = work["No_HP"].astype(str).str.replace(r"\D", "", regex=True)
    work = work[work["No_HP_Clean"].str.len() >= 8]
    if work.empty:
        return pd.DataFrame()
    grouped = (
        work.groupby(["Tanggal_Date", "Nama_SPG", "No_HP_Clean"], dropna=False)
        .agg(
            Jumlah_Entry=("No_HP_Clean", "size"),
            Warkop_Unik=("Warkop_LKK", "nunique"),
        )
        .reset_index()
    )
    out = grouped[grouped["Jumlah_Entry"] > 1].copy()
    out = out.rename(columns={"Tanggal_Date": "Tanggal", "No_HP_Clean": "No_HP"})
    return out.sort_values("Jumlah_Entry", ascending=False)


def _integrity_nohp_invalid(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Deteksi No_HP tidak wajar (panjang aneh, semua digit sama, dll)."""
    if df_sales.empty:
        return pd.DataFrame(columns=["Tanggal", "Nama_SPG", "No_HP", "Alasan"])
    work = df_sales.copy()
    work["No_HP_Clean"] = work["No_HP"].astype(str).str.replace(r"\D", "", regex=True)

    def _check(nohp: str) -> str:
        if not nohp or nohp == "nan":
            return "Kosong"
        if len(nohp) < 9 or len(nohp) > 15:
            return f"Panjang tidak wajar ({len(nohp)})"
        if len(set(nohp)) == 1:
            return "Semua digit sama"
        if nohp in {"1234567890", "08123456789", "0000000000"}:
            return "Nomor dummy"
        return ""

    work["Alasan"] = work["No_HP_Clean"].apply(_check)
    out = work[work["Alasan"] != ""].copy()
    out["Tanggal"] = out["Tanggal_Date"]
    return out[["Tanggal", "Nama_SPG", "No_HP", "Alasan"]]


def _integrity_entry_bertumpuk(df_sales: pd.DataFrame,
                               max_selisih_menit: int = 5) -> pd.DataFrame:
    """Deteksi dua entry di warkop berbeda dalam selisih < max_selisih_menit."""
    if df_sales.empty:
        return pd.DataFrame(columns=["Tanggal", "Nama_SPG",
                                     "Waktu_1", "Warkop_1",
                                     "Waktu_2", "Warkop_2",
                                     "Selisih_Menit"])
    work = df_sales.dropna(subset=["Waktu_Dt"]).sort_values(
        ["Nama_SPG", "Waktu_Dt"]
    ).copy()
    if work.empty:
        return pd.DataFrame()

    rows = []
    for spg, grp in work.groupby("Nama_SPG"):
        grp = grp.sort_values("Waktu_Dt")
        prev = None
        for _, row in grp.iterrows():
            if prev is not None:
                delta_min = (row["Waktu_Dt"] - prev["Waktu_Dt"]).total_seconds() / 60
                if delta_min < max_selisih_menit and row["Warkop_LKK"] != prev["Warkop_LKK"]:
                    rows.append({
                        "Tanggal": row["Tanggal_Date"],
                        "Nama_SPG": spg,
                        "Waktu_1": prev["Waktu_Dt"].strftime("%H:%M:%S"),
                        "Warkop_1": prev["Warkop_LKK"],
                        "Waktu_2": row["Waktu_Dt"].strftime("%H:%M:%S"),
                        "Warkop_2": row["Warkop_LKK"],
                        "Selisih_Menit": round(delta_min, 1),
                    })
            prev = row
    return pd.DataFrame(rows)


def _integrity_brand_tidak_terdaftar(df_sales: pd.DataFrame,
                                     master_brands: list) -> pd.DataFrame:
    """Deteksi Brand_Rokok tidak ada di master."""
    if df_sales.empty:
        return pd.DataFrame(columns=["Tanggal", "Nama_SPG", "Brand_Rokok", "Jumlah_Entry"])
    master_set = {_normalize_brand(b) for b in master_brands if str(b).strip()}
    work = df_sales.copy()
    work["_brand_key"] = work["Brand_Rokok"].apply(_normalize_brand)
    work = work[work["_brand_key"] != ""]
    out = work[~work["_brand_key"].isin(master_set)].copy()
    if out.empty:
        return pd.DataFrame()
    grouped = (
        out.groupby(["Tanggal_Date", "Nama_SPG", "Brand_Rokok"], dropna=False)
        .size().reset_index(name="Jumlah_Entry")
    )
    return grouped.rename(columns={"Tanggal_Date": "Tanggal"})


def _integrity_warkop_tidak_terdaftar(df_sales: pd.DataFrame,
                                      df_master_lokasi: pd.DataFrame) -> pd.DataFrame:
    """Deteksi Warkop_LKK tidak ada di Master WarkopLKK.xlsx."""
    if df_sales.empty or df_master_lokasi is None or df_master_lokasi.empty:
        return pd.DataFrame(columns=["Tanggal", "Nama_SPG", "Kota_Kab",
                                     "Kecamatan", "Warkop_LKK", "Jumlah_Entry"])
    c_kota = next((c for c in df_master_lokasi.columns if "kota" in str(c).lower()), None)
    c_kec = next((c for c in df_master_lokasi.columns if "kec" in str(c).lower()), None)
    c_wrk = next((c for c in df_master_lokasi.columns
                  if "warkop" in str(c).lower() or "lkk" in str(c).lower()), None)
    if not c_wrk:
        return pd.DataFrame()

    master_set = set()
    for _, r in df_master_lokasi.iterrows():
        key = (
            _normalize_name(r.get(c_kota, "")) if c_kota else "",
            _normalize_name(r.get(c_kec, "")) if c_kec else "",
            _normalize_name(r.get(c_wrk, "")),
        )
        master_set.add(key)

    work = df_sales.copy()

    def _key(row):
        return (
            _normalize_name(row.get("Kota_Kab", "")),
            _normalize_name(row.get("Kecamatan", "")),
            _normalize_name(row.get("Warkop_LKK", "")),
        )

    work["_key"] = work.apply(_key, axis=1)
    out = work[~work["_key"].isin(master_set)].copy()
    if out.empty:
        return pd.DataFrame()
    grouped = (
        out.groupby(["Tanggal_Date", "Nama_SPG", "Kota_Kab", "Kecamatan", "Warkop_LKK"],
                    dropna=False)
        .size().reset_index(name="Jumlah_Entry")
    )
    return grouped.rename(columns={"Tanggal_Date": "Tanggal"})


def render_data_integrity_report(df_sales: pd.DataFrame, start_date, end_date) -> None:
    st.markdown("### 🔍 Data Integrity Report — Deteksi Anomali Data")
    st.caption(
        "Menandai laporan yang berpotensi tidak valid: GPS di luar poligon, nomor HP "
        "duplikat/dummy, entry di luar jam kerja, entry bertumpuk, atau referensi master "
        "yang tidak dikenal."
    )

    if df_sales.empty:
        st.info("Tidak ada data penjualan pada rentang tanggal yang dipilih.")
        return

    # Ambil master data sekali
    try:
        from reportspg import load_master_brands, load_master_lokasi_excel
        master_brands = load_master_brands() or []
        master_lokasi = load_master_lokasi_excel()
    except Exception:
        master_brands = []
        master_lokasi = pd.DataFrame()

    # ---- 1. GPS di luar geofence ----
    st.markdown("#### 1️⃣ GPS di Luar Poligon / Tidak Valid")
    df_gps_out = _integrity_gps_di_luar_geofence(df_sales)
    if df_gps_out.empty:
        st.success("✅ Tidak ada laporan dengan GPS di luar poligon.")
    else:
        st.warning(f"⚠️ {len(df_gps_out)} laporan dengan GPS di luar / tidak dapat diverifikasi.")
        _render_toggle_table(
            df_gps_out, "eval_tbl_gps_out",
            "Tabel GPS di Luar Poligon", use_container_width=True, hide_index=True,
        )

    # ---- 2. GPS kosong ----
    st.markdown("#### 2️⃣ GPS Kosong / (0,0)")
    df_gps_kosong = _integrity_gps_kosong(df_sales)
    if df_gps_kosong.empty:
        st.success("✅ Semua laporan memiliki GPS valid.")
    else:
        st.error(f"❌ {len(df_gps_kosong)} laporan tanpa GPS valid.")
        _render_toggle_table(
            df_gps_kosong, "eval_tbl_gps_kosong",
            "Tabel GPS Kosong", use_container_width=True, hide_index=True,
        )

    # ---- 3. Entry di luar jam kerja ----
    st.markdown("#### 3️⃣ Entry di Luar Jam Kerja (sebelum 06:00 / sesudah 21:00)")
    df_jam = _integrity_entry_luar_jam(df_sales)
    if df_jam.empty:
        st.success("✅ Semua entry berada di jam wajar.")
    else:
        st.warning(f"⚠️ {len(df_jam)} entry di luar jam kerja wajar.")
        _render_toggle_table(
            df_jam, "eval_tbl_jam_aneh",
            "Tabel Entry Luar Jam Kerja", use_container_width=True, hide_index=True,
        )

    # ---- 4. Duplikat No HP ----
    st.markdown("#### 4️⃣ Duplikat No HP dalam 1 Hari (SPG sama)")
    df_dup = _integrity_duplikat_konsumen(df_sales)
    if df_dup.empty:
        st.success("✅ Tidak ada duplikat No HP yang mencurigakan.")
    else:
        st.warning(f"⚠️ {len(df_dup)} nomor HP diinput > 1x di hari yang sama.")
        _render_toggle_table(
            df_dup, "eval_tbl_dup_hp",
            "Tabel Duplikat No HP", use_container_width=True, hide_index=True,
        )

    # ---- 5. No HP invalid ----
    st.markdown("#### 5️⃣ No HP Tidak Wajar (dummy / panjang aneh)")
    df_hp_inv = _integrity_nohp_invalid(df_sales)
    if df_hp_inv.empty:
        st.success("✅ Semua No HP wajar.")
    else:
        st.warning(f"⚠️ {len(df_hp_inv)} No HP tidak wajar.")
        _render_toggle_table(
            df_hp_inv, "eval_tbl_hp_invalid",
            "Tabel No HP Tidak Wajar", use_container_width=True, hide_index=True,
        )

    # ---- 6. Entry bertumpuk ----
    st.markdown("#### 6️⃣ Entry Bertumpuk (< 5 menit di warkop berbeda)")
    df_tumpuk = _integrity_entry_bertumpuk(df_sales)
    if df_tumpuk.empty:
        st.success("✅ Tidak ada entry bertumpuk.")
    else:
        st.warning(f"⚠️ {len(df_tumpuk)} pasangan entry bertumpuk.")
        _render_toggle_table(
            df_tumpuk, "eval_tbl_tumpuk",
            "Tabel Entry Bertumpuk", use_container_width=True, hide_index=True,
        )

    # ---- 7. Brand tidak terdaftar ----
    st.markdown("#### 7️⃣ Brand Tidak Terdaft
