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
