import hashlib
import json
import os
import re
import tempfile
from datetime import date, datetime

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

_ISO_DATE_PREFIX = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:([ T])(.*))?$")
_DISPLAY_DATE_PREFIX = re.compile(r"^(\d{2}-\d{2}-\d{4})(?:([ T])(.*))?$")


def _is_date_column(column) -> bool:
    normalized = str(column).strip().casefold().replace(" ", "_")
    return (
        "tanggal" in normalized
        or normalized.endswith("_date")
        or normalized in {"waktu", "created_at", "updated_at", "timestamp", "dibuat_pada"}
    )


def format_date_for_display(value):
    """Render ISO dates as DD-MM-YYYY without changing stored values."""
    if pd.isna(value):
        return value
    if isinstance(value, (datetime, date, pd.Timestamp)):
        formatted = value.strftime("%d-%m-%Y")
        if isinstance(value, datetime) and value.time() != datetime.min.time():
            formatted += value.strftime(" %H:%M:%S")
        return formatted
    if not isinstance(value, str):
        return value

    text = value.strip()
    match = _ISO_DATE_PREFIX.fullmatch(text)
    if not match:
        return value
    try:
        parsed = datetime.strptime(match.group(1), "%Y-%m-%d")
    except ValueError:
        return value
    suffix = match.group(3)
    if suffix is not None:
        suffix = " " + suffix if match.group(2) == "T" else match.group(2) + suffix
    return parsed.strftime("%d-%m-%Y") + (suffix or "")


def format_date_for_storage(value):
    """Normalize DD-MM-YYYY display dates back to ISO for persistence."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    match = _DISPLAY_DATE_PREFIX.fullmatch(text)
    if not match:
        return value
    try:
        parsed = datetime.strptime(match.group(1), "%d-%m-%Y")
    except ValueError:
        return value
    suffix = match.group(3)
    if suffix is not None:
        suffix = " " + suffix if match.group(2) == "T" else match.group(2) + suffix
    return parsed.strftime("%Y-%m-%d") + (suffix or "")


def format_dataframe_dates_for_display(dataframe):
    """Return a display-only copy with ISO date columns rendered day-first."""
    if not isinstance(dataframe, pd.DataFrame):
        return dataframe

    formatted = dataframe.copy()
    for column in formatted.columns:
        if _is_date_column(column):
            formatted[column] = formatted[column].map(format_date_for_display)
    return formatted


def format_dataframe_dates_for_storage(dataframe):
    """Return a copy with displayed DD-MM-YYYY date fields normalized to ISO."""
    if not isinstance(dataframe, pd.DataFrame):
        return dataframe

    normalized = dataframe.copy()
    for column in normalized.columns:
        if _is_date_column(column):
            normalized[column] = normalized[column].map(format_date_for_storage)
    return normalized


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
    text = str(value).strip()
    dayfirst = not bool(re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}", text))
    parsed = pd.to_datetime(value, dayfirst=dayfirst, errors="coerce")
    return None if pd.isna(parsed) else parsed.date()


# ===== dari operational_calendar.py =====
"""Periode operasional: Minggu sampai Sabtu, tujuh hari, tanpa ISO week."""
from datetime import date, timedelta
import pandas as pd


def operational_week(value):
    day = pd.Timestamp(value).date()
    start = day - timedelta(days=(day.weekday() + 1) % 7)
    end = start + timedelta(days=6)
    year = end.year
    first = date(year, 1, 1)
    first_saturday = first + timedelta(days=(5 - first.weekday()) % 7)
    number = 1 + (end - first_saturday).days // 7
    return start, end, year, number
