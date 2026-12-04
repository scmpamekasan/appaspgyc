import hashlib
import hmac
import json
import math
import os
import secrets
import tempfile
import uuid
from datetime import datetime, timedelta
from io import BytesIO

import pandas as pd
import requests
import streamlit as st


EVENT_DATA_FILE = "data_event.json"
PAYMENT_METHODS = ("Tunai", "QRIS")
CHANNELS = {
    "SPG Mobile": "mobile",
    "Booth": "booth",
}


def _now_wib() -> str:
    return (datetime.utcnow() + timedelta(hours=7)).strftime("%Y-%m-%d %H:%M:%S")


def _empty_store() -> dict:
    return {"version": 1, "events": []}


def reset_event_data(event: dict) -> None:
    identity = {
        key: event[key]
        for key in ("id", "name", "event_date", "created_at")
        if key in event
    }
    event.clear()
    event.update(
        {
            **identity,
            "status": "open",
            "brands": [],
            "merchandise": [],
            "bundles": [],
            "teams": [],
            "coaching_issues": [],
            "admin_cash_fund_additions": [],
        }
    )


def remove_event_from_store(store: dict, event_id: str) -> tuple[int, dict]:
    for index, event in enumerate(store.get("events", [])):
        if event.get("id") == event_id:
            return index, store["events"].pop(index)
    raise ValueError("Event tidak ditemukan.")


def load_event_store(path: str = EVENT_DATA_FILE) -> dict:
    if not os.path.exists(path):
        return _empty_store()
    try:
        with open(path, "r", encoding="utf-8") as file:
            store = json.load(file)
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("Data Event lokal tidak dapat dibaca.") from exc
    if (
        not isinstance(store, dict)
        or store.get("version") != 1
        or not isinstance(store.get("events"), list)
    ):
        raise RuntimeError("Format Data Event lokal tidak valid.")
    return store


def save_event_store(
    store: dict,
    backup_callback=None,
    path: str = EVENT_DATA_FILE,
) -> str | None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    descriptor, temporary_path = tempfile.mkstemp(
        dir=directory,
        prefix=f".{os.path.basename(path)}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(store, file, ensure_ascii=False, indent=2)
        os.replace(temporary_path, path)
    finally:
        if os.path.exists(temporary_path):
            os.remove(temporary_path)

    if backup_callback is None:
        return None
    try:
        backup_callback()
    except Exception as exc:
        return str(exc)
    return None


def backup_event_store_to_supabase(path: str = EVENT_DATA_FILE) -> None:
    supabase_url, supabase_key = _supabase_event_config()

    store = load_event_store(path)
    try:
        response = requests.post(
            f"{supabase_url}/rest/v1/app_event_backups",
            json={"data": store},
            headers={
                "apikey": supabase_key,
                "Authorization": f"Bearer {supabase_key}",
                "Content-Type": "application/json",
                "Prefer": "return=minimal",
            },
            timeout=(10, 30),
        )
        response.raise_for_status()
    except requests.HTTPError as exc:
        raise RuntimeError(
            f"Supabase Event backup mengembalikan HTTP {response.status_code}."
        ) from exc
    except requests.RequestException as exc:
        raise RuntimeError(
            "Tidak dapat menghubungi Supabase untuk backup Event."
        ) from exc


def _supabase_event_config() -> tuple[str, str]:
    try:
        supabase_url = st.secrets.get(
            "SUPABASE_URL", os.environ.get("SUPABASE_URL")
        )
        supabase_key = st.secrets.get(
            "SUPABASE_KEY", os.environ.get("SUPABASE_KEY")
        )
    except FileNotFoundError:
        supabase_url = os.environ.get("SUPABASE_URL")
        supabase_key = os.environ.get("SUPABASE_KEY")

    if not supabase_url or not supabase_key:
        raise RuntimeError(
            "Konfigurasi SUPABASE_URL dan SUPABASE_KEY belum tersedia."
        )

    return str(supabase_url).rstrip("/"), str(supabase_key)


def get_latest_event_backup() -> dict:
    supabase_url, supabase_key = _supabase_event_config()
    try:
        response = requests.get(
            f"{supabase_url}/rest/v1/app_event_backups",
            params={
                "select": "id,created_at,data",
                "order": "created_at.desc,id.desc",
                "limit": "1",
            },
            headers={
                "apikey": supabase_key,
                "Authorization": f"Bearer {supabase_key}",
            },
            timeout=(10, 30),
        )
        response.raise_for_status()
    except requests.HTTPError as exc:
        raise RuntimeError(
            f"Supabase Event load mengembalikan HTTP {response.status_code}."
        ) from exc
    except requests.RequestException as exc:
        raise RuntimeError(
            "Tidak dapat menghubungi Supabase untuk memuat backup Event."
        ) from exc

    try:
        backups = response.json()
    except ValueError as exc:
        raise RuntimeError("Supabase tidak mengembalikan JSON yang valid.") from exc
    if not isinstance(backups, list):
        raise RuntimeError("Format respons backup Event Supabase tidak valid.")
    if not backups:
        raise RuntimeError("Belum ada backup Event di Supabase.")
    backup = backups[0]
    if not isinstance(backup, dict):
        raise RuntimeError("Data backup Event Supabase tidak valid.")
    store = backup.get("data")
    if (
        not isinstance(store, dict)
        or store.get("version") != 1
        or not isinstance(store.get("events"), list)
        or any(not isinstance(event, dict) for event in store["events"])
    ):
        raise RuntimeError("Isi backup Event Supabase tidak valid.")
    return backup

def _pin_hash(pin: str) -> str:
    salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256", str(pin).encode("utf-8"), bytes.fromhex(salt), 200_000
    )
    return f"{salt}:{derived.hex()}"


def _team_pin_matches(team: dict, pin: str) -> bool:
    stored_hash = str(team.get("pin_hash") or "")
    try:
        salt, expected_hash = stored_hash.split(":", maxsplit=1)
        supplied_hash = hashlib.pbkdf2_hmac(
            "sha256", str(pin).encode("utf-8"), bytes.fromhex(salt), 200_000
        ).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(supplied_hash, expected_hash)


def _sku(kind: str, name: str) -> str:
    return f"{kind}:{name}"


def _clean_text(value) -> str:
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def _items_by_sku(event: dict) -> dict[str, dict]:
    items = {}
    for brand in event.get("brands", []):
        name = str(brand.get("name") or "").strip()
        if name:
            items[_sku("brand", name)] = {
                "kind": "brand",
                "name": name,
                "opening_stock": int(brand.get("opening_stock", 0)),
            }
    for item in event.get("merchandise", []):
        name = str(item.get("name") or "").strip()
        if name:
            items[_sku("merchandise", name)] = {
                "kind": "merchandise",
                "name": name,
                "opening_stock": int(item.get("opening_stock", 0)),
            }
    return items


def _team_issued_stock(team: dict) -> dict[str, int]:
    totals: dict[str, int] = {}
    for issue in team.get("stock_issues", []):
        sku = str(issue.get("sku") or "")
        totals[sku] = totals.get(sku, 0) + int(issue.get("quantity", 0))
    return totals


def _new_spg_record(name: str) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "name": name,
        "channel": "mobile",
        "stock_issues": [],
        "stock_returned": {},
        "stock_returned_current": {},
        "cash_float_issues": [],
        "cash_float_returned_total": 0,
        "requests": [],
        "sales": [],
        "sales_reports": [],
        "settlement": None,
    }


def _spg_records(team: dict) -> dict[str, dict]:
    records = team.setdefault("spg_records", {})
    for member in team.get("members", []):
        records.setdefault(member, _new_spg_record(member))
    return records


def _team_stock_returns(team: dict) -> dict[str, int]:
    returned = {
        str(sku): int(quantity)
        for sku, quantity in team.get("stock_returned", {}).items()
    }
    for record in team.get("spg_records", {}).values():
        for sku, quantity in record.get("stock_returned", {}).items():
            returned[sku] = returned.get(sku, 0) + int(quantity)
    return returned


def _team_cash_float_returns(team: dict) -> int:
    returned = int(
        team["cash_float_returned_total"]
        if team.get("cash_float_returned_total") is not None
        else (team.get("settlement") or {}).get("cash_float_returned", 0)
    )
    return returned + sum(
        int(record.get("cash_float_returned_total", 0))
        for record in team.get("spg_records", {}).values()
    )


def _team_issued_stock_breakdown(team: dict) -> dict[str, tuple[int, int]]:
    totals: dict[str, tuple[int, int]] = {}
    seen_skus = set()
    for issue in team.get("stock_issues", []):
        sku = str(issue.get("sku") or "")
        quantity = int(issue.get("quantity", 0))
        initial, additional = totals.get(sku, (0, 0))
        issue_kind = issue.get("kind")
        is_additional = issue_kind in {"topup", "additional"} or (
            issue_kind != "initial"
            and (bool(issue.get("request_id")) or sku in seen_skus)
        )
        totals[sku] = (
            (initial, additional + quantity)
            if is_additional
            else (initial + quantity, additional)
        )
        seen_skus.add(sku)
    return totals


def _legacy_team_sales_stock(team: dict, event: dict) -> dict[str, int]:
    brands = {
        str(item.get("name")): item
        for item in event.get("brands", [])
        if item.get("name")
    }
    bundles = {
        str(item.get("name")): item
        for item in event.get("bundles", [])
        if item.get("name")
    }
    totals: dict[str, int] = {}
    for sale in team.get("sales", []):
        quantity = int(sale.get("quantity", 0))
        if sale.get("product_kind") == "brand":
            sku = _sku("brand", str(sale.get("product_name") or ""))
            totals[sku] = totals.get(sku, 0) + quantity
        elif sale.get("product_kind") == "bundle":
            bundle = bundles.get(str(sale.get("product_name") or ""))
            if not bundle:
                continue
            for component in bundle.get("components", []):
                sku = str(component.get("sku") or "")
                used = quantity * int(component.get("quantity", 0))
                totals[sku] = totals.get(sku, 0) + used
    return totals


def _team_sales_reports(team: dict) -> list[dict]:
    reports = list(team.get("sales_reports", []))
    closing_report = team.get("closing_report")
    if closing_report:
        reports.append(closing_report)
    return reports


def _archive_closing_report(team: dict) -> None:
    report = team.pop("closing_report", None)
    if report:
        team.setdefault("sales_reports", []).append(report)


def _current_stock_returns(team: dict) -> dict[str, int]:
    return team.get("stock_returned_current") or (
        (team.get("settlement") or {}).get("stock_returned", {})
    )


def _available_stock_for_report(team: dict, event: dict) -> dict[str, int]:
    issued = _team_issued_stock(team)
    sold = _legacy_team_sales_stock(team, event)
    for report in team.get("sales_reports", []):
        for sku, quantity in report.get("sold_stock", {}).items():
            sold[sku] = sold.get(sku, 0) + int(quantity)
    returned = _team_stock_returns(team)
    return {
        sku: quantity - sold.get(sku, 0) - int(returned.get(sku, 0))
        for sku, quantity in issued.items()
    }


def _team_sales_stock(team: dict, event: dict) -> dict[str, int]:
    totals = _legacy_team_sales_stock(team, event)
    for report in _team_sales_reports(team):
        for sku, quantity in report.get("sold_stock", {}).items():
            totals[sku] = totals.get(sku, 0) + int(quantity)
    for record in team.get("spg_records", {}).values():
        for sku, quantity in _team_sales_stock(record, event).items():
            totals[sku] = totals.get(sku, 0) + quantity
    return totals


def _team_bundle_stock_consumption(team: dict, event: dict) -> dict[str, int]:
    bundles = {
        str(bundle.get("name") or ""): bundle
        for bundle in event.get("bundles", [])
    }
    consumption: dict[str, int] = {}

    def add_bundle_consumption(bundle_name: str, quantity: int) -> None:
        bundle = bundles.get(bundle_name)
        if not bundle:
            return
        for component in bundle.get("components", []):
            sku = str(component.get("sku") or "")
            component_quantity = int(component.get("quantity", 0))
            consumption[sku] = consumption.get(sku, 0) + (
                quantity * component_quantity
            )

    for sale in team.get("sales", []):
        if sale.get("product_kind") == "bundle":
            add_bundle_consumption(
                str(sale.get("product_name") or ""),
                int(sale.get("quantity", 0)),
            )
    for report in _team_sales_reports(team):
        for product in report.get("products", []):
            if product.get("kind") == "bundle":
                add_bundle_consumption(
                    str(product.get("name") or ""),
                    int(product.get("quantity", 0)),
                )
    return consumption


def _team_inventory_summary_rows(event: dict) -> list[dict]:
    rows = []
    item_lookup = _items_by_sku(event)
    for team in event.get("teams", []):
        member_records = team.get("spg_records", {})
        if team.get("channel") == "mobile" and member_records:
            subjects = [
                (record, f"{team.get('name', '')} / {member}")
                for member, record in member_records.items()
            ]
            parent_issued = _team_issued_stock(team)
            parent_breakdown = _team_issued_stock_breakdown(team)
            member_issued: dict[str, int] = {}
            member_breakdown: dict[str, tuple[int, int]] = {}
            for record in member_records.values():
                for sku, quantity in _team_issued_stock(record).items():
                    member_issued[sku] = member_issued.get(sku, 0) + quantity
                for sku, (initial, additional) in _team_issued_stock_breakdown(
                    record
                ).items():
                    previous_initial, previous_additional = member_breakdown.get(
                        sku, (0, 0)
                    )
                    member_breakdown[sku] = (
                        previous_initial + initial,
                        previous_additional + additional,
                    )
            parent_copy = dict(team)
            parent_copy.pop("spg_records", None)
            parent_copy["stock_issues"] = [
                {
                    "sku": sku,
                    "quantity": max(0, quantity - member_issued.get(sku, 0)),
                }
                for sku, quantity in parent_issued.items()
                if quantity > member_issued.get(sku, 0)
            ]
            parent_copy["stock_returned"] = team.get("stock_returned", {})
            subjects.append((parent_copy, f"{team.get('name', '')} / belum dibagi"))

            for subject, subject_name in subjects:
                issued = _team_issued_stock(subject)
                breakdown = _team_issued_stock_breakdown(subject)
                sold = _team_sales_stock(subject, event)
                bundle_consumption = _team_bundle_stock_consumption(subject, event)
                returned = subject.get("stock_returned", {})
                remaining = (
                    _unallocated_team_stock(team, event)
                    if subject is parent_copy
                    else team_stock_balances(subject, event)
                )
                for sku, item in item_lookup.items():
                    initial, additional = breakdown.get(sku, (0, 0))
                    if subject is parent_copy:
                        member_initial, member_additional = member_breakdown.get(
                            sku, (0, 0)
                        )
                        parent_initial, parent_additional = parent_breakdown.get(
                            sku, (0, 0)
                        )
                        initial = max(0, parent_initial - member_initial)
                        additional = max(0, parent_additional - member_additional)
                    bundle_quantity = bundle_consumption.get(sku, 0)
                    rows.append(
                        {
                            "Team": subject_name,
                            "Jenis": (
                                "Rokok"
                                if item["kind"] == "brand"
                                else "Merchandise"
                            ),
                            "Item": item["name"],
                            "Stok awal dibawa": initial,
                            "Tambahan dibawa": additional,
                            "Total dibawa": (
                                max(
                                    0,
                                    parent_issued.get(sku, 0)
                                    - member_issued.get(sku, 0),
                                )
                                if subject is parent_copy
                                else issued.get(sku, 0)
                            ),
                            "Terpakai dalam paket": bundle_quantity,
                            "Terjual satuan": (
                                max(0, sold.get(sku, 0) - bundle_quantity)
                                if item["kind"] == "brand"
                                else 0
                            ),
                            "Merchandise keluar": (
                                max(0, sold.get(sku, 0) - bundle_quantity)
                                if item["kind"] == "merchandise"
                                else 0
                            ),
                            "Dikembalikan": int(returned.get(sku, 0)),
                            "Sisa di team": remaining.get(sku, 0),
                        }
                    )
        else:
            issued = _team_issued_stock(team)
            issued_breakdown = _team_issued_stock_breakdown(team)
            sold = _team_sales_stock(team, event)
            bundle_consumption = _team_bundle_stock_consumption(team, event)
            returned = _team_stock_returns(team)
            remaining = team_stock_balances(team, event)
            for sku, item in item_lookup.items():
                initial, additional = issued_breakdown.get(sku, (0, 0))
                bundle_quantity = bundle_consumption.get(sku, 0)
                rows.append(
                    {
                        "Team": team.get("name", ""),
                        "Jenis": (
                            "Rokok" if item["kind"] == "brand" else "Merchandise"
                        ),
                        "Item": item["name"],
                        "Stok awal dibawa": initial,
                        "Tambahan dibawa": additional,
                        "Total dibawa": issued.get(sku, 0),
                        "Terpakai dalam paket": bundle_quantity,
                        "Terjual satuan": (
                            max(0, sold.get(sku, 0) - bundle_quantity)
                            if item["kind"] == "brand"
                            else 0
                        ),
                        "Merchandise keluar": (
                            max(0, sold.get(sku, 0) - bundle_quantity)
                            if item["kind"] == "merchandise"
                            else 0
                        ),
                        "Dikembalikan": int(returned.get(sku, 0)),
                        "Sisa di team": remaining.get(sku, 0),
                    }
                )
    return rows


