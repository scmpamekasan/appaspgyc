# Source: pages/admin/evaluation_advanced.py
"""
Menu Evaluasi Lanjutan — Productivity, Target per SPG, Heatmap, Tren,
Cross-tab Demografi, Brand Performance, Export Excel.
"""

from datetime import datetime, timedelta
from io import BytesIO

import pandas as pd
import streamlit as st


WIB_OFFSET = timedelta(hours=7)
MAX_MAP_POINTS = 2000


# ---------------------------------------------------------------------------
# Helper umum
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
        if st.button(label, key=f"btn_toggle_{state_key}", use_container_width=True):
            st.session_state[state_key] = not is_visible
            st.rerun()
    if st.session_state.get(state_key, False):
        st.dataframe(data, **kwargs)


def _prepare_period(df_sales: pd.DataFrame, start_date, end_date) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    work = df_sales.copy()
    work["Waktu_Dt"] = pd.to_datetime(work["Waktu"], errors="coerce")
    work["Tanggal_Date"] = work["Waktu_Dt"].dt.date
    work = work[work["Tanggal_Date"].between(start_date, end_date)].copy()
    if "Jumlah_Bungkus" in work.columns:
        work["Jumlah_Bungkus"] = pd.to_numeric(
            work["Jumlah_Bungkus"], errors="coerce"
        ).fillna(0)
    return work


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


