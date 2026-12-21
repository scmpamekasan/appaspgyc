"""Import rekap lengkap (Excel) dan CSV jurnal Supabase ke database lokal Ayu Agency.

Satu file Excel berisi dua sheet:
  - Rekap_Laporan_SPG       -> rekap_laporan_spg.csv        (penjualan SPG)
  - Rekap_Kontak_Supervisi  -> rekap_kontak_supervisi.csv   (kontak supervisi)

Logika inti (parse, validasi, rencana gabung) berupa fungsi murni tanpa Streamlit
supaya bisa diuji. `render_import_rekap_excel` adalah UI tab-nya.

Aturan impor:
  * Hanya MENAMBAH baris baru. Baris yang sudah ada di aplikasi dilewati
    (tidak menimpa, tidak menghapus apa pun).
  * Jika ada satu saja baris tidak valid di sheet mana pun, tidak ada yang diimpor.
  * Backup CSV lama dibuat otomatis oleh `import_transactions_atomic`.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass, field
from io import BytesIO
from typing import Callable

import pandas as pd

SALES_SHEET = "Rekap_Laporan_SPG"
SUPERVISI_SHEET = "Rekap_Kontak_Supervisi"
MODE_MERGE = "Gabungkan & Hapus Duplikat"

# Kunci duplikat: sama dengan menu Upload Data yang sudah ada.
SALES_KEY = [
    "Waktu", "Promotor", "Nama_SPG", "Warkop_LKK",
    "Brand_Rokok", "Nama_Konsumen", "Jumlah_Bungkus",
]
SUPERVISI_KEY = [
    "Waktu", "Promotor", "Kota_Kab", "Kecamatan",
    "Warkop_LKK", "Jumlah_Kontak_Manual",
]

_SALES_REQUIRED_TEXT = [
    "Promotor", "Nama_SPG", "Kota_Kab", "Kecamatan",
    "Warkop_LKK", "Brand_Rokok", "Nama_Konsumen",
]
_SUPERVISI_REQUIRED_TEXT = ["Promotor", "Kota_Kab", "Kecamatan", "Warkop_LKK"]
_SUPERVISI_FILL_DASH = ["Nama_Supervisi", "Plat_Mobil", "Alamat_Warkop"]
_SALES_OPTIONAL_INT = [
    "Target_SPG_Snapshot", "Target_Team_Snapshot",
    "Fee_SPG_Snapshot", "Fee_Supervisi_Snapshot",
]
_UUID_TEXT = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_LOST_ZERO_PHONE = re.compile(r"^8\d{8,11}$")  # 8xxxxxxxxx -> 08xxxxxxxxx
# Kotak kasar Indonesia, hanya untuk peringatan (bukan error).
_LAT_RANGE = (-11.5, 6.5)
_LON_RANGE = (94.5, 141.5)


@dataclass
class SheetParse:
    sheet: str
    present: bool = False
    frame: pd.DataFrame | None = None
    rows_in_file: int = 0
    errors: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class MergePlan:
    new_rows: pd.DataFrame
    rows_in_file: int
    in_file_duplicates: int
    already_in_db: int
    # posisi baris lama di CSV aplikasi -> Transaction_ID yang akan dilengkapi
    backfill: dict = field(default_factory=dict)

    @property
    def new_count(self) -> int:
        return len(self.new_rows)


# --------------------------------------------------------------------------
# Parse & validasi
# --------------------------------------------------------------------------
def _blank_to_na(series: pd.Series) -> pd.Series:
    text = series.astype(object).where(series.notna(), None)
    text = text.map(lambda v: v.strip() if isinstance(v, str) else v)
    return text.map(lambda v: None if v is None or v == "" else v)


def _err(errors: list[dict], index, column: str, message: str) -> None:
    errors.append({"Baris": int(index) + 2, "Kolom": column, "Masalah": message})


def _int_column(frame, column, errors, *, minimum, required) -> pd.Series:
    raw = pd.to_numeric(frame[column], errors="coerce")
    blank = frame[column].isna()
    bad = raw.isna() & ~blank
    for idx in frame.index[bad]:
        _err(errors, idx, column, f"Bukan angka: {frame.at[idx, column]!r}")
    if required:
        for idx in frame.index[blank]:
            _err(errors, idx, column, "Wajib diisi")
    present = raw.notna()
    fractional = present & (raw.mod(1) != 0)
    for idx in frame.index[fractional]:
        _err(errors, idx, column, f"Harus bilangan bulat: {raw.at[idx]}")
    too_small = present & (raw < minimum)
    for idx in frame.index[too_small]:
        _err(errors, idx, column, f"Minimal {minimum}: {raw.at[idx]:g}")
    return raw.round().astype("Int64")


def _float_column(frame, column, errors) -> pd.Series:
    raw = pd.to_numeric(frame[column], errors="coerce")
    bad = raw.isna() & frame[column].notna()
    for idx in frame.index[bad]:
        _err(errors, idx, column, f"Bukan angka: {frame.at[idx, column]!r}")
    return raw


def _normalize_waktu(frame, errors, parse_waktu) -> pd.Series:
    out = []
    for idx, value in frame["Waktu"].items():
        parsed = pd.NaT if value is None else parse_waktu(value)
        if pd.isna(parsed):
            _err(errors, idx, "Waktu", f"Format tidak valid: {value!r} (pakai YYYY-MM-DD HH:MM:SS)")
            out.append("")
        else:
            out.append(f"{parsed.strftime('%Y-%m-%d %H:%M:%S')} (WIB)")
    return pd.Series(out, index=frame.index, dtype=object)


def _clean_transaction_id(frame) -> pd.Series:
    """UUID valid dipertahankan; '-' / kosong / selain UUID dianggap data lama (kosong)."""
    def clean(value):
        text = "" if value is None else str(value).strip()
        return text.lower() if _UUID_TEXT.match(text) else None
    return frame["Transaction_ID"].map(clean).astype(object)


def _prepare(raw: pd.DataFrame, columns: list[str], result: SheetParse) -> pd.DataFrame | None:
    frame = raw.copy()
    frame.columns = [str(c).strip() for c in frame.columns]
    if "Usia" in frame.columns and "Range_Umur" not in frame.columns:
        frame = frame.rename(columns={"Usia": "Range_Umur"})
    frame = frame.dropna(how="all")  # indeks asli dipertahankan -> nomor baris Excel tetap benar
    result.rows_in_file = len(frame)

    required = [c for c in columns if c != "Transaction_ID"]
    missing = [c for c in required if c not in frame.columns]
    if missing:
        result.errors.append({"Baris": 1, "Kolom": ", ".join(missing),
                              "Masalah": "Kolom header tidak ditemukan di sheet"})
        return None
    extra = [c for c in frame.columns if c not in columns]
    if extra:
        result.warnings.append("Kolom tidak dikenal diabaikan: " + ", ".join(extra))
    if "Transaction_ID" not in frame.columns:
        frame["Transaction_ID"] = None
    frame = frame[columns].copy()
    for column in columns:
        frame[column] = _blank_to_na(frame[column])
    return frame


def _parse_sales(raw, columns, parse_waktu, fix_phone_zero) -> SheetParse:
    result = SheetParse(SALES_SHEET, present=True)
    frame = _prepare(raw, columns, result)
    if frame is None:
        return result
    errors = result.errors

    for column in _SALES_REQUIRED_TEXT:
        for idx in frame.index[frame[column].isna()]:
            _err(errors, idx, column, "Wajib diisi")
    frame["Waktu"] = _normalize_waktu(frame, errors, parse_waktu)
    frame["Jumlah_Bungkus"] = _int_column(frame, "Jumlah_Bungkus", errors, minimum=1, required=True)
    frame["Harga_Konsumen"] = _int_column(frame, "Harga_Konsumen", errors, minimum=0, required=True)
    frame["Omset_Rp"] = _int_column(frame, "Omset_Rp", errors, minimum=0, required=True)
    for column in _SALES_OPTIONAL_INT:
        if column in frame.columns:
            frame[column] = _int_column(frame, column, errors, minimum=0, required=False)
    frame["Latitude"] = _float_column(frame, "Latitude", errors)
    frame["Longitude"] = _float_column(frame, "Longitude", errors)
    frame["Transaction_ID"] = _clean_transaction_id(frame)

    # --- peringatan (tidak memblokir impor) ---
    mismatch = (frame["Jumlah_Bungkus"] * frame["Harga_Konsumen"] != frame["Omset_Rp"]).fillna(False)
    if mismatch.any():
        rows = ", ".join(str(i + 2) for i in frame.index[mismatch][:5])
        result.warnings.append(
            f"{int(mismatch.sum())} baris Omset_Rp ≠ Jumlah_Bungkus × Harga_Konsumen (baris: {rows}"
            f"{' …' if mismatch.sum() > 5 else ''}). Data tetap diimpor apa adanya."
        )
    odd_gender = ~frame["Gender"].isin(["L", "P"]) & frame["Gender"].notna()
    if odd_gender.any():
        result.warnings.append(f"{int(odd_gender.sum())} baris Gender bukan L/P.")
    no_age = frame["Range_Umur"].isna().sum()
    if no_age:
        result.warnings.append(f"{int(no_age)} baris Range_Umur kosong.")
    lat_bad = frame["Latitude"].notna() & ~frame["Latitude"].between(*_LAT_RANGE)
    lon_bad = frame["Longitude"].notna() & ~frame["Longitude"].between(*_LON_RANGE)
    if (lat_bad | lon_bad).any():
        result.warnings.append(
            f"{int((lat_bad | lon_bad).sum())} baris koordinat di luar wilayah Indonesia."
        )
    phone = frame["No_HP"].map(lambda v: re.sub(r"\.0+$", "", v) if isinstance(v, str) else v)
    lost_zero = phone.map(lambda v: isinstance(v, str) and bool(_LOST_ZERO_PHONE.match(v)))
    if lost_zero.any():
        if fix_phone_zero:
            phone = phone.where(~lost_zero, "0" + phone.astype(str))
            result.warnings.append(
                f"{int(lost_zero.sum())} nomor HP kehilangan angka 0 di depan dan sudah dipulihkan."
            )
        else:
            result.warnings.append(
                f"{int(lost_zero.sum())} nomor HP tampak kehilangan angka 0 di depan; dibiarkan apa adanya."
            )
    frame["No_HP"] = phone
    result.frame = frame
    return result


def _parse_supervisi(raw, columns, parse_waktu) -> SheetParse:
    result = SheetParse(SUPERVISI_SHEET, present=True)
    frame = _prepare(raw, columns, result)
    if frame is None:
        return result
    errors = result.errors

    for column in _SUPERVISI_REQUIRED_TEXT:
        for idx in frame.index[frame[column].isna()]:
            _err(errors, idx, column, "Wajib diisi")
    for column in _SUPERVISI_FILL_DASH:
        frame[column] = frame[column].fillna("-")
    frame["Waktu"] = _normalize_waktu(frame, errors, parse_waktu)
    frame["Jumlah_Kontak_Manual"] = _int_column(
        frame, "Jumlah_Kontak_Manual", errors, minimum=0, required=True
    )
    frame["Latitude"] = _float_column(frame, "Latitude", errors)
    frame["Longitude"] = _float_column(frame, "Longitude", errors)
    frame["Transaction_ID"] = _clean_transaction_id(frame)

    no_geo = (frame["Latitude"].isna() | frame["Longitude"].isna()).sum()
    if no_geo:
        result.warnings.append(f"{int(no_geo)} baris tanpa koordinat (Latitude/Longitude kosong).")
    result.frame = frame
    return result


def parse_rekap_workbook(
    source,
    *,
    sales_columns: list[str],
    supervisi_columns: list[str],
    parse_waktu: Callable,
    fix_phone_zero: bool = True,
) -> dict[str, SheetParse]:
    """Baca workbook; kembalikan hasil per sheet. Raise ValueError bila bukan format rekap."""
    try:
        workbook = pd.ExcelFile(source)
    except Exception as exc:  # file rusak / bukan xlsx
        raise ValueError(f"File Excel tidak dapat dibuka: {exc}") from exc

    lookup = {name.strip().casefold(): name for name in workbook.sheet_names}
    sales_name = lookup.get(SALES_SHEET.casefold())
    sup_name = lookup.get(SUPERVISI_SHEET.casefold())
    if not sales_name and not sup_name:
        raise ValueError(
            f"Sheet `{SALES_SHEET}` / `{SUPERVISI_SHEET}` tidak ditemukan. "
            f"Sheet di file: {', '.join(workbook.sheet_names)}"
        )

    results: dict[str, SheetParse] = {
        SALES_SHEET: SheetParse(SALES_SHEET),
        SUPERVISI_SHEET: SheetParse(SUPERVISI_SHEET),
    }
    if sales_name:
        raw = pd.read_excel(workbook, sheet_name=sales_name, dtype=str)
        results[SALES_SHEET] = _parse_sales(raw, sales_columns, parse_waktu, fix_phone_zero)
    if sup_name:
        raw = pd.read_excel(workbook, sheet_name=sup_name, dtype=str)
        results[SUPERVISI_SHEET] = _parse_supervisi(raw, supervisi_columns, parse_waktu)
    for result in results.values():
        result.errors.sort(key=lambda e: (e["Baris"], e["Kolom"]))
    return results


# --------------------------------------------------------------------------
# Parser CSV jurnal Supabase (tabel app_entries)
# --------------------------------------------------------------------------
ENTRY_SPG = "spg_sale"
ENTRY_SUPERVISI = "supervisor_report"


def _read_entry_data(cell) -> dict:
    """Kolom `data` bisa JSON valid atau repr dict Python (kutip tunggal, None)."""
    text = str(cell).strip()
    try:
        obj = json.loads(text)
    except ValueError:
        obj = ast.literal_eval(text)
    if not isinstance(obj, dict):
        raise ValueError("isi kolom data bukan object")
    return obj


def parse_supabase_csv(
    source,
    *,
    sales_columns: list[str],
    supervisi_columns: list[str],
    parse_waktu: Callable,
    fix_phone_zero: bool = True,
    use_csv_id: bool = True,
) -> tuple[dict[str, SheetParse], list[str]]:
    """Baca CSV ekspor app_entries (id, entry_type, created_at, data).

    Mengembalikan (hasil per dataset, catatan umum). Hanya entri insert yang dipakai.
    Transaction_ID diambil dari data["Transaction_ID"], lalu kolom `record_id`, lalu kolom
    `id` CSV (bila use_csv_id) — dipakai yang pertama berupa UUID valid.
    """
    try:
        raw = pd.read_csv(source, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    except Exception as exc:
        raise ValueError(f"File CSV tidak dapat dibaca: {exc}") from exc
    raw.columns = [str(c).strip() for c in raw.columns]
    missing = [c for c in ("entry_type", "data") if c not in raw.columns]
    if missing:
        raise ValueError(
            "Bukan CSV ekspor app_entries Supabase: kolom "
            + ", ".join(missing) + f" tidak ada. Kolom di file: {', '.join(raw.columns)}"
        )

    notes: list[str] = []
    if "operation" in raw.columns:
        op = raw["operation"].str.strip().str.casefold()
        skipped = ~op.isin(["", "insert"])
        if skipped.any():
            notes.append(
                f"{int(skipped.sum())} baris operasi update/delete dilewati; hanya insert yang diimpor."
            )
        raw = raw[~skipped]

    known = {ENTRY_SPG, ENTRY_SUPERVISI}
    kind = raw["entry_type"].str.strip()
    unknown = ~kind.isin(known)
    if unknown.any():
        names = ", ".join(sorted(set(kind[unknown])) or ["(kosong)"])
        notes.append(f"{int(unknown.sum())} baris entry_type tidak dikenal dilewati: {names}.")

    results = {
        SALES_SHEET: SheetParse(SALES_SHEET),
        SUPERVISI_SHEET: SheetParse(SUPERVISI_SHEET),
    }
    plan = {
        ENTRY_SPG: (SALES_SHEET, sales_columns, _parse_sales),
        ENTRY_SUPERVISI: (SUPERVISI_SHEET, supervisi_columns, _parse_supervisi),
    }
    for entry_type, (sheet, columns, parser) in plan.items():
        subset = raw[kind == entry_type]
        if subset.empty:
            continue
        records, bad_rows = [], []
        for idx, cell in subset["data"].items():
            try:
                obj = _read_entry_data(cell)
                if not _UUID_TEXT.match(str(obj.get("Transaction_ID") or "").strip()):
                    candidates = [subset.at[idx, "id"] if "id" in subset.columns else ""]
                    if "record_id" in subset.columns:
                        candidates.insert(0, subset.at[idx, "record_id"])
                    obj["Transaction_ID"] = next(
                        (str(c).strip() for c in candidates
                         if use_csv_id and _UUID_TEXT.match(str(c).strip())), None)
                records.append((idx, obj))
            except (ValueError, SyntaxError, MemoryError) as exc:
                bad_rows.append({"Baris": int(idx) + 2, "Kolom": "data",
                                 "Masalah": f"Tidak dapat dibaca: {exc}"})
        frame = pd.DataFrame([r for _, r in records], index=[i for i, _ in records])
        seen = set(frame.columns)
        absent = [c for c in columns if c not in seen and c != "Transaction_ID"]
        no_id = sum(1 for _, r in records if not r.get("Transaction_ID"))
        id_warning = (f"{no_id} baris tanpa Transaction_ID yang valid di CSV (disimpan tanpa ID)."
                      if no_id else None)
        for column in columns:
            if column not in frame.columns:
                frame[column] = None
        if "Usia" in frame.columns and "Range_Umur" not in seen:
            frame["Range_Umur"] = frame["Usia"]
        result = parser(frame, columns, parse_waktu, fix_phone_zero) if parser is _parse_sales \
            else parser(frame, columns, parse_waktu)
        result.errors = bad_rows + result.errors
        result.rows_in_file = len(subset)
        if id_warning:
            result.warnings.append(id_warning)
        if absent:
            result.warnings.append(
                "Kolom tidak ada di data Supabase (dikosongkan): " + ", ".join(absent)
            )
        results[sheet] = result
    if not any(r.present for r in results.values()):
        raise ValueError("Tidak ada baris spg_sale / supervisor_report (insert) di file CSV.")
    for result in results.values():
        result.errors.sort(key=lambda e: (e["Baris"], e["Kolom"]))
    return results, notes


# --------------------------------------------------------------------------
# Rencana gabung (baru vs sudah ada)
# --------------------------------------------------------------------------
def _norm_cell(value) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    text = re.sub(r"\s*\(WIB\)\s*$", "", str(value).strip(), flags=re.IGNORECASE)
    if re.fullmatch(r"-?\d+\.0+", text):
        text = text.split(".")[0]
    return text.casefold()


def _row_keys(frame: pd.DataFrame, key_columns: list[str]) -> list[tuple]:
    columns = []
    for column in key_columns:
        series = frame[column] if column in frame.columns else pd.Series([""] * len(frame), index=frame.index)
        values = series.map(_norm_cell)
        if column == "Waktu":
            values = values.str[:19]
        columns.append(values.tolist())
    return list(zip(*columns)) if columns else []


def _valid_ids(frame: pd.DataFrame) -> list[str | None]:
    if "Transaction_ID" not in frame.columns:
        return [None] * len(frame)
    out = []
    for value in frame["Transaction_ID"]:
        text = _norm_cell(value)
        out.append(text if _UUID_TEXT.match(text) else None)
    return out


def read_existing_raw(path: str) -> pd.DataFrame:
    if not os.path.exists(path):
        return pd.DataFrame()
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def plan_merge(incoming: pd.DataFrame, existing_raw: pd.DataFrame, key_columns: list[str]) -> MergePlan:
    """Pisahkan baris baru dari duplikat; catat data lama yang perlu dilengkapi Transaction_ID-nya."""
    total = len(incoming)
    keys = _row_keys(incoming, key_columns)
    last_position = {key: pos for pos, key in enumerate(keys)}  # duplikat: pertahankan yang terakhir
    keep = sorted(last_position.values())
    deduped = incoming.iloc[keep]
    in_file_dups = total - len(deduped)

    has_existing = len(existing_raw) > 0
    existing_keys = _row_keys(existing_raw, key_columns) if has_existing else []
    existing_ids_list = _valid_ids(existing_raw) if has_existing else []
    existing_ids = {i for i in existing_ids_list if i}
    key_set = set(existing_keys)
    legacy_positions: dict[tuple, list[int]] = {}
    for pos, (key, tid) in enumerate(zip(existing_keys, existing_ids_list)):
        if tid is None:
            legacy_positions.setdefault(key, []).append(pos)

    incoming_ids = _valid_ids(deduped)
    incoming_keys = [keys[pos] for pos in keep]
    is_existing, backfill = [], {}
    for tid, key in zip(incoming_ids, incoming_keys):
        if tid is not None and tid in existing_ids:
            is_existing.append(True)
        elif key in key_set:
            positions = legacy_positions.get(key, [])
            if tid is not None and len(positions) == 1 and positions[0] not in backfill:
                backfill[positions[0]] = tid  # baris lama tanpa ID, cocok persis satu
            is_existing.append(True)
        else:
            is_existing.append(False)
    mask = pd.Series(is_existing, index=deduped.index, dtype=bool)
    return MergePlan(
        new_rows=deduped[~mask].copy(),
        rows_in_file=total,
        in_file_duplicates=in_file_dups,
        already_in_db=int(mask.sum()),
        backfill=backfill,
    )


# --------------------------------------------------------------------------
# UI Streamlit
# --------------------------------------------------------------------------
def _render_preview_and_import(
    st, parsed, notes, *, sales_path, sales_columns, supervisi_path,
    supervisi_columns, import_atomic, button_key, kind,
) -> None:
    targets = {
        SALES_SHEET: ("📊 Penjualan SPG", sales_path, sales_columns, SALES_KEY),
        SUPERVISI_SHEET: ("🧾 Kontak Supervisi", supervisi_path, supervisi_columns, SUPERVISI_KEY),
    }
    for note in notes:
        st.info(note)
    plans: dict[str, MergePlan] = {}
    any_errors = False

    for sheet, (label, path, columns, key_cols) in targets.items():
        result = parsed[sheet]
        st.markdown(f"#### {label}")
        if not result.present:
            st.caption("Tidak ada data jenis ini di file — dilewati.")
            continue
        if result.errors:
            any_errors = True
            st.error(
                f"{len(result.errors):,} masalah ditemukan pada data {label}. "
                "Perbaiki file lalu unggah ulang; tidak ada data yang diimpor."
            )
            st.dataframe(pd.DataFrame(result.errors).head(200), width="stretch", hide_index=True)
            if len(result.errors) > 200:
                st.caption(f"Menampilkan 200 dari {len(result.errors):,} masalah.")
            continue

        plan = plan_merge(result.frame, read_existing_raw(path), key_cols)
        plans[sheet] = plan
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Baris di file", f"{plan.rows_in_file:,}")
        c2.metric("Duplikat dalam file", f"{plan.in_file_duplicates:,}")
        c3.metric("Sudah ada di aplikasi", f"{plan.already_in_db:,}")
        c4.metric("Baru ditambahkan", f"{plan.new_count:,}")
        if plan.backfill:
            st.caption(
                f"🆔 {len(plan.backfill):,} baris lama di aplikasi belum punya Transaction_ID "
                "dan cocok dengan file ini."
            )
        for warning in result.warnings:
            st.warning(warning)
        if plan.new_count:
            frame = plan.new_rows
            st.caption(f"Rentang waktu data baru: {frame['Waktu'].min()} → {frame['Waktu'].max()}")
            st.dataframe(frame.head(20), width="stretch", hide_index=True)
        else:
            st.success("Semua baris jenis ini sudah ada di aplikasi.")

    do_backfill = True
    if any(p.backfill for p in plans.values()):
        do_backfill = st.checkbox(
            "Lengkapi Transaction_ID pada data lama yang cocok (isi lain tidak diubah)",
            value=True, key=f"{button_key}_backfill",
        )
    to_import = {
        s: p for s, p in plans.items()
        if p.new_count or (do_backfill and p.backfill)
    }
    if any_errors:
        return
    if not to_import:
        st.info("Tidak ada data baru untuk diimpor.")
        return

    if st.button("💾 Import Data Baru ke Aplikasi", type="primary", key=button_key):
        summary = []
        try:
            for sheet in to_import:
                label, path, columns, key_cols = targets[sheet]
                # Hitung ulang tepat sebelum menulis: laporan live bisa masuk sejak pratinjau.
                fresh = plan_merge(parsed[sheet].frame, read_existing_raw(path), key_cols)
                parts = []
                if do_backfill and fresh.backfill:
                    typed = pd.read_csv(path)  # dtype sama dengan yang dibaca import_atomic
                    if len(typed) != len(read_existing_raw(path)):
                        raise RuntimeError("Isi file berubah saat dibaca; ulangi import.")
                    rows = typed.iloc[list(fresh.backfill)].copy()
                    rows["Transaction_ID"] = list(fresh.backfill.values())
                    import_atomic(rows, MODE_MERGE, path, columns, key_cols)
                    parts.append(f"ID dilengkapi {len(rows):,}")
                if fresh.new_count:
                    import_atomic(fresh.new_rows, MODE_MERGE, path, columns, key_cols)
                    parts.append(f"+{fresh.new_count:,} baris baru")
                summary.append(f"{label}: " + (", ".join(parts) or "tidak ada perubahan"))
        except (OSError, RuntimeError, ValueError) as exc:
            done = "; ".join(summary) or "belum ada"
            st.error(f"Impor berhenti: {exc}. Sudah masuk sebelum error: {done}.")
            return
        st.session_state.pop(f"_{kind}_cache_key", None)
        st.success("✅ Import selesai — " + "; ".join(summary))
        st.caption("Backup CSV sebelum impor tersimpan otomatis (`*.pre_import_*.bak`).")


def _upload_and_parse(st, *, kind, file_type, picker_label, fix_label, parse_fn, cache_extra=(), **parse_kwargs):
    """Uploader + checkbox + parsing ber-cache. Kembalikan (parsed, notes) atau None."""
    uploaded = st.file_uploader(picker_label, type=[file_type], key=f"admin_{kind}_file")
    if uploaded is None:
        st.info(f"Pilih file `.{file_type}` untuk melihat pratinjau sebelum data diimpor.")
        return None
    fix_zero = st.checkbox(fix_label, value=True, key=f"admin_{kind}_fix_zero")

    payload = uploaded.getvalue()
    cache_key = (hashlib.md5(payload).hexdigest(), fix_zero, tuple(cache_extra))
    state_key = f"_{kind}_cache_key"
    if st.session_state.get(state_key) != cache_key:
        try:
            with st.spinner("Membaca & memeriksa file…"):
                out = parse_fn(BytesIO(payload), fix_phone_zero=fix_zero, **parse_kwargs)
        except ValueError as exc:
            st.session_state.pop(state_key, None)
            st.error(str(exc))
            return None
        st.session_state[state_key] = cache_key
        st.session_state[f"_{kind}_parsed"] = out
    out = st.session_state[f"_{kind}_parsed"]
    return out if isinstance(out, tuple) else (out, [])


_FIX_LABEL = "Pulihkan angka 0 di depan No_HP yang hilang (8xxx → 08xxx)"


def render_import_rekap_excel(
    *, sales_path, sales_columns, supervisi_path, supervisi_columns, import_atomic, parse_waktu,
) -> None:
    import streamlit as st

    st.markdown("### 📦 Import Rekap Lengkap (Excel)")
    st.caption(
        f"Unggah satu file Excel berisi sheet `{SALES_SHEET}` dan/atau `{SUPERVISI_SHEET}` "
        "(format sama dengan rekap_semua_data.xlsx). Hanya baris baru yang ditambahkan; "
        "data yang sudah ada di aplikasi tidak diubah atau dihapus."
    )
    got = _upload_and_parse(
        st, kind="import_rekap", file_type="xlsx", picker_label="Pilih file rekap (.xlsx)",
        fix_label=_FIX_LABEL, parse_fn=parse_rekap_workbook,
        sales_columns=sales_columns, supervisi_columns=supervisi_columns, parse_waktu=parse_waktu,
    )
    if got:
        _render_preview_and_import(
            st, *got, sales_path=sales_path, sales_columns=sales_columns,
            supervisi_path=supervisi_path, supervisi_columns=supervisi_columns,
            import_atomic=import_atomic, button_key="btn_import_rekap_excel", kind="import_rekap",
        )


def render_import_supabase_csv(
    *, sales_path, sales_columns, supervisi_path, supervisi_columns, import_atomic, parse_waktu,
) -> None:
    import streamlit as st

    st.markdown("### ☁️ Upload CSV from Supabase")
    st.caption(
        "Unggah hasil ekspor tabel `app_entries` dari Supabase (kolom `id, entry_type, created_at, data`). "
        "Baris `spg_sale` masuk ke data penjualan, `supervisor_report` ke kontak supervisi. "
        "Hanya baris baru yang ditambahkan; data lama hanya dilengkapi Transaction_ID-nya, tidak dihapus."
    )
    use_id = st.checkbox(
        "Pakai kolom `id` CSV sebagai Transaction_ID (bila data tidak memuat Transaction_ID)",
        value=True, key="admin_import_supabase_csv_use_id",
    )
    got = _upload_and_parse(
        st, kind="import_supabase_csv", file_type="csv", picker_label="Pilih file CSV Supabase (.csv)",
        fix_label=_FIX_LABEL, parse_fn=parse_supabase_csv, cache_extra=(use_id,), use_csv_id=use_id,
        sales_columns=sales_columns, supervisi_columns=supervisi_columns, parse_waktu=parse_waktu,
    )
    if got:
        _render_preview_and_import(
            st, *got, sales_path=sales_path, sales_columns=sales_columns,
            supervisi_path=supervisi_path, supervisi_columns=supervisi_columns,
            import_atomic=import_atomic, button_key="btn_import_supabase_csv", kind="import_supabase_csv",
        )
