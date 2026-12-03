# Source: pages/admin/evaluation.py
"""
Menu Evaluasi — Compliance Report & Data Integrity Report.

Dua tab:
- Compliance Report  : kepatuhan SPG terhadap jadwal, jam kerja, kunjungan warkop.
- Data Integrity Report : anomali data (GPS, duplikat HP, jam tidak wajar,
  entry bertumpuk, referensi master tidak dikenal).
"""

from datetime import datetime, timedelta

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
        if st.button(label, key=f"btn_toggle_{state_key}", use_container_width=True):
            st.session_state[state_key] = not is_visible
            st.rerun()
    if st.session_state.get(state_key, False):
        from reportspg import paginate_dataframe

        st.dataframe(paginate_dataframe(data, state_key), **kwargs)


def _prepare_period(df_sales: pd.DataFrame, start_date, end_date) -> pd.DataFrame:
    """Filter data + siapkan kolom bantu Waktu_Dt & Tanggal_Date."""
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    work = df_sales.copy()
    if "Waktu_Dt" not in work.columns:
        work["Waktu_Dt"] = pd.to_datetime(work["Waktu"], errors="coerce")
    if "Tanggal_Date" not in work.columns:
        work["Tanggal_Date"] = work["Waktu_Dt"].dt.date
    work = work[work["Tanggal_Date"].between(start_date, end_date)].copy()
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


def _compliance_durasi_kunjungan(df_sales: pd.DataFrame) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    work = df_sales.dropna(subset=["Waktu_Dt"])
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
    return grouped[["Tanggal", "Nama_SPG", "Warkop_LKK", "Waktu_Pertama",
                    "Waktu_Terakhir", "Jumlah_Entry", "Durasi_Menit", "Flag"]]


def _compliance_batas_lkk(df_supervisi: pd.DataFrame) -> pd.DataFrame:
    if df_supervisi is None or df_supervisi.empty:
        return pd.DataFrame()
    work = df_supervisi.copy()
    work["Waktu_Dt"] = pd.to_datetime(work["Waktu"], errors="coerce")
    work["Warkop_LKK"] = work["Warkop_LKK"].fillna("").astype(str).str.strip()
    work = work[
        work["Waktu_Dt"].notna()
        & ~work["Warkop_LKK"].str.casefold().isin({"", "-", "nan", "none"})
    ]
    if work.empty:
        return pd.DataFrame()
    work["Minggu"] = work["Waktu_Dt"].dt.to_period("W").astype(str)
    grouped = (
        work.groupby(["Minggu", "Warkop_LKK"], dropna=False)
        .size().reset_index(name="Jumlah_Kunjungan")
    )
    grouped["Batas"] = MAX_KUNJUNGAN_LKK_PER_MINGGU
    grouped["Status"] = grouped["Jumlah_Kunjungan"].apply(
        lambda x: "⚠️ Melebihi" if x > MAX_KUNJUNGAN_LKK_PER_MINGGU else "✅ Normal"
    )
    return grouped.sort_values("Jumlah_Kunjungan", ascending=False)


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
                use_container_width=True, hide_index=True,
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
            use_container_width=True, hide_index=True,
        )

    # 3. Durasi Kunjungan
    st.markdown("#### 3️⃣ Durasi Kunjungan per Warkop")
    df_durasi = _compliance_durasi_kunjungan(df_sales)
    if df_durasi.empty:
        st.info("Tidak ada data durasi kunjungan.")
    else:
        st.metric("⚠️ Kunjungan dengan Flag", int((df_durasi["Flag"] != "").sum()))
        _render_toggle_table(
            df_durasi, "eval_tbl_durasi",
            "Tabel Durasi Kunjungan",
            use_container_width=True, hide_index=True,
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
            use_container_width=True, hide_index=True,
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
                              jam_mulai: int = 5,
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


def _integrity_warkop_tidak_terdaftar(df_sales: pd.DataFrame,
                                      df_master: pd.DataFrame) -> pd.DataFrame:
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
    out = work[~work["_key"].isin(master_set)].copy()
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
            use_container_width=True, hide_index=True,
        )

    # 2. Entry luar jam
    st.markdown("#### 2️⃣ Entry di Luar Jam Kerja (05:00–24:00)")
    df_jam = _integrity_entry_luar_jam(df_sales)
    if df_jam.empty:
        st.success("✅ Semua entry dalam jam wajar.")
    else:
        st.warning(f"⚠️ {len(df_jam)} entry di luar jam kerja.")
        _render_toggle_table(
            df_jam, "eval_tbl_jam",
            "Tabel Entry Luar Jam",
            use_container_width=True, hide_index=True,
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
            use_container_width=True, hide_index=True,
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
            use_container_width=True, hide_index=True,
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
            use_container_width=True, hide_index=True,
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
            use_container_width=True, hide_index=True,
        )

    # 7. Warkop tidak terdaftar
    st.markdown("#### 7️⃣ Warkop Tidak Terdaftar di Master")
    df_wrk = _integrity_warkop_tidak_terdaftar(df_sales, master_lokasi)
    if df_wrk.empty:
        st.success("✅ Semua warkop terdaftar.")
    else:
        st.warning(f"⚠️ {len(df_wrk)} baris warkop tidak terdaftar.")
        _render_toggle_table(
            df_wrk, "eval_tbl_wrk",
            "Tabel Warkop Tidak Terdaftar",
            use_container_width=True, hide_index=True,
        )


# ---------------------------------------------------------------------------
# ENTRY POINT — dipanggil dari ADMIN_PAGES di reportspg.py
# ---------------------------------------------------------------------------
def render_evaluation():
    st.markdown("## 🧪 Evaluasi")
    st.caption(
        "Dua laporan evaluasi: **Compliance Report** (kepatuhan kerja SPG) dan "
        "**Data Integrity Report** (deteksi anomali data)."
    )

    # Filter rentang tanggal
    today = (datetime.utcnow() + WIB_OFFSET).date()
    st.session_state.setdefault("eval_start", today - timedelta(days=6))
    st.session_state.setdefault("eval_end", today)
    c1, c2 = st.columns(2)
    with c1:
        start_date = st.date_input("Dari", key="eval_start")
    with c2:
        end_date = st.date_input("Sampai", key="eval_end")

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
        st.info("Belum ada data penjualan atau laporan supervisi di database.")
        return

    df_sales = _prepare_period(df_raw, start_date, end_date)
    df_supervisi = _prepare_period(df_supervisi_raw, start_date, end_date)

    tab_comp, tab_integ = st.tabs([
        "📋 Compliance Report",
        "🔍 Data Integrity Report",
    ])
    with tab_comp:
        render_compliance_report(
            df_sales,
            df_supervisi,
            start_date,
            end_date,
        )
    with tab_integ:
        render_data_integrity_report(df_sales, start_date, end_date)

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard", key="btn_back_eval"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()


# ---------------------------------------------------------------------------
# AUTO-RUN saat file dijalankan sebagai halaman Streamlit (st.navigation)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    render_evaluation()