# ---------------------------------------------------------------------------
# POIN 3 — PRODUCTIVITY / EFFICIENCY REPORT
# ---------------------------------------------------------------------------
def build_productivity_report(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Rata-rata bungkus per kunjungan, per konsumen, conversion rate per SPG."""
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()

    grouped = (
        df_sales.groupby(["Promotor", "Nama_SPG"], dropna=False)
        .agg(
            Total_Bungkus=("Jumlah_Bungkus", "sum"),
            Total_Transaksi=("Nama_Konsumen", "count"),
            Warkop_Unik=("Warkop_LKK", "nunique"),
            Hari_Aktif=("Tanggal_Date", "nunique"),
        )
        .reset_index()
    )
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

    # Efisiensi: bungkus per hari kerja (bukan total)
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

    # KPI ringkas
    total_bks = int(df_prod["Total_Bungkus"].sum())
    total_spg = len(df_prod)
    rata_bks_spg = round(total_bks / total_spg, 1) if total_spg else 0
    c1, c2, c3 = st.columns(3)
    c1.metric("Total Bungkus", f"{total_bks:,}")
    c2.metric("SPG Aktif", total_spg)
    c3.metric("Rata2 Bungkus/SPG", rata_bks_spg)

    # Top 5 & bottom 5
    st.markdown("#### 🏆 Top 5 SPG Paling Efisien")
    _render_toggle_table(
        df_prod.head(5)[[
            "Nama_SPG", "Promotor", "Total_Bungkus",
            "Skor_Efisiensi", "Rata2_Bungkus_per_Hari",
        ]],
        "eval_adv_tbl_top_efisiensi",
        "Top 5 Efisiensi", use_container_width=True, hide_index=True,
    )

    st.markdown("#### 🔻 Bottom 5 SPG (Perlu Coaching)")
    _render_toggle_table(
        df_prod.tail(5)[[
            "Nama_SPG", "Promotor", "Total_Bungkus",
            "Skor_Efisiensi", "Rata2_Bungkus_per_Hari",
        ]],
        "eval_adv_tbl_bottom_efisiensi",
        "Bottom 5 Efisiensi", use_container_width=True, hide_index=True,
    )

    st.markdown("#### 📊 Tabel Lengkap Produktivitas")
    _render_toggle_table(
        df_prod, "eval_adv_tbl_produktivitas",
        "Tabel Productivity per SPG",
        use_container_width=True, hide_index=True,
    )


# ---------------------------------------------------------------------------
# POIN 4 — TARGET VS REALISASI PER SPG
# ---------------------------------------------------------------------------
def build_target_per_spg(df_sales: pd.DataFrame, start_date, end_date) -> pd.DataFrame:
    """Target vs realisasi per SPG per brand (termasuk grup gabungan)."""
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()

    helpers = _try_import_reportspg()
    get_target = helpers.get("get_target_for_brand")
    clean_brand = helpers.get("clean_brand_target_name")

    if not get_target or not clean_brand:
        return pd.DataFrame()

    work = df_sales.copy()
    work["Brand_Target"] = work["Brand_Rokok"].apply(clean_brand)

    grouped = (
        work.groupby(["Nama_SPG", "Promotor", "Brand_Target"], dropna=False)
        .agg(
            Realisasi_Bungkus=("Jumlah_Bungkus", "sum"),
            Hari_Aktif=("Tanggal_Date", "nunique"),
        )
        .reset_index()
    )
    # Target harian × jumlah hari aktif = target periode
    grouped["Target_Harian"] = grouped["Brand_Target"].apply(
        lambda b: int(get_target(b, "target_spg", 25))
    )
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


def render_target_per_spg(df_sales, start_date, end_date) -> None:
    st.markdown("### 🎯 Target vs Realisasi per SPG")
    st.caption(
        "Breakdown target per individu SPG, bukan hanya tim. Memakai aturan target "
        "dari `master_target_brand.json` (termasuk grup gabungan)."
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

    st.markdown("#### 📊 Tabel Target vs Realisasi")
    _render_toggle_table(
        df_target, "eval_adv_tbl_target_spg",
        "Tabel Target per SPG",
        use_container_width=True, hide_index=True,
    )

    st.markdown("#### ⚠️ SPG yang Belum Mencapai Target")
    df_below = df_target[df_target["Status"].str.startswith("❌")]
    if df_below.empty:
        st.success("✅ Semua SPG mencapai target.")
    else:
        _render_toggle_table(
            df_below, "eval_adv_tbl_target_below",
            "Tabel SPG Belum Achieved",
            use_container_width=True, hide_index=True,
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

    # Agregasi per titik (agar warna = intensitas)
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
        "Top 10 Titik", use_container_width=True, hide_index=True,
    )


# ---------------------------------------------------------------------------
# POIN 7 — PERBANDINGAN PERIODE & TREN
# ---------------------------------------------------------------------------
def build_trend_daily(df_sales: pd.DataFrame) -> pd.DataFrame:
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()
    return (
        df_sales.groupby(["Tanggal_Date", "Promotor"], dropna=False)
        .agg(Total_Bungkus=("Jumlah_Bungkus", "sum"))
        .reset_index()
        .sort_values("Tanggal_Date")
    )


def build_period_comparison(df_sales: pd.DataFrame) -> pd.DataFrame:
    """Bandingkan periode ini vs periode sebelumnya (durasi sama)."""
    if df_sales is None or df_sales.empty:
        return pd.DataFrame()

    dates = sorted(df_sales["Tanggal_Date"].dropna().unique())
    if len(dates) < 2:
        return pd.DataFrame()

    # Bagi dua rentang
    mid = dates[len(dates) // 2]
    first = df_sales[df_sales["Tanggal_Date"] < mid]
    second = df_sales[df_sales["Tanggal_Date"] >= mid]

    rows = []
    for label, subset in [("Periode Awal", first), ("Periode Akhir", second)]:
        if subset.empty:
            continue
        rows.append({
            "Periode": label,
            "Total_Bungkus": int(subset["Jumlah_Bungkus"].sum()),
            "Total_Transaksi": len(subset),
            "SPG_Aktif": subset["Nama_SPG"].nunique(),
            "Hari": subset["Tanggal_Date"].nunique(),
        })
    df = pd.DataFrame(rows)
    if len(df) == 2:
        df.loc[2] = {
            "Periode": "Pertumbuhan",
            "Total_Bungkus": df.loc[1, "Total_Bungkus"] - df.loc[0, "Total_Bungkus"],
            "Total_Transaksi": df.loc[1, "Total_Transaksi"] - df.loc[0, "Total_Transaksi"],
            "SPG_Aktif": df.loc[1, "SPG_Aktif"] - df.loc[0, "SPG_Aktif"],
            "Hari": df.loc[1, "Hari"] - df.loc[0, "Hari"],
        }
    return df


def render_trend_comparison(df_sales: pd.DataFrame) -> None:
    st.markdown("### 📈 Perbandingan Periode & Tren")
    st.caption(
        "Tren harian per tim + perbandingan paruh awal vs paruh akhir periode "
        "untuk mendeteksi naik/turun performa."
    )

    df_trend = build_trend_daily(df_sales)
    if df_trend.empty:
        st.info("Tidak ada data tren.")
        return

    # Grafik garis
    st.markdown("#### 📊 Tren Harian per Tim")
    pivot = df_trend.pivot_table(
        index="Tanggal_Date", columns="Promotor",
        values="Total_Bungkus", aggfunc="sum", fill_value=0,
    )
    st.line_chart(pivot, use_container_width=True)

    # Moving average (3 hari)
    st.markdown("#### 〰️ Moving Average 3 Hari (semua tim)")
    ma = df_trend.groupby("Tanggal_Date")["Total_Bungkus"].sum().rolling(3).mean()
    st.line_chart(ma, use_container_width=True)

    # Perbandingan periode
    st.markdown("#### ⚖️ Perbandingan Periode Awal vs Akhir")
    df_cmp = build_period_comparison(df_sales)
    if df_cmp.empty:
        st.info("Periode terlalu pendek untuk perbandingan.")
    else:
        _render_toggle_table(
            df_cmp, "eval_adv_tbl_perbandingan",
            "Tabel Perbandingan Periode",
            use_container_width=True, hide_index=True,
        )


# ---------------------------------------------------------------------------
# POIN 8 — CROSS-TAB DEMOGRAFI × BRAND
# ---------------------------------------------------------------------------
def build_demografi_crosstab(df_sales: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Kembalikan 3 cross-tab: Gender × Brand, Umur × Brand, Kota × Brand."""
    if df_sales is None or df_sales.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    work = df_sales.copy()

    # --- Bersihkan kolom yang dipakai ---
    # 1. Pastikan Jumlah_Bungkus numerik
    work["Jumlah_Bungkus"] = pd.to_numeric(
        work["Jumlah_Bungkus"], errors="coerce"
    ).fillna(0)

    # 2. Bersihkan string: strip, ganti kosong/nan/- jadi "(Tidak Diisi)"
    def _clean_col(series, fallback="(Tidak Diisi)"):
        s = series.astype(str).str.strip()
        mask = s.str.casefold().isin({"", "nan", "none", "-", "null"})
        s = s.mask(mask, fallback)
        return s

    work["Gender"] = _clean_col(work["Gender"]) if "Gender" in work.columns else "(Tidak Diisi)"
    work["Brand_Rokok"] = _clean_col(work["Brand_Rokok"]) if "Brand_Rokok" in work.columns else "(Tidak Diisi)"
    work["Range_Umur"] = _clean_col(work["Range_Umur"]) if "Range_Umur" in work.columns else "(Tidak Diisi)"
    work["Kota_Kab"] = _clean_col(work["Kota_Kab"]) if "Kota_Kab" in work.columns else "(Tidak Diisi)"

    # 3. Helper crosstab yang aman
    def _safe_crosstab(index_col, columns_col, values_col):
        try:
            # Buang baris yang index/column-nya kosong (setelah cleaning harusnya tidak ada)
            sub = work[[index_col, columns_col, values_col]].dropna()
            if sub.empty:
                return pd.DataFrame()
            # Cek minimal ada 1 nilai unik di index & columns
            if sub[index_col].nunique() == 0 or sub[columns_col].nunique() == 0:
                return pd.DataFrame()
            return pd.crosstab(
                sub[index_col],
                sub[columns_col],
                values=sub[values_col],
                aggfunc="sum",
                fill_value=0,
            )
        except (TypeError, ValueError, KeyError):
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
        return

    st.markdown("#### 👫 Gender × Brand (Jumlah Bungkus)")
    if not gender_brand.empty:
        st.dataframe(gender_brand, use_container_width=True)
        st.bar_chart(gender_brand.T, use_container_width=True)

    st.markdown("#### 🎂 Range Umur × Brand (Jumlah Bungkus)")
    if not umur_brand.empty:
        st.dataframe(umur_brand, use_container_width=True)
        st.bar_chart(umur_brand.T, use_container_width=True)

    st.markdown("#### 🏙️ Kota × Brand (Jumlah Bungkus)")
    if not kota_brand.empty:
        st.dataframe(kota_brand, use_container_width=True)
        st.bar_chart(kota_brand.T, use_container_width=True)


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
        use_container_width=True, hide_index=True,
    )

    # Bar chart market share
    st.markdown("#### 📊 Market Share Internal (%)")
    chart_data = df_brand.set_index("Brand_Rokok")["Market_Share_%"]
    st.bar_chart(chart_data, use_container_width=True)

    # Dead stock
    st.markdown("#### 💀 Brand Tidak Pernah Terjual / Sangat Rendah")
    df_dead = df_brand[df_brand["Total_Bungkus"] <= 5]
    if df_dead.empty:
        st.success("✅ Semua brand terjual dalam jumlah wajar.")
    else:
        _render_toggle_table(
            df_dead, "eval_adv_tbl_dead_brand",
            "Tabel Brand Dead Stock",
            use_container_width=True, hide_index=True,
        )

    # BUMO analysis
    st.markdown("#### 🔄 Analisis Rokok Asal BUMO")
    df_bumo = build_bumo_analysis(df_sales)
    if df_bumo.empty:
        st.info("Kolom `Rokok_Asal_BUMO` kosong / tidak tersedia.")
    else:
        _render_toggle_table(
            df_bumo, "eval_adv_tbl_bumo",
            "Tabel Analisis BUMO",
            use_container_width=True, hide_index=True,
        )


