"""Edit & upload hasil query SQL Editor (tabel app_entries) langsung ke aplikasi.

Alur:
  1. Isi kolom `data` dibuka menjadi kolom biasa (Waktu, Nama_SPG, Warkop_LKK, dst)
     sehingga bisa diedit di tabel, lalu hasil editnya bisa diunduh lagi sebagai CSV.
  2. Hasil edit diperiksa dengan parser yang sama seperti menu Upload Data
     "Upload CSV from Supabase".
  3. Dua mode simpan:
       - Ganti data lama yang mirip (default): baris lama dengan Transaction_ID yang sama,
         atau tanggal + Nama_SPG (penjualan) / Nama_Supervisi (supervisi) + LKK yang sama,
         dihapus lalu diganti baris baru.
       - Hanya tambah baris baru: perilaku lama, data yang sudah ada dilewati.
"""
from __future__ import annotations

import hashlib
import json
from io import BytesIO

import pandas as pd

from import_rekap_excel import (
    _FIX_LABEL,
    _upload_and_parse,
    SALES_KEY,
    SALES_SHEET,
    SUPERVISI_KEY,
    SUPERVISI_SHEET,
    _norm_cell,
    _read_entry_data,
    _render_preview_and_import,
    _row_keys,
    _valid_ids,
    parse_supabase_csv,
    read_existing_raw,
)

META_COLUMNS = ["id", "entry_type", "created_at"]
LOCKED_COLUMNS = META_COLUMNS + ["Transaction_ID"]
_EMPTY_NAMES = {"", "-"}


# --------------------------------------------------------------------------
# Hasil query <-> tabel yang bisa diedit
# --------------------------------------------------------------------------
def _cell_text(value) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def flatten_entries(frame: pd.DataFrame) -> tuple[pd.DataFrame, list[set]]:
    """Buka kolom `data` menjadi kolom biasa. Kembalikan (tabel teks, kunci asli per baris)."""
    records, original_keys, data_columns = [], [], []
    for pos, (_, row) in enumerate(frame.iterrows(), start=1):
        raw = row["data"]
        try:
            obj = raw if isinstance(raw, dict) else _read_entry_data(raw)
        except (ValueError, SyntaxError, MemoryError) as exc:
            raise ValueError(f"Baris {pos}: kolom data tidak dapat dibaca ({exc}).") from exc
        item = {c: _cell_text(row[c]) if c in frame.columns else "" for c in META_COLUMNS}
        keys = set()
        for key, value in obj.items():
            key = str(key)
            if key in META_COLUMNS:
                continue
            keys.add(key)
            if key not in data_columns:
                data_columns.append(key)
            item[key] = _cell_text(value)
        records.append(item)
        original_keys.append(keys)
    flat = pd.DataFrame(records, columns=META_COLUMNS + data_columns).fillna("")
    return flat.astype(str), original_keys


def rebuild_entries(edited: pd.DataFrame, original_keys: list[set]) -> pd.DataFrame:
    """Kembalikan tabel hasil edit ke bentuk ekspor Supabase (id, entry_type, created_at, data)."""
    rows = []
    for pos, (_, row) in enumerate(edited.reset_index(drop=True).iterrows()):
        data = {}
        for column in edited.columns:
            if column in META_COLUMNS:
                continue
            text = _cell_text(row[column]).strip()
            if text == "" and column not in original_keys[pos]:
                continue
            data[column] = text if text != "" else None
        rows.append({
            "id": _cell_text(row["id"]),
            "entry_type": _cell_text(row["entry_type"]),
            "created_at": _cell_text(row["created_at"]),
            "data": json.dumps(data, ensure_ascii=False),
        })
    return pd.DataFrame(rows, columns=META_COLUMNS + ["data"])


def entries_to_csv_bytes(entries: pd.DataFrame) -> bytes:
    return entries.to_csv(index=False).encode("utf-8-sig")


# --------------------------------------------------------------------------
# Rencana ganti data lama
# --------------------------------------------------------------------------
def _column(frame: pd.DataFrame, name: str) -> pd.Series:
    if name in frame.columns:
        return frame[name]
    return pd.Series([""] * len(frame), index=frame.index, dtype=object)


