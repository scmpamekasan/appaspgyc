# Source: pages/admin/evaluation.py
"""
Menu Evaluasi — Compliance Report & Data Integrity Report.

Dua tab:
- Compliance Report  : kepatuhan SPG terhadap jadwal, jam kerja, kunjungan warkop.
- Data Integrity Report : anomali data (GPS, duplikat HP, jam tidak wajar,
  entry bertumpuk, referensi master tidak dikenal).
"""

from datetime import datetime, timedelta
from io import BytesIO

import pandas as pd
import streamlit as st


# ---------------------------------------------------------------------------
# Konstanta
# ---------------------------------------------------------------------------
WIB_OFFSET = timedelta(hours=7)
MAX_KUNJUNGAN_LKK_PER_MINGGU = 2


# ---------------------------------------------------------------------------
# Helper umum
# ---------------------------------------------------------------------------
def _normalize_name(value) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def _normalize_brand(value) -> str:
    return "".join(str(value or "").casefold().split())


def _render_toggle_table(data, state_key: str, title: str, **kwargs) -> None:
    """Toggle view tabel, konsisten dengan pola reportspg.py."""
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
        from reportspg import (
            format_dataframe_dates_for_display,
            paginate_dataframe,
        )

        display_data = paginate_dataframe(data, state_key)
        st.dataframe(
            format_dataframe_dates_for_display(display_data),
            **kwargs,
        )


def _prepare_period(df_sales: pd.DataFrame, start_date, end_date) -> pd.DataFrame:
    """Filter data + siapkan kolom bantu Waktu_Dt & Tanggal_Date."""
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    work = df_sales.copy()
    timestamps = work["Waktu"].astype(str).str.replace(
        r"\s*\(WIB\)$", "", case=False, regex=True
    )
    work["Waktu_Dt"] = pd.to_datetime(timestamps, errors="coerce")
    work["Tanggal_Date"] = pd.to_datetime(
        work["Waktu_Dt"], errors="coerce"
    ).dt.date
    start_key = pd.Timestamp(start_date).strftime("%Y-%m-%d")
    end_key = pd.Timestamp(end_date).strftime("%Y-%m-%d")
    date_keys = pd.to_datetime(work["Waktu_Dt"], errors="coerce").dt.strftime(
        "%Y-%m-%d"
    )
    work = work[date_keys.between(start_key, end_key)].copy()
    return work


# ---------------------------------------------------------------------------
# COMPLIANCE — builder
# ---------------------------------------------------------------------------
def _build_schedule_lookup(target_date) -> pd.DataFrame:
    try:
        from schedule_entry import get_scheduled_slots_for_date
    except Exception:
        return pd.DataFrame(columns=["Team", "Kota", "Kecamatan"])
    slots = get_scheduled_slots_for_date(target_date) or []
    if not slots:
        return pd.DataFrame(columns=["Team", "Kota", "Kecamatan"])
    df = pd.DataFrame(slots).rename(
        columns={"team": "Team", "kota": "Kota", "kecamatan": "Kecamatan"}
    )
    return df[["Team", "Kota", "Kecamatan"]].drop_duplicates()


def _compliance_kehadiran(df_sales: pd.DataFrame, df_schedule: pd.DataFrame) -> pd.DataFrame:
    if df_schedule is None or df_schedule.empty:
        return pd.DataFrame()
    rows = []
    for _, sched in df_schedule.iterrows():
        team_norm = _normalize_name(sched["Team"])
        kota_norm = _normalize_name(sched["Kota"])
        kec_norm = _normalize_name(sched["Kecamatan"])
        if df_sales is None or df_sales.empty:
            aktif = 0
        else:
            mask = (
                df_sales["Promotor"].apply(_normalize_name).eq(team_norm)
                & df_sales["Kota_Kab"].apply(_normalize_name).eq(kota_norm)
                & df_sales["Kecamatan"].apply(_normalize_name).eq(kec_norm)
            )
            aktif = int(df_sales.loc[mask, "Nama_SPG"].nunique())
        rows.append({
            "Team": sched["Team"],
            "Kota": sched["Kota"],
            "Kecamatan": sched["Kecamatan"],
            "Jumlah_SPG_Aktif": aktif,
            "Status": "✅ Ada aktivitas" if aktif > 0 else "❌ Tidak ada input",
        })
    return pd.DataFrame(rows)


def _compliance_jam_kerja(df_sales: pd.DataFrame) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    work = df_sales.dropna(subset=["Waktu_Dt"])
    if work.empty:
        return pd.DataFrame()
    grouped = (
        work.groupby(["Tanggal_Date", "Nama_SPG", "Promotor"], dropna=False)
        .agg(
            Jam_Mulai_Dt=("Waktu_Dt", "min"),
            Jam_Selesai_Dt=("Waktu_Dt", "max"),
            Jumlah_Entry=("Waktu_Dt", "size"),
        )
        .reset_index()
    )
    grouped["Durasi_Jam"] = (
        (grouped["Jam_Selesai_Dt"] - grouped["Jam_Mulai_Dt"])
        .dt.total_seconds()
        / 3600
    ).round(2)
    grouped["Jam_Mulai"] = grouped["Jam_Mulai_Dt"].dt.strftime("%H:%M")
    grouped["Jam_Selesai"] = grouped["Jam_Selesai_Dt"].dt.strftime("%H:%M")

    def _flag(row):
        flags = []
        try:
            sh = int(row["Jam_Mulai"].split(":")[0])
            eh = int(row["Jam_Selesai"].split(":")[0])
        except (ValueError, IndexError):
            return ""
        if sh >= 12:
            flags.append("Mulai siang")
        if eh < 12 and sh < 12:
            flags.append("Selesai sebelum siang")
        if row["Durasi_Jam"] < 2:
            flags.append("Durasi < 2 jam")
        if row["Jumlah_Entry"] <= 1:
            flags.append("Hanya 1 entry")
        return "; ".join(flags)

    grouped["Flag"] = grouped.apply(_flag, axis=1)
    grouped = grouped.rename(columns={"Tanggal_Date": "Tanggal"})
    return grouped[["Tanggal", "Nama_SPG", "Promotor", "Jam_Mulai",
                    "Jam_Selesai", "Durasi_Jam", "Jumlah_Entry", "Flag"]]


def _build_lkk_save_time_lookup(
    lock_data,
    history_key: str,
) -> dict[tuple[str, str, str, str, str], pd.Timestamp]:
    if isinstance(lock_data, list):
        entries = list(lock_data)
    elif isinstance(lock_data, dict):
        entries = list(lock_data.get(history_key, []))
        entries.extend(
            {**payload, "team": payload.get("team") or key}
            for key, payload in lock_data.items()
            if key != history_key and isinstance(payload, dict)
        )
    else:
        return {}

    lookup = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        raw_time = str(entry.get("locked_at") or "").replace("(WIB)", "").strip()
        save_time = pd.to_datetime(raw_time, errors="coerce")
        if pd.isna(save_time):
            continue
        raw_date = entry.get("tanggal") or save_time.strftime("%Y-%m-%d")
        parsed_date = pd.to_datetime(raw_date, errors="coerce")
        date_key = (
            parsed_date.strftime("%Y-%m-%d")
            if pd.notna(parsed_date)
            else save_time.strftime("%Y-%m-%d")
        )
        key = (
            date_key,
            _normalize_name(entry.get("team")),
            _normalize_name(entry.get("kota")),
            _normalize_name(entry.get("kecamatan")),
            _normalize_name(entry.get("warkop")),
        )
        if not all(key[1:]):
            continue
        if key not in lookup or save_time > lookup[key]:
            lookup[key] = save_time
    return lookup