# ---------------------------------------------------------------------------
# POIN 10 — EXPORT EXCEL MULTI-SHEET
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner="Menyiapkan file Excel...")
def _build_excel_bytes(
    df_sales_signature: str,
    start_date_str: str,
    end_date_str: str,
) -> bytes:
    """Build Excel multi-sheet dari data. Cache by signature agar tidak rebuild tiap klik."""
    from reportspg import load_database

    df_raw = load_database()
    start = pd.to_datetime(start_date_str).date()
    end = pd.to_datetime(end_date_str).date()
    df_sales = _prepare_period(df_raw, start, end)

    if df_sales.empty:
        return b""

    sheets = {}
    # Sheet 1: Raw data
    sheets["Raw_Penjualan"] = df_sales.drop(
        columns=["Waktu_Dt", "Tanggal_Date"], errors="ignore",
    )
    # Sheet 2: Productivity
    df_prod = build_productivity_report(df_sales)
    if not df_prod.empty:
        sheets["Productivity"] = df_prod
    # Sheet 3: Target per SPG
    df_target = build_target_per_spg(df_sales, start, end)
    if not df_target.empty:
        sheets["Target_per_SPG"] = df_target
    # Sheet 4: Trend
    df_trend = build_trend_daily(df_sales)
    if not df_trend.empty:
        sheets["Trend_Harian"] = df_trend
    # Sheet 5: Brand performance
    df_brand = build_brand_performance(df_sales)
    if not df_brand.empty:
        sheets["Brand_Performance"] = df_brand
    # Sheet 6: BUMO
    df_bumo = build_bumo_analysis(df_sales)
    if not df_bumo.empty:
        sheets["Analisis_BUMO"] = df_bumo
    # Sheet 7-9: Cross-tab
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
        "Raw, Productivity, Target, Trend, Brand, BUMO, dan Cross-tab demografi."
    )

    if df_sales is None or df_sales.empty:
        st.info("Tidak ada data untuk diexport pada rentang tanggal ini.")
        return

    # Signature untuk cache key (mtime + row count + range)
    try:
        from reportspg import DB_FILE
        import os
        mtime = os.stat(DB_FILE).st_mtime_ns if os.path.exists(DB_FILE) else 0
    except Exception:
        mtime = 0
    signature = f"{mtime}_{len(df_sales)}_{start_date}_{end_date}"

    if st.button("🛠️ Siapkan File Excel", key="btn_prepare_excel_adv"):
        with st.spinner("Membangun file Excel..."):
            excel_bytes = _build_excel_bytes(signature, str(start_date), str(end_date))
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
            use_container_width=True,
            key="btn_download_excel_adv",
        )