def _group_keys(frame: pd.DataFrame, name_col: str, with_lkk: bool) -> list[tuple]:
    day = _column(frame, "Waktu").map(_norm_cell).str[:10].tolist()
    name = _column(frame, name_col).map(_norm_cell).tolist()
    lkk = (
        _column(frame, "Warkop_LKK").map(_norm_cell).tolist()
        if with_lkk else [""] * len(frame)
    )
    return list(zip(day, name, lkk))


def dedupe_incoming(frame: pd.DataFrame, key_columns: list[str]) -> pd.DataFrame:
    keys = _row_keys(frame, key_columns)
    last = {key: pos for pos, key in enumerate(keys)}  # duplikat: pertahankan yang terakhir
    return frame.iloc[sorted(last.values())]


def find_replace_positions(
    existing_raw: pd.DataFrame, incoming: pd.DataFrame, name_col: str, with_lkk: bool
) -> list[int]:
    """Posisi baris lama yang harus diganti oleh `incoming`.

    Cocok bila Transaction_ID sama, atau tanggal + nama (SPG/Supervisi) [+ LKK] sama.
    """
    if existing_raw is None or existing_raw.empty or incoming is None or incoming.empty:
        return []
    incoming_ids = {i for i in _valid_ids(incoming) if i}
    incoming_groups = {
        g for g in _group_keys(incoming, name_col, with_lkk)
        if g[0] and g[1] not in _EMPTY_NAMES
    }
    existing_ids = _valid_ids(existing_raw)
    existing_groups = _group_keys(existing_raw, name_col, with_lkk)
    return [
        pos
        for pos, (tid, group) in enumerate(zip(existing_ids, existing_groups))
        if (tid is not None and tid in incoming_ids) or group in incoming_groups
    ]


def _render_replace_preview_and_import(
    st, parsed, notes, *, sales_path, sales_columns, supervisi_path, supervisi_columns,
    replace_atomic, button_key, with_lkk,
) -> None:
    targets = {
        SALES_SHEET: ("📊 Penjualan SPG", sales_path, sales_columns, SALES_KEY, "Nama_SPG"),
        SUPERVISI_SHEET: ("🧾 Kontak Supervisi", supervisi_path, supervisi_columns,
                          SUPERVISI_KEY, "Nama_Supervisi"),
    }
    for note in notes:
        st.info(note)

    plans: dict[str, pd.DataFrame] = {}
    any_errors = False
    for sheet, (label, path, _columns, key_cols, name_col) in targets.items():
        result = parsed[sheet]
        st.markdown(f"#### {label}")
        if not result.present:
            st.caption("Tidak ada data jenis ini di hasil — dilewati.")
            continue
        if result.errors:
            any_errors = True
            st.error(
                f"{len(result.errors):,} masalah ditemukan pada data {label}. "
                "Perbaiki di tabel edit di atas; tidak ada data yang disimpan."
            )
            st.dataframe(pd.DataFrame(result.errors).head(200), width="stretch", hide_index=True)
            continue

        incoming = dedupe_incoming(result.frame, key_cols)
        existing_raw = read_existing_raw(path)
        positions = find_replace_positions(existing_raw, incoming, name_col, with_lkk)
        total_after = len(existing_raw) - len(positions) + len(incoming)

        c1, c2, c3 = st.columns(3)
        c1.metric("Baris dari hasil/edit", f"{len(incoming):,}")
        c2.metric("Data lama yang diganti", f"{len(positions):,}")
        c3.metric("Total baris setelah simpan", f"{total_after:,}")
        for warning in result.warnings:
            st.warning(warning)
        if positions:
            with st.expander(f"Lihat {len(positions):,} data lama yang akan diganti"):
                shown = [c for c in (
                    "Waktu", "Promotor", name_col, "Warkop_LKK", "Brand_Rokok",
                    "Nama_Konsumen", "Jumlah_Bungkus", "Jumlah_Kontak_Manual",
                ) if c in existing_raw.columns]
                st.dataframe(existing_raw.iloc[positions][shown].head(100),
                             width="stretch", hide_index=True)
        else:
            st.caption("Tidak ada data lama yang cocok — semua baris ditambahkan sebagai data baru.")
        plans[sheet] = incoming

    if any_errors:
        return
    if not plans:
        st.info("Tidak ada data untuk disimpan.")
        return

    if st.button("💾 Simpan & Ganti Data Lama", type="primary", key=button_key):
        summary = []
        try:
            for sheet, incoming in plans.items():
                label, path, columns, _key_cols, name_col = targets[sheet]

                def finder(existing_raw, inc, _name=name_col):
                    return find_replace_positions(existing_raw, inc, _name, with_lkk)

                replaced = replace_atomic(incoming, path, columns, finder)
                summary.append(
                    f"{label}: {replaced:,} baris lama diganti, {len(incoming):,} baris disimpan"
                )
        except (OSError, RuntimeError, ValueError) as exc:
            done = "; ".join(summary) or "belum ada"
            st.error(f"Penyimpanan berhenti: {exc}. Sudah tersimpan sebelum error: {done}.")
            return
        st.success("✅ Selesai — " + "; ".join(summary))
        st.caption("Backup CSV sebelum diganti tersimpan otomatis (`*.pre_import_*.bak`).")