def _team_settlement_summary_rows(event: dict) -> list[dict]:
    rows = []
    for team in event.get("teams", []):
        member_records = team.get("spg_records", {})
        subjects = (
            [
                (record, f"{team.get('name', '')} / {member}")
                for member, record in member_records.items()
            ]
            if team.get("channel") == "mobile" and member_records
            else [(team, team.get("name", ""))]
        )
        if team.get("channel") == "mobile" and member_records and (
            team.get("sales")
            or team.get("closing_report")
            or team.get("sales_reports")
            or team.get("settlement")
            or _unallocated_team_cash_float(team)
            or any(_unallocated_team_stock(team, event).values())
        ):
            subjects.append((team, f"{team.get('name', '')} / riwayat team"))
        for subject, subject_name in subjects:
            settlement = subject.get("settlement") or {}
            expected_total = _expected_total_sales_direct(subject)
            cash_due, qris_due = _reported_payments_direct(subject)
            cash_received = int(settlement.get("cash_sales_received", 0))
            qris_received = int(settlement.get("qris_received", 0))
            issued_float = sum(
                int(item.get("amount", 0))
                for item in subject.get("cash_float_issues", [])
            )
            returned_float = int(
                subject["cash_float_returned_total"]
                if subject.get("cash_float_returned_total") is not None
                else settlement.get("cash_float_returned", 0)
            )
            if subject is team and team.get("channel") == "mobile":
                issued_float = _unallocated_team_cash_float(team)
                returned_float = 0
            rows.append(
                {
                    "Team": subject_name,
                    "Kanal": CHANNELS.get(team.get("channel"), ""),
                    "Status": "Selesai" if settlement else "Belum diselesaikan",
                    "Total harus disetor": expected_total,
                    "Tunai harus disetor": cash_due,
                    "QRIS harus disetor": qris_due,
                    "Selisih laporan": cash_due + qris_due - expected_total,
                    "Tunai diterima admin": cash_received,
                    "QRIS diterima admin": qris_received,
                    "Selisih setoran": cash_received
                    + qris_received
                    - cash_due
                    - qris_due,
                    "Bon dibagikan": issued_float,
                    "Bon dikembalikan": returned_float,
                    "Bon belum kembali": max(issued_float - returned_float, 0),
                }
            )
    return rows


def _event_team_settlement_report_rows(event: dict) -> list[dict]:
    rows = []
    for team in event.get("teams", []):
        member_records = team.get("spg_records", {})
        subjects = (
            list(member_records.values())
            if team.get("channel") == "mobile" and member_records
            else [team]
        )
        if team.get("channel") == "mobile" and member_records and (
            team.get("sales")
            or team.get("closing_report")
            or team.get("sales_reports")
            or team.get("settlement")
            or _unallocated_team_cash_float(team)
            or any(_unallocated_team_stock(team, event).values())
        ):
            subjects.append(team)

        totals = {
            "Total harus disetor": 0,
            "Tunai harus disetor": 0,
            "QRIS harus disetor": 0,
            "Selisih laporan": 0,
            "Tunai diterima admin": 0,
            "QRIS diterima admin": 0,
            "Selisih setoran": 0,
            "Bon dibagikan": 0,
            "Bon dikembalikan": 0,
            "Bon belum kembali": 0,
        }
        all_settled = bool(subjects)
        for subject in subjects:
            settlement = subject.get("settlement") or {}
            expected_total = _expected_total_sales_direct(subject)
            cash_due, qris_due = _reported_payments_direct(subject)
            cash_received = int(settlement.get("cash_sales_received", 0))
            qris_received = int(settlement.get("qris_received", 0))
            issued_float = sum(
                int(issue.get("amount", 0))
                for issue in subject.get("cash_float_issues", [])
            )
            returned_float = int(
                subject["cash_float_returned_total"]
                if subject.get("cash_float_returned_total") is not None
                else settlement.get("cash_float_returned", 0)
            )
            if subject is team and team.get("channel") == "mobile":
                issued_float = _unallocated_team_cash_float(team)
                returned_float = 0

            totals["Total harus disetor"] += expected_total
            totals["Tunai harus disetor"] += cash_due
            totals["QRIS harus disetor"] += qris_due
            totals["Selisih laporan"] += cash_due + qris_due - expected_total
            totals["Tunai diterima admin"] += cash_received
            totals["QRIS diterima admin"] += qris_received
            totals["Selisih setoran"] += (
                cash_received + qris_received - cash_due - qris_due
            )
            totals["Bon dibagikan"] += issued_float
            totals["Bon dikembalikan"] += returned_float
            totals["Bon belum kembali"] += max(issued_float - returned_float, 0)
            all_settled = all_settled and bool(settlement)

        rows.append(
            {
                "Team": team.get("name", ""),
                "Kanal": CHANNELS.get(team.get("channel"), ""),
                "Status": "Selesai" if all_settled else "Belum diselesaikan",
                **totals,
            }
        )
    return rows


def _event_report_sheets(event: dict) -> dict[str, pd.DataFrame]:
    items = _items_by_sku(event)
    central = central_stock_balances(event)
    team_sold: dict[str, int] = {}
    team_issued: dict[str, int] = {}
    team_returned: dict[str, int] = {}
    team_remaining: dict[str, int] = {}
    bundle_consumption: dict[str, int] = {}
    for team in event.get("teams", []):
        for sku, quantity in _team_sales_stock(team, event).items():
            team_sold[sku] = team_sold.get(sku, 0) + quantity
        for sku, quantity in _team_issued_stock(team).items():
            team_issued[sku] = team_issued.get(sku, 0) + quantity
        for sku, quantity in _team_stock_returns(team).items():
            team_returned[sku] = team_returned.get(sku, 0) + quantity
        for sku, quantity in team_stock_balances(team, event).items():
            team_remaining[sku] = team_remaining.get(sku, 0) + quantity
        for sku, quantity in _team_bundle_stock_consumption(team, event).items():
            bundle_consumption[sku] = bundle_consumption.get(sku, 0) + quantity

    coaching: dict[str, int] = {}
    for issue in event.get("coaching_issues", []):
        sku = str(issue.get("sku") or "")
        coaching[sku] = coaching.get(sku, 0) + int(issue.get("quantity", 0))

    inventory_rows = _team_inventory_summary_rows(event)
    sheets = {}
    for kind, sheet_name, label in (
        ("brand", "Rokok", "Rokok"),
        ("merchandise", "Merchandise", "Merchandise"),
    ):
        rows = []
        for sku, item in items.items():
            if item["kind"] != kind:
                continue
            coaching_quantity = coaching.get(sku, 0)
            remaining_gudang = central.get(sku, 0)
            remaining_team = team_remaining.get(sku, 0)
            summary_row = {
                "Item": item["name"],
                "Stok Awal Gudang": item["opening_stock"],
                "Keluar ke Team": team_issued.get(sku, 0),
                f"{label} Keluar/Terjual": team_sold.get(sku, 0),
                "Terpakai dalam Paket": bundle_consumption.get(sku, 0),
                "Dikembalikan ke Gudang": team_returned.get(sku, 0),
                "Stok Akhir Gudang": remaining_gudang,
                "Stok Akhir Team": remaining_team,
                "Stok Akhir Total": remaining_gudang + remaining_team,
            }
            if kind == "brand":
                summary_row["Rokok Pembinaan"] = coaching_quantity
            rows.append(summary_row)
        summary_columns = [
            "Item",
            "Stok Awal Gudang",
            "Keluar ke Team",
            f"{label} Keluar/Terjual",
            "Terpakai dalam Paket",
        ]
        if kind == "brand":
            summary_columns.append("Rokok Pembinaan")
        summary_columns.extend(
            [
                "Dikembalikan ke Gudang",
                "Stok Akhir Gudang",
                "Stok Akhir Team",
                "Stok Akhir Total",
            ]
        )
        sheets[sheet_name] = pd.DataFrame(
            rows,
            columns=summary_columns,
        )

        item_type = "Rokok" if kind == "brand" else "Merchandise"
        detail_columns = [
            "Team",
            "Item",
            "Stok awal dibawa",
            "Tambahan dibawa",
            "Total dibawa",
            "Terpakai dalam paket",
            "Terjual satuan" if kind == "brand" else "Merchandise keluar",
            "Dikembalikan",
            "Sisa di team",
        ]
        detail_rows = [
            {column: row[column] for column in detail_columns}
            for row in inventory_rows
            if row["Jenis"] == item_type
        ]
        sheets[f"Rincian {sheet_name}"] = pd.DataFrame(
            detail_rows, columns=detail_columns
        )

    settlement_columns = [
        "Team",
        "Kanal",
        "Status",
        "Total harus disetor",
        "Tunai harus disetor",
        "QRIS harus disetor",
        "Selisih laporan",
        "Tunai diterima admin",
        "QRIS diterima admin",
        "Selisih setoran",
        "Bon dibagikan",
        "Bon dikembalikan",
        "Bon belum kembali",
    ]
    settlement_rows = _event_team_settlement_report_rows(event)
    if settlement_rows:
        total_row = {column: "" for column in settlement_columns}
        total_row["Team"] = "TOTAL"
        for column in settlement_columns[3:]:
            total_row[column] = sum(
                int(row.get(column, 0) or 0) for row in settlement_rows
            )
        settlement_rows.append(total_row)
    sheets["Rekonsiliasi"] = pd.DataFrame(
        settlement_rows,
        columns=settlement_columns,
    )
    sheets["Info Event"] = pd.DataFrame(
        [
            {"Keterangan": "Nama Event", "Nilai": event.get("name", "")},
            {"Keterangan": "Tanggal Event", "Nilai": event.get("event_date", "")},
            {"Keterangan": "Status Event", "Nilai": event.get("status", "")},
            {"Keterangan": "Dibuat pada", "Nilai": _now_wib()},
        ]
    )
    return sheets


def build_event_report_excel(event: dict) -> bytes:
    output = BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        header_format = writer.book.add_format(
            {"bold": True, "bg_color": "#D9EAD3", "border": 1}
        )
        for sheet_name, frame in _event_report_sheets(event).items():
            frame.to_excel(writer, sheet_name=sheet_name[:31], index=False)
            worksheet = writer.sheets[sheet_name[:31]]
            worksheet.freeze_panes(1, 0)
            if len(frame.columns):
                worksheet.autofilter(0, 0, len(frame), len(frame.columns) - 1)
            for column_index, column in enumerate(frame.columns):
                worksheet.write(0, column_index, column, header_format)
                values_width = (
                    frame[column].astype(str).map(len).max()
                    if not frame.empty
                    else 0
                )
                worksheet.set_column(
                    column_index,
                    column_index,
                    min(max(len(str(column)), int(values_width or 0)) + 2, 36),
                )
    return output.getvalue()


def team_stock_balances(team: dict, event: dict) -> dict[str, int]:
    issued = _team_issued_stock(team)
    sold = _team_sales_stock(team, event)
    returned = _team_stock_returns(team)
    all_skus = set(issued) | set(sold) | set(returned)
    return {
        sku: issued.get(sku, 0) - sold.get(sku, 0) - int(returned.get(sku, 0))
        for sku in all_skus
    }


def central_stock_balances(event: dict) -> dict[str, int]:
    items = _items_by_sku(event)
    issued: dict[str, int] = {}
    returned: dict[str, int] = {}
    for team in event.get("teams", []):
        for sku, quantity in _team_issued_stock(team).items():
            issued[sku] = issued.get(sku, 0) + quantity
        for sku, quantity in _team_stock_returns(team).items():
            returned[sku] = returned.get(sku, 0) + int(quantity)
    coaching: dict[str, int] = {}
    for movement in event.get("coaching_issues", []):
        sku = str(movement.get("sku") or "")
        coaching[sku] = coaching.get(sku, 0) + int(movement.get("quantity", 0))
    return {
        sku: item["opening_stock"]
        - issued.get(sku, 0)
        - coaching.get(sku, 0)
        + returned.get(sku, 0)
        for sku, item in items.items()
    }


def _expected_sales(team: dict, payment_method: str) -> int:
    return sum(
        int(sale.get("quantity", 0)) * int(sale.get("unit_price", 0))
        for sale in team.get("sales", [])
        if sale.get("payment_method") == payment_method
    )


def _expected_total_sales_direct(team: dict) -> int:
    legacy_total = sum(
        int(sale.get("quantity", 0)) * int(sale.get("unit_price", 0))
        for sale in team.get("sales", [])
    )
    report_total = sum(
        int(report.get("expected_sales", 0))
        for report in _team_sales_reports(team)
    )
    return legacy_total + report_total


def _expected_total_sales(team: dict) -> int:
    member_total = sum(
        _expected_total_sales(record)
        for record in team.get("spg_records", {}).values()
    )
    return _expected_total_sales_direct(team) + member_total


def _reported_payments_direct(team: dict) -> tuple[int, int]:
    reports = _team_sales_reports(team)
    return (
        _expected_sales(team, "Tunai")
        + sum(int(report.get("cash_reported", 0)) for report in reports),
        _expected_sales(team, "QRIS")
        + sum(int(report.get("qris_reported", 0)) for report in reports),
    )


def _reported_payments(team: dict) -> tuple[int, int]:
    direct_cash, direct_qris = _reported_payments_direct(team)
    return (
        direct_cash
        + sum(
            _reported_payments(record)[0]
            for record in team.get("spg_records", {}).values()
        ),
        direct_qris
        + sum(
            _reported_payments(record)[1]
            for record in team.get("spg_records", {}).values()
        ),
    )


def _archived_reported_payments_direct(team: dict) -> tuple[int, int]:
    reports = team.get("sales_reports", [])
    return (
        _expected_sales(team, "Tunai")
        + sum(int(report.get("cash_reported", 0)) for report in reports),
        _expected_sales(team, "QRIS")
        + sum(int(report.get("qris_reported", 0)) for report in reports),
    )


def _archived_reported_payments(team: dict) -> tuple[int, int]:
    direct_cash, direct_qris = _archived_reported_payments_direct(team)
    return (
        direct_cash
        + sum(
            _archived_reported_payments(record)[0]
            for record in team.get("spg_records", {}).values()
        ),
        direct_qris
        + sum(
            _archived_reported_payments(record)[1]
            for record in team.get("spg_records", {}).values()
        ),
    )


def _event_has_activity(event: dict) -> bool:
    return any(
        team.get("sales")
        or team.get("stock_issues")
        or team.get("cash_float_issues")
        or team.get("requests")
        or team.get("closing_report")
        or team.get("sales_reports")
        or team.get("settlement")
        or any(
            record.get("sales")
            or record.get("stock_issues")
            or record.get("cash_float_issues")
            or record.get("closing_report")
            or record.get("sales_reports")
            or record.get("settlement")
            for record in team.get("spg_records", {}).values()
        )
        for team in event.get("teams", [])
    ) or bool(event.get("coaching_issues"))


def _format_money(value: int | float) -> str:
    return f"Rp {int(value):,}".replace(",", ".")


def _quantity_or_amount(value, label: str, minimum: int = 0) -> int:
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} harus berupa bilangan bulat.") from exc
    if not math.isfinite(numeric) or not numeric.is_integer() or numeric < minimum:
        raise ValueError(f"{label} harus berupa bilangan bulat minimal {minimum}.")
    return int(numeric)