# ---------------------------------------------------------------------------
# ENTRY POINT
# ---------------------------------------------------------------------------
def render_evaluation_advanced():
    st.markdown("## 📊 Evaluasi Lanjutan")
    st.caption(
        "Report lanjutan: Productivity, Target per SPG, Heatmap, Tren, "
        "Cross-tab Demografi, Brand Performance, dan Export Excel."
    )

    today = (datetime.utcnow() + WIB_OFFSET).date()
    st.session_state.setdefault("eval_adv_start", today - timedelta(days=29))
    st.session_state.setdefault("eval_adv_end", today)
    c1, c2 = st.columns(2)
    with c1:
        start_date = st.date_input("Dari", key="eval_adv_start")
    with c2:
        end_date = st.date_input("Sampai", key="eval_adv_end")

    if start_date > end_date:
        st.warning("Tanggal mulai harus ≤ tanggal akhir.")
        return

    try:
        from reportspg import load_database
        df_raw = load_database()
    except Exception as exc:
        st.error(f"Gagal memuat database: {exc}")
        return

    if df_raw is None or df_raw.empty:
        st.info("Belum ada data penjualan di database.")
        return

    df_sales = _prepare_period(df_raw, start_date, end_date)

    tab_prod, tab_target, tab_heatmap, tab_trend, tab_demo, tab_brand, tab_export = st.tabs([
        "⚡ Productivity",
        "🎯 Target per SPG",
        "🗺️ Heatmap",
        "📈 Tren",
        "👥 Demografi × Brand",
        "🚬 Brand Performance",
        "📥 Export Excel",
    ])
    with tab_prod:
        render_productivity_report(df_sales)
    with tab_target:
        render_target_per_spg(df_sales, start_date, end_date)
    with tab_heatmap:
        render_heatmap(df_sales)
    with tab_trend:
        render_trend_comparison(df_sales)
    with tab_demo:
        render_demografi_crosstab(df_sales)
    with tab_brand:
        render_brand_performance(df_sales)
    with tab_export:
        render_export_excel(df_sales, start_date, end_date)

    st.markdown("---")
    if st.button("⬅️ Kembali ke Dashboard", key="btn_back_eval_adv"):
        st.session_state["admin_view"] = "Dashboard"
        st.rerun()


if __name__ == "__main__":
    render_evaluation_advanced()