# --------------------------------------------------------------------------
# UI utama
# --------------------------------------------------------------------------
def render_import_supabase_frame(
    frame: pd.DataFrame,
    *,
    key_prefix: str,
    truncated: bool = False,
    sales_path,
    sales_columns,
    supervisi_path,
    supervisi_columns,
    import_atomic,
    replace_atomic,
    parse_waktu,
) -> None:
    import streamlit as st

    missing = [c for c in ("entry_type", "data") if c not in frame.columns]
    if missing:
        st.info(
            "Edit & upload tersedia jika hasil query memuat kolom `entry_type` dan `data` "
            "(contoh: `SELECT id, entry_type, created_at, data FROM public.app_entries ...`). "
            f"Kolom yang belum ada: {', '.join(missing)}."
        )
        return
    if frame.empty:
        st.info("Hasil query kosong, tidak ada data untuk diedit atau diupload.")
        return
    if truncated:
        st.warning("Hasil dibatasi 1.000 baris, hanya baris yang tampil yang diedit/diupload.")

    try:
        flat, original_keys = flatten_entries(frame)
    except ValueError as exc:
        st.error(str(exc))
        return

    st.markdown("##### ✏️ Edit data (opsional)")
    st.caption(
        "Klik sel untuk mengubah isinya. Kolom `id`, `entry_type`, `created_at`, dan "
        "`Transaction_ID` dikunci. Perubahan dipakai saat upload di bawah dan bisa diunduh sebagai CSV."
    )
    digest = hashlib.md5(flat.to_csv(index=False).encode("utf-8")).hexdigest()[:10]
    edited = st.data_editor(
        flat,
        key=f"{key_prefix}_editor_{digest}",
        disabled=[c for c in LOCKED_COLUMNS if c in flat.columns],
        num_rows="fixed",
        hide_index=True,
        width="stretch",
    )
    try:
        changed = int((edited.fillna("").astype(str).values != flat.values).sum())
    except ValueError:
        changed = 0
    st.caption(f"Sel yang diubah: {changed:,}")

    entries = rebuild_entries(edited, original_keys)
    csv_bytes = entries_to_csv_bytes(entries)
    st.download_button(
        "⬇️ Unduh hasil edit (CSV)",
        data=csv_bytes,
        file_name=f"supabase-query-diedit-{key_prefix}.csv",
        mime="text/csv",
        key=f"{key_prefix}_download_edited",
    )

    st.markdown("##### ☁️ Simpan ke aplikasi")
    st.caption(
        "Baris `spg_sale` masuk ke data penjualan, `supervisor_report` ke kontak supervisi."
    )
    mode = st.radio(
        "Jika data yang mirip sudah ada di aplikasi",
        options=["Ganti data lama dengan data baru", "Lewati (hanya tambah baris baru)"],
        key=f"{key_prefix}_mode",
        horizontal=True,
    )
    replace_mode = mode.startswith("Ganti")
    with_lkk = True
    if replace_mode:
        with_lkk = st.checkbox(
            "Cocokkan juga nama LKK/Warkop (disarankan)",
            value=True,
            key=f"{key_prefix}_with_lkk",
            help=(
                "Data lama dianggap mirip bila Transaction_ID sama, atau tanggal + Nama_SPG "
                "(penjualan) / Nama_Supervisi (supervisi) + LKK yang sama. Matikan hanya jika "
                "satu orang hanya bertugas di satu LKK per hari."
            ),
        )
    use_id = st.checkbox(
        "Pakai kolom `id` sebagai Transaction_ID (bila data tidak memuat Transaction_ID)",
        value=True,
        key=f"{key_prefix}_use_id",
    )
    fix_zero = st.checkbox(_FIX_LABEL, value=True, key=f"{key_prefix}_fix_zero")

    try:
        parsed, notes = parse_supabase_csv(
            BytesIO(csv_bytes),
            sales_columns=sales_columns,
            supervisi_columns=supervisi_columns,
            parse_waktu=parse_waktu,
            fix_phone_zero=fix_zero,
            use_csv_id=use_id,
        )
    except ValueError as exc:
        st.error(str(exc))
        return

    common = dict(
        sales_path=sales_path,
        sales_columns=sales_columns,
        supervisi_path=supervisi_path,
        supervisi_columns=supervisi_columns,
    )
    if replace_mode:
        _render_replace_preview_and_import(
            st, parsed, notes, replace_atomic=replace_atomic,
            button_key=f"btn_{key_prefix}_replace", with_lkk=with_lkk, **common,
        )
    else:
        _render_preview_and_import(
            st, parsed, notes, import_atomic=import_atomic,
            button_key=f"btn_{key_prefix}", kind=key_prefix, **common,
        )