def admin_cash_fund_summary(event: dict) -> dict[str, int]:
    funded = sum(
        int(item.get("amount", 0))
        for item in event.get("admin_cash_fund_additions", [])
    )
    issued = sum(
        int(issue.get("amount", 0))
        for team in event.get("teams", [])
        for issue in team.get("cash_float_issues", [])
    )
    returned = sum(
        _team_cash_float_returns(team)
        for team in event.get("teams", [])
    )
    return {
        "funded": funded,
        "issued": issued,
        "returned": returned,
        "available": funded + returned - issued,
    }


def record_admin_cash_funding(
    event: dict,
    amount: int,
    note: str = "",
) -> dict:
    funding = {
        "id": str(uuid.uuid4()),
        "amount": _quantity_or_amount(amount, "Dana tunai admin", minimum=1),
        "note": str(note).strip(),
        "created_at": _now_wib(),
    }
    event.setdefault("admin_cash_fund_additions", []).append(funding)
    return funding


def build_team_sales_report(
    event: dict,
    team: dict,
    closing_stock: dict[str, int],
    bundle_quantities: dict[str, int],
    qris_amount: int,
    cash_amount: int | None = None,
) -> dict:
    items = _items_by_sku(event)
    previous_report = team.get("closing_report") or {}
    available = previous_report.get("available_stock") or _available_stock_for_report(
        team, event
    )
    available = {sku: int(quantity) for sku, quantity in available.items()}
    if any(quantity < 0 for quantity in available.values()):
        raise ValueError("Riwayat stok team tidak valid; periksa distribusi stok.")

    brand_skus = {
        sku for sku, item in items.items() if item.get("kind") == "brand"
    }
    mobile = team.get("channel") == "mobile"
    allowed_closing_skus = set(items) if mobile else brand_skus
    if set(closing_stock) - allowed_closing_skus:
        raise ValueError("Stok akhir berisi item yang tidak terdaftar pada event.")
    closing_values = {}
    closing_skus = items if mobile else {
        sku: item for sku, item in items.items() if sku in brand_skus
    }
    for sku, item in closing_skus.items():
        quantity = _quantity_or_amount(
            closing_stock.get(sku, available.get(sku, 0) if mobile else 0),
            "Sisa stok",
        )
        if quantity > available.get(sku, 0):
            raise ValueError(
                f"Sisa {item['name']} melebihi stok team yang dibagikan."
            )
        closing_values[sku] = quantity

    sold_stock: dict[str, int] = {}
    products = []
    expected_sales = 0
    if mobile:
        prices = {
            _sku("brand", str(brand.get("name") or "")): int(
                brand.get("mobile_price", 0)
            )
            for brand in event.get("brands", [])
        }
        for sku, item in items.items():
            sold_quantity = available.get(sku, 0) - closing_values[sku]
            if sold_quantity <= 0:
                continue
            sold_stock[sku] = sold_quantity
            if item.get("kind") == "brand":
                price = prices.get(sku, 0)
                if price <= 0:
                    raise ValueError(
                        f"Harga mobile {item['name']} belum diatur admin."
                    )
                products.append(
                    {
                        "kind": "brand",
                        "name": item["name"],
                        "quantity": sold_quantity,
                        "unit_price": price,
                    }
                )
                expected_sales += sold_quantity * price
        closing_items = dict(available)
        closing_items.update(closing_values)
    else:
        bundles = {
            str(bundle.get("name") or ""): bundle
            for bundle in event.get("bundles", [])
        }
        for bundle_name, raw_quantity in bundle_quantities.items():
            quantity = _quantity_or_amount(raw_quantity, "Jumlah paket")
            if not quantity:
                continue
            bundle = bundles.get(bundle_name)
            if not bundle or int(bundle.get("price", 0)) <= 0:
                raise ValueError(f"Paket {bundle_name} tidak valid atau belum aktif.")
            for component in bundle.get("components", []):
                sku = str(component.get("sku") or "")
                component_quantity = _quantity_or_amount(
                    component.get("quantity", 0), "Komponen paket", minimum=1
                )
                sold_stock[sku] = sold_stock.get(sku, 0) + (
                    quantity * component_quantity
                )
            products.append(
                {
                    "kind": "bundle",
                    "name": bundle_name,
                    "quantity": quantity,
                    "unit_price": int(bundle["price"]),
                }
            )
            expected_sales += quantity * int(bundle["price"])
        insufficient = [
            items.get(sku, {}).get("name", sku)
            for sku, quantity in sold_stock.items()
            if sku not in items or quantity > available.get(sku, 0)
        ]
        if insufficient:
            raise ValueError(
                "Paket melebihi stok team untuk: " + ", ".join(insufficient)
            )
        prices = {
            _sku("brand", str(brand.get("name") or "")): int(
                brand.get("mobile_price", 0)
            )
            for brand in event.get("brands", [])
        }
        for sku in brand_skus:
            expected_closing = available.get(sku, 0) - sold_stock.get(sku, 0)
            if closing_values[sku] > expected_closing:
                raise ValueError(
                    f"Sisa {items[sku]['name']} melebihi stok setelah komponen "
                    "paket dihitung; periksa jumlah paket atau stok akhir."
                )
            loose_quantity = expected_closing - closing_values[sku]
            if loose_quantity:
                price = prices.get(sku, 0)
                if price <= 0:
                    raise ValueError(
                        f"Harga mobile {items[sku]['name']} belum diatur admin."
                    )
                sold_stock[sku] = sold_stock.get(sku, 0) + loose_quantity
                products.append(
                    {
                        "kind": "brand",
                        "name": items[sku]["name"],
                        "quantity": loose_quantity,
                        "unit_price": price,
                    }
                )
                expected_sales += loose_quantity * price
        closing_items = {
            sku: quantity - sold_stock.get(sku, 0)
            for sku, quantity in available.items()
        }

    qris_total = _quantity_or_amount(qris_amount, "Nominal QRIS")
    archived_cash, archived_qris = _archived_reported_payments(team)
    if qris_total < archived_qris:
        raise ValueError(
            "Total QRIS tidak boleh lebih kecil dari laporan sebelumnya."
        )
    expected_total = (
        _expected_sales(team, "Tunai")
        + _expected_sales(team, "QRIS")
        + sum(
            int(report.get("expected_sales", 0))
            for report in team.get("sales_reports", [])
        )
        + expected_sales
    )
    expected_cash_total = expected_total - qris_total
    if expected_cash_total < archived_cash:
        raise ValueError(
            "Nominal QRIS melebihi total penjualan setelah memperhitungkan "
            "laporan sebelumnya."
        )
    if mobile and cash_amount is None:
        raise ValueError("Jumlah tunai aktual wajib dimasukkan untuk laporan Mobile.")
    cash_total = (
        _quantity_or_amount(cash_amount, "Jumlah tunai aktual")
        if mobile
        else expected_cash_total
    )

    return {
        "available_stock": available,
        "closing_stock": closing_items,
        "sold_stock": sold_stock,
        "products": products,
        "expected_sales": expected_sales,
        "expected_total": expected_total,
        "cash_counted": cash_total,
        "cash_expected": expected_cash_total,
        "cash_difference": cash_total - expected_cash_total,
        "payment_matches": cash_total + qris_total == expected_total,
        "cash_reported": cash_total - archived_cash,
        "qris_reported": qris_total - archived_qris,
        "saved_at": _now_wib(),
    }


def request_team_stock(team: dict, quantities: dict[str, int], reason: str) -> dict:
    requested_items = {}
    for sku, quantity in quantities.items():
        quantity = _quantity_or_amount(quantity, "Jumlah stok")
        if quantity:
            requested_items[str(sku)] = quantity
    if not requested_items:
        raise ValueError("Isi jumlah stok yang ingin diminta.")
    if not str(reason).strip():
        raise ValueError("Alasan permintaan wajib diisi.")
    request = {
        "id": str(uuid.uuid4()),
        "type": "stock",
        "items": requested_items,
        "reason": str(reason).strip(),
        "status": "pending",
        "requested_at": _now_wib(),
    }
    team.setdefault("requests", []).append(request)
    return request


def request_team_cash_float(team: dict, amount: int, reason: str) -> dict:
    requested_amount = _quantity_or_amount(
        amount, "Jumlah bon", minimum=1
    )
    if not str(reason).strip():
        raise ValueError("Alasan permintaan wajib diisi.")
    request = {
        "id": str(uuid.uuid4()),
        "type": "cash_float",
        "amount": requested_amount,
        "reason": str(reason).strip(),
        "status": "pending",
        "requested_at": _now_wib(),
    }
    team.setdefault("requests", []).append(request)
    return request


def request_team_distribution(
    event: dict,
    team: dict,
    quantities: dict[str, int],
    cash_float_amount: int,
    reason: str = "",
) -> dict:
    items = _items_by_sku(event)
    requested_items = {}
    for sku, raw_quantity in quantities.items():
        quantity = _quantity_or_amount(raw_quantity, "Jumlah stok")
        if quantity:
            requested_items[str(sku)] = quantity
    if set(requested_items) - set(items):
        raise ValueError("Pilih stok rokok atau merchandise yang tersedia.")
    requested_float = _quantity_or_amount(cash_float_amount, "Jumlah bon")
    if not requested_items and not requested_float:
        raise ValueError("Ajukan jumlah stok dan/atau bon yang dibutuhkan.")
    request = {
        "id": str(uuid.uuid4()),
        "type": "distribution",
        "items": requested_items,
        "cash_float_amount": requested_float,
        "reason": str(reason).strip(),
        "status": "pending",
        "requested_at": _now_wib(),
    }
    team.setdefault("requests", []).append(request)
    return request


def update_pending_team_distribution(
    event: dict,
    team: dict,
    request_id: str,
    quantities: dict[str, int],
    cash_float_amount: int,
    reason: str = "",
) -> None:
    request = next(
        (
            item
            for item in team.get("requests", [])
            if item.get("id") == request_id
        ),
        None,
    )
    if not request or request.get("status") != "pending":
        raise ValueError("Permintaan tidak ditemukan atau sudah diproses.")
    items = _items_by_sku(event)
    requested_items = {}
    for sku, raw_quantity in quantities.items():
        quantity = _quantity_or_amount(raw_quantity, "Jumlah stok")
        if quantity:
            requested_items[str(sku)] = quantity
    if set(requested_items) - set(items):
        raise ValueError("Pilih stok rokok atau merchandise yang tersedia.")
    requested_float = _quantity_or_amount(cash_float_amount, "Jumlah bon")
    if not requested_items and not requested_float:
        raise ValueError("Ajukan jumlah stok dan/atau bon yang dibutuhkan.")
    request.update(
        {
            "type": "distribution",
            "items": requested_items,
            "cash_float_amount": requested_float,
            "reason": str(reason).strip(),
            "updated_at": _now_wib(),
        }
    )


def delete_pending_team_request(team: dict, request_id: str) -> None:
    requests = team.get("requests", [])
    request = next(
        (item for item in requests if item.get("id") == request_id),
        None,
    )
    if not request or request.get("status") != "pending":
        raise ValueError("Permintaan tidak ditemukan atau sudah diproses.")
    requests.remove(request)


def _unallocated_team_stock(team: dict, event: dict) -> dict[str, int]:
    team_balance = team_stock_balances(team, event)
    member_balances: dict[str, int] = {}
    for record in team.get("spg_records", {}).values():
        for sku, quantity in team_stock_balances(record, event).items():
            member_balances[sku] = member_balances.get(sku, 0) + quantity
    skus = set(team_balance) | set(member_balances)
    return {
        sku: max(0, team_balance.get(sku, 0) - member_balances.get(sku, 0))
        for sku in skus
    }


def _unallocated_team_cash_float(team: dict) -> int:
    issued = sum(
        int(issue.get("amount", 0))
        for issue in team.get("cash_float_issues", [])
    )
    team_returned = int(
        team["cash_float_returned_total"]
        if team.get("cash_float_returned_total") is not None
        else (team.get("settlement") or {}).get("cash_float_returned", 0)
    )
    assigned = sum(
        int(issue.get("amount", 0))
        for record in team.get("spg_records", {}).values()
        for issue in record.get("cash_float_issues", [])
    )
    return max(0, issued - team_returned - assigned)


def allocate_team_resources_to_spgs(
    event: dict,
    team: dict,
    stock_allocations: dict[str, dict[str, int]],
    cash_allocations: dict[str, int],
) -> None:
    if team.get("channel") != "mobile":
        raise ValueError("Pembagian per SPG hanya tersedia untuk team Mobile.")
    records = _spg_records(team)
    members = set(records)
    if set(stock_allocations) - members or set(cash_allocations) - members:
        raise ValueError("Pilih anggota team yang terdaftar.")
    items = _items_by_sku(event)
    requested_stock: dict[str, int] = {}
    normalized_stock = {}
    for member, quantities in stock_allocations.items():
        normalized_stock[member] = {}
        for sku, raw_quantity in quantities.items():
            quantity = _quantity_or_amount(raw_quantity, "Jumlah stok")
            if sku not in items:
                raise ValueError("Pilih stok rokok atau merchandise yang tersedia.")
            if quantity:
                normalized_stock[member][sku] = quantity
                requested_stock[sku] = requested_stock.get(sku, 0) + quantity
    available_stock = _unallocated_team_stock(team, event)
    insufficient = [
        items[sku]["name"]
        for sku, quantity in requested_stock.items()
        if quantity > available_stock.get(sku, 0)
    ]
    if insufficient:
        raise ValueError(
            "Stok team belum cukup untuk dibagikan: " + ", ".join(insufficient)
        )
    normalized_cash = {
        member: _quantity_or_amount(amount, "Jumlah bon")
        for member, amount in cash_allocations.items()
    }
    if sum(normalized_cash.values()) > _unallocated_team_cash_float(team):
        raise ValueError("Sisa bon team belum cukup untuk dibagikan.")
    if not requested_stock and not any(normalized_cash.values()):
        raise ValueError("Isi stok dan/atau bon yang akan dibagikan.")

    for member, record in records.items():
        quantities = normalized_stock.get(member, {})
        cash_amount = normalized_cash.get(member, 0)
        if not quantities and not cash_amount:
            continue
        _archive_closing_report(record)
        record["stock_returned_current"] = {}
        record["settlement"] = None
        for sku, quantity in quantities.items():
            previous = _team_issued_stock(record).get(sku, 0)
            record.setdefault("stock_issues", []).append(
                {
                    "id": str(uuid.uuid4()),
                    "sku": sku,
                    "quantity": quantity,
                    "created_at": _now_wib(),
                    "kind": "topup" if previous else "initial",
                }
            )
        if cash_amount:
            previous_float = sum(
                int(issue.get("amount", 0))
                for issue in record.get("cash_float_issues", [])
            )
            record.setdefault("cash_float_issues", []).append(
                {
                    "id": str(uuid.uuid4()),
                    "amount": cash_amount,
                    "created_at": _now_wib(),
                    "kind": "topup" if previous_float else "initial",
                }
            )


