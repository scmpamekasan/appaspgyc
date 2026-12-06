import hashlib
import json
import os
import tempfile

import pandas as pd


DEFAULT_BRAND_NAMES = (
    "D.Super 12",
    "D.Super Kretek 12",
    "MLD Fresh Cola 16",
    "D.76 Apel 12",
    "D.76 Apel Royal 12",
    "Djarum 76 Aksara 12",
    "Black Matcha K12",
    "Black Matcha Siro 16",
    "Black Matcha Kuro 16",
    "Forte Fuji Apple 20",
    "Forte Hokkaido Melon 20",
    "LA Lights 16",
    "LA Ice 16",
    "LA Ice Purple Boost 16",
    "LA Ice Mangoboost 16",
    "LA Bold 16",
    "LA Bold 20",
    "LA Bold 16 - Venue Shamrock",
    "LA Bold 20 - Venue Shamrock",
)


def file_mtime(path: str) -> int:
    return os.stat(path).st_mtime_ns if os.path.exists(path) else 0


def write_atomically(path: str, writer) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    descriptor, temporary_path = tempfile.mkstemp(
        dir=directory,
        prefix=f".{os.path.basename(path)}.",
        suffix=os.path.splitext(path)[1] or ".tmp",
    )
    os.close(descriptor)
    try:
        writer(temporary_path)
        os.replace(temporary_path, path)
    finally:
        if os.path.exists(temporary_path):
            os.remove(temporary_path)


def write_json_atomic(path: str, data) -> None:
    def write(temporary_path):
        with open(temporary_path, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)

    write_atomically(path, write)


def write_dataframe_atomic(
    df: pd.DataFrame,
    path: str,
    sheet_name: str = "Sheet1",
) -> None:
    extension = os.path.splitext(path)[1].lower()
    if extension == ".csv":
        writer = lambda temporary_path: df.to_csv(temporary_path, index=False)
    elif extension == ".xlsx":
        writer = lambda temporary_path: df.to_excel(
            temporary_path,
            index=False,
            sheet_name=sheet_name,
        )
    else:
        raise ValueError(f"Format file tidak didukung untuk penulisan atomik: {extension}")
    write_atomically(path, writer)


def hash_pin(pin_plain: str) -> str:
    return hashlib.sha256(str(pin_plain or "").strip().encode("utf-8")).hexdigest()


def normalize_text(value):
    if pd.isna(value):
        return ""
    return str(value).strip()


def is_same_team_reference(team_cell, team_name):
    normalized_cell = " ".join(normalize_text(team_cell).casefold().split())
    normalized_team = " ".join(normalize_text(team_name).casefold().split())
    if not normalized_cell or normalized_cell in {"nan", "none"}:
        return False
    if normalized_cell == "-":
        return normalized_cell == normalized_team
    return normalized_cell == normalized_team


def named_column(frame, *names):
    normalized_names = {" ".join(name.casefold().split()) for name in names}
    for column in frame.columns:
        normalized_column = " ".join(str(column).strip().casefold().split())
        if normalized_column in normalized_names:
            return column
    return None


def location_columns(frame):
    city_column = next(
        (column for column in frame.columns if "kota" in str(column).casefold()),
        None,
    )
    district_column = next(
        (
            column
            for column in frame.columns
            if "kecamatan" in str(column).casefold()
        ),
        None,
    ) or named_column(frame, "sektor")
    return city_column, district_column


def parsed_schedule_date(value):
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else parsed.date()