# --------------------------------------------------------------------------
# Menu "Upload CSV from Supabase" dengan pilihan tambah / timpa
# --------------------------------------------------------------------------
MODE_OVERWRITE = "Timpa Seluruh Data Lama"  # sama dengan mode di import_transactions_atomic
_MODE_ADD_LABEL = "Tambahkan data yang belum ada"
_MODE_OVERWRITE_LABEL = "Timpa semua data di aplikasi"


def _render_overwrite_preview_and_import(
    st, parsed, notes, *, sales_path, sales_columns, supervisi_path, supervisi_columns,
    import_atomic, button_key, kind,
) -> None:
    targets = {
        SALES_SHEET: ("📊 Penjualan SPG", sales_path, sales_columns, SALES_KEY),
        SUPERVISI_SHEET: ("🧾 Kontak Supervisi", supervisi_path, supervisi_columns, SUPERVISI_KEY),
    }
    for note in notes:
        st.info(note)

    plans: dict[str, pd.DataFrame] = {}
    any_errors = False
    for sheet, (label, path, _columns, key_cols) in targets.items():
        result = parsed[sheet]
        st.markdown(f"#### {label}")
        if not result.present:
            st.caption("Tidak ada data jenis ini di file — data di aplikasi untuk jenis ini TIDAK diubah.")
            continue
        if result.errors:
            any_errors = True
            st.error(
                f"{len(result.errors):,} masalah ditemukan pada data {label}. "
                "Perbaiki file lalu unggah ulang; tidak ada data yang diubah."
            )
            st.dataframe(pd.DataFrame(result.errors).head(200), width="stretch", hide_index=True)
            if len(result.errors) > 200:
                st.caption(f"Menampilkan 200 dari {len(result.errors):,} masalah.")
            continue

        incoming = dedupe_incoming(result.frame, key_cols)
        existing_count = len(read_existing_raw(path))
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Baris di file", f"{len(result.frame):,}")
        c2.metric("Duplikat dalam file", f"{len(result.frame) - len(incoming):,}")
        c3.metric("Data lama (dihapus)", f"{existing_count:,}")
        c4.metric("Total setelah ditimpa", f"{len(incoming):,}")
        if len(incoming) < existing_count:
            st.warning(
                f"Jumlah data {label} di aplikasi akan BERKURANG "
                f"{existing_count - len(incoming):,} baris."
            )
        for warning in result.warnings:
            st.warning(warning)
        st.caption(f"Rentang waktu data baru: {incoming['Waktu'].min()} → {incoming['Waktu'].max()}")
        st.dataframe(incoming.head(20), width="stretch", hide_index=True)
        plans[sheet] = incoming

    if any_errors:
        return
    if not plans:
        st.info("Tidak ada data untuk disimpan.")
        return

    st.error(
        "Mode ini menghapus SELURUH data lama pada jenis data di atas, lalu menggantinya "
        "dengan isi file. Backup CSV otomatis dibuat sebelum menimpa."
    )
    confirmed = st.checkbox(
        "Saya mengerti dan ingin menimpa semua data di atas.",
        key=f"{button_key}_confirm",
    )
    if st.button("⚠️ Timpa Semua Data di Aplikasi", type="primary", key=button_key, disabled=not confirmed):
        summary = []
        try:
            for sheet, incoming in plans.items():
                label, path, columns, key_cols = targets[sheet]
                import_atomic(incoming, MODE_OVERWRITE, path, columns, key_cols)
                summary.append(f"{label}: {len(incoming):,} baris")
        except (OSError, RuntimeError, ValueError) as exc:
            done = "; ".join(summary) or "belum ada"
            st.error(f"Penimpaan berhenti: {exc}. Sudah tertimpa sebelum error: {done}.")
            return
        st.session_state.pop(f"_{kind}_cache_key", None)
        st.success("✅ Data ditimpa — " + "; ".join(summary))
        st.caption("Backup CSV sebelum menimpa tersimpan otomatis (`*.pre_import_*.bak`).")