def resolve_team_request(
    event: dict,
    team: dict,
    request_id: str,
    approve: bool,
    admin_note: str = "",
) -> None:
    request = next(
        (
            item
            for item in team.get("requests", [])
            if item.get("id") == request_id
        ),
        None,
    )
    if not request or request.get("status") != "pending":
        raise ValueError("Permintaan tidak ditemukan atau sudah diproses.")

    if approve:
        if request.get("type") in {"stock", "distribution"}:
            items = _items_by_sku(event)
            quantities = request.get("items", {})
            invalid_skus = [sku for sku in quantities if sku not in items]
            if invalid_skus:
                raise ValueError(
                    "Produk yang diminta tidak lagi tersedia pada event."
                )
            cash_float_amount = (
                _quantity_or_amount(
                    request.get("cash_float_amount", 0), "Jumlah bon"
                )
                if request.get("type") == "distribution"
                else 0
            )
            if not quantities and not cash_float_amount:
                raise ValueError("Permintaan tidak memiliki stok atau bon.")
            balances = central_stock_balances(event)
            insufficient = [
                items[sku]["name"]
                for sku, quantity in quantities.items()
                if int(quantity) > balances.get(sku, 0)
            ]
            if insufficient:
                raise ValueError(
                    "Stok gudang tidak cukup untuk menyetujui: "
                    + ", ".join(insufficient)
                )
            cash_balance = admin_cash_fund_summary(event)["available"]
            if cash_float_amount > cash_balance:
                raise ValueError(
                    "Dana tunai admin tidak cukup. Saldo tersedia: "
                    f"{_format_money(cash_balance)}."
                )
            if quantities:
                issued = _team_issued_stock(team)
                _archive_closing_report(team)
                team["stock_returned_current"] = {}
                for sku, quantity in quantities.items():
                    team.setdefault("stock_issues", []).append(
                        {
                            "id": str(uuid.uuid4()),
                            "sku": sku,
                            "quantity": int(quantity),
                            "created_at": _now_wib(),
                            "kind": (
                                "topup" if issued.get(sku, 0) else "initial"
                            ),
                            "request_id": request["id"],
                        }
                    )
            if cash_float_amount:
                previous_float = sum(
                    int(issue.get("amount", 0))
                    for issue in team.get("cash_float_issues", [])
                )
                team.setdefault("cash_float_issues", []).append(
                    {
                        "id": str(uuid.uuid4()),
                        "amount": cash_float_amount,
                        "created_at": _now_wib(),
                        "kind": "topup" if previous_float else "initial",
                        "request_id": request["id"],
                    }
                )
        elif request.get("type") == "cash_float":
            amount = _quantity_or_amount(
                request.get("amount"), "Jumlah bon", minimum=1
            )
            cash_balance = admin_cash_fund_summary(event)["available"]
            if amount > cash_balance:
                raise ValueError(
                    "Dana tunai admin tidak cukup. Saldo tersedia: "
                    f"{_format_money(cash_balance)}."
                )
            team.setdefault("cash_float_issues", []).append(
                {
                    "amount": amount,
                    "created_at": _now_wib(),
                    "kind": "topup",
                    "request_id": request["id"],
                }
            )
        else:
            raise ValueError("Jenis permintaan tidak dikenali.")
        team["settlement"] = None

    request["status"] = "approved" if approve else "rejected"
    request["resolved_at"] = _now_wib()
    request["admin_note"] = str(admin_note).strip()


def _persist_event(store: dict, backup_callback, path: str) -> bool:
    try:
        backup_error = save_event_store(store, backup_callback, path)
    except OSError as exc:
        st.error(f"Perubahan gagal disimpan ke penyimpanan lokal: {exc}")
        return False
    if backup_error:
        st.session_state["event_backup_status"] = {
            "ok": False,
            "message": (
                "Data tersimpan lokal, tetapi backup otomatis ke Supabase gagal: "
                f"{backup_error}. Periksa koneksi/konfigurasi lalu gunakan Backup ke Supabase."
            ),
        }
    else:
        st.session_state["event_backup_status"] = {
            "ok": True,
            "message": "Perubahan tersimpan dan backup Supabase berhasil.",
        }
    return True


def _event_sales_frame(event: dict) -> pd.DataFrame:
    rows = []
    for team in event.get("teams", []):
        sales_subjects = [(team, team.get("name", ""))]
        sales_subjects.extend(
            (record, f"{team.get('name', '')} / {member}")
            for member, record in team.get("spg_records", {}).items()
        )
        for subject, subject_name in sales_subjects:
            for sale in subject.get("sales", []):
                rows.append(
                    {
                        "Kanal": CHANNELS.get(team.get("channel"), team.get("channel", "")),
                        "Team": subject_name,
                        "Produk": sale.get("product_name", ""),
                        "Jenis": "Bundling" if sale.get("product_kind") == "bundle" else "Rokok",
                        "Metode": sale.get("payment_method", ""),
                        "Jumlah": int(sale.get("quantity", 0)),
                        "Harga": int(sale.get("unit_price", 0)),
                        "Omzet": int(sale.get("quantity", 0)) * int(sale.get("unit_price", 0)),
                    }
                )
            for report in _team_sales_reports(subject):
                for sale in report.get("products", []):
                    rows.append(
                        {
                            "Kanal": CHANNELS.get(
                                team.get("channel"), team.get("channel", "")
                            ),
                            "Team": subject_name,
                            "Produk": sale.get("name", ""),
                            "Jenis": (
                                "Bundling"
                                if sale.get("kind") == "bundle"
                                else "Rokok"
                            ),
                            "Metode": "Rekap",
                            "Jumlah": int(sale.get("quantity", 0)),
                            "Harga": int(sale.get("unit_price", 0)),
                            "Omzet": int(sale.get("quantity", 0))
                            * int(sale.get("unit_price", 0)),
                        }
                    )
    return pd.DataFrame(
        rows,
        columns=[
            "Kanal",
            "Team",
            "Produk",
            "Jenis",
            "Metode",
            "Jumlah",
            "Harga",
            "Omzet",
        ],
    )


def _render_event_summary(event: dict) -> None:
    sales = _event_sales_frame(event)
    expected_total = sum(
        _expected_total_sales(team) for team in event.get("teams", [])
    )
    reported_cash = sum(
        _reported_payments(team)[0] for team in event.get("teams", [])
    )
    reported_qris = sum(
        _reported_payments(team)[1] for team in event.get("teams", [])
    )
    stock_rows = []
    for sku, item in _items_by_sku(event).items():
        central = central_stock_balances(event).get(sku, 0)
        team_remaining = sum(
            team_stock_balances(team, event).get(sku, 0)
            for team in event.get("teams", [])
        )
        sold = sum(
            _team_sales_stock(team, event).get(sku, 0)
            for team in event.get("teams", [])
        )
        coaching = sum(
            int(move.get("quantity", 0))
            for move in event.get("coaching_issues", [])
            if move.get("sku") == sku
        )
        stock_rows.append(
            {
                "Item": item["name"],
                "Jenis": "Rokok" if item["kind"] == "brand" else "Merchandise",
                "Stok awal": item["opening_stock"],
                "Terjual/terpakai": sold,
                "Pembinaan": coaching,
                "Stok gudang": central,
                "Stok di tim": team_remaining,
            }
        )

    cash_col, qris_col, total_col, teams_col = st.columns(4)
    cash_col.metric("Tunai dilaporkan", _format_money(reported_cash))
    qris_col.metric("QRIS dilaporkan", _format_money(reported_qris))
    total_col.metric("Omzet terhitung", _format_money(expected_total))
    teams_col.metric("Team", len(event.get("teams", [])))

    if not sales.empty:
        st.markdown("#### Penjualan per team/SPG dan kanal")
        summary = (
            sales.groupby(["Kanal", "Team", "Produk", "Jenis"], as_index=False)
            .agg(Jumlah=("Jumlah", "sum"), Omzet=("Omzet", "sum"))
        )
        st.dataframe(summary, hide_index=True, use_container_width=True)
    else:
        st.info("Belum ada laporan penjualan pada event ini.")

    for label, title in (
        ("Rokok", "#### Rekap stok rokok"),
        ("Merchandise", "#### Rekap stok merchandise"),
    ):
        rows = [row for row in stock_rows if row["Jenis"] == label]
        if rows:
            st.markdown(title)
            st.dataframe(
                pd.DataFrame(rows).drop(columns=["Jenis"]),
                hide_index=True,
                use_container_width=True,
            )

    inventory_rows = _team_inventory_summary_rows(event)
    for kind, title in (
        ("Rokok", "#### Rincian stok rokok per SPG/team"),
        ("Merchandise", "#### Rincian stok merchandise per SPG/team"),
    ):
        rows = [row for row in inventory_rows if row["Jenis"] == kind]
        if rows:
            st.markdown(title)
            st.dataframe(
                pd.DataFrame(rows).drop(columns=["Jenis"]),
                hide_index=True,
                use_container_width=True,
            )
    if not inventory_rows:
        st.info("Belum ada rincian team dan stok yang dibagikan.")

    if event.get("coaching_issues"):
        st.markdown("#### Pengeluaran rokok pembinaan")
        st.dataframe(
            pd.DataFrame(event["coaching_issues"]),
            hide_index=True,
            use_container_width=True,
        )

    reconciliation_rows = _team_settlement_summary_rows(event)
    if reconciliation_rows:
        st.markdown("#### Rekap setoran & pengembalian bon per SPG/team")
        st.dataframe(
            pd.DataFrame(reconciliation_rows),
            hide_index=True,
            use_container_width=True,
        )


def _pending_event_requests(event: dict) -> list[tuple[dict, dict]]:
    return [
        (team, request)
        for team in event.get("teams", [])
        for request in team.get("requests", [])
        if request.get("status") == "pending"
    ]


@st.dialog("🔔 Permintaan baru dari team")
def _show_pending_event_request_dialog(
    requests: list[tuple[dict, dict]],
    event: dict,
) -> None:
    items = _items_by_sku(event)
    st.warning(
        f"Ada {len(requests)} permintaan stok atau bon yang perlu ditinjau."
    )
    for team, request in requests:
        st.markdown(
            f"**{team.get('name', 'Team')}** · "
            f"{request.get('requested_at', 'Waktu tidak tersedia')}"
        )
        requested_items = [
            f"{items.get(sku, {}).get('name', sku)} × {quantity}"
            for sku, quantity in request.get("items", {}).items()
            if int(quantity) > 0
        ]
        if requested_items:
            st.write("Stok: " + ", ".join(requested_items))
        amount = int(
            request.get(
                "cash_float_amount",
                request.get("amount", 0)
                if request.get("type") == "cash_float"
                else 0,
            )
        )
        if amount:
            st.write(f"Bon kembalian: {_format_money(amount)}")
        st.caption(f"Catatan team: {request.get('reason') or '-'}")
    if st.button("Mengerti", type="primary"):
        st.rerun()


@st.fragment(run_every="10s")
def _render_pending_event_request_notifications(
    event_id: str,
    data_path: str,
) -> None:
    store = load_event_store(data_path)
    event = next(
        (item for item in store["events"] if item.get("id") == event_id),
        None,
    )
    if event is None:
        return

    pending_requests = _pending_event_requests(event)
    notification_key = f"event_admin_notified_requests_{event_id}"
    notified_ids = set(st.session_state.get(notification_key, []))
    new_requests = [
        (team, request)
        for team, request in pending_requests
        if request.get("id") not in notified_ids
    ]
    if new_requests:
        notified_ids.update(
            request.get("id") for _, request in new_requests
        )
        st.session_state[notification_key] = list(notified_ids)
        _show_pending_event_request_dialog(new_requests, event)

    if pending_requests:
        items = _items_by_sku(event)
        st.error(
            f"🔔 Ada {len(pending_requests)} permintaan team yang menunggu "
            "persetujuan. Buka tab **Team & stok** untuk meninjau dan "
            "menyetujui atau menolak."
        )
        for team, request in pending_requests:
            item_details = [
                f"{items.get(sku, {}).get('name', sku)} × {quantity}"
                for sku, quantity in request.get("items", {}).items()
                if int(quantity) > 0
            ]
            amount = int(
                request.get(
                    "cash_float_amount",
                    request.get("amount", 0)
                    if request.get("type") == "cash_float"
                    else 0,
                )
            )
            details = item_details + (
                [f"bon {_format_money(amount)}"] if amount else []
            )
            st.markdown(
                f"- **{team.get('name', 'Team')}** · "
                f"{', '.join(details) or 'permintaan perlu ditinjau'}"
            )
    else:
        st.success("Tidak ada permintaan stok atau bon yang menunggu.")