def _compliance_durasi_kunjungan(
    df_sales: pd.DataFrame,
    lock_data=None,
    lock_history_key: str = "_riwayat_lock_titik_supervisi",
) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    required_columns = {
        "Tanggal_Date",
        "Nama_SPG",
        "Warkop_LKK",
        "Waktu_Dt",
    }
    if not required_columns.issubset(df_sales.columns):
        return pd.DataFrame()
    work = df_sales.dropna(subset=["Waktu_Dt"]).copy()
    if work.empty:
        return pd.DataFrame()
    for column in ("Promotor", "Kota_Kab", "Kecamatan"):
        if column not in work.columns:
            work[column] = ""
        work[column] = work[column].fillna("").astype(str).str.strip()

    group_columns = [
        "Tanggal_Date",
        "Promotor",
        "Kota_Kab",
        "Kecamatan",
        "Nama_SPG",
        "Warkop_LKK",
    ]
    grouped = (
        work.groupby(group_columns, dropna=False)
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
    save_time_lookup = _build_lkk_save_time_lookup(lock_data, lock_history_key)
    save_times = []
    for _, row in grouped.iterrows():
        date_value = pd.to_datetime(row["Tanggal_Date"], errors="coerce")
        date_key = (
            date_value.strftime("%Y-%m-%d") if pd.notna(date_value) else ""
        )
        lookup_key = (
            date_key,
            _normalize_name(row["Promotor"]),
            _normalize_name(row["Kota_Kab"]),
            _normalize_name(row["Kecamatan"]),
            _normalize_name(row["Warkop_LKK"]),
        )
        save_times.append(save_time_lookup.get(lookup_key, pd.NaT))
    grouped["Waktu_Save_Titik"] = pd.to_datetime(save_times)
    grouped["Selisih_Save_ke_Input_Pertama_Menit"] = (
        (grouped["Waktu_Pertama"] - grouped["Waktu_Save_Titik"])
        .dt.total_seconds()
        .div(60)
        .round(1)
    )
    grouped["Selisih_Save_ke_Input_Terakhir_Menit"] = (
        (grouped["Waktu_Terakhir"] - grouped["Waktu_Save_Titik"])
        .dt.total_seconds()
        .div(60)
        .round(1)
    )

    def _flag(row):
        flags = []
        if row["Jumlah_Entry"] > 1 and row["Durasi_Menit"] < 2:
            flags.append("Entry bertumpuk < 2 menit")
        if row["Jumlah_Entry"] > 1 and row["Durasi_Menit"] > 240:
            flags.append("Durasi > 4 jam di 1 warkop")
        if row["Jumlah_Entry"] > 4 and row["Durasi_Menit"] < 5:
            flags.append("Lebih dari 4 transaksi dalam < 5 menit")
        if (
            pd.notna(row["Waktu_Save_Titik"])
            and row["Selisih_Save_ke_Input_Pertama_Menit"] < 0
        ):
            flags.append("Transaksi SPG mendahului Save Titik")
        return "; ".join(flags)

    grouped["Flag"] = grouped.apply(_flag, axis=1)
    grouped["Status_Kewajaran"] = grouped.apply(
        lambda row: (
            "Perlu dicek"
            if row["Flag"]
            else "Waktu Save Titik tidak ditemukan"
            if pd.isna(row["Waktu_Save_Titik"])
            else "Urutan waktu masuk akal"
        ),
        axis=1,
    )
    grouped["Jam_Save_Titik"] = grouped["Waktu_Save_Titik"].dt.strftime("%H:%M:%S")
    grouped["Jam_Save_Titik"] = grouped["Jam_Save_Titik"].fillna("-")
    grouped["Waktu_Pertama"] = grouped["Waktu_Pertama"].dt.strftime("%H:%M:%S")
    grouped["Waktu_Terakhir"] = grouped["Waktu_Terakhir"].dt.strftime("%H:%M:%S")
    grouped = grouped.rename(columns={"Tanggal_Date": "Tanggal"})
    return grouped[
        [
            "Tanggal",
            "Promotor",
            "Kota_Kab",
            "Kecamatan",
            "Nama_SPG",
            "Warkop_LKK",
            "Jam_Save_Titik",
            "Waktu_Pertama",
            "Waktu_Terakhir",
            "Jumlah_Entry",
            "Durasi_Menit",
            "Selisih_Save_ke_Input_Pertama_Menit",
            "Selisih_Save_ke_Input_Terakhir_Menit",
            "Status_Kewajaran",
            "Flag",
        ]
    ]


def _compliance_batas_lkk(df_supervisi: pd.DataFrame) -> pd.DataFrame:
    if df_supervisi is None or df_supervisi.empty:
        return pd.DataFrame()
    work = df_supervisi.copy()
    work["Waktu_Dt"] = pd.to_datetime(
        work["Waktu"].astype(str).str.replace(r"\s*\(WIB\)\s*$", "", regex=True),
        errors="coerce",
    )
    work["Warkop_LKK"] = work["Warkop_LKK"].fillna("").astype(str).str.strip()
    work = work[
        work["Waktu_Dt"].notna()
        & ~work["Warkop_LKK"].str.casefold().isin({"", "-", "nan", "none"})
    ]
    if work.empty:
        return pd.DataFrame()
    # Minggu Sabtu–Jumat, sama dengan _custom_week_ending() di reportspg.py
    # (dasar kuota 2x kunjungan LKK per minggu).
    week_end = work["Waktu_Dt"].dt.normalize() + pd.to_timedelta(
        (4 - work["Waktu_Dt"].dt.weekday) % 7, unit="D"
    )
    week_start = week_end - pd.Timedelta(days=6)
    work["Minggu"] = (
        week_start.dt.strftime("%Y-%m-%d") + "/" + week_end.dt.strftime("%Y-%m-%d")
    )
    grouped = (
        work.groupby(["Minggu", "Warkop_LKK"], dropna=False)
        .size().reset_index(name="Jumlah_Kunjungan")
    )
    grouped["Batas"] = MAX_KUNJUNGAN_LKK_PER_MINGGU
    grouped["Status"] = grouped["Jumlah_Kunjungan"].apply(
        lambda x: "⚠️ Melebihi" if x > MAX_KUNJUNGAN_LKK_PER_MINGGU else "✅ Normal"
    )
    return grouped.sort_values("Jumlah_Kunjungan", ascending=False)


def _build_lkk_success_rate(
    df_sales: pd.DataFrame,
    df_supervisi: pd.DataFrame,
) -> pd.DataFrame:
    """Compare purchases with reported consumer contacts per team and LKK."""
    location_columns = ["Promotor", "Kota_Kab", "Kecamatan", "Warkop_LKK"]
    key_columns = ["_team_key", "_city_key", "_district_key", "_warkop_key"]
    display_columns = ["Team", "Kota/Kabupaten", "Kecamatan/Sektor", "Titik LKK"]

    def prepare_source(frame: pd.DataFrame) -> pd.DataFrame:
        if frame is None or frame.empty:
            return pd.DataFrame()
        work = frame.copy()
        for column in location_columns:
            if column not in work.columns:
                work[column] = ""
        for column in location_columns:
            work[column] = work[column].fillna("").astype(str).str.strip()
        work = work[
            work["Warkop_LKK"].map(_normalize_name).ne("")
            & work["Warkop_LKK"].map(_normalize_name).ne("-")
            & work["Promotor"].map(_normalize_name).ne("")
        ].copy()
        if work.empty:
            return pd.DataFrame()
        work["_team_key"] = work["Promotor"].map(_normalize_name)
        work["_city_key"] = work["Kota_Kab"].map(_normalize_name)
        work["_district_key"] = work["Kecamatan"].map(_normalize_name)
        work["_warkop_key"] = work["Warkop_LKK"].map(_normalize_name)
        if "Tanggal_Date" in work.columns:
            visit_dt = pd.to_datetime(work["Tanggal_Date"], errors="coerce")
        else:
            waktu = work.get("Waktu", pd.Series("", index=work.index))
            visit_dt = pd.to_datetime(
                waktu.astype(str).str.replace(r"\s*\(WIB\)\s*$", "", regex=True),
                errors="coerce",
            )
        work["_visit_date"] = visit_dt.dt.date
        return work

    sales = prepare_source(df_sales)
    if not sales.empty:
        sales["Jumlah_Bungkus"] = pd.to_numeric(
            sales.get("Jumlah_Bungkus", pd.Series(0, index=sales.index)),
            errors="coerce",
        ).fillna(0)
        sales["Nama_Konsumen"] = sales.get(
            "Nama_Konsumen", pd.Series("", index=sales.index)
        ).fillna("").astype(str).str.strip()
        sales_agg = (
            sales.groupby(key_columns, dropna=False)
            .agg(
                Transaksi_Pembelian=("Nama_Konsumen", lambda values: values.ne("").sum()),
                Total_Bungkus=("Jumlah_Bungkus", "sum"),
            )
            .reset_index()
        )
        for key, source in zip(key_columns, location_columns):
            labels = sales.groupby(key, dropna=False)[source].first()
            sales_agg[display_columns[location_columns.index(source)]] = (
                sales_agg[key].map(labels)
            )
    else:
        sales_agg = pd.DataFrame(columns=key_columns + display_columns + [
            "Transaksi_Pembelian", "Total_Bungkus"
        ])

    contacts = prepare_source(df_supervisi)
    if not contacts.empty:
        contacts["Jumlah_Kontak_Manual"] = pd.to_numeric(
            contacts.get(
                "Jumlah_Kontak_Manual", pd.Series(0, index=contacts.index)
            ),
            errors="coerce",
        ).fillna(0)
        contacts_agg = (
            contacts.groupby(key_columns, dropna=False)
            .agg(Kontak_Konsumen=("Jumlah_Kontak_Manual", "sum"))
            .reset_index()
        )
        for key, source in zip(key_columns, location_columns):
            labels = contacts.groupby(key, dropna=False)[source].first()
            contacts_agg[display_columns[location_columns.index(source)]] = (
                contacts_agg[key].map(labels)
            )
    else:
        contacts_agg = pd.DataFrame(columns=key_columns + display_columns + [
            "Kontak_Konsumen"
        ])

    if sales_agg.empty and contacts_agg.empty:
        return pd.DataFrame(columns=display_columns + [
            "Transaksi_Pembelian", "Total_Bungkus", "Kontak_Konsumen",
            "Success_Rate_Persen", "Jumlah_Kunjungan",
            "Rata2_Transaksi_per_Kunjungan",
        ])

    result = sales_agg.merge(
        contacts_agg,
        on=key_columns,
        how="outer",
        suffixes=("_sales", "_contacts"),
    )
    for column in display_columns:
        sales_label = f"{column}_sales"
        contacts_label = f"{column}_contacts"
        result[column] = result.get(sales_label, pd.Series(index=result.index)).combine_first(
            result.get(contacts_label, pd.Series(index=result.index))
        )
    for column in ("Transaksi_Pembelian", "Total_Bungkus", "Kontak_Konsumen"):
        if column not in result.columns:
            result[column] = 0
        result[column] = pd.to_numeric(result[column], errors="coerce").fillna(0)
    result["Success_Rate_Persen"] = (
        result["Transaksi_Pembelian"]
        .div(result["Kontak_Konsumen"].where(result["Kontak_Konsumen"].ne(0)))
        .mul(100)
        .round(1)
    )
    # Jumlah kunjungan = jumlah hari berbeda tim mengunjungi titik LKK tersebut
    # (gabungan tanggal transaksi SPG dan tanggal kontak supervisi) pada rentang terpilih.
    visit_frames = [
        frame[key_columns + ["_visit_date"]]
        for frame in (sales, contacts)
        if not frame.empty
    ]
    if visit_frames:
        visit_counts = (
            pd.concat(visit_frames, ignore_index=True)
            .dropna(subset=["_visit_date"])
            .drop_duplicates()
            .groupby(key_columns, dropna=False)
            .size()
            .rename("Jumlah_Kunjungan")
            .reset_index()
        )
        result = result.merge(visit_counts, on=key_columns, how="left")
    else:
        result["Jumlah_Kunjungan"] = 0
    result["Jumlah_Kunjungan"] = (
        pd.to_numeric(result["Jumlah_Kunjungan"], errors="coerce").fillna(0).astype(int)
    )
    result["Rata2_Transaksi_per_Kunjungan"] = (
        result["Transaksi_Pembelian"]
        .div(result["Jumlah_Kunjungan"].where(result["Jumlah_Kunjungan"].ne(0)))
        .round(1)
    )
    return result[
        display_columns
        + [
            "Transaksi_Pembelian",
            "Total_Bungkus",
            "Kontak_Konsumen",
            "Success_Rate_Persen",
            "Jumlah_Kunjungan",
            "Rata2_Transaksi_per_Kunjungan",
        ]
    ].sort_values(
        ["Total_Bungkus", "Transaksi_Pembelian"],
        ascending=[False, False],
        kind="stable",
    ).reset_index(drop=True)


def render_lkk_success_rate(
    df_sales: pd.DataFrame,
    df_supervisi: pd.DataFrame,
) -> None:
    st.markdown("### 🎯 Success Rate Penjualan vs Kontak Konsumen per Titik LKK")
    st.caption(
        "Dibandingkan per team dan titik LKK. Success rate = transaksi pembelian "
        "dibagi jumlah kontak konsumen supervisi; total bungkus menggabungkan semua brand. "
        "Jumlah Kunjungan = jumlah hari titik dikunjungi pada rentang terpilih; "
        "Rata2 Transaksi / Kunjungan = transaksi pembelian dibagi jumlah kunjungan."
    )

    report = _build_lkk_success_rate(df_sales, df_supervisi)
    if report.empty:
        st.info("Tidak ada data penjualan atau kontak konsumen pada rentang ini.")
        return
    if df_supervisi is None or df_supervisi.empty:
        st.warning(
            "Data kontak konsumen Supervisi belum tersedia pada rentang tanggal ini. "
            "Total penjualan tetap ditampilkan, tetapi Success Rate belum dapat dihitung."
        )

    city_options = ["Semua Kota/Kabupaten"] + sorted(
        report["Kota/Kabupaten"].dropna().astype(str).loc[lambda values: values.str.strip().ne("")].unique().tolist()
    )
    city_filter = st.selectbox(
        "Filter Kota/Kabupaten",
        city_options,
        key="eval_lkk_success_city",
    )
    filtered = report.copy()
    if city_filter != "Semua Kota/Kabupaten":
        filtered = filtered[
            filtered["Kota/Kabupaten"].astype(str) == city_filter
        ]

    district_options = ["Semua Kecamatan/Sektor"] + sorted(
        filtered["Kecamatan/Sektor"].dropna().astype(str).loc[lambda values: values.str.strip().ne("")].unique().tolist()
    )
    district_filter = st.selectbox(
        "Filter Kecamatan/Sektor",
        district_options,
        key="eval_lkk_success_district",
    )
    if district_filter != "Semua Kecamatan/Sektor":
        filtered = filtered[
            filtered["Kecamatan/Sektor"].astype(str) == district_filter
        ]

    if filtered.empty:
        st.info("Tidak ada titik LKK untuk filter yang dipilih.")
        return

    top_ten = filtered.head(10).copy()
    top_ten["Success Rate"] = top_ten["Success_Rate_Persen"].map(
        lambda value: f"{value:.1f}%" if pd.notna(value) else "—"
    )
    top_ten = top_ten.rename(
        columns={
            "Transaksi_Pembelian": "Transaksi Pembelian",
            "Total_Bungkus": "Total Bungkus (Semua Brand)",
            "Kontak_Konsumen": "Kontak Konsumen",
            "Jumlah_Kunjungan": "Jumlah Kunjungan",
            "Rata2_Transaksi_per_Kunjungan": "Rata2 Transaksi / Kunjungan",
        }
    )
    st.markdown("#### 🏆 Top 10 Titik LKK berdasarkan Total Penjualan")
    st.dataframe(
        top_ten[
            [
                "Team",
                "Kota/Kabupaten",
                "Kecamatan/Sektor",
                "Titik LKK",
                "Transaksi Pembelian",
                "Total Bungkus (Semua Brand)",
                "Kontak Konsumen",
                "Success Rate",
                "Jumlah Kunjungan",
                "Rata2 Transaksi / Kunjungan",
            ]
        ],
        width="stretch",
        hide_index=True,
    )

    full_table = filtered.copy()
    full_table["Success Rate"] = full_table["Success_Rate_Persen"].map(
        lambda value: f"{value:.1f}%" if pd.notna(value) else "—"
    )
    full_table = full_table.rename(
        columns={
            "Transaksi_Pembelian": "Transaksi Pembelian",
            "Total_Bungkus": "Total Bungkus (Semua Brand)",
            "Kontak_Konsumen": "Kontak Konsumen",
            "Jumlah_Kunjungan": "Jumlah Kunjungan",
            "Rata2_Transaksi_per_Kunjungan": "Rata2 Transaksi / Kunjungan",
        }
    )
    _render_toggle_table(
        full_table[
            [
                "Team",
                "Kota/Kabupaten",
                "Kecamatan/Sektor",
                "Titik LKK",
                "Transaksi Pembelian",
                "Total Bungkus (Semua Brand)",
                "Kontak Konsumen",
                "Success Rate",
                "Jumlah Kunjungan",
                "Rata2 Transaksi / Kunjungan",
            ]
        ],
        "eval_tbl_lkk_success_rate",
        "Data Lengkap Success Rate per Titik LKK",
        width="stretch",
        hide_index=True,
    )
# ---------------------------------------------------------------------------
# JAM EFEKTIF — builder & render
# ---------------------------------------------------------------------------
JAM_EFEKTIF_START = 6
JAM_EFEKTIF_END = 24


def _build_jam_efektif_buckets() -> list[dict]:
    return [
        {"hour_start": h, "label": f"{h:02d}:00 - {h + 1:02d}:00"}
        for h in range(JAM_EFEKTIF_START, JAM_EFEKTIF_END)
    ]


def _compute_jam_efektif_summary(df_sales: pd.DataFrame) -> pd.DataFrame:
    buckets = _build_jam_efektif_buckets()
    labels = [b["label"] for b in buckets]

    empty = pd.DataFrame({
        "Interval": labels,
        "Total_Bungkus": [0] * len(labels),
        "Jumlah_Transaksi": [0] * len(labels),
        "Jumlah_Konsumen_Unik": [0] * len(labels),
        "Rata2_Bungkus_per_Transaksi": [0.0] * len(labels),
        "Persentase_Kontribusi": [0.0] * len(labels),
    })

    if df_sales is None or df_sales.empty or "Waktu_Dt" not in df_sales.columns:
        return empty

    work = df_sales.dropna(subset=["Waktu_Dt"]).copy()
    if work.empty:
        return empty

    work["Jumlah_Bungkus"] = pd.to_numeric(
        work.get("Jumlah_Bungkus", 0), errors="coerce"
    ).fillna(0)
    work["_Jam"] = work["Waktu_Dt"].dt.hour
    work = work[
        work["_Jam"].between(JAM_EFEKTIF_START, JAM_EFEKTIF_END - 1)
    ]
    if work.empty:
        return empty

    agg = (
        work.groupby("_Jam", dropna=False)
        .agg(
            Total_Bungkus=("Jumlah_Bungkus", "sum"),
            Jumlah_Transaksi=("Jumlah_Bungkus", "size"),
            Jumlah_Konsumen_Unik=("Nama_Konsumen", "nunique"),
        )
        .reset_index()
    )
    agg["Rata2_Bungkus_per_Transaksi"] = (
        agg["Total_Bungkus"] / agg["Jumlah_Transaksi"].replace(0, pd.NA)
    ).fillna(0.0).round(2)

    total = agg["Total_Bungkus"].sum()
    agg["Persentase_Kontribusi"] = (
        (agg["Total_Bungkus"] / total * 100).round(2) if total > 0 else 0.0
    )
    agg["Interval"] = agg["_Jam"].map(
        {b["hour_start"]: b["label"] for b in buckets}
    )
    agg = agg.drop(columns=["_Jam"])

    result = empty[["Interval"]].merge(
        agg[[
            "Interval", "Total_Bungkus", "Jumlah_Transaksi",
            "Jumlah_Konsumen_Unik", "Rata2_Bungkus_per_Transaksi",
            "Persentase_Kontribusi",
        ]],
        on="Interval", how="left",
    ).fillna(0)
    return result


def _chart_jam_efektif(summary: pd.DataFrame, value_column: str):
    labels = [b["label"] for b in _build_jam_efektif_buckets()]
    return (
        summary.set_index("Interval")[value_column]
        .reindex(labels).fillna(0).rename(value_column).to_frame()
    )


def _compute_jam_efektif_quarter_summary(
    df_sales: pd.DataFrame,
    hour_start: int,
) -> pd.DataFrame:
    interval_starts = range(hour_start * 60, hour_start * 60 + 60, 15)
    labels = [
        f"{minute // 60:02d}:{minute % 60:02d} - "
        f"{(minute + 15) // 60:02d}:{(minute + 15) % 60:02d}"
        for minute in interval_starts
    ]
    result = pd.DataFrame(
        {
            "Interval": labels,
            "Total_Bungkus": [0] * 4,
            "Jumlah_Transaksi": [0] * 4,
            "Jumlah_Konsumen_Unik": [0] * 4,
            "Rata2_Bungkus_per_Transaksi": [0.0] * 4,
            "Persentase_Kontribusi": [0.0] * 4,
        }
    )
    if (
        df_sales is None
        or df_sales.empty
        or "Waktu_Dt" not in df_sales.columns
        or not JAM_EFEKTIF_START <= hour_start < JAM_EFEKTIF_END
    ):
        return result

    work = df_sales.dropna(subset=["Waktu_Dt"]).copy()
    if work.empty:
        return result
    work = work[work["Waktu_Dt"].dt.hour == hour_start].copy()
    if work.empty:
        return result
    work["Jumlah_Bungkus"] = pd.to_numeric(
        work.get("Jumlah_Bungkus", 0), errors="coerce"
    ).fillna(0)
    if "Nama_Konsumen" not in work.columns:
        work["Nama_Konsumen"] = ""
    work["_Interval_Start"] = work["Waktu_Dt"].dt.floor("15min")
    agg = (
        work.groupby("_Interval_Start", dropna=False)
        .agg(
            Total_Bungkus=("Jumlah_Bungkus", "sum"),
            Jumlah_Transaksi=("Jumlah_Bungkus", "size"),
            Jumlah_Konsumen_Unik=("Nama_Konsumen", "nunique"),
        )
        .reset_index()
    )
    labels_by_start = {
        f"{minute // 60:02d}:{minute % 60:02d}": label
        for minute, label in zip(interval_starts, labels)
    }
    agg["Interval"] = agg["_Interval_Start"].dt.strftime("%H:%M").map(
        labels_by_start
    )
    agg["Rata2_Bungkus_per_Transaksi"] = (
        agg["Total_Bungkus"] / agg["Jumlah_Transaksi"].replace(0, pd.NA)
    ).fillna(0.0).round(2)
    total = agg["Total_Bungkus"].sum()
    agg["Persentase_Kontribusi"] = (
        (agg["Total_Bungkus"] / total * 100).round(2) if total > 0 else 0.0
    )
    return result[["Interval"]].merge(
        agg[
            [
                "Interval",
                "Total_Bungkus",
                "Jumlah_Transaksi",
                "Jumlah_Konsumen_Unik",
                "Rata2_Bungkus_per_Transaksi",
                "Persentase_Kontribusi",
            ]
        ],
        on="Interval",
        how="left",
    ).fillna(0)


def _build_selectable_hourly_chart(summary: pd.DataFrame, state_prefix: str):
    import altair as alt

    chart_data = summary[["Interval", "Total_Bungkus"]].copy()
    selection = alt.selection_point(
        fields=["Interval"],
        name="jam_dipilih",
        on="click",
        clear="dblclick",
    )
    labels = [bucket["label"] for bucket in _build_jam_efektif_buckets()]
    chart = (
        alt.Chart(chart_data)
        .mark_bar()
        .encode(
            x=alt.X("Interval:N", sort=labels, title="Interval Jam"),
            y=alt.Y("Total_Bungkus:Q", title="Total Bungkus"),
            opacity=alt.condition(selection, alt.value(1), alt.value(0.65)),
            tooltip=["Interval:N", "Total_Bungkus:Q"],
        )
        .add_params(selection)
        .properties(height=280)
    )
    return st.altair_chart(
        chart,
        width="stretch",
        key=f"{state_prefix}_hourly_chart",
        on_select="rerun",
        selection_mode="jam_dipilih",
    )


def _render_jam_efektif_block(
    df_sales: pd.DataFrame,
    title: str,
    subtitle: str,
    filter_column: str | None = None,
    filter_label: str | None = None,
    state_prefix: str = "jam_efektif",
) -> None:
    st.markdown(f"#### {title}")
    st.caption(subtitle)

    df_scope = df_sales
    selected = "Semua"
    if filter_column and filter_column in df_sales.columns:
        options = ["Semua"] + sorted([
            str(v) for v in df_sales[filter_column].dropna().unique().tolist()
            if str(v).strip()
        ])
        selected = st.selectbox(
            filter_label or f"Filter {filter_column}",
            options=options,
            key=f"{state_prefix}_filter",
        )
        if selected != "Semua":
            df_scope = df_sales[
                df_sales[filter_column].astype(str) == selected
            ]

    summary = _compute_jam_efektif_summary(df_scope)
    if summary["Total_Bungkus"].sum() == 0:
        st.info("Belum ada transaksi pada rentang 06:00–24:00 untuk data ini.")
        return

    peak = summary.loc[summary["Total_Bungkus"].idxmax()]
    best_avg = summary.loc[summary["Rata2_Bungkus_per_Transaksi"].idxmax()]

    c1, c2, c3 = st.columns(3)
    c1.metric(
        "Jam Paling Produktif", str(peak["Interval"]),
        f"{int(peak['Total_Bungkus']):,}".replace(",", "."),
    )
    c2.metric(
        "Rata2 Terbaik / Transaksi", str(best_avg["Interval"]),
        f"{best_avg['Rata2_Bungkus_per_Transaksi']:.2f} bungkus",
    )
    c3.metric(
        "Total Bungkus 06:00–24:00",
        f"{int(summary['Total_Bungkus'].sum()):,}".replace(",", "."),
    )

    tab1, tab2, tab3 = st.tabs(
        ["Total Bungkus per Jam", "Jumlah Transaksi", "Rata2 Bungkus/Transaksi"]
    )
    with tab1:
        st.caption("Klik batang interval jam untuk melihat rincian per 15 menit; klik dua kali untuk menghapus pilihan.")
        chart_event = _build_selectable_hourly_chart(summary, state_prefix)
        chart_selection = getattr(chart_event, "selection", {})
        selected_intervals = (
            chart_selection.get("jam_dipilih", [])
            if hasattr(chart_selection, "get")
            else []
        )
        selected_hour = None
        if selected_intervals and isinstance(selected_intervals[0], dict):
            selected_label = str(selected_intervals[0].get("Interval", ""))
            try:
                selected_hour = int(selected_label.split(":", 1)[0])
            except (ValueError, IndexError):
                selected_hour = None
        if selected_hour is not None:
            quarter_summary = _compute_jam_efektif_quarter_summary(
                df_scope,
                selected_hour,
            )
            st.markdown(
                f"##### Rincian 15 menit · {selected_hour:02d}:00–{selected_hour + 1:02d}:00"
            )
            if quarter_summary["Jumlah_Transaksi"].sum() == 0:
                st.info("Tidak ada transaksi pada interval jam yang dipilih.")
            else:
                st.bar_chart(
                    quarter_summary.set_index("Interval")["Total_Bungkus"],
                    color="#ad3540",
                    width="stretch",
                )
                quarter_display = quarter_summary.copy()
                quarter_display["Persentase_Kontribusi"] = (
                    quarter_display["Persentase_Kontribusi"].map(
                        lambda value: f"{value:.2f}%".replace(".", ",")
                    )
                )
                st.dataframe(
                    quarter_display,
                    width="stretch",
                    hide_index=True,
                )
    with tab2:
        st.bar_chart(
            _chart_jam_efektif(summary, "Jumlah_Transaksi"),
            color="#547f91", width="stretch",
        )
    with tab3:
        st.line_chart(
            _chart_jam_efektif(summary, "Rata2_Bungkus_per_Transaksi"),
            color="#16a34a", width="stretch",
        )

    display = summary.copy()
    display["Persentase_Kontribusi"] = display["Persentase_Kontribusi"].map(
        lambda v: f"{v:.2f}%".replace(".", ",")
    )
    _render_toggle_table(
        display,
        f"{state_prefix}_table_{selected}",
        "Tabel Ringkasan per Interval Jam",
        width="stretch", hide_index=True,
    )

    st.markdown("**Insight cepat (3 jam teratas):**")
    for i, (_, row) in enumerate(
        summary.sort_values("Total_Bungkus", ascending=False).head(3).iterrows(),
        start=1,
    ):
        st.write(
            f"{i}. **{row['Interval']}** — {int(row['Total_Bungkus'])} bungkus "
            f"({row['Persentase_Kontribusi']:.2f}%), "
            f"{int(row['Jumlah_Transaksi'])} transaksi, "
            f"avg {row['Rata2_Bungkus_per_Transaksi']:.2f} bks/transaksi."
        )


def render_jam_efektif_spg(df_sales: pd.DataFrame) -> None:
    st.markdown("### ⏰ Evaluasi Jam Efektif SPG (06:00–24:00)")
    st.caption(
        "Analisis produktivitas per interval 1 jam pada rentang 06:00–24:00 WIB, "
        "berdasarkan kolom `Waktu` pada rekap penjualan."
    )

    if df_sales is None or df_sales.empty:
        st.info("Tidak ada data penjualan pada rentang tanggal ini.")
        return

    overall = _compute_jam_efektif_summary(df_sales)
    if overall["Total_Bungkus"].sum() == 0:
        st.warning(
            "Tidak ditemukan transaksi pada 06:00–24:00. "
            "Pastikan kolom `Waktu` berformat `YYYY-MM-DD HH:MM:SS (WIB)`."
        )
        return

    total_bks = int(overall["Total_Bungkus"].sum())
    total_trx = int(overall["Jumlah_Transaksi"].sum())
    peak = overall.loc[overall["Total_Bungkus"].idxmax()]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Bungkus", f"{total_bks:,}".replace(",", "."))
    c2.metric("Total Transaksi", f"{total_trx:,}".replace(",", "."))
    c3.metric(
        "Rata2/Transaksi",
        f"{(total_bks / total_trx if total_trx else 0):.2f}",
    )
    c4.metric(
        "Jam Paling Produktif", str(peak["Interval"]),
        f"{int(peak['Total_Bungkus']):,}".replace(",", "."),
    )

    st.markdown("---")

    tab_all, tab_team, tab_spg, tab_brand, tab_wil = st.tabs(
        ["📊 Semua", "👥 Per Team", "👩‍💼 Per SPG", "🚬 Per Brand", "🗺️ Per Wilayah"]
    )
    with tab_all:
        _render_jam_efektif_block(
            df_sales, "Semua Data",
            "Produktivitas gabungan seluruh tim.",
            state_prefix="jam_all",
        )
    with tab_team:
        _render_jam_efektif_block(
            df_sales, "Per Team", "Pilih team/promotor.",
            filter_column="Promotor",
            filter_label="Pilih Team", state_prefix="jam_team",
        )
    with tab_spg:
        _render_jam_efektif_block(
            df_sales, "Per SPG", "Pilih nama SPG.",
            filter_column="Nama_SPG",
            filter_label="Pilih SPG", state_prefix="jam_spg",
        )
    with tab_brand:
        _render_jam_efektif_block(
            df_sales, "Per Brand", "Pilih brand rokok.",
            filter_column="Brand_Rokok",
            filter_label="Pilih Brand", state_prefix="jam_brand",
        )
    with tab_wil:
        df_w = df_sales.copy()
        if {"Kota_Kab", "Kecamatan"}.issubset(df_w.columns):
            df_w["Wilayah"] = (
                df_w["Kota_Kab"].astype(str).str.strip()
                + " / " + df_w["Kecamatan"].astype(str).str.strip()
            )
            _render_jam_efektif_block(
                df_w, "Per Wilayah", "Pilih Kota / Kecamatan.",
                filter_column="Wilayah",
                filter_label="Pilih Wilayah", state_prefix="jam_wil",
            )
        else:
            st.info("Kolom `Kota_Kab` / `Kecamatan` tidak tersedia.")

# ---------------------------------------------------------------------------
# COMPLIANCE — render
# ---------------------------------------------------------------------------
def render_compliance_report(
    df_sales: pd.DataFrame,
    df_supervisi: pd.DataFrame,
    start_date,
    end_date,
) -> None:
    st.markdown("### 📋 Compliance Report — Kepatuhan Kerja SPG")
    st.caption(
        "Membandingkan jadwal vs aktivitas aktual untuk mendeteksi SPG yang tidak "
        "bekerja sesuai jadwal, jam kerja tidak wajar, atau melanggar aturan kunjungan."
    )

    if (
        (df_sales is None or df_sales.empty)
        and (df_supervisi is None or df_supervisi.empty)
    ):
        st.info("Tidak ada data penjualan atau laporan supervisi pada rentang tanggal ini.")
        return

    # 1. Kehadiran vs Jadwal
    st.markdown("#### 1️⃣ Kehadiran SPG vs Jadwal Harian")
    date_range = pd.date_range(start_date, end_date, freq="D")
    frames = []
    for d in date_range:
        sched = _build_schedule_lookup(d.date())
        if sched.empty:
            continue
        day_sales = (
            df_sales[df_sales["Tanggal_Date"] == d.date()]
            if df_sales is not None and not df_sales.empty
            else pd.DataFrame()
        )
        frames.append(_compliance_kehadiran(day_sales, sched))
    if frames:
        df_hadir = pd.concat(frames, ignore_index=True)
        if not df_hadir.empty:
            n_tidak = int(df_hadir["Status"].str.startswith("❌").sum())
            c1, c2, c3 = st.columns(3)
            c1.metric("Slot Jadwal", len(df_hadir))
            c2.metric("Ada Aktivitas", len(df_hadir) - n_tidak)
            c3.metric("❌ Tidak Ada Input", n_tidak)
            _render_toggle_table(
                df_hadir, "eval_tbl_kehadiran",
                "Tabel Kehadiran vs Jadwal",
                width="stretch", hide_index=True,
            )
    else:
        st.info("Tidak ada data jadwal pada rentang tanggal ini.")

    # 2. Jam Kerja
    st.markdown("#### 2️⃣ Jam Kerja & Durasi per SPG")
    df_jam = _compliance_jam_kerja(df_sales)
    if df_jam.empty:
        st.info("Tidak ada data jam kerja.")
    else:
        st.metric("⚠️ Baris dengan Flag", int((df_jam["Flag"] != "").sum()))
        _render_toggle_table(
            df_jam, "eval_tbl_jam_kerja",
            "Tabel Jam Kerja SPG",
            width="stretch", hide_index=True,
        )

    # 3. Durasi Kunjungan
    st.markdown("#### 3️⃣ Durasi Kunjungan per Warkop")
    from reportspg import LOCKED_LKK_HISTORY_KEY, load_locked_lkk_points

    st.caption(
        "Bandingkan waktu Save Titik Supervisi dengan transaksi SPG pertama/terakhir. "
        "Lebih dari 4 transaksi dalam kurang dari 5 menit, atau transaksi yang "
        "tercatat sebelum Save Titik, ditandai untuk dicek."
    )
    df_durasi = _compliance_durasi_kunjungan(
        df_sales,
        load_locked_lkk_points(),
        LOCKED_LKK_HISTORY_KEY,
    )
    if df_durasi.empty:
        st.info("Tidak ada data durasi kunjungan.")
    else:
        st.metric("⚠️ Kunjungan dengan Flag", int((df_durasi["Flag"] != "").sum()))
        _render_toggle_table(
            df_durasi, "eval_tbl_durasi",
            "Tabel Durasi Kunjungan",
            width="stretch", hide_index=True,
        )

    # 4. Batas Kunjungan LKK
    st.markdown("#### 4️⃣ Pelanggaran Batas Kunjungan LKK per Minggu")
    st.caption(
        f"Batas maksimal {MAX_KUNJUNGAN_LKK_PER_MINGGU} kunjungan per warkop "
        "per minggu, dihitung dari laporan supervisi seluruh team (satu laporan "
        "pada satu titik dihitung sebagai satu kunjungan)."
    )
    df_lkk = _compliance_batas_lkk(df_supervisi)
    if df_lkk.empty:
        st.info("Tidak ada data kunjungan LKK.")
    else:
        n_lebih = int(df_lkk["Status"].str.startswith("⚠️").sum())
        st.metric("⚠️ Warkop Melebihi Batas", n_lebih)
        _render_toggle_table(
            df_lkk, "eval_tbl_lkk",
            "Tabel Batas Kunjungan LKK",
            width="stretch", hide_index=True,
        )


# ---------------------------------------------------------------------------
# DATA INTEGRITY — builder
# ---------------------------------------------------------------------------
def _integrity_gps_kosong(df_sales: pd.DataFrame) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    work = df_sales.copy()

    def _check(row):
        try:
            lat = float(row.get("Latitude"))
            lon = float(row.get("Longitude"))
        except (TypeError, ValueError):
            return "❌ Kosong / invalid"
        if pd.isna(lat) or pd.isna(lon):
            return "❌ Kosong / invalid"
        if lat == 0 and lon == 0:
            return "❌ (0,0) default"
        return ""

    work["Status"] = work.apply(_check, axis=1)
    out = work[work["Status"] != ""].copy()
    out["Tanggal"] = out["Tanggal_Date"]
    return out[["Tanggal", "Nama_SPG", "Warkop_LKK",
                "Latitude", "Longitude", "Status"]]


def _integrity_entry_luar_jam(df_sales: pd.DataFrame,
                              jam_mulai: int = 6,
                              jam_selesai: int = 24) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    work = df_sales.dropna(subset=["Waktu_Dt"]).copy()
    if work.empty:
        return pd.DataFrame()
    work["Jam"] = work["Waktu_Dt"].dt.hour
    out = work[(work["Jam"] < jam_mulai) | (work["Jam"] >= jam_selesai)].copy()
    out["Tanggal"] = out["Tanggal_Date"]
    out["Waktu_Str"] = out["Waktu_Dt"].dt.strftime("%Y-%m-%d %H:%M")
    return out[["Tanggal", "Nama_SPG", "Waktu_Str", "Jam", "Warkop_LKK"]].rename(
        columns={"Waktu_Str": "Waktu"}
    )


def _integrity_duplikat_hp(df_sales: pd.DataFrame) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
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
    return out.rename(columns={"Tanggal_Date": "Tanggal", "No_HP_Clean": "No_HP"})


def _integrity_hp_invalid(df_sales: pd.DataFrame) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    work = df_sales.copy()

    # Bersihkan No_HP: pastikan string, buang NaN, ambil digit saja
    work["No_HP_Clean"] = (
        work["No_HP"]
        .fillna("")                       # NaN -> ""
        .astype(str)                      # semua jadi string
        .str.replace(r"\D", "", regex=True)  # hanya digit
    )

    def _check(nohp) -> str:
        # Pastikan string & tidak NaN
        if nohp is None:
            return "Kosong"
        nohp = str(nohp).strip()
        if nohp == "" or nohp.casefold() == "nan":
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


def _integrity_entry_tumpuk(df_sales: pd.DataFrame,
                            max_menit: int = 5) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    work = (
        df_sales.dropna(subset=["Waktu_Dt"])
        .sort_values(["Nama_SPG", "Waktu_Dt"])
        .copy()
    )
    if work.empty:
        return pd.DataFrame()
    rows = []
    for spg, grp in work.groupby("Nama_SPG"):
        prev = None
        for _, row in grp.iterrows():
            if prev is not None:
                delta = (row["Waktu_Dt"] - prev["Waktu_Dt"]).total_seconds() / 60
                if delta < max_menit and row["Warkop_LKK"] != prev["Warkop_LKK"]:
                    rows.append({
                        "Tanggal": row["Tanggal_Date"],
                        "Nama_SPG": spg,
                        "Waktu_1": prev["Waktu_Dt"].strftime("%H:%M:%S"),
                        "Warkop_1": prev["Warkop_LKK"],
                        "Waktu_2": row["Waktu_Dt"].strftime("%H:%M:%S"),
                        "Warkop_2": row["Warkop_LKK"],
                        "Selisih_Menit": round(delta, 1),
                    })
            prev = row
    return pd.DataFrame(rows)


def _integrity_brand_tidak_terdaftar(df_sales: pd.DataFrame,
                                     master_brands: list) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    master_set = {_normalize_brand(b) for b in (master_brands or []) if str(b).strip()}
    work = df_sales.copy()
    work["_bk"] = work["Brand_Rokok"].apply(_normalize_brand)
    work = work[work["_bk"] != ""]
    out = work[~work["_bk"].isin(master_set)].copy()
    if out.empty:
        return pd.DataFrame()
    grouped = (
        out.groupby(["Tanggal_Date", "Nama_SPG", "Brand_Rokok"], dropna=False)
        .size().reset_index(name="Jumlah_Entry")
    )
    return grouped.rename(columns={"Tanggal_Date": "Tanggal"})


def _unregistered_warkop_rows(
    df_sales: pd.DataFrame,
    df_master: pd.DataFrame,
) -> pd.DataFrame:
    if df_sales is None or df_sales.empty or df_master is None or df_master.empty:
        return pd.DataFrame()
    c_kota = next((c for c in df_master.columns if "kota" in str(c).lower()), None)
    c_kec = next((c for c in df_master.columns if "kec" in str(c).lower()), None)
    c_wrk = next(
        (c for c in df_master.columns
         if "warkop" in str(c).lower() or "lkk" in str(c).lower()),
        None,
    )
    if not c_wrk:
        return pd.DataFrame()
    master_set = set()
    for _, r in df_master.iterrows():
        master_set.add((
            _normalize_name(r.get(c_kota, "")) if c_kota else "",
            _normalize_name(r.get(c_kec, "")) if c_kec else "",
            _normalize_name(r.get(c_wrk, "")),
        ))
    work = df_sales.copy()
    work["_key"] = work.apply(
        lambda r: (
            _normalize_name(r.get("Kota_Kab", "")),
            _normalize_name(r.get("Kecamatan", "")),
            _normalize_name(r.get("Warkop_LKK", "")),
        ),
        axis=1,
    )
    return work[~work["_key"].isin(master_set)].copy()


def _integrity_warkop_tidak_terdaftar(
    df_sales: pd.DataFrame,
    df_master: pd.DataFrame,
) -> pd.DataFrame:
    out = _unregistered_warkop_rows(df_sales, df_master)
    if out.empty:
        return pd.DataFrame()
    grouped = (
        out.groupby(
            ["Tanggal_Date", "Nama_SPG", "Kota_Kab", "Kecamatan", "Warkop_LKK"],
            dropna=False,
        )
        .size().reset_index(name="Jumlah_Entry")
    )
    return grouped.rename(columns={"Tanggal_Date": "Tanggal"})


def _build_unregistered_warkop_export(
    df_sales: pd.DataFrame,
    df_master: pd.DataFrame,
) -> pd.DataFrame:
    out = _unregistered_warkop_rows(df_sales, df_master)
    export_columns = [
        "Kabupaten/Kota",
        "Kecamatan",
        "Nama Warkop",
        "Alamat",
        "Longitude",
        "Latitude",
    ]
    if out.empty:
        return pd.DataFrame(columns=export_columns)

    work = out.copy()
    for column in ("Kota_Kab", "Kecamatan", "Warkop_LKK", "Alamat_Warkop"):
        if column not in work.columns:
            work[column] = ""
    for column, key_column in (
        ("Warkop_LKK", "_warkop_key"),
        ("Alamat_Warkop", "_alamat_key"),
    ):
        work[key_column] = work[column].map(_normalize_name)

    from reportspg import _normalize_map_coordinate

    for column, axis in (("Longitude", "longitude"), ("Latitude", "latitude")):
        if column not in work.columns:
            work[column] = pd.NA
        work[column] = work[column].map(
            lambda value: _normalize_map_coordinate(value, axis)
        )

    if "Waktu_Dt" in work.columns:
        work = work.sort_values(
            "Waktu_Dt", kind="stable", na_position="first"
        )

    def latest_non_empty(values):
        for value in reversed(values.tolist()):
            if pd.isna(value):
                continue
            if str(value).strip().casefold() not in {"", "-", "nan", "none", "<na>"}:
                return value
        return ""

    export = (
        work.groupby(
            ["_warkop_key", "_alamat_key"],
            sort=False,
            dropna=False,
        )
        .agg(
            {
                "Kota_Kab": latest_non_empty,
                "Kecamatan": latest_non_empty,
                "Warkop_LKK": latest_non_empty,
                "Alamat_Warkop": latest_non_empty,
                "Longitude": latest_non_empty,
                "Latitude": latest_non_empty,
            }
        )
        .reset_index(drop=True)
        .rename(
            columns={
                "Kota_Kab": "Kabupaten/Kota",
                "Warkop_LKK": "Nama Warkop",
                "Alamat_Warkop": "Alamat",
            }
        )
    )
    return export[export_columns]


def _build_unregistered_warkop_excel(dataframe: pd.DataFrame) -> bytes:
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        dataframe.to_excel(
            writer,
            sheet_name="Warkop Tidak Terdaftar",
            index=False,
        )
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# DATA INTEGRITY — render
# ---------------------------------------------------------------------------
def render_data_integrity_report(df_sales: pd.DataFrame, start_date, end_date) -> None:
    st.markdown("### 🔍 Data Integrity Report — Deteksi Anomali Data")
    st.caption(
        "Menandai laporan yang berpotensi tidak valid: GPS kosong, nomor HP "
        "duplikat/dummy, entry di luar jam kerja, entry bertumpuk, atau referensi "
        "master yang tidak dikenal."
    )

    if df_sales is None or df_sales.empty:
        st.info("Tidak ada data penjualan pada rentang tanggal ini.")
        return

    try:
        from reportspg import load_master_brands, load_master_lokasi_excel
        master_brands = load_master_brands() or []
        master_lokasi = load_master_lokasi_excel()
    except Exception:
        master_brands = []
        master_lokasi = pd.DataFrame()

    # 1. GPS kosong
    st.markdown("#### 1️⃣ GPS Kosong / (0,0)")
    df_gps = _integrity_gps_kosong(df_sales)
    if df_gps.empty:
        st.success("✅ Semua laporan memiliki GPS valid.")
    else:
        st.error(f"❌ {len(df_gps)} laporan tanpa GPS valid.")
        _render_toggle_table(
            df_gps, "eval_tbl_gps",
            "Tabel GPS Kosong",
            width="stretch", hide_index=True,
        )

    # 2. Entry luar jam
    st.markdown("#### 2️⃣ Entry di Luar Jam Kerja (06:00–24:00)")
    df_jam = _integrity_entry_luar_jam(df_sales)
    if df_jam.empty:
        st.success("✅ Semua entry dalam jam wajar.")
    else:
        st.warning(f"⚠️ {len(df_jam)} entry di luar jam kerja.")
        _render_toggle_table(
            df_jam, "eval_tbl_jam",
            "Tabel Entry Luar Jam",
            width="stretch", hide_index=True,
        )

    # 3. Duplikat No HP
    st.markdown("#### 3️⃣ Duplikat No HP dalam 1 Hari")
    df_dup = _integrity_duplikat_hp(df_sales)
    if df_dup.empty:
        st.success("✅ Tidak ada duplikat No HP.")
    else:
        st.warning(f"⚠️ {len(df_dup)} No HP diinput > 1x.")
        _render_toggle_table(
            df_dup, "eval_tbl_dup",
            "Tabel Duplikat No HP",
            width="stretch", hide_index=True,
        )

    # 4. No HP invalid
    st.markdown("#### 4️⃣ No HP Tidak Wajar")
    df_hp = _integrity_hp_invalid(df_sales)
    if df_hp.empty:
        st.success("✅ Semua No HP wajar.")
    else:
        st.warning(f"⚠️ {len(df_hp)} No HP tidak wajar.")
        _render_toggle_table(
            df_hp, "eval_tbl_hp",
            "Tabel No HP Tidak Wajar",
            width="stretch", hide_index=True,
        )

    # 5. Entry bertumpuk
    st.markdown("#### 5️⃣ Entry Bertumpuk (< 5 menit di warkop berbeda)")
    df_tumpuk = _integrity_entry_tumpuk(df_sales)
    if df_tumpuk.empty:
        st.success("✅ Tidak ada entry bertumpuk.")
    else:
        st.warning(f"⚠️ {len(df_tumpuk)} pasangan entry bertumpuk.")
        _render_toggle_table(
            df_tumpuk, "eval_tbl_tumpuk",
            "Tabel Entry Bertumpuk",
            width="stretch", hide_index=True,
        )

    # 6. Brand tidak terdaftar
    st.markdown("#### 6️⃣ Brand Tidak Terdaftar di Master")
    df_brand = _integrity_brand_tidak_terdaftar(df_sales, master_brands)
    if df_brand.empty:
        st.success("✅ Semua brand terdaftar.")
    else:
        st.warning(f"⚠️ {len(df_brand)} baris brand tidak terdaftar.")
        _render_toggle_table(
            df_brand, "eval_tbl_brand",
            "Tabel Brand Tidak Terdaftar",
            width="stretch", hide_index=True,
        )

    # 7. Warkop tidak terdaftar
    st.markdown("#### 7️⃣ Warkop Tidak Terdaftar di Master")
    df_wrk = _integrity_warkop_tidak_terdaftar(df_sales, master_lokasi)
    if df_wrk.empty:
        st.success("✅ Semua warkop terdaftar.")
    else:
        st.warning(f"⚠️ {len(df_wrk)} baris warkop tidak terdaftar.")
        df_wrk_export = _build_unregistered_warkop_export(
            df_sales,
            master_lokasi,
        )
        st.download_button(
            "⬇️ Download Excel Warkop Tidak Terdaftar",
            data=_build_unregistered_warkop_excel(df_wrk_export),
            file_name=f"warkop_tidak_terdaftar_{start_date}_{end_date}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="download_unregistered_warkop_excel",
        )
        _render_toggle_table(
            df_wrk, "eval_tbl_wrk",
            "Tabel Warkop Tidak Terdaftar",
            width="stretch", hide_index=True,
        )


# ---------------------------------------------------------------------------
# ENTRY POINT — dipanggil dari ADMIN_PAGES di reportspg.py
# ---------------------------------------------------------------------------
EVALUATION_TAB_CATEGORIES = {
    "Compliance Report": "personal",
    "Jam Efektif SPG": "personal",
    "Success Rate LKK": "market",
    "Data Integrity Report": "team",
}


def render_evaluation(
    category=None,
    start_date=None,
    end_date=None,
    tab_containers=None,
):
    if category is not None and category not in {"personal", "team", "market"}:
        raise ValueError(f"Kategori evaluasi tidak dikenal: {category}")

    selected_tabs = [
        (tab_name, tab_category)
        for tab_name, tab_category in EVALUATION_TAB_CATEGORIES.items()
        if category is None or tab_category == category
    ]
    if category is not None and not selected_tabs:
        return

    if category is None:
        st.markdown("## 🧪 Evaluasi")
        st.caption(
            "Laporan kepatuhan kerja, success rate penjualan vs kontak konsumen per titik "
            "LKK, evaluasi jam efektif SPG (06:00–24:00), dan integritas data."
        )
    elif tab_containers is None:
        st.markdown("### Evaluasi operasional")

    if start_date is None and end_date is None:
        today = (datetime.utcnow() + WIB_OFFSET).date()
        st.session_state.setdefault("eval_start", today - timedelta(days=6))
        st.session_state.setdefault("eval_end", today)
        c1, c2 = st.columns(2)
        with c1:
            start_date = st.date_input("Dari", key="eval_start")
        with c2:
            end_date = st.date_input("Sampai", key="eval_end")
    elif start_date is None or end_date is None:
        raise ValueError("Tanggal mulai dan akhir evaluasi harus diisi bersama.")

    if start_date > end_date:
        st.warning("Tanggal mulai harus ≤ tanggal akhir.")
        return

    # Muat database
    try:
        from reportspg import load_admin_dashboard_sales, load_supervisi_database
        df_raw = load_admin_dashboard_sales()
        df_supervisi_raw = load_supervisi_database()
    except Exception as exc:
        st.error(f"Gagal memuat database: {exc}")
        return

    if (
        (df_raw is None or df_raw.empty)
        and (df_supervisi_raw is None or df_supervisi_raw.empty)
    ):
        message = "Belum ada data penjualan atau laporan supervisi di database."
        if tab_containers is None:
            st.info(message)
        else:
            for tab_name, _ in selected_tabs:
                with tab_containers[tab_name]:
                    st.info(message)
        return

    df_sales = _prepare_period(df_raw, start_date, end_date)
    df_supervisi = _prepare_period(df_supervisi_raw, start_date, end_date)

    tab_labels = {
        "Compliance Report": "📋 Compliance Report",
        "Success Rate LKK": "🎯 Success Rate LKK",
        "Jam Efektif SPG": "⏰ Jam Efektif SPG",
        "Data Integrity Report": "🔍 Data Integrity Report",
    }
    tabs = (
        [tab_containers[name] for name, _ in selected_tabs]
        if tab_containers is not None
        else st.tabs([tab_labels[name] for name, _ in selected_tabs])
    )
    for (tab_name, _), tab in zip(selected_tabs, tabs):
        with tab:
            if tab_name == "Compliance Report":
                render_compliance_report(
                    df_sales,
                    df_supervisi,
                    start_date,
                    end_date,
                )
            elif tab_name == "Success Rate LKK":
                render_lkk_success_rate(df_sales, df_supervisi)
            elif tab_name == "Jam Efektif SPG":
                render_jam_efektif_spg(df_sales)
            else:
                render_data_integrity_report(df_sales, start_date, end_date)

    if category is None:
        st.markdown("---")
        if st.button("⬅️ Kembali ke Dashboard", key="btn_back_eval"):
            st.session_state["admin_view"] = "Dashboard"
            st.rerun()


# ---------------------------------------------------------------------------
# AUTO-RUN saat file dijalankan sebagai halaman Streamlit (st.navigation)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    render_evaluation()