def render_import_supabase_csv_with_mode(
    *, sales_path, sales_columns, supervisi_path, supervisi_columns, import_atomic, parse_waktu,
) -> None:
    """Menu Upload CSV from Supabase: pilih tambah data baru saja atau timpa semua data."""
    import streamlit as st

    kind = "import_supabase_csv"
    st.markdown("### ☁️ Upload CSV from Supabase")
    st.caption(
        "Unggah hasil ekspor tabel `app_entries` dari Supabase (kolom `id, entry_type, created_at, data`). "
        "Baris `spg_sale` masuk ke data penjualan, `supervisor_report` ke kontak supervisi."
    )
    mode = st.radio(
        "Mode upload",
        options=[_MODE_ADD_LABEL, _MODE_OVERWRITE_LABEL],
        key="admin_import_supabase_csv_mode",
        horizontal=True,
        help=(
            "Tambahkan: hanya baris baru yang masuk, data lama tidak diubah. "
            "Timpa: seluruh data lama (hanya untuk jenis data yang ada di file) dihapus dan "
            "diganti isi file."
        ),
    )
    overwrite = mode == _MODE_OVERWRITE_LABEL
    if overwrite:
        st.warning("Mode timpa menggantikan seluruh data lama di aplikasi dengan isi file CSV.")
    else:
        st.caption("Data lama hanya dilengkapi Transaction_ID-nya, tidak dihapus.")

    use_id = st.checkbox(
        "Pakai kolom `id` CSV sebagai Transaction_ID (bila data tidak memuat Transaction_ID)",
        value=True, key="admin_import_supabase_csv_use_id",
    )
    got = _upload_and_parse(
        st, kind=kind, file_type="csv", picker_label="Pilih file CSV Supabase (.csv)",
        fix_label=_FIX_LABEL, parse_fn=parse_supabase_csv, cache_extra=(use_id,), use_csv_id=use_id,
        sales_columns=sales_columns, supervisi_columns=supervisi_columns, parse_waktu=parse_waktu,
    )
    if not got:
        return
    common = dict(
        sales_path=sales_path, sales_columns=sales_columns,
        supervisi_path=supervisi_path, supervisi_columns=supervisi_columns,
        import_atomic=import_atomic,
    )
    if overwrite:
        _render_overwrite_preview_and_import(
            st, *got, button_key="btn_import_supabase_csv_overwrite", kind=kind, **common,
        )
    else:
        _render_preview_and_import(
            st, *got, button_key="btn_import_supabase_csv", kind=kind, **common,
        )