def _render_event_admin(
    store: dict,
    brand_options: list[str],
    backup_callback,
    data_path: str,
) -> None:
    st.markdown("### Admin Event")
    if "event_admin_selection_reset" in st.session_state:
        selected_after_delete = st.session_state.pop(
            "event_admin_selection_reset"
        )
        if selected_after_delete:
            st.session_state["event_admin_selected"] = selected_after_delete
        else:
            st.session_state.pop("event_admin_selected", None)
    with st.expander("💾 Backup & load backup Supabase Event"):
        st.caption(
            "Backup menyimpan seluruh data Event ke Supabase. Load mengganti "
            "seluruh data Event lokal dengan snapshot terbaru."
        )
        backup_column, load_column = st.columns(2)
        with backup_column:
            if st.button(
                "⬆️ Backup ke Supabase",
                use_container_width=True,
                key="event_manual_supabase_backup",
            ):
                try:
                    with st.spinner("Menyimpan backup Event ke Supabase..."):
                        backup_event_store_to_supabase(data_path)
                except RuntimeError as exc:
                    st.error(f"Backup Event gagal: {exc}")
                else:
                    st.success("Backup Event berhasil disimpan ke Supabase.")
        with load_column:
            if st.button(
                "⬇️ Load dari Supabase",
                use_container_width=True,
                key="event_load_supabase_backup",
            ):
                try:
                    with st.spinner("Memuat backup Event terbaru..."):
                        st.session_state.pop(
                            "event_confirm_supabase_restore", None
                        )
                        st.session_state["event_pending_restore"] = (
                            get_latest_event_backup()
                        )
                except RuntimeError as exc:
                    st.error(f"Load backup Event gagal: {exc}")

        pending_restore = st.session_state.get("event_pending_restore")
        if pending_restore:
            backup_store = pending_restore["data"]
            backup_events = backup_store["events"]
            st.info(
                f"Backup: {pending_restore.get('created_at', 'Waktu tidak tersedia')} · "
                f"{len(backup_events)} event"
            )
            st.write(
                [
                    f"{event.get('name', 'Event tanpa nama')} "
                    f"({event.get('event_date', '-')})"
                    for event in backup_events
                ]
                or ["Backup tidak berisi event."]
            )
            confirm_restore = st.checkbox(
                "Saya memahami Load akan mengganti seluruh data Event lokal.",
                key="event_confirm_supabase_restore",
            )
            if st.button(
                "Konfirmasi & load backup",
                type="primary",
                disabled=not confirm_restore,
                key="event_confirm_load_supabase_backup",
            ):
                previous_store = dict(store)
                store.clear()
                store.update(backup_store)
                if _persist_event(store, backup_callback, data_path):
                    st.session_state.pop("event_pending_restore", None)
                    st.success("Backup Event berhasil dimuat.")
                    st.rerun()
                else:
                    store.clear()
                    store.update(previous_store)
    if not store["events"]:
        selected_event = None
    else:
        event_ids = [event["id"] for event in store["events"]]
        selected_id = st.selectbox(
            "Pilih event",
            event_ids,
            format_func=lambda value: next(
                f"{item['name']} — {item['event_date']} ({'Buka' if item['status'] == 'open' else 'Ditutup'})"
                for item in store["events"]
                if item["id"] == value
            ),
            key="event_admin_selected",
        )
        selected_event = next(
            event for event in store["events"] if event["id"] == selected_id
        )

    with st.expander("➕ Buat event", expanded=selected_event is None):
        with st.form("event_create_form", clear_on_submit=True):
            name = st.text_input("Nama event", max_chars=100)
            event_date = st.date_input("Tanggal event")
            selected_brands = st.multiselect(
                "Brand yang disiapkan untuk event",
                options=sorted(set(brand_options)),
                help="Tim hanya memilih brand yang diaktifkan admin pada event ini.",
            )
            create = st.form_submit_button("Buat event", type="primary")
        if create:
            all_brands = list(dict.fromkeys(selected_brands))
            if not name.strip():
                st.error("Nama event wajib diisi.")
            elif any(
                event["name"].strip().casefold() == name.strip().casefold()
                and event["event_date"] == event_date.isoformat()
                for event in store["events"]
            ):
                st.error("Event dengan nama dan tanggal yang sama sudah ada.")
            else:
                store["events"].append(
                    {
                        "id": str(uuid.uuid4()),
                        "name": name.strip(),
                        "event_date": event_date.isoformat(),
                        "status": "open",
                        "created_at": _now_wib(),
                        "brands": [
                            {"name": item, "mobile_price": 0, "opening_stock": 0}
                            for item in all_brands
                        ],
                        "merchandise": [],
                        "bundles": [],
                        "teams": [],
                        "coaching_issues": [],
                        "admin_cash_fund_additions": [],
                    }
                )
                if _persist_event(store, backup_callback, data_path):
                    st.rerun()

    if selected_event is None:
        st.info("Buat event untuk mengatur brand, harga, stok, dan team.")
        return

    event = selected_event
    closed = event.get("status") != "open"
    if not closed:
        _render_pending_event_request_notifications(event["id"], data_path)
    with st.expander("🗑️ Hapus event yang batal"):
        st.warning(
            f"Penghapusan **{event['name']}** bersifat permanen dan akan "
            "menghapus konfigurasi, team, permintaan, stok, penjualan, "
            "setoran, serta rekonsiliasi event ini. Snapshot backup "
            "terdahulu tetap tersimpan."
        )
        delete_name = st.text_input(
            "Ketik nama event untuk konfirmasi",
            key=f"event_delete_name_{event['id']}",
        )
        confirm_delete = st.checkbox(
            "Saya memahami seluruh data event akan dihapus.",
            key=f"event_delete_confirm_{event['id']}",
        )
        if st.button(
            "Hapus event secara permanen",
            type="primary",
            disabled=not (confirm_delete and delete_name == event["name"]),
            key=f"event_delete_button_{event['id']}",
        ):
            if not confirm_delete or delete_name != event["name"]:
                st.error("Konfirmasi penghapusan event belum lengkap.")
            else:
                try:
                    removed_index, removed_event = remove_event_from_store(
                        store, event["id"]
                    )
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    if _persist_event(store, backup_callback, data_path):
                        st.session_state["event_admin_selection_reset"] = (
                            store["events"][0]["id"]
                            if store["events"]
                            else None
                        )
                        st.rerun()
                    else:
                        store["events"].insert(removed_index, removed_event)
    tabs = st.tabs(
        [
            "Ringkasan",
            "Konfigurasi",
            "Team & stok",
            "Rekonsiliasi",
            "Download laporan",
        ]
    )

    with tabs[0]:
        _render_event_summary(event)
        if closed:
            st.info("Event ini sudah ditutup; penjualan dan pergerakan stok dikunci.")
            if st.button(
                "Buka kembali event",
                key=f"event_reopen_{event['id']}",
            ):
                event["status"] = "open"
                event.pop("closed_at", None)
                if _persist_event(store, backup_callback, data_path):
                    st.rerun()
        elif st.button(
            "Tutup event",
            type="primary",
            key=f"event_close_{event['id']}",
        ):
            unsettled = []
            missing_reports = []
            for team in event.get("teams", []):
                member_records = team.get("spg_records", {})
                legacy_activity = bool(
                    team.get("sales")
                    or team.get("closing_report")
                    or team.get("sales_reports")
                    or team.get("settlement")
                )
                use_member_records = (
                    team.get("channel") == "mobile"
                    and member_records
                    and (
                        not legacy_activity
                        or any(
                            record.get("stock_issues")
                            or record.get("cash_float_issues")
                            or record.get("closing_report")
                            or record.get("sales")
                            or record.get("sales_reports")
                            or record.get("settlement")
                            for record in member_records.values()
                        )
                    )
                )
                if use_member_records:
                    for member, record in member_records.items():
                        member_label = f"{team['name']} / {member}"
                        if not record.get("settlement"):
                            unsettled.append(member_label)
                        if not (
                            record.get("closing_report")
                            or record.get("sales")
                            or record.get("sales_reports")
                        ):
                            missing_reports.append(member_label)
                    if legacy_activity:
                        legacy_label = f"{team['name']} / riwayat team"
                        if not team.get("settlement"):
                            unsettled.append(legacy_label)
                        if not (
                            team.get("closing_report")
                            or team.get("sales")
                            or team.get("sales_reports")
                        ):
                            missing_reports.append(legacy_label)
                else:
                    if not team.get("settlement"):
                        unsettled.append(team["name"])
                    if not (
                        team.get("closing_report")
                        or team.get("sales")
                        or team.get("sales_reports")
                    ):
                        missing_reports.append(team["name"])
            pending_requests = [
                f"{team['name']} ({sum(1 for request in team.get('requests', []) if request.get('status') == 'pending')} permintaan)"
                for team in event.get("teams", [])
                if any(
                    request.get("status") == "pending"
                    for request in team.get("requests", [])
                )
            ]
            if not event.get("teams"):
                st.error("Daftarkan minimal satu team sebelum menutup event.")
            elif missing_reports:
                st.error(
                    "Minta laporan stok akhir dan penjualan dari team: "
                    + ", ".join(missing_reports)
                )
            elif unsettled:
                st.error(
                    "Selesaikan rekonsiliasi semua team terlebih dahulu: "
                    + ", ".join(unsettled)
                )
            elif pending_requests:
                st.error(
                    "Proses semua permintaan team sebelum menutup event: "
                    + ", ".join(pending_requests)
                )
            else:
                event["status"] = "closed"
                event["closed_at"] = _now_wib()
                if _persist_event(store, backup_callback, data_path):
                    st.rerun()

        with st.expander("⚠️ Reset seluruh data Event"):
            st.warning(
                "Reset akan menghapus konfigurasi brand dan merchandise, harga, "
                "stok, team/PIN, permintaan, penjualan, bon, pembinaan, dan "
                "rekonsiliasi dari Event ini. Nama dan tanggal Event dipertahankan "
                "agar dapat dikonfigurasi ulang. Snapshot backup sebelumnya tidak "
                "dihapus."
            )
            reset_key = f"event_reset_confirmation_{event['id']}"
            reset_token = st.session_state.get(reset_key)
            if not reset_token:
                if st.button(
                    "Mulai reset seluruh data",
                    key=f"event_start_reset_{event['id']}",
                ):
                    st.session_state[reset_key] = str(uuid.uuid4())
                    st.rerun()
            else:
                st.error(
                    "Tindakan ini tidak dapat dibatalkan dari aplikasi. "
                    "Pastikan Event dan data yang dipilih sudah benar."
                )
                confirmed = st.checkbox(
                    "Saya paham seluruh data operasional dan konfigurasi Event ini "
                    "akan dikosongkan.",
                    key=f"event_reset_confirm_{event['id']}_{reset_token}",
                )
                if st.button(
                    "Konfirmasi reset Event",
                    type="primary",
                    disabled=not confirmed,
                    key=f"event_confirm_reset_{event['id']}_{reset_token}",
                ):
                    original_event = event.copy()
                    reset_event_data(event)
                    if _persist_event(store, backup_callback, data_path):
                        st.session_state.pop(reset_key, None)
                        st.rerun()
                    event.clear()
                    event.update(original_event)

    with tabs[1]:
        if closed:
            st.info("Konfigurasi event yang ditutup hanya dapat dilihat.")
        else:
            st.caption(
                "Setelah ada distribusi stok, transaksi, pembinaan, atau bon, "
                "konfigurasi dikunci agar harga dan riwayat stok tetap konsisten."
            )
            if _event_has_activity(event):
                st.warning("Konfigurasi dikunci karena event sudah memiliki aktivitas.")
            else:
                existing_brands = {
                    str(item.get("name") or ""): item
                    for item in event.get("brands", [])
                    if item.get("name")
                }
                brand_choices = sorted(
                    set(brand_options)
                    | set(existing_brands)
                )
                st.markdown("#### Brand dan stok awal")
                st.caption("Pilih brand dari master rokok yang tersedia.")
                if brand_choices:
                    selected_brand_names = st.multiselect(
                        "Brand rokok",
                        options=brand_choices,
                        default=[
                            name
                            for name in existing_brands
                            if name in brand_choices
                        ],
                        key=f"event_brand_selection_v2_{event['id']}",
                    )
                else:
                    st.warning(
                        "Master brand rokok kosong; brand tidak dapat "
                        "ditambahkan sampai master tersedia."
                    )
                    selected_brand_names = []
                merchandise_frame = pd.DataFrame(
                    event.get("merchandise", []),
                    columns=["name", "opening_stock"],
                )
                with st.form(
                    f"event_config_form_{event['id']}",
                    clear_on_submit=True,
                ):
                    brand_details = {}
                    for brand_name in selected_brand_names:
                        previous_brand = existing_brands.get(brand_name, {})
                        st.markdown(f"**{brand_name}**")
                        price_column, stock_column = st.columns(2)
                        with price_column:
                            mobile_price = st.number_input(
                                "Harga mobile (Rp)",
                                min_value=0,
                                step=1000,
                                value=int(previous_brand.get("mobile_price", 0)),
                                key=(
                                    f"event_brand_price_{event['id']}_"
                                    f"{brand_name}"
                                ),
                            )
                        with stock_column:
                            opening_stock = st.number_input(
                                "Stok awal gudang",
                                min_value=0,
                                step=1,
                                value=int(previous_brand.get("opening_stock", 0)),
                                key=(
                                    f"event_brand_stock_{event['id']}_"
                                    f"{brand_name}"
                                ),
                            )
                        brand_details[brand_name] = {
                            "mobile_price": mobile_price,
                            "opening_stock": opening_stock,
                        }
                    st.markdown("#### Merchandise dan stok awal")
                    edited_merchandise = st.data_editor(
                        merchandise_frame,
                        num_rows="dynamic",
                        use_container_width=True,
                        key=f"event_merch_editor_{event['id']}",
                    )
                    save_config = st.form_submit_button(
                        "Simpan konfigurasi event",
                        type="primary",
                    )
                if save_config:
                    brands = []
                    merchandise = []
                    try:
                        for item_name in selected_brand_names:
                            details = brand_details[item_name]
                            price = _quantity_or_amount(
                                details["mobile_price"], "Harga brand"
                            )
                            stock = _quantity_or_amount(
                                details["opening_stock"], "Stok awal"
                            )
                            brands.append(
                                {
                                    "name": item_name,
                                    "mobile_price": price,
                                    "opening_stock": stock,
                                }
                            )
                        for row in edited_merchandise.to_dict("records"):
                            item_name = _clean_text(row.get("name"))
                            if not item_name:
                                continue
                            stock = _quantity_or_amount(
                                row.get("opening_stock", 0) or 0, "Stok merchandise"
                            )
                            merchandise.append(
                                {"name": item_name, "opening_stock": stock}
                            )
                    except (TypeError, ValueError) as exc:
                        st.error(f"Konfigurasi tidak valid: {exc}")
                    else:
                        brand_names = [item["name"].casefold() for item in brands]
                        merchandise_names = [
                            item["name"].casefold() for item in merchandise
                        ]
                        if len(set(brand_names)) != len(brand_names):
                            st.error("Nama brand tidak boleh duplikat.")
                        elif len(set(merchandise_names)) != len(merchandise_names):
                            st.error("Nama merchandise tidak boleh duplikat.")
                        else:
                            configured_skus = {
                                _sku("brand", item["name"]) for item in brands
                            } | {
                                _sku("merchandise", item["name"])
                                for item in merchandise
                            }
                            bundle_skus = {
                                str(component.get("sku") or "")
                                for bundle in event.get("bundles", [])
                                for component in bundle.get("components", [])
                            }
                            removed_bundle_items = bundle_skus - configured_skus
                            if removed_bundle_items:
                                st.error(
                                    "Brand/merchandise masih digunakan oleh paket booth: "
                                    + ", ".join(sorted(removed_bundle_items))
                                )
                            else:
                                event["brands"] = brands
                                event["merchandise"] = merchandise
                                if _persist_event(store, backup_callback, data_path):
                                    st.rerun()

            if event.get("brands") and event.get("merchandise"):
                with st.expander("➕ Tambah paket bundling booth"):
                    bundle_options = ["Paket baru"] + [
                        item["name"] for item in event.get("bundles", [])
                    ]
                    selected_bundle_name = st.selectbox(
                        "Pilih paket untuk dibuat atau diedit",
                        bundle_options,
                        key=f"event_bundle_select_{event['id']}",
                    )
                    selected_bundle = next(
                        (
                            item
                            for item in event.get("bundles", [])
                            if item["name"] == selected_bundle_name
                        ),
                        None,
                    )
                    sku_to_component = {
                        _sku("brand", item["name"]): {
                            "jenis": "Rokok",
                            "nama_item": item["name"],
                        }
                        for item in event.get("brands", [])
                    }
                    sku_to_component.update(
                        {
                            _sku("merchandise", item["name"]): {
                                "jenis": "Merchandise",
                                "nama_item": item["name"],
                            }
                            for item in event.get("merchandise", [])
                        }
                    )
                    component_rows = [
                        {
                            **sku_to_component[component["sku"]],
                            "jumlah": int(component["quantity"]),
                        }
                        for component in (selected_bundle or {}).get(
                            "components", []
                        )
                        if component.get("sku") in sku_to_component
                    ]
                    if not component_rows:
                        component_rows = [
                            {
                                "jenis": "Rokok",
                                "nama_item": event["brands"][0]["name"],
                                "jumlah": 1,
                            }
                        ]
                    item_options = [
                        item["name"] for item in event.get("brands", [])
                    ] + [
                        item["name"] for item in event.get("merchandise", [])
                    ]
                    with st.form(
                        f"event_bundle_form_{event['id']}",
                        clear_on_submit=True,
                    ):
                        bundle_name = st.text_input(
                            "Nama paket",
                            value=(
                                selected_bundle_name
                                if selected_bundle
                                else ""
                            ),
                        )
                        bundle_price = st.number_input(
                            "Harga jual paket (Rp)",
                            min_value=0,
                            step=1000,
                            value=int((selected_bundle or {}).get("price", 0)),
                        )
                        edited_components = st.data_editor(
                            pd.DataFrame(
                                component_rows,
                                columns=["jenis", "nama_item", "jumlah"],
                            ),
                            num_rows="dynamic",
                            column_config={
                                "jenis": st.column_config.SelectboxColumn(
                                    "Jenis",
                                    options=["Rokok", "Merchandise"],
                                    required=True,
                                ),
                                "nama_item": st.column_config.SelectboxColumn(
                                    "Komponen",
                                    options=item_options,
                                    required=True,
                                ),
                                "jumlah": st.column_config.NumberColumn(
                                    "Jumlah per paket",
                                    min_value=1,
                                    step=1,
                                    required=True,
                                ),
                            },
                            use_container_width=True,
                            key=f"event_bundle_components_{event['id']}",
                        )
                        save_bundle = st.form_submit_button(
                            "Simpan paket bundling",
                            type="primary",
                        )
                    if save_bundle:
                        if not bundle_name.strip():
                            st.error("Nama paket wajib diisi.")
                        else:
                            components = []
                            try:
                                for row in edited_components.to_dict("records"):
                                    kind = _clean_text(row.get("jenis"))
                                    item_name = _clean_text(row.get("nama_item"))
                                    quantity = _quantity_or_amount(
                                        row.get("jumlah") or 0,
                                        "Jumlah komponen",
                                        minimum=1,
                                    )
                                    sku = _sku(
                                        "brand"
                                        if kind == "Rokok"
                                        else "merchandise",
                                        item_name,
                                    )
                                    if sku not in sku_to_component:
                                        raise ValueError(
                                            "Pilih komponen yang valid."
                                        )
                                    if quantity < 1:
                                        raise ValueError(
                                            "Jumlah komponen harus minimal 1."
                                        )
                                    components.append(
                                        {"sku": sku, "quantity": quantity}
                                    )
                            except (TypeError, ValueError) as exc:
                                st.error(f"Komponen paket tidak valid: {exc}")
                            else:
                                component_kinds = {
                                    sku.split(":", 1)[0]
                                    for sku in [
                                        component["sku"]
                                        for component in components
                                    ]
                                }
                                if (
                                    int(bundle_price) <= 0
                                    or "brand" not in component_kinds
                                    or "merchandise" not in component_kinds
                                ):
                                    st.error(
                                        "Paket harus memiliki harga lebih dari nol, "
                                        "minimal satu brand rokok dan satu merchandise."
                                    )
                                else:
                                    existing = next(
                                        (
                                            item
                                            for item in event.get("bundles", [])
                                            if item["name"].casefold()
                                            == bundle_name.strip().casefold()
                                        ),
                                        None,
                                    )
                                    if (
                                        existing
                                        and existing is not selected_bundle
                                    ):
                                        st.error(
                                            "Nama paket sudah digunakan."
                                        )
                                    else:
                                        bundle_record = {
                                            "name": bundle_name.strip(),
                                            "price": int(bundle_price),
                                            "components": components,
                                        }
                                        if existing:
                                            existing.update(bundle_record)
                                        else:
                                            event.setdefault(
                                                "bundles", []
                                            ).append(bundle_record)
                                        if _persist_event(
                                            store, backup_callback, data_path
                                        ):
                                            st.rerun()
            if event.get("bundles"):
                st.markdown("#### Paket booth")
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Nama paket": bundle["name"],
                                "Harga": bundle["price"],
                                "Komponen": ", ".join(
                                    f"{component['sku']} × {component['quantity']}"
                                    for component in bundle.get("components", [])
                                ),
                            }
                            for bundle in event["bundles"]
                        ]
                    ),
                    hide_index=True,
                    use_container_width=True,
                )

    with tabs[2]:
        if closed:
            st.info("Event ditutup.")
        else:
            st.caption(
                "Stok awal gudang dicatat pada tab Konfigurasi. Team mengajukan "
                "stok awal/tambahan dan bon kembalian dari akunnya sendiri; "
                "stok dan bon baru diserahkan setelah admin menyetujui. "
                "Bon menggunakan dana tunai admin yang tersedia."
            )
            st.markdown("#### Dana tunai admin")
            cash_fund = admin_cash_fund_summary(event)
            fund_columns = st.columns(4)
            fund_columns[0].metric(
                "Dana masuk", _format_money(cash_fund["funded"])
            )
            fund_columns[1].metric(
                "Bon dibagikan", _format_money(cash_fund["issued"])
            )
            fund_columns[2].metric(
                "Bon dikembalikan", _format_money(cash_fund["returned"])
            )
            fund_columns[3].metric(
                "Saldo tersedia", _format_money(cash_fund["available"])
            )
            if cash_fund["available"] < 0:
                st.warning(
                    "Saldo dana tunai admin negatif karena bon historis belum "
                    "memiliki pencatatan dana. Catat dana masuk sebelum "
                    "menyetujui bon baru."
                )
            with st.expander(
                "➕ Catat / tambah dana tunai admin",
                expanded=not event.get("admin_cash_fund_additions"),
            ):
                with st.form(
                    f"event_admin_cash_fund_{event['id']}",
                    clear_on_submit=True,
                ):
                    cash_funding_amount = st.number_input(
                        "Jumlah uang tunai yang disediakan (Rp)",
                        min_value=0,
                        step=10000,
                    )
                    cash_funding_note = st.text_input(
                        "Catatan (opsional)", max_chars=250
                    )
                    add_cash_funding = st.form_submit_button(
                        "Catat dana masuk"
                    )
                if add_cash_funding:
                    try:
                        record_admin_cash_funding(
                            event,
                            cash_funding_amount,
                            cash_funding_note,
                        )
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        if _persist_event(store, backup_callback, data_path):
                            st.rerun()
            funding_rows = [
                {
                    "Tanggal": item.get("created_at", ""),
                    "Dana masuk": _format_money(item.get("amount", 0)),
                    "Catatan": item.get("note", ""),
                }
                for item in reversed(event.get("admin_cash_fund_additions", []))
            ]
            if funding_rows:
                st.dataframe(
                    pd.DataFrame(funding_rows),
                    hide_index=True,
                    use_container_width=True,
                )
            else:
                st.info("Belum ada dana tunai admin yang dicatat.")
            with st.expander("➕ Daftarkan team Event"):
                with st.form(
                    f"event_team_create_{event['id']}",
                    clear_on_submit=True,
                ):
                    team_name = st.text_input("Nama team")
                    channel_label = st.selectbox(
                        "Kanal penjualan", list(CHANNELS)
                    )
                    member_one = st.text_input("Nama anggota 1")
                    member_two = st.text_input("Nama anggota 2")
                    team_pin = st.text_input(
                        "PIN login team (minimal 4 angka)",
                        type="password",
                        max_chars=8,
                    )
                    create_team = st.form_submit_button(
                        "Simpan team", type="primary"
                    )
                if create_team:
                    if not team_name.strip() or not member_one.strip() or not member_two.strip():
                        st.error("Nama team dan kedua anggota wajib diisi.")
                    elif len(team_pin) < 4 or not team_pin.isdigit():
                        st.error("PIN harus terdiri dari 4–8 angka.")
                    elif member_one.strip().casefold() == member_two.strip().casefold():
                        st.error("Nama kedua anggota team harus berbeda.")
                    elif any(
                        team["name"].casefold() == team_name.strip().casefold()
                        for team in event.get("teams", [])
                    ):
                        st.error("Nama team sudah ada di event ini.")
                    else:
                        members = [member_one.strip(), member_two.strip()]
                        channel = CHANNELS[channel_label]
                        event.setdefault("teams", []).append(
                            {
                                "id": str(uuid.uuid4()),
                                "name": team_name.strip(),
                                "channel": channel,
                                "members": members,
                                "spg_records": (
                                    {
                                        member: _new_spg_record(member)
                                        for member in members
                                    }
                                    if channel == "mobile"
                                    else {}
                                ),
                                "pin_hash": _pin_hash(team_pin),
                                "stock_issues": [],
                                "stock_returned": {},
                                "stock_returned_current": {},
                                "cash_float_issues": [],
                                "cash_float_returned_total": 0,
                                "requests": [],
                                "sales_reports": [],
                                "sales": [],
                                "settlement": None,
                            }
                        )
                        if _persist_event(store, backup_callback, data_path):
                            st.rerun()

            teams = event.get("teams", [])
            if not teams:
                st.info("Daftarkan team untuk mulai mengatur stok dan bon.")
            else:
                team_by_id = {team["id"]: team for team in teams}
                selected_team_id = st.selectbox(
                    "Pilih team",
                    list(team_by_id),
                    format_func=lambda value: (
                        f"{team_by_id[value]['name']} "
                        f"({CHANNELS.get(team_by_id[value]['channel'], '')})"
                        + (
                            f" · {sum(1 for request in team_by_id[value].get('requests', []) if request.get('status') == 'pending')} permintaan"
                            if any(
                                request.get("status") == "pending"
                                for request in team_by_id[value].get("requests", [])
                            )
                            else ""
                        )
                    ),
                    key=f"event_stock_team_{event['id']}",
                )
                team = team_by_id[selected_team_id]
                with st.expander("🔑 Atur ulang PIN login team"):
                    with st.form(
                        f"event_team_pin_reset_{event['id']}_{team['id']}",
                        clear_on_submit=True,
                    ):
                        replacement_pin = st.text_input(
                            "PIN baru (4–8 angka)",
                            type="password",
                            max_chars=8,
                        )
                        confirm_pin = st.text_input(
                            "Ulangi PIN baru",
                            type="password",
                            max_chars=8,
                        )
                        reset_pin = st.form_submit_button("Simpan PIN baru")
                    if reset_pin:
                        if (
                            len(replacement_pin) < 4
                            or not replacement_pin.isdigit()
                            or replacement_pin != confirm_pin
                        ):
                            st.error(
                                "PIN harus 4–8 angka dan kedua isian harus sama."
                            )
                        else:
                            team["pin_hash"] = _pin_hash(replacement_pin)
                            if _persist_event(store, backup_callback, data_path):
                                st.rerun()

                pending_team_requests = [
                    request
                    for request in team.get("requests", [])
                    if request.get("status") == "pending"
                ]
                st.markdown("#### Permintaan team")
                if not pending_team_requests:
                    st.caption("Tidak ada permintaan yang menunggu persetujuan.")
                for request in pending_team_requests:
                    request_type = request.get("type")
                    has_stock_request = request_type in {"stock", "distribution"}
                    has_float_request = request_type in {"cash_float", "distribution"}
                    request_title = (
                        "Permintaan stok awal/bon awal"
                        if not _team_issued_stock(team)
                        and not team.get("cash_float_issues")
                        else "Permintaan stok/bon tambahan"
                    )
                    with st.expander(
                        f"{request_title} — {request.get('requested_at', '')}"
                    ):
                        if has_stock_request and request.get("items"):
                            requested_rows = [
                                {
                                    "Produk": _items_by_sku(event).get(sku, {}).get(
                                        "name", sku
                                    ),
                                    "Jumlah": quantity,
                                }
                                for sku, quantity in request.get("items", {}).items()
                            ]
                            st.dataframe(
                                pd.DataFrame(requested_rows),
                                hide_index=True,
                                use_container_width=True,
                            )
                        requested_float = (
                            request.get("cash_float_amount", 0)
                            if request_type == "distribution"
                            else request.get("amount", 0)
                        )
                        if has_float_request and int(requested_float) > 0:
                            st.write(
                                f"Bon kembalian: {_format_money(requested_float)}"
                            )
                            st.caption(
                                "Saldo dana tunai admin saat ini: "
                                f"{_format_money(admin_cash_fund_summary(event)['available'])}"
                            )
                        st.caption(f"Alasan team: {request.get('reason', '-')}")
                        with st.form(
                            f"event_resolve_request_{event['id']}_{request['id']}",
                            clear_on_submit=True,
                        ):
                            admin_note = st.text_input(
                                "Catatan admin (opsional)"
                            )
                            approve_column, reject_column = st.columns(2)
                            with approve_column:
                                approve = st.form_submit_button(
                                    "Setujui permintaan",
                                    type="primary",
                                )
                            with reject_column:
                                reject = st.form_submit_button("Tolak permintaan")
                        if approve or reject:
                            try:
                                resolve_team_request(
                                    event,
                                    team,
                                    request["id"],
                                    approve=approve,
                                    admin_note=admin_note,
                                )
                            except ValueError as exc:
                                st.error(str(exc))
                            else:
                                if _persist_event(
                                    store, backup_callback, data_path
                                ):
                                    st.rerun()

                stock_items = _items_by_sku(event)
                st.markdown("#### Stok & bon yang sudah disetujui")
                st.caption(
                    "Stok dan bon baru tercatat sebagai diserahkan setelah admin "
                    "menyetujui pengajuan team."
                )
                record_rows = []
                seen_stock_skus = set()
                for issue in team.get("stock_issues", []):
                    sku = str(issue.get("sku") or "")
                    source = (
                        "Permintaan team · "
                        + (
                            "Tambahan"
                            if issue.get("kind") == "topup"
                            else "Stok awal"
                        )
                        if issue.get("request_id")
                        else "Tambahan"
                        if issue.get("kind") == "topup" or sku in seen_stock_skus
                        else "Stok awal"
                    )
                    seen_stock_skus.add(sku)
                    record_rows.append(
                        {
                            "Tanggal": issue.get("created_at", ""),
                            "Jenis": "Stok",
                            "Item": stock_items.get(sku, {}).get("name", sku),
                            "Jumlah": int(issue.get("quantity", 0)),
                            "Sumber": source,
                        }
                    )
                for issue in team.get("cash_float_issues", []):
                    record_rows.append(
                        {
                            "Tanggal": issue.get("created_at", ""),
                            "Jenis": "Bon kembalian",
                            "Item": "Uang tunai",
                            "Jumlah": _format_money(issue.get("amount", 0)),
                            "Sumber": (
                                "Permintaan team · "
                                + (
                                    "Bon tambahan"
                                    if issue.get("kind") == "topup"
                                    else "Bon awal"
                                )
                                if issue.get("request_id")
                                else "Tambahan"
                                if issue.get("kind") == "topup"
                                else "Bon awal"
                            ),
                        }
                    )
                if record_rows:
                    st.dataframe(
                        pd.DataFrame(record_rows),
                        hide_index=True,
                        use_container_width=True,
                    )
                else:
                    st.info("Belum ada stok atau bon yang diserahkan ke team.")
                st.write(
                    {
                        "Sisa stok di team": {
                            stock_items.get(sku, {}).get("name", sku): quantity
                            for sku, quantity in team_stock_balances(
                                team, event
                            ).items()
                        },
                        "Total bon dibagikan": _format_money(
                            sum(
                                int(issue.get("amount", 0))
                                for issue in team.get("cash_float_issues", [])
                            )
                        ),
                    }
                )

            st.markdown("#### Pengeluaran rokok untuk pembinaan")
            brands = event.get("brands", [])
            if brands:
                with st.form(
                    f"event_coaching_{event['id']}",
                    clear_on_submit=True,
                ):
                    brand_names = [item["name"] for item in brands]
                    coaching_brand = st.selectbox(
                        "Brand rokok", brand_names
                    )
                    coaching_quantity = st.number_input(
                        "Jumlah bungkus", min_value=1, step=1
                    )
                    coaching_recipient = st.text_input(
                        "Penerima / keterangan pembinaan"
                    )
                    issue_coaching = st.form_submit_button(
                        "Catat pengeluaran pembinaan"
                    )
                if issue_coaching:
                    sku = _sku("brand", coaching_brand)
                    if coaching_quantity > central_stock_balances(event).get(sku, 0):
                        st.error("Stok gudang tidak cukup untuk pengeluaran ini.")
                    elif not coaching_recipient.strip():
                        st.error("Penerima/keterangan wajib diisi.")
                    else:
                        event["coaching_issues"].append(
                            {
                                "sku": sku,
                                "brand": coaching_brand,
                                "quantity": int(coaching_quantity),
                                "recipient": coaching_recipient.strip(),
                                "created_at": _now_wib(),
                            }
                        )
                        if _persist_event(store, backup_callback, data_path):
                            st.rerun()

    with tabs[3]:
        if closed:
            st.info(
                "Event sudah ditutup. Untuk mengubah rekonsiliasi, buka kembali event terlebih dahulu."
            )
        elif not event.get("teams"):
            st.info("Belum ada team untuk direkonsiliasi.")
        else:
            team_by_id = {team["id"]: team for team in event["teams"]}
            selected_team_id = st.selectbox(
                "Team untuk rekonsiliasi",
                list(team_by_id),
                format_func=lambda value: team_by_id[value]["name"],
                key=f"event_settlement_team_{event['id']}",
            )
            parent_team = team_by_id[selected_team_id]
            if parent_team.get("channel") == "mobile":
                member_records = _spg_records(parent_team)
                settlement_options = {
                    member: record for member, record in member_records.items()
                }
                if (
                    parent_team.get("sales")
                    or parent_team.get("closing_report")
                    or parent_team.get("sales_reports")
                    or parent_team.get("settlement")
                ):
                    settlement_options["__team_legacy__"] = parent_team
                selected_member = st.selectbox(
                    "SPG / laporan lama untuk rekonsiliasi",
                    list(settlement_options),
                    format_func=lambda value: (
                        f"{parent_team['name']} / riwayat team"
                        if value == "__team_legacy__"
                        else value
                    ),
                    key=f"event_settlement_spg_{event['id']}_{parent_team['id']}",
                )
                team = settlement_options[selected_member]
                st.caption(
                    "Rekonsiliasi untuk "
                    + (
                        f"{parent_team['name']} / riwayat team."
                        if selected_member == "__team_legacy__"
                        else f"{parent_team['name']} / {selected_member}."
                    )
                )
            else:
                team = parent_team
            closing_report = team.get("closing_report")
            team_cash_reported, team_qris_reported = _reported_payments(team)
            expected_total = _expected_total_sales(team)
            st.markdown(
                f"**Omzet terhitung dari stok/paket:** {_format_money(expected_total)}  \n"
                f"**Tunai dilaporkan:** {_format_money(team_cash_reported)} · "
                f"**Nominal QRIS dilaporkan:** {_format_money(team_qris_reported)}"
            )
            if not closing_report and not team.get("sales"):
                st.warning("SPG ini belum mengirim laporan stok akhir dan penjualan.")
            issued_float = sum(
                int(item["amount"]) for item in team.get("cash_float_issues", [])
            )
            st.caption(f"Total bon uang yang sudah dibagikan: {_format_money(issued_float)}")
            balances = team_stock_balances(team, event)
            item_lookup = _items_by_sku(event)
            current_settlement = team.get("settlement") or {}
            with st.form(
                f"event_settlement_form_{event['id']}_{team['id']}",
                clear_on_submit=True,
            ):
                st.markdown("#### Hasil hitung uang dan setoran")
                cash_received = st.number_input(
                    "Uang hasil penjualan tunai diterima admin (Rp)",
                    min_value=0,
                    step=10000,
                    value=int(
                        (team.get("settlement") or {}).get(
                            "cash_sales_received", team_cash_reported
                        )
                    ),
                )
                qris_received = st.number_input(
                    "Pembayaran QRIS terkonfirmasi (Rp)",
                    min_value=0,
                    step=10000,
                    value=int(
                        (team.get("settlement") or {}).get(
                            "qris_received", team_qris_reported
                        )
                    ),
                )
                float_returned = st.number_input(
                    "Bon kembalian dikembalikan (Rp)",
                    min_value=0,
                    step=10000,
                    value=int(
                        team["cash_float_returned_total"]
                        if team.get("cash_float_returned_total") is not None
                        else (team.get("settlement") or {}).get(
                            "cash_float_returned", 0
                        )
                    ),
                )
                st.markdown("#### Stok sisa dikembalikan ke gudang")
                return_values = {}
                issued_breakdown = _team_issued_stock_breakdown(team)
                for sku, item in item_lookup.items():
                    previously_returned = int(
                        _current_stock_returns(team).get(sku, 0)
                    )
                    initial_issued, additional_issued = issued_breakdown.get(
                        sku, (0, 0)
                    )
                    report_return = int(
                        (closing_report or {})
                        .get("closing_stock", {})
                        .get(sku, previously_returned)
                    )
                    maximum_return = max(
                        balances.get(sku, 0) + previously_returned, 0
                    )
                    return_values[sku] = st.number_input(
                        f"{item['name']} (sisa di team {balances.get(sku, 0)}; "
                        f"stok awal {initial_issued} + tambahan {additional_issued})",
                        min_value=0,
                        max_value=maximum_return,
                        value=min(report_return, maximum_return),
                        step=1,
                        key=f"return_{event['id']}_{team['id']}_{sku}",
                    )
                save_settlement = st.form_submit_button(
                    "Simpan rekonsiliasi team",
                    type="primary",
                )
            if save_settlement:
                if not closing_report and not team.get("sales"):
                    st.error(
                        "SPG ini harus mengirim laporan stok akhir dan penjualan terlebih dahulu."
                    )
                elif float_returned > issued_float:
                    st.error("Bon dikembalikan tidak boleh melebihi bon dibagikan.")
                elif any(
                    quantity
                    > balances.get(sku, 0)
                    + int(_current_stock_returns(team).get(sku, 0))
                    for sku, quantity in return_values.items()
                ):
                    st.error("Jumlah stok kembali melebihi stok yang tersisa di team.")
                else:
                    cumulative_returns = dict(team.get("stock_returned", {}))
                    current_returns = _current_stock_returns(team)
                    for sku, quantity in current_returns.items():
                        cumulative_returns[sku] = max(
                            0,
                            int(cumulative_returns.get(sku, 0))
                            - int(quantity),
                        )
                    for sku, quantity in return_values.items():
                        if quantity:
                            cumulative_returns[sku] = (
                                int(cumulative_returns.get(sku, 0))
                                + int(quantity)
                            )
                    team["stock_returned"] = {
                        sku: quantity
                        for sku, quantity in cumulative_returns.items()
                        if quantity
                    }
                    team["stock_returned_current"] = {
                        sku: int(quantity)
                        for sku, quantity in return_values.items()
                        if quantity
                    }
                    team["settlement"] = {
                        "cash_sales_received": int(cash_received),
                        "qris_received": int(qris_received),
                        "cash_float_returned": int(float_returned),
                        "stock_returned": {
                            sku: int(quantity)
                            for sku, quantity in return_values.items()
                            if quantity
                        },
                        "saved_at": _now_wib(),
                    }
                    team["cash_float_returned_total"] = int(float_returned)
                    if _persist_event(store, backup_callback, data_path):
                        st.rerun()

            settlement = team.get("settlement")
            if settlement:
                reported_total = team_cash_reported + team_qris_reported
                received_total = int(settlement["cash_sales_received"]) + int(
                    settlement["qris_received"]
                )
                float_difference = int(settlement["cash_float_returned"]) - issued_float
                st.markdown("#### Selisih yang perlu ditinjau")
                st.write(
                    {
                        "Selisih laporan vs omzet terhitung": _format_money(
                            reported_total - expected_total
                        ),
                        "Selisih setoran admin vs laporan team": _format_money(
                            received_total - reported_total
                        ),
                        "Selisih bon": _format_money(float_difference),
                    }
                )

    with tabs[4]:
        st.markdown("#### Laporan Event dalam format Excel")
        st.caption(
            "File berisi rekap dan rincian stok rokok, merchandise, pembinaan, "
            "stok akhir gudang/team, serta setoran tunai, QRIS, dan bon."
        )
        st.download_button(
            "⬇️ Download Laporan Event (.xlsx)",
            data=build_event_report_excel(event),
            file_name=f"Laporan_Event_{event.get('event_date', 'event')}.xlsx",
            mime=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ),
            use_container_width=True,
            key=f"event_download_report_{event['id']}",
        )


def render_event_page(
    *,
    brand_options: list[str],
    verify_admin,
    backup_callback,
    home_callback=None,
    data_path: str = EVENT_DATA_FILE,
) -> None:
    st.title("🎪 Penjualan Rokok Event")
    st.caption(
        "Halaman Event berdiri sendiri dan tidak memakai jadwal, geotag, "
        "atau batasan brand SPG reguler."
    )
    with st.sidebar:
        if st.button("⬅️ Kembali ke aplikasi reguler", use_container_width=True):
            for key in ("event_logged_in", "event_team_id", "event_id", "event_role"):
                st.session_state.pop(key, None)
            if home_callback:
                home_callback()
            else:
                st.query_params.clear()
                st.rerun()

    try:
        store = load_event_store(data_path)
    except RuntimeError as exc:
        st.error(str(exc))
        st.stop()
    backup_status = st.session_state.pop("event_backup_status", None)
    if backup_status:
        if backup_status["ok"]:
            st.success(backup_status["message"])
        else:
            st.warning(backup_status["message"])

    if (
        st.session_state.get("event_logged_in")
        and st.session_state.get("event_role") == "admin"
    ):
        if st.button("Keluar dari Admin Event", key="event_admin_logout"):
            for key in ("event_logged_in", "event_team_id", "event_id", "event_role"):
                st.session_state.pop(key, None)
            st.rerun()
        _render_event_admin(
            store,
            brand_options,
            backup_callback,
            data_path,
        )
        return

    if (
        st.session_state.get("event_logged_in")
        and st.session_state.get("event_role") == "team"
    ):
        event = next(
            (
                item
                for item in store["events"]
                if item.get("id") == st.session_state.get("event_id")
            ),
            None,
        )
        team = (
            next(
                (
                    item
                    for item in event.get("teams", [])
                    if item.get("id") == st.session_state.get("event_team_id")
                ),
                None,
            )
            if event
            else None
        )
        if (
            st.session_state.get("event_role") != "team"
            or not event
            or not team
            or event.get("status") != "open"
        ):
            st.session_state.pop("event_logged_in", None)
            st.session_state.pop("event_team_id", None)
            st.session_state.pop("event_id", None)
            st.session_state.pop("event_role", None)
            st.rerun()

        st.markdown(
            f"**Event:** {event['name']} · **Team:** {team['name']} · "
            f"**Kanal:** {CHANNELS.get(team['channel'], team['channel'])}"
        )
        st.caption("Anggota: " + " & ".join(team.get("members", [])))
        if st.button("Keluar dari Event", key="event_team_logout"):
            for key in ("event_logged_in", "event_team_id", "event_id", "event_role"):
                st.session_state.pop(key, None)
            st.rerun()

        balances = team_stock_balances(team, event)
        items = _items_by_sku(event)
        parent_team = team
        if team.get("channel") == "mobile":
            spg_records = _spg_records(parent_team)
            st.markdown("#### Stok tersedia per SPG")
            inventory_columns = st.columns(2)
            for index, (member, record) in enumerate(spg_records.items()):
                with inventory_columns[index % len(inventory_columns)]:
                    st.markdown(f"**{member}**")
                    member_balances = team_stock_balances(record, event)
                    st.dataframe(
                        pd.DataFrame(
                            [
                                {
                                    "Produk": item["name"],
                                    "Sisa": member_balances.get(sku, 0),
                                }
                                for sku, item in items.items()
                            ]
                        ),
                        hide_index=True,
                        use_container_width=True,
                    )
            unallocated_stock = _unallocated_team_stock(parent_team, event)
            st.caption(
                "Stok team yang belum dibagikan: "
                + (
                    "; ".join(
                        f"{items.get(sku, {}).get('name', sku)} {quantity}"
                        for sku, quantity in sorted(unallocated_stock.items())
                        if quantity
                    )
                    or "tidak ada"
                )
            )

            st.markdown("#### Pembagian stok dan bon ke SPG")
            available_for_allocation = _unallocated_team_stock(
                parent_team, event
            )
            available_float = _unallocated_team_cash_float(parent_team)
            st.caption(
                "Stok dan bon hanya dapat dibagikan dari jumlah yang sudah "
                "disetujui admin. "
                f"Bon team yang belum dibagikan: "
                f"{_format_money(available_float)}."
            )
            with st.form(
                f"team_spg_allocation_{event['id']}_{parent_team['id']}",
                clear_on_submit=True,
            ):
                stock_allocations = {}
                cash_allocations = {}
                allocation_columns = st.columns(2)
                for index, member in enumerate(spg_records):
                    with allocation_columns[index % len(allocation_columns)]:
                        st.markdown(f"**{member}**")
                        member_stock = {}
                        for sku, item in items.items():
                            widget_key = (
                                f"spg_stock_allocation_{event['id']}_"
                                f"{parent_team['id']}_{member}_{sku}"
                            )
                            member_stock[sku] = st.number_input(
                                f"{item['name']} (stok team belum dibagikan "
                                f"{available_for_allocation.get(sku, 0)})",
                                min_value=0,
                                max_value=max(
                                    available_for_allocation.get(sku, 0),
                                    int(st.session_state.get(widget_key, 0)),
                                ),
                                step=1,
                                key=widget_key,
                            )
                        stock_allocations[member] = member_stock
                        cash_allocations[member] = st.number_input(
                            f"Bon kembalian {member} (Rp)",
                            min_value=0,
                            step=10000,
                            key=(
                                f"spg_cash_allocation_{event['id']}_"
                                f"{parent_team['id']}_{member}"
                            ),
                        )
                submit_allocation = st.form_submit_button(
                    "Simpan pembagian ke SPG",
                    type="primary",
                )
            if submit_allocation:
                try:
                    allocate_team_resources_to_spgs(
                        event,
                        parent_team,
                        stock_allocations,
                        cash_allocations,
                    )
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    if _persist_event(store, backup_callback, data_path):
                        st.rerun()
        else:
            st.markdown("#### Stok yang tersedia pada team")
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Produk": items.get(sku, {}).get("name", sku),
                            "Sisa": quantity,
                        }
                        for sku, quantity in balances.items()
                    ]
                ),
                hide_index=True,
                use_container_width=True,
            )

        team_requests = team.get("requests", [])
        pending_requests = [
            request
            for request in team_requests
            if request.get("status") == "pending"
        ]
        issued_stock = _team_issued_stock(team)
        issued_float = sum(
            int(issue.get("amount", 0))
            for issue in team.get("cash_float_issues", [])
        )
        warehouse_balances = central_stock_balances(event)
        request_form_revision_key = (
            f"team_distribution_request_form_revision_{event['id']}_{team['id']}"
        )
        request_form_revision = int(
            st.session_state.get(request_form_revision_key, 0)
        )
        with st.expander(
            "📦 Ajukan stok awal/tambahan & bon kembalian",
            expanded=not issued_stock and not issued_float,
        ):
            st.caption(
                "Ajukan jumlah stok per team dan bon uang kembalian. "
                "Barang dan uang baru diserahkan setelah admin menyetujui."
            )
            if pending_requests:
                st.warning(
                    "Selesaikan, edit, atau hapus pengajuan yang sedang menunggu "
                    "persetujuan sebelum membuat pengajuan baru."
                )
            with st.form(
                f"team_distribution_request_{event['id']}_{team['id']}_"
                f"{request_form_revision}",
                clear_on_submit=True,
            ):
                request_stock_values = {}
                for sku, item in items.items():
                    stock_label = (
                        "Stok awal"
                        if issued_stock.get(sku, 0) == 0
                        else "Tambahan stok"
                    )
                    available_in_warehouse = max(
                        warehouse_balances.get(sku, 0), 0
                    )
                    request_quantity_key = (
                        f"team_request_stock_{event['id']}_{team['id']}_"
                        f"{sku}_{request_form_revision}"
                    )
                    request_stock_values[sku] = st.number_input(
                        f"{stock_label} {item['name']} "
                        f"(tersedia di gudang {available_in_warehouse})",
                        min_value=0,
                        max_value=max(
                            available_in_warehouse,
                            int(st.session_state.get(request_quantity_key, 0)),
                        ),
                        step=1,
                        key=request_quantity_key,
                    )
                float_label = (
                    "Bon kembalian awal (Rp)"
                    if issued_float == 0
                    else "Bon kembalian tambahan (Rp)"
                )
                request_float_amount = st.number_input(
                    float_label,
                    min_value=0,
                    step=10000,
                    key=(
                        f"team_request_float_{event['id']}_{team['id']}_"
                        f"{request_form_revision}"
                    ),
                )
                request_reason = st.text_input(
                    "Catatan untuk admin (opsional)",
                    max_chars=250,
                    key=(
                        f"team_request_reason_{event['id']}_{team['id']}_"
                        f"{request_form_revision}"
                    ),
                )
                submit_distribution_request = st.form_submit_button(
                    "Kirim pengajuan untuk persetujuan",
                    type="primary",
                    disabled=bool(pending_requests),
                )
            if submit_distribution_request:
                try:
                    request_team_distribution(
                        event,
                        team,
                        request_stock_values,
                        request_float_amount,
                        request_reason,
                    )
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    if _persist_event(store, backup_callback, data_path):
                        st.session_state[request_form_revision_key] = (
                            request_form_revision + 1
                        )
                        st.rerun()

        if team_requests:
            st.markdown("#### Status permintaan ke admin")
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Jenis": (
                                "Stok & bon"
                                if request.get("type") == "distribution"
                                else "Tambahan stok"
                                if request.get("type") == "stock"
                                else "Bon kembalian"
                            ),
                            "Permintaan": (
                                "; ".join(
                                    part
                                    for part in (
                                        ", ".join(
                                            f"{items.get(sku, {}).get('name', sku)} × {quantity}"
                                            for sku, quantity in request.get("items", {}).items()
                                        ),
                                        _format_money(
                                            request.get(
                                                "cash_float_amount",
                                                request.get("amount", 0),
                                            )
                                        )
                                        if request.get("type")
                                        in {"distribution", "cash_float"}
                                        else "",
                                    )
                                    if part
                                )
                            ),
                            "Alasan": request.get("reason", ""),
                            "Status": {
                                "pending": "Menunggu admin",
                                "approved": "Disetujui",
                                "rejected": "Ditolak",
                            }.get(request.get("status"), request.get("status", "")),
                            "Catatan admin": request.get("admin_note", ""),
                        }
                        for request in reversed(team_requests)
                    ]
                ),
                hide_index=True,
                use_container_width=True,
            )

        if pending_requests:
            with st.expander("✏️ Edit / hapus pengajuan yang menunggu"):
                pending_request_options = {
                    request["id"]: request for request in pending_requests
                }
                request_edit_revision_key = (
                    f"team_pending_request_revision_{event['id']}_{team['id']}"
                )
                request_edit_revision = int(
                    st.session_state.get(request_edit_revision_key, 0)
                )
                selected_request_id = st.selectbox(
                    "Pilih pengajuan",
                    list(pending_request_options),
                    format_func=lambda value: (
                        f"{pending_request_options[value].get('requested_at', '')}"
                    ),
                    key=(
                        f"team_pending_request_select_{event['id']}_{team['id']}_"
                        f"{request_edit_revision}"
                    ),
                )
                selected_request = pending_request_options[selected_request_id]
                with st.form(
                    f"team_pending_request_edit_{event['id']}_{team['id']}_"
                    f"{selected_request_id}_{request_edit_revision}",
                    clear_on_submit=True,
                ):
                    edited_request_stock = {}
                    for sku, item in items.items():
                        edit_stock_key = (
                            f"edit_pending_stock_{selected_request_id}_"
                            f"{sku}_{request_edit_revision}"
                        )
                        current_request_quantity = int(
                            selected_request.get("items", {}).get(sku, 0)
                        )
                        edited_request_stock[sku] = st.number_input(
                            f"{item['name']}",
                            min_value=0,
                            max_value=max(
                                warehouse_balances.get(sku, 0),
                                current_request_quantity,
                                int(st.session_state.get(edit_stock_key, 0)),
                                0,
                            ),
                            value=current_request_quantity,
                            step=1,
                            key=edit_stock_key,
                        )
                    selected_request_float = int(
                        selected_request.get(
                            "cash_float_amount",
                            selected_request.get("amount", 0)
                            if selected_request.get("type") == "cash_float"
                            else 0,
                        )
                    )
                    edited_request_float = st.number_input(
                        "Bon kembalian (Rp)",
                        min_value=0,
                        value=selected_request_float,
                        step=10000,
                        key=(
                            f"edit_pending_float_{selected_request_id}_"
                            f"{request_edit_revision}"
                        ),
                    )
                    edited_request_reason = st.text_input(
                        "Catatan untuk admin (opsional)",
                        value=selected_request.get("reason", ""),
                        max_chars=250,
                        key=(
                            f"edit_pending_reason_{selected_request_id}_"
                            f"{request_edit_revision}"
                        ),
                    )
                    save_request_edit = st.form_submit_button(
                        "Simpan perubahan pengajuan"
                    )
                    confirm_delete_request = st.checkbox(
                        "Saya yakin ingin menghapus pengajuan ini."
                    )
                    delete_request = st.form_submit_button(
                        "Hapus pengajuan",
                        disabled=not confirm_delete_request,
                    )
                if save_request_edit or delete_request:
                    try:
                        if save_request_edit:
                            update_pending_team_distribution(
                                event,
                                team,
                                selected_request_id,
                                edited_request_stock,
                                edited_request_float,
                                edited_request_reason,
                            )
                        else:
                            delete_pending_team_request(
                                team, selected_request_id
                            )
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        if _persist_event(store, backup_callback, data_path):
                            st.session_state[request_edit_revision_key] = (
                                request_edit_revision + 1
                            )
                            st.rerun()

        def render_sales_report(team, selected_member=None):
            closing_report = team.get("closing_report") or {}
            available_stock = closing_report.get("available_stock") or (
                _available_stock_for_report(team, event)
            )
            team_brands = {
                sku: item
                for sku, item in items.items()
                if item.get("kind") == "brand"
                and (
                    available_stock.get(sku, 0) > 0
                    or sku in closing_report.get("closing_stock", {})
                )
            }
            team_report_items = (
                {
                    sku: item
                    for sku, item in items.items()
                    if available_stock.get(sku, 0) > 0
                    or sku in closing_report.get("closing_stock", {})
                }
                if team.get("channel") == "mobile"
                else team_brands
            )
            team_bundles = [
                bundle
                for bundle in event.get("bundles", [])
                if int(bundle.get("price", 0)) > 0 and bundle.get("components")
            ]
            if team.get("channel") == "booth" and not team_bundles:
                st.warning(
                    "Admin belum menyiapkan paket Booth aktif. Penjualan rokok "
                    "satuan tetap dapat dilaporkan dengan harga mobile."
                )

            edit_key = f"event_edit_sales_report_{event['id']}_{team['id']}"
            report_revision_key = (
                f"event_sales_report_revision_{event['id']}_{team['id']}"
            )
            report_revision = int(st.session_state.get(report_revision_key, 0))
            editing_report = bool(st.session_state.get(edit_key, False))
            report_preview = None
            needs_submission = not closing_report or editing_report
            if closing_report and not editing_report:
                st.markdown("#### Laporan penjualan tersimpan")
                reported_cash, reported_qris = _reported_payments(team)
                st.write(
                    {
                        "Total penjualan yang harus disetor": _format_money(
                            _expected_total_sales(team)
                        ),
                        "QRIS dilaporkan": _format_money(reported_qris),
                        "Tunai yang harus disetor": _format_money(reported_cash),
                    }
                )
                if st.button(
                    "Edit / revisi laporan terakhir",
                    key=f"edit_sales_report_{event['id']}_{team['id']}",
                ):
                    st.session_state[edit_key] = True
                    st.rerun()
            else:
                st.markdown(
                    "#### Revisi laporan penjualan"
                    if closing_report
                    else "#### Laporan stok akhir dan penjualan"
                )
                st.caption("Masukkan stok akhir untuk menghitung total penjualan.")
                if team.get("channel") == "mobile":
                    st.caption(
                        "Masukkan total QRIS dan tunai fisik kumulatif. "
                        "Keduanya harus sama dengan total penjualan agar laporan "
                        "dapat dikirim."
                    )
                else:
                    st.caption(
                        "Setelah QRIS diisi, sistem menghitung tunai yang harus disetor."
                    )
                if team.get("channel") == "booth":
                    st.caption(
                        "Rokok yang terjual di luar paket dihitung dari selisih stok "
                        "akhir dengan pemakaian paket, lalu dihargai memakai harga mobile."
                    )
                if closing_report and st.button(
                    "Batalkan revisi",
                    key=f"cancel_edit_sales_report_{event['id']}_{team['id']}",
                ):
                    st.session_state[edit_key] = False
                    st.rerun()

                st.markdown(
                    "##### Sisa stok rokok & merchandise"
                    if team.get("channel") == "mobile"
                    else "##### Sisa stok rokok"
                )
                closing_stock = {}
                closing_columns = (
                    st.columns(2)
                    if team.get("channel") == "mobile"
                    else [st.container()]
                )
                for index, (sku, item) in enumerate(team_report_items.items()):
                    with closing_columns[index % len(closing_columns)]:
                        default_stock = int(
                            closing_report.get("closing_stock", {}).get(
                                sku, available_stock.get(sku, 0)
                            )
                        )
                        closing_stock[sku] = st.number_input(
                            f"{item['name']} (stok awal laporan: "
                            f"{available_stock.get(sku, 0)})",
                            min_value=0,
                            max_value=max(available_stock.get(sku, 0), 0),
                            value=min(
                                default_stock, max(available_stock.get(sku, 0), 0)
                            ),
                            step=1,
                            key=(
                                f"closing_{event['id']}_{team['id']}_{sku}_"
                                f"{report_revision}"
                            ),
                        )

                bundle_quantities = {}
                if team.get("channel") == "booth":
                    st.markdown("##### Jumlah paket Booth terjual")
                    prior_bundle_sales = {
                        product.get("name"): int(product.get("quantity", 0))
                        for product in closing_report.get("products", [])
                        if product.get("kind") == "bundle"
                    }
                    for bundle in team_bundles:
                        bundle_name = str(bundle["name"])
                        bundle_quantities[bundle_name] = st.number_input(
                            f"{bundle_name} — {_format_money(bundle['price'])} per paket",
                            min_value=0,
                            value=prior_bundle_sales.get(bundle_name, 0),
                            step=1,
                            key=(
                                f"bundle_report_{event['id']}_{team['id']}_"
                                f"{bundle_name}_{report_revision}"
                            ),
                        )

                _, qris_default = _reported_payments(team)
                qris_amount = st.number_input(
                    "Total transaksi QRIS sampai saat ini (Rp)",
                    min_value=0,
                    value=qris_default,
                    step=10000,
                    key=(
                        f"qris_report_{event['id']}_{team['id']}_"
                        f"{len(team.get('sales_reports', []))}_{report_revision}"
                    ),
                )
                cash_amount = None
                if team.get("channel") == "mobile":
                    previous_cash_counted = closing_report.get("cash_counted")
                    if previous_cash_counted is None:
                        archived_cash, _ = _archived_reported_payments(team)
                        previous_cash_counted = (
                            archived_cash + int(closing_report.get("cash_reported", 0))
                            if closing_report
                            else 0
                        )
                    cash_amount = st.number_input(
                        "Total uang tunai aktual sampai saat ini (Rp)",
                        min_value=0,
                        value=int(previous_cash_counted),
                        step=10000,
                        key=(
                            f"cash_report_{event['id']}_{team['id']}_"
                            f"{len(team.get('sales_reports', []))}_"
                            f"{report_revision}"
                        ),
                        help=(
                            "Masukkan jumlah uang tunai fisik kumulatif yang benar-benar "
                            "ada, bukan jumlah tunai yang dihitung sistem."
                        ),
                    )
                try:
                    report_preview = build_team_sales_report(
                        event,
                        team,
                        closing_stock,
                        bundle_quantities,
                        qris_amount,
                        cash_amount=cash_amount,
                    )
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    if team.get("channel") == "booth":
                        loose_sales = [
                            product
                            for product in report_preview["products"]
                            if product.get("kind") == "brand"
                        ]
                        if loose_sales:
                            st.caption(
                                "Rokok terjual di luar paket: "
                                + "; ".join(
                                    f"{product['name']} {product['quantity']} × "
                                    f"{_format_money(product['unit_price'])}"
                                    for product in loose_sales
                                )
                            )
                    if team.get("channel") == "mobile":
                        cash_expected = report_preview["cash_expected"]
                        cash_counted = report_preview["cash_counted"]
                        cash_difference = report_preview["cash_difference"]
                        st.write(
                            {
                                "Total penjualan": _format_money(
                                    report_preview["expected_total"]
                                ),
                                "QRIS kumulatif": _format_money(qris_amount),
                                "Tunai aktual kumulatif": _format_money(cash_counted),
                                "Tunai seharusnya": _format_money(cash_expected),
                                "Selisih tunai": _format_money(cash_difference),
                            }
                        )
                        if report_preview["payment_matches"]:
                            st.success(
                                "QRIS + tunai aktual sama dengan total penjualan."
                            )
                        else:
                            st.error(
                                "QRIS + tunai aktual harus sama dengan total penjualan. "
                                "Perbaiki nominal sebelum mengirim laporan."
                            )
                    else:
                        total_cash = (
                            _archived_reported_payments(team)[0]
                            + report_preview["cash_reported"]
                        )
                        st.info(
                            f"**Total penjualan yang harus disetor:** "
                            f"{_format_money(report_preview['expected_total'])}\n\n"
                            f"**QRIS yang dimasukkan:** {_format_money(qris_amount)}\n\n"
                            f"**Uang tunai yang harus disetor:** "
                            f"{_format_money(total_cash)}"
                        )
                        st.caption(
                            "Pastikan jumlah QRIS dan tunai sesuai sebelum mengirim. "
                            "Laporan tidak dapat disimpan jika QRIS melebihi omzet."
                        )

            team_sales = _event_sales_frame(event)
            report_subject_name = (
                f"{parent_team['name']} / {selected_member}"
                if parent_team.get("channel") == "mobile"
                else parent_team["name"]
            )
            if not team_sales.empty:
                team_sales = team_sales[team_sales["Team"] == report_subject_name]
            st.markdown(
                "#### Rekap penjualan SPG"
                if parent_team.get("channel") == "mobile"
                else "#### Rekap penjualan team"
            )
            if team_sales.empty:
                st.info("Laporan penjualan belum disimpan.")
            else:
                summary = team_sales.groupby(
                    ["Produk", "Jenis", "Harga"], as_index=False
                ).agg(Jumlah=("Jumlah", "sum"), Omzet=("Omzet", "sum"))
                st.dataframe(summary, hide_index=True, use_container_width=True)

            if closing_report:
                expected_total = _expected_total_sales(team)
                reported_cash, reported_qris = _reported_payments(team)
                st.markdown("#### Ringkasan laporan tersimpan")
                st.write(
                    {
                        "Omzet terhitung dari stok/paket": _format_money(expected_total),
                        "Tunai dilaporkan": _format_money(reported_cash),
                        "Nominal QRIS dilaporkan": _format_money(reported_qris),
                        "Selisih laporan": _format_money(
                            reported_cash + reported_qris - expected_total
                        ),
                    }
                )
            return report_preview, needs_submission, edit_key, report_revision_key

        report_updates = []
        has_pending_reports = False
        all_reports_valid = True
        if parent_team.get("channel") == "mobile":
            report_columns = st.columns(2)
            for index, (member, member_record) in enumerate(
                _spg_records(parent_team).items()
            ):
                with report_columns[index % len(report_columns)]:
                    st.markdown(f"#### Laporan untuk {member}")
                    (
                        report_preview,
                        needs_submission,
                        edit_key,
                        report_revision_key,
                    ) = (
                        render_sales_report(member_record, member)
                    )
                    if needs_submission:
                        has_pending_reports = True
                        if (
                            report_preview is None
                            or not report_preview["payment_matches"]
                        ):
                            all_reports_valid = False
                        else:
                            report_updates.append(
                                (
                                    member_record,
                                    report_preview,
                                    edit_key,
                                    report_revision_key,
                                )
                            )
        else:
            (
                report_preview,
                needs_submission,
                edit_key,
                report_revision_key,
            ) = render_sales_report(team)
            if needs_submission:
                has_pending_reports = True
                if (
                    report_preview is None
                    or not report_preview["payment_matches"]
                ):
                    all_reports_valid = False
                else:
                    report_updates.append(
                        (team, report_preview, edit_key, report_revision_key)
                    )

        submit_label = (
            "Konfirmasi & kirim semua laporan SPG"
            if parent_team.get("channel") == "mobile"
            else "Konfirmasi & kirim laporan"
        )
        submit_reports = st.button(
            submit_label,
            type="primary",
            disabled=not has_pending_reports or not all_reports_valid,
            key=f"submit_sales_reports_{event['id']}_{parent_team['id']}",
        )
        if submit_reports:
            if not has_pending_reports or not all_reports_valid:
                st.error("Lengkapi dan periksa semua laporan sebelum mengirim.")
            else:
                for report_team, report_preview, edit_key, _ in report_updates:
                    if not report_preview["payment_matches"]:
                        st.error(
                            "Laporan tidak dapat disimpan: QRIS + tunai aktual "
                            "belum sama dengan total penjualan."
                        )
                        break
                else:
                    for (
                        report_team,
                        report_preview,
                        edit_key,
                        report_revision_key,
                    ) in report_updates:
                        report_team["closing_report"] = report_preview
                        cumulative_returns = dict(
                            report_team.get("stock_returned", {})
                        )
                        current_returns = _current_stock_returns(report_team)
                        for sku, quantity in current_returns.items():
                            cumulative_returns[sku] = max(
                                0,
                                int(cumulative_returns.get(sku, 0)) - int(quantity),
                            )
                        report_team["stock_returned"] = {
                            sku: quantity
                            for sku, quantity in cumulative_returns.items()
                            if quantity
                        }
                        report_team["stock_returned_current"] = {}
                        report_team["settlement"] = None
                    if _persist_event(store, backup_callback, data_path):
                        for _, _, edit_key, report_revision_key in report_updates:
                            st.session_state[edit_key] = False
                            st.session_state[report_revision_key] = (
                                int(st.session_state.get(report_revision_key, 0)) + 1
                            )
                        st.rerun()
        return

    role = st.radio(
        "Pilih akses",
        ["Team Event", "Admin Event"],
        horizontal=True,
        key="event_login_role_choice",
    )
    if role == "Admin Event":
        with st.form("event_admin_login", clear_on_submit=True):
            password = st.text_input("Password Admin", type="password")
            login_admin = st.form_submit_button(
                "Masuk Admin Event", type="primary"
            )
        if login_admin:
            if verify_admin(password):
                st.session_state["event_logged_in"] = True
                st.session_state["event_role"] = "admin"
                st.rerun()
            st.error("Password admin salah atau belum dikonfigurasi.")
        return

    open_events = [
        event for event in store["events"] if event.get("status") == "open"
    ]
    if not open_events:
        st.info("Belum ada event yang dibuka oleh admin.")
        return

    event_id = st.selectbox(
        "Pilih event",
        [event["id"] for event in open_events],
        format_func=lambda value: next(
            f"{event['name']} — {event['event_date']}"
            for event in open_events
            if event["id"] == value
        ),
    )
    event = next(item for item in open_events if item["id"] == event_id)
    teams = event.get("teams", [])
    if not teams:
        st.info("Admin belum mendaftarkan team untuk event ini.")
        return
    team_by_id = {team["id"]: team for team in teams}
    team_id = st.selectbox(
        "Pilih team",
        list(team_by_id),
        format_func=lambda value: (
            f"{team_by_id[value]['name']} "
            f"({CHANNELS.get(team_by_id[value]['channel'], '')})"
        ),
    )
    with st.form("event_team_login", clear_on_submit=True):
        pin = st.text_input("PIN team", type="password", max_chars=8)
        login_team = st.form_submit_button(
            "Masuk ke penjualan Event", type="primary"
        )
    if login_team:
        if _team_pin_matches(team_by_id[team_id], pin):
            st.session_state["event_logged_in"] = True
            st.session_state["event_role"] = "team"
            st.session_state["event_id"] = event_id
            st.session_state["event_team_id"] = team_id
            st.rerun()
        else:
            st.error("PIN team salah.")
