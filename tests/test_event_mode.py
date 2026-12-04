import tempfile
import unittest
from pathlib import Path
from io import BytesIO
from unittest.mock import Mock, patch

from openpyxl import load_workbook

from event_mode import (
    admin_cash_fund_summary,
    _expected_total_sales,
    _expected_sales,
    _pin_hash,
    _pending_event_requests,
    _reported_payments,
    _team_inventory_summary_rows,
    _team_issued_stock_breakdown,
    _team_settlement_summary_rows,
    allocate_team_resources_to_spgs,
    _event_report_sheets,
    _event_team_settlement_report_rows,
    build_event_report_excel,
    delete_pending_team_request,
    get_latest_event_backup,
    request_team_cash_float,
    request_team_distribution,
    request_team_stock,
    resolve_team_request,
    build_team_sales_report,
    _team_pin_matches,
    central_stock_balances,
    load_event_store,
    record_admin_cash_funding,
    remove_event_from_store,
    reset_event_data,
    save_event_store,
    team_stock_balances,
    update_pending_team_distribution,
)


class EventModeTests(unittest.TestCase):
    def setUp(self):
        self.event = {
            "brands": [
                {"name": "Rokok A", "mobile_price": 1000, "opening_stock": 20}
            ],
            "merchandise": [{"name": "Tumbler", "opening_stock": 10}],
            "bundles": [
                {
                    "name": "Paket Booth",
                    "price": 5000,
                    "components": [
                        {"sku": "brand:Rokok A", "quantity": 2},
                        {"sku": "merchandise:Tumbler", "quantity": 1},
                    ],
                }
            ],
            "coaching_issues": [
                {"sku": "brand:Rokok A", "quantity": 2}
            ],
            "teams": [
                {
                    "name": "Booth A",
                    "channel": "booth",
                    "stock_issues": [
                        {"sku": "brand:Rokok A", "quantity": 10},
                        {"sku": "merchandise:Tumbler", "quantity": 3},
                    ],
                    "stock_returned": {"brand:Rokok A": 1},
                    "cash_float_issues": [{"amount": 50000, "kind": "initial"}],
                    "sales": [
                        {
                            "product_kind": "bundle",
                            "product_name": "Paket Booth",
                            "quantity": 2,
                            "payment_method": "Tunai",
                            "unit_price": 5000,
                        }
                    ],
                    "settlement": {"stock_returned": {"brand:Rokok A": 1}},
                }
            ],
            "admin_cash_fund_additions": [{"amount": 100000}],
        }

    def test_pending_event_requests_only_includes_unresolved_requests(self):
        event = {
            "teams": [
                {
                    "name": "Team A",
                    "requests": [
                        {"id": "pending", "status": "pending"},
                        {"id": "approved", "status": "approved"},
                        {"id": "rejected", "status": "rejected"},
                    ],
                },
                {
                    "name": "Team B",
                    "requests": [{"id": "pending-2", "status": "pending"}],
                },
            ]
        }

        pending = _pending_event_requests(event)

        self.assertEqual(
            [(team["name"], request["id"]) for team, request in pending],
            [("Team A", "pending"), ("Team B", "pending-2")],
        )

    @patch("event_mode.requests.get")
    @patch("event_mode._supabase_event_config", return_value=("https://db.test", "key"))
    def test_load_latest_event_backup_from_supabase(self, _config, get_request):
        response = Mock()
        response.json.return_value = [
            {
                "id": 3,
                "created_at": "2026-12-04T00:00:00Z",
                "data": {"version": 1, "events": [{"id": "event-1"}]},
            }
        ]
        get_request.return_value = response

        backup = get_latest_event_backup()

        self.assertEqual(backup["id"], 3)
        self.assertEqual(backup["data"]["events"][0]["id"], "event-1")
        get_request.assert_called_once_with(
            "https://db.test/rest/v1/app_event_backups",
            params={
                "select": "id,created_at,data",
                "order": "created_at.desc,id.desc",
                "limit": "1",
            },
            headers={"apikey": "key", "Authorization": "Bearer key"},
            timeout=(10, 30),
        )

    @patch("event_mode.requests.get")
    @patch("event_mode._supabase_event_config", return_value=("https://db.test", "key"))
    def test_load_latest_event_backup_rejects_invalid_store(self, _config, get_request):
        response = Mock()
        response.json.return_value = [{"data": {"version": 2, "events": []}}]
        get_request.return_value = response

        with self.assertRaisesRegex(RuntimeError, "tidak valid"):
            get_latest_event_backup()

    def test_event_excel_report_includes_inventory_coaching_and_settlement(self):
        event = {
            "name": "Event Uji",
            "event_date": "2026-12-04",
            "status": "open",
            "brands": [{"name": "Rokok A", "mobile_price": 1000, "opening_stock": 10}],
            "merchandise": [{"name": "Tumbler", "opening_stock": 5}],
            "bundles": [],
            "coaching_issues": [
                {"sku": "brand:Rokok A", "quantity": 1},
            ],
            "teams": [
                {
                    "name": "Booth A",
                    "channel": "booth",
                    "stock_issues": [
                        {"sku": "brand:Rokok A", "quantity": 4},
                        {"sku": "merchandise:Tumbler", "quantity": 3},
                    ],
                    "stock_returned": {
                        "brand:Rokok A": 1,
                        "merchandise:Tumbler": 1,
                    },
                    "cash_float_issues": [],
                    "cash_float_returned_total": 0,
                    "sales": [],
                    "sales_reports": [],
                    "closing_report": {
                        "sold_stock": {
                            "brand:Rokok A": 2,
                            "merchandise:Tumbler": 1,
                        },
                        "expected_sales": 2000,
                        "expected_total": 2000,
                        "cash_reported": 1000,
                        "qris_reported": 1000,
                        "products": [
                            {
                                "kind": "brand",
                                "name": "Rokok A",
                                "quantity": 2,
                                "unit_price": 1000,
                            }
                        ],
                        "closing_stock": {
                            "brand:Rokok A": 2,
                            "merchandise:Tumbler": 1,
                        },
                    },
                    "settlement": {
                        "cash_sales_received": 1000,
                        "qris_received": 1000,
                        "cash_float_returned": 0,
                    },
                }
            ],
        }

        sheets = _event_report_sheets(event)
        rokok = sheets["Rokok"].iloc[0]
        merchandise = sheets["Merchandise"].iloc[0]
        settlement = sheets["Rekonsiliasi"].iloc[0]

        self.assertEqual(rokok["Stok Awal Gudang"], 10)
        self.assertEqual(rokok["Rokok Keluar/Terjual"], 2)
        self.assertEqual(rokok["Rokok Pembinaan"], 1)
        self.assertEqual(rokok["Stok Akhir Total"], 7)
        self.assertEqual(merchandise["Merchandise Keluar/Terjual"], 1)
        self.assertEqual(merchandise["Stok Akhir Total"], 4)
        self.assertEqual(settlement["Tunai harus disetor"], 1000)
        self.assertEqual(settlement["QRIS harus disetor"], 1000)

        workbook = load_workbook(BytesIO(build_event_report_excel(event)))
        self.assertIn("Rokok", workbook.sheetnames)
        self.assertIn("Rincian Merchandise", workbook.sheetnames)
        self.assertIn("Rekonsiliasi", workbook.sheetnames)

    def test_event_excel_settlement_sheet_aggregates_mobile_spgs_by_team(self):
        event = {
            "teams": [
                {
                    "name": "Team Mobile",
                    "channel": "mobile",
                    "spg_records": {
                        "SPG A": {
                            "sales_reports": [],
                            "closing_report": {
                                "expected_sales": 500,
                                "cash_reported": 300,
                                "qris_reported": 200,
                            },
                            "settlement": {
                                "cash_sales_received": 300,
                                "qris_received": 200,
                                "cash_float_returned": 10000,
                            },
                            "cash_float_issues": [{"amount": 20000}],
                            "cash_float_returned_total": 10000,
                        },
                        "SPG B": {
                            "sales_reports": [],
                            "closing_report": {
                                "expected_sales": 1000,
                                "cash_reported": 400,
                                "qris_reported": 600,
                            },
                            "settlement": {
                                "cash_sales_received": 350,
                                "qris_received": 600,
                                "cash_float_returned": 15000,
                            },
                            "cash_float_issues": [{"amount": 30000}],
                            "cash_float_returned_total": 15000,
                        },
                    },
                    "stock_issues": [],
                    "cash_float_issues": [],
                    "sales": [],
                    "sales_reports": [],
                    "settlement": None,
                }
            ]
        }

        rows = _event_team_settlement_report_rows(event)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Team"], "Team Mobile")
        self.assertEqual(rows[0]["Status"], "Selesai")
        self.assertEqual(rows[0]["Total harus disetor"], 1500)
        self.assertEqual(rows[0]["Tunai harus disetor"], 700)
        self.assertEqual(rows[0]["QRIS harus disetor"], 800)
        self.assertEqual(rows[0]["Tunai diterima admin"], 650)
        self.assertEqual(rows[0]["Bon dibagikan"], 50000)
        self.assertEqual(rows[0]["Bon dikembalikan"], 25000)

    def test_bundle_sales_and_coaching_reconcile_stock(self):
        team = self.event["teams"][0]

        self.assertEqual(
            team_stock_balances(team, self.event),
            {"brand:Rokok A": 5, "merchandise:Tumbler": 1},
        )
        self.assertEqual(
            central_stock_balances(self.event),
            {"brand:Rokok A": 9, "merchandise:Tumbler": 7},
        )
        self.assertEqual(_expected_sales(team, "Tunai"), 10000)
        self.assertEqual(_expected_sales(team, "QRIS"), 0)

    def test_team_stock_breakdown_includes_initial_and_additional_issues(self):
        team = {
            "stock_issues": [
                {
                    "sku": "brand:Rokok A",
                    "quantity": 10,
                    "kind": "initial",
                    "request_id": "initial-request",
                },
                {
                    "sku": "brand:Rokok A",
                    "quantity": 3,
                    "kind": "topup",
                    "request_id": "restock-request",
                },
                {
                    "sku": "merchandise:Tumbler",
                    "quantity": 2,
                    "request_id": "restock-request",
                },
            ]
        }

        self.assertEqual(
            _team_issued_stock_breakdown(team),
            {"brand:Rokok A": (10, 3), "merchandise:Tumbler": (0, 2)},
        )

    def test_team_stock_and_float_request_waits_for_admin_approval(self):
        event = {
            "brands": [{"name": "Rokok A", "mobile_price": 1000, "opening_stock": 20}],
            "merchandise": [{"name": "Tumbler", "opening_stock": 10}],
            "coaching_issues": [],
            "teams": [],
            "admin_cash_fund_additions": [{"amount": 100000}],
        }
        team = {
            "id": "team-1",
            "name": "Mobile A",
            "stock_issues": [],
            "stock_returned": {},
            "stock_returned_current": {},
            "cash_float_issues": [],
            "sales": [],
            "sales_reports": [],
            "settlement": None,
        }
        event["teams"].append(team)

        request = request_team_distribution(
            event,
            team,
            {"brand:Rokok A": 10, "merchandise:Tumbler": 3},
            50000,
            "Stok dan bon awal",
        )
        self.assertEqual(request["status"], "pending")
        self.assertEqual(team["stock_issues"], [])
        self.assertEqual(team["cash_float_issues"], [])
        self.assertEqual(
            central_stock_balances(event),
            {"brand:Rokok A": 20, "merchandise:Tumbler": 10},
        )

        resolve_team_request(event, team, request["id"], approve=True)
        self.assertEqual(request["status"], "approved")
        self.assertEqual(team_stock_balances(team, event)["brand:Rokok A"], 10)
        self.assertEqual(central_stock_balances(event)["brand:Rokok A"], 10)
        self.assertEqual(team["stock_issues"][0]["kind"], "initial")
        self.assertEqual(team["cash_float_issues"][0]["kind"], "initial")
        self.assertEqual(admin_cash_fund_summary(event)["available"], 50000)

        topup_request = request_team_distribution(
            event, team, {"brand:Rokok A": 2}, 10000
        )
        resolve_team_request(event, team, topup_request["id"], approve=True)
        topup_issue = next(
            issue
            for issue in team["stock_issues"]
            if issue["request_id"] == topup_request["id"]
        )
        self.assertEqual(topup_issue["kind"], "topup")
        self.assertEqual(team["cash_float_issues"][1]["kind"], "topup")
        self.assertEqual(central_stock_balances(event)["brand:Rokok A"], 8)
        self.assertEqual(admin_cash_fund_summary(event)["available"], 40000)

    def test_pending_team_distribution_request_can_be_edited_or_deleted(self):
        team = {
            "requests": [],
            "stock_issues": [],
            "cash_float_issues": [],
        }
        event = {
            "brands": [{"name": "Rokok A", "mobile_price": 1000, "opening_stock": 20}],
            "merchandise": [],
        }
        request = request_team_distribution(
            event, team, {"brand:Rokok A": 4}, 25000
        )
        update_pending_team_distribution(
            event, team, request["id"], {"brand:Rokok A": 3}, 30000
        )
        self.assertEqual(request["items"], {"brand:Rokok A": 3})
        self.assertEqual(request["cash_float_amount"], 30000)

        delete_pending_team_request(team, request["id"])
        self.assertEqual(team["requests"], [])

    def test_approval_rejects_insufficient_stock_without_issuing_cash(self):
        team = {
            "requests": [],
            "stock_issues": [],
            "stock_returned": {},
            "cash_float_issues": [],
            "settlement": None,
        }
        event = {
            "brands": [{"name": "Rokok A", "mobile_price": 1000, "opening_stock": 5}],
            "merchandise": [],
            "coaching_issues": [],
            "teams": [team],
        }
        request = request_team_distribution(
            event, team, {"brand:Rokok A": 6}, 50000
        )

        with self.assertRaisesRegex(ValueError, "Stok gudang tidak cukup"):
            resolve_team_request(event, team, request["id"], approve=True)

        self.assertEqual(request["status"], "pending")
        self.assertEqual(team["stock_issues"], [])
        self.assertEqual(team["cash_float_issues"], [])
        self.assertEqual(central_stock_balances(event)["brand:Rokok A"], 5)

    def test_reset_event_data_preserves_identity_and_clears_event_contents(self):
        event = {
            "id": "event-1",
            "name": "Peluncuran",
            "event_date": "2026-12-03",
            "created_at": "2026-12-01 10:00:00",
            "status": "closed",
            "closed_at": "2026-12-03 22:00:00",
            "brands": [{"name": "Rokok A", "opening_stock": 20}],
            "merchandise": [{"name": "Tumbler", "opening_stock": 10}],
            "bundles": [{"name": "Paket"}],
            "teams": [{"name": "Team A"}],
            "coaching_issues": [{"sku": "brand:Rokok A", "quantity": 2}],
        }

        reset_event_data(event)

        self.assertEqual(
            {key: event[key] for key in ("id", "name", "event_date", "created_at")},
            {
                "id": "event-1",
                "name": "Peluncuran",
                "event_date": "2026-12-03",
                "created_at": "2026-12-01 10:00:00",
            },
        )
        self.assertEqual(event["status"], "open")
        self.assertEqual(event["brands"], [])
        self.assertEqual(event["merchandise"], [])
        self.assertEqual(event["bundles"], [])
        self.assertEqual(event["teams"], [])
        self.assertEqual(event["coaching_issues"], [])
        self.assertEqual(event["admin_cash_fund_additions"], [])
        self.assertNotIn("closed_at", event)

    def test_remove_event_from_store_only_deletes_selected_event(self):
        first_event = {"id": "event-1", "name": "Batal"}
        remaining_event = {"id": "event-2", "name": "Lanjut"}
        store = {"events": [first_event, remaining_event]}

        removed_index, removed_event = remove_event_from_store(store, "event-1")

        self.assertEqual(removed_index, 0)
        self.assertIs(removed_event, first_event)
        self.assertEqual(store["events"], [remaining_event])
        with self.assertRaisesRegex(ValueError, "Event tidak ditemukan"):
            remove_event_from_store(store, "missing")

    def test_team_recap_shows_inventory_sales_deposits_and_cash_float(self):
        team = {
            "name": "Booth A",
            "channel": "booth",
            "stock_issues": [
                {
                    "sku": "brand:LA Bold 16",
                    "quantity": 10,
                    "kind": "initial",
                    "request_id": "initial",
                },
                {
                    "sku": "brand:LA Bold 16",
                    "quantity": 2,
                    "kind": "topup",
                    "request_id": "topup",
                },
                {
                    "sku": "merchandise:Tumbler",
                    "quantity": 4,
                    "kind": "initial",
                    "request_id": "initial",
                },
            ],
            "stock_returned": {
                "brand:LA Bold 16": 1,
                "merchandise:Tumbler": 1,
            },
            "sales": [],
            "sales_reports": [
                {
                    "sold_stock": {
                        "brand:LA Bold 16": 5,
                        "merchandise:Tumbler": 1,
                    },
                    "products": [
                        {
                            "kind": "bundle",
                            "name": "Paket A",
                            "quantity": 1,
                            "unit_price": 20000,
                        },
                        {
                            "kind": "brand",
                            "name": "LA Bold 16",
                            "quantity": 3,
                            "unit_price": 10000,
                        },
                    ],
                    "expected_sales": 50000,
                    "expected_total": 50000,
                    "cash_reported": 40000,
                    "qris_reported": 10000,
                }
            ],
            "cash_float_issues": [{"amount": 50000}],
            "cash_float_returned_total": 30000,
            "settlement": {
                "cash_sales_received": 39000,
                "qris_received": 10000,
                "cash_float_returned": 30000,
            },
        }
        event = {
            "brands": [{"name": "LA Bold 16", "opening_stock": 20}],
            "merchandise": [{"name": "Tumbler", "opening_stock": 10}],
            "bundles": [
                {
                    "name": "Paket A",
                    "components": [
                        {"sku": "brand:LA Bold 16", "quantity": 2},
                        {"sku": "merchandise:Tumbler", "quantity": 1},
                    ],
                }
            ],
            "teams": [team],
        }

        inventory = _team_inventory_summary_rows(event)
        cigarettes = next(row for row in inventory if row["Jenis"] == "Rokok")
        merchandise = next(
            row for row in inventory if row["Jenis"] == "Merchandise"
        )
        self.assertEqual(
            (
                cigarettes["Stok awal dibawa"],
                cigarettes["Tambahan dibawa"],
                cigarettes["Total dibawa"],
                cigarettes["Terpakai dalam paket"],
                cigarettes["Terjual satuan"],
                cigarettes["Dikembalikan"],
                cigarettes["Sisa di team"],
            ),
            (10, 2, 12, 2, 3, 1, 6),
        )
        self.assertEqual(
            (
                merchandise["Total dibawa"],
                merchandise["Terpakai dalam paket"],
                merchandise["Sisa di team"],
            ),
            (4, 1, 2),
        )

        settlement = _team_settlement_summary_rows(event)[0]
        self.assertEqual(settlement["Tunai harus disetor"], 40000)
        self.assertEqual(settlement["QRIS harus disetor"], 10000)
        self.assertEqual(settlement["Total harus disetor"], 50000)
        self.assertEqual(settlement["Selisih setoran"], -1000)
        self.assertEqual(settlement["Bon dibagikan"], 50000)
        self.assertEqual(settlement["Bon dikembalikan"], 30000)
        self.assertEqual(settlement["Bon belum kembali"], 20000)

    def test_admin_cash_fund_balance_tracks_issues_returns_and_topups(self):
        team = {
            "cash_float_issues": [{"amount": 30000}],
            "settlement": {"cash_float_returned": 10000},
        }
        event = {
            "admin_cash_fund_additions": [{"amount": 100000}],
            "teams": [team],
        }
        self.assertEqual(
            admin_cash_fund_summary(event),
            {
                "funded": 100000,
                "issued": 30000,
                "returned": 10000,
                "available": 80000,
            },
        )

        team["cash_float_returned_total"] = 10000
        team["settlement"] = None
        self.assertEqual(admin_cash_fund_summary(event)["available"], 80000)

        record_admin_cash_funding(event, 20000, "Tambah dana")
        self.assertEqual(admin_cash_fund_summary(event)["available"], 100000)

    def test_cash_float_approval_requires_available_admin_fund(self):
        team = {
            "requests": [],
            "stock_issues": [],
            "cash_float_issues": [],
            "settlement": None,
        }
        event = {
            "brands": [{"name": "Rokok A", "opening_stock": 5}],
            "merchandise": [],
            "teams": [team],
            "admin_cash_fund_additions": [{"amount": 5000}],
        }
        request = request_team_distribution(
            event, team, {"brand:Rokok A": 2}, 6000
        )

        with self.assertRaisesRegex(ValueError, "Dana tunai admin tidak cukup"):
            resolve_team_request(event, team, request["id"], approve=True)

        self.assertEqual(request["status"], "pending")
        self.assertEqual(team["stock_issues"], [])
        self.assertEqual(team["cash_float_issues"], [])
        self.assertEqual(central_stock_balances(event)["brand:Rokok A"], 5)

    def test_mobile_stock_sales_and_cash_are_tracked_per_spg(self):
        event = {
            "brands": [{"name": "Rokok A", "mobile_price": 1000, "opening_stock": 10}],
            "merchandise": [{"name": "Tumbler", "opening_stock": 4}],
            "bundles": [],
            "coaching_issues": [],
            "admin_cash_fund_additions": [{"amount": 100000}],
            "teams": [],
        }
        team = {
            "id": "mobile-1",
            "name": "Mobile A",
            "channel": "mobile",
            "members": ["Ana", "Budi"],
            "spg_records": {},
            "stock_issues": [
                {"sku": "brand:Rokok A", "quantity": 8, "kind": "initial"},
                {"sku": "merchandise:Tumbler", "quantity": 2, "kind": "initial"},
            ],
            "stock_returned": {},
            "cash_float_issues": [{"amount": 50000, "kind": "initial"}],
            "cash_float_returned_total": 0,
            "sales": [],
            "sales_reports": [],
            "settlement": None,
        }
        event["teams"].append(team)

        allocate_team_resources_to_spgs(
            event,
            team,
            {
                "Ana": {"brand:Rokok A": 4, "merchandise:Tumbler": 1},
                "Budi": {"brand:Rokok A": 4, "merchandise:Tumbler": 1},
            },
            {"Ana": 20000, "Budi": 30000},
        )

        ana = team["spg_records"]["Ana"]
        budi = team["spg_records"]["Budi"]
        ana["closing_report"] = build_team_sales_report(
            event,
            ana,
            {"brand:Rokok A": 2, "merchandise:Tumbler": 0},
            {},
            2000,
            cash_amount=0,
        )
        budi["closing_report"] = build_team_sales_report(
            event,
            budi,
            {"brand:Rokok A": 4, "merchandise:Tumbler": 1},
            {},
            0,
            cash_amount=0,
        )
        ana["settlement"] = {
            "cash_sales_received": 0,
            "qris_received": 2000,
            "cash_float_returned": 10000,
            "stock_returned": {"brand:Rokok A": 1},
        }
        ana["stock_returned"] = {"brand:Rokok A": 1}
        ana["stock_returned_current"] = {"brand:Rokok A": 1}
        ana["cash_float_returned_total"] = 10000

        self.assertEqual(team_stock_balances(ana, event)["brand:Rokok A"], 1)
        self.assertEqual(team_stock_balances(budi, event)["brand:Rokok A"], 4)
        self.assertEqual(central_stock_balances(event)["brand:Rokok A"], 3)
        self.assertEqual(_expected_total_sales(team), 2000)
        self.assertEqual(_reported_payments(team), (0, 2000))
        self.assertEqual(admin_cash_fund_summary(event)["returned"], 10000)
        self.assertEqual(
            {row["Team"] for row in _team_settlement_summary_rows(event)},
            {"Mobile A / Ana", "Mobile A / Budi"},
        )
        inventory_rows = _team_inventory_summary_rows(event)
        ana_inventory = next(
            row
            for row in inventory_rows
            if row["Team"] == "Mobile A / Ana"
            and row["Item"] == "Rokok A"
        )
        self.assertEqual(ana_inventory["Terjual satuan"], 2)
        self.assertEqual(ana_inventory["Merchandise keluar"], 0)
        self.assertEqual(ana_inventory["Dikembalikan"], 1)
        self.assertEqual(ana_inventory["Sisa di team"], 1)
        ana_merchandise = next(
            row
            for row in inventory_rows
            if row["Team"] == "Mobile A / Ana"
            and row["Item"] == "Tumbler"
        )
        self.assertEqual(ana_merchandise["Merchandise keluar"], 1)

        with self.assertRaisesRegex(ValueError, "belum cukup untuk dibagikan"):
            allocate_team_resources_to_spgs(
                event,
                team,
                {"Ana": {"brand:Rokok A": 1}},
                {},
            )

    def test_team_pin_is_stored_as_hash(self):
        team = {"pin_hash": _pin_hash("1234")}

        self.assertTrue(_team_pin_matches(team, "1234"))
        self.assertFalse(_team_pin_matches(team, "1235"))
        self.assertNotEqual(team["pin_hash"], "1234")

    def test_event_store_persists_and_calls_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "event.json"
            store = {"version": 1, "events": [{"name": "Launch"}]}
            backups = []

            backup_error = save_event_store(
                store, lambda: backups.append("saved"), str(path)
            )

            self.assertIsNone(backup_error)
            self.assertEqual(backups, ["saved"])
            self.assertEqual(load_event_store(str(path)), store)

    def test_team_stock_request_is_issued_only_after_admin_approval(self):
        team = self.event["teams"][0]
        request = request_team_stock(
            team,
            {"brand:Rokok A": 4, "merchandise:Tumbler": 2},
            "Stok team hampir habis",
        )

        self.assertEqual(team_stock_balances(team, self.event)["brand:Rokok A"], 5)
        resolve_team_request(self.event, team, request["id"], approve=True)

        self.assertEqual(request["status"], "approved")
        self.assertEqual(team_stock_balances(team, self.event)["brand:Rokok A"], 9)
        self.assertEqual(central_stock_balances(self.event)["brand:Rokok A"], 5)

    def test_stock_request_cannot_be_approved_without_central_stock(self):
        team = self.event["teams"][0]
        request = request_team_stock(
            team, {"brand:Rokok A": 10}, "Membutuhkan stok tambahan"
        )

        with self.assertRaisesRegex(ValueError, "Stok gudang tidak cukup"):
            resolve_team_request(self.event, team, request["id"], approve=True)

        self.assertEqual(request["status"], "pending")
        self.assertEqual(
            len(team["stock_issues"]),
            2,
        )

    def test_cash_float_request_is_recorded_after_admin_approval(self):
        team = self.event["teams"][0]
        request = request_team_cash_float(team, 25000, "Perlu uang kembalian")

        self.assertEqual(len(team["cash_float_issues"]), 1)
        resolve_team_request(self.event, team, request["id"], approve=True)

        self.assertEqual(request["status"], "approved")
        self.assertEqual(
            sum(issue["amount"] for issue in team["cash_float_issues"]),
            75000,
        )
        with self.assertRaisesRegex(ValueError, "sudah diproses"):
            resolve_team_request(self.event, team, request["id"], approve=True)

    def test_mobile_report_calculates_sales_from_team_specific_closing_stock(self):
        event = {
            "brands": [
                {"name": "Brand A", "mobile_price": 1000, "opening_stock": 20},
                {"name": "Brand B", "mobile_price": 2500, "opening_stock": 20},
            ],
            "merchandise": [],
            "bundles": [],
        }
        team = {
            "name": "Mobile A",
            "channel": "mobile",
            "stock_issues": [
                {"sku": "brand:Brand A", "quantity": 10},
                {"sku": "brand:Brand B", "quantity": 6},
            ],
            "stock_returned": {},
            "sales": [],
            "sales_reports": [],
        }

        report = build_team_sales_report(
            event,
            team,
            {"brand:Brand A": 3, "brand:Brand B": 2},
            {},
            qris_amount=10000,
            cash_amount=7000,
        )

        self.assertEqual(report["sold_stock"], {
            "brand:Brand A": 7,
            "brand:Brand B": 4,
        })
        self.assertEqual(report["expected_sales"], 17000)
        self.assertEqual(report["expected_total"], 17000)
        self.assertEqual(report["cash_reported"], 7000)
        self.assertEqual(report["qris_reported"], 10000)
        self.assertTrue(report["payment_matches"])
        self.assertEqual(report["cash_counted"], 7000)
        self.assertEqual(report["closing_stock"]["brand:Brand A"], 3)
        self.assertEqual(report["closing_stock"]["brand:Brand B"], 2)
        mismatch_report = build_team_sales_report(
            event,
            team,
            {"brand:Brand A": 3, "brand:Brand B": 2},
            {},
            qris_amount=10000,
            cash_amount=6999,
        )
        self.assertFalse(mismatch_report["payment_matches"])
        self.assertEqual(mismatch_report["cash_difference"], -1)
        team["closing_report"] = report
        self.assertEqual(team_stock_balances(team, event), {
            "brand:Brand A": 3,
            "brand:Brand B": 2,
        })
        self.assertEqual(_expected_total_sales(team), 17000)
        self.assertEqual(_reported_payments(team), (7000, 10000))

        revised_report = build_team_sales_report(
            event,
            team,
            {"brand:Brand A": 4, "brand:Brand B": 2},
            {},
            qris_amount=10000,
            cash_amount=6000,
        )
        team["closing_report"] = revised_report
        self.assertEqual(revised_report["expected_total"], 16000)
        self.assertEqual(_reported_payments(team), (6000, 10000))

    def test_booth_report_calculates_bundle_sales_and_validates_cigarette_stock(self):
        event = {
            "brands": [
                {"name": "Brand A", "mobile_price": 1000, "opening_stock": 20}
            ],
            "merchandise": [{"name": "Tumbler", "opening_stock": 20}],
            "bundles": [
                {
                    "name": "Paket Satu",
                    "price": 12000,
                    "components": [
                        {"sku": "brand:Brand A", "quantity": 2},
                        {"sku": "merchandise:Tumbler", "quantity": 1},
                    ],
                },
                {
                    "name": "Paket Dua",
                    "price": 15000,
                    "components": [
                        {"sku": "brand:Brand A", "quantity": 1},
                        {"sku": "merchandise:Tumbler", "quantity": 2},
                    ],
                },
            ],
        }
        team = {
            "name": "Booth A",
            "channel": "booth",
            "stock_issues": [
                {"sku": "brand:Brand A", "quantity": 10},
                {"sku": "merchandise:Tumbler", "quantity": 8},
            ],
            "stock_returned": {},
            "sales": [],
            "sales_reports": [],
        }

        report = build_team_sales_report(
            event,
            team,
            {"brand:Brand A": 5},
            {"Paket Satu": 2, "Paket Dua": 1},
            qris_amount=15000,
        )

        self.assertEqual(report["expected_sales"], 39000)
        self.assertEqual(report["cash_reported"], 24000)
        self.assertEqual(report["sold_stock"]["brand:Brand A"], 5)
        self.assertEqual(report["sold_stock"]["merchandise:Tumbler"], 4)
        self.assertEqual(report["closing_stock"]["merchandise:Tumbler"], 4)

        loose_sale_report = build_team_sales_report(
            event,
            team,
            {"brand:Brand A": 4},
            {"Paket Satu": 2, "Paket Dua": 1},
            qris_amount=15000,
        )
        self.assertEqual(loose_sale_report["expected_sales"], 40000)
        self.assertEqual(loose_sale_report["sold_stock"]["brand:Brand A"], 6)
        self.assertEqual(
            loose_sale_report["products"][-1],
            {
                "kind": "brand",
                "name": "Brand A",
                "quantity": 1,
                "unit_price": 1000,
            },
        )

        with self.assertRaisesRegex(ValueError, "melebihi stok setelah komponen"):
            build_team_sales_report(
                event,
                team,
                {"brand:Brand A": 6},
                {"Paket Satu": 2, "Paket Dua": 1},
                qris_amount=15000,
            )

        with self.assertRaisesRegex(ValueError, "melebihi total penjualan"):
            build_team_sales_report(
                event,
                team,
                {"brand:Brand A": 5},
                {"Paket Satu": 2, "Paket Dua": 1},
                qris_amount=40000,
            )

    def test_approving_restock_archives_previous_sales_report(self):
        team = {
            "stock_issues": [{"sku": "brand:Rokok A", "quantity": 10}],
            "stock_returned": {},
            "sales": [],
            "closing_report": {
                "sold_stock": {"brand:Rokok A": 4},
                "expected_sales": 4000,
                "products": [],
                "cash_reported": 4000,
                "qris_reported": 0,
                "available_stock": {"brand:Rokok A": 10},
            },
            "requests": [],
            "cash_float_issues": [],
            "settlement": None,
        }
        event = {
            "brands": [{"name": "Rokok A", "mobile_price": 1000, "opening_stock": 20}],
            "merchandise": [],
            "bundles": [],
            "coaching_issues": [],
            "teams": [team],
        }
        request = request_team_stock(
            team, {"brand:Rokok A": 2}, "Perlu stok tambahan"
        )

        resolve_team_request(event, team, request["id"], approve=True)

        self.assertNotIn("closing_report", team)
        self.assertEqual(len(team["sales_reports"]), 1)
        self.assertEqual(team_stock_balances(team, event)["brand:Rokok A"], 8)
        self.assertEqual(_expected_total_sales(team), 4000)

    def test_followup_report_keeps_cumulative_payment_totals(self):
        event = {
            "brands": [{"name": "Rokok A", "mobile_price": 1000, "opening_stock": 20}],
            "merchandise": [],
            "bundles": [],
            "coaching_issues": [],
        }
        team = {
            "name": "Mobile A",
            "channel": "mobile",
            "stock_issues": [{"sku": "brand:Rokok A", "quantity": 10}],
            "stock_returned": {},
            "stock_returned_current": {},
            "cash_float_issues": [],
            "sales": [],
            "sales_reports": [],
            "requests": [],
            "settlement": None,
        }
        team["closing_report"] = build_team_sales_report(
            event,
            team,
            {"brand:Rokok A": 6},
            {},
            qris_amount=1000,
            cash_amount=3000,
        )
        event["teams"] = [team]
        request = request_team_stock(
            team, {"brand:Rokok A": 2}, "Penjualan lanjut"
        )
        resolve_team_request(event, team, request["id"], approve=True)
        team["closing_report"] = build_team_sales_report(
            event,
            team,
            {"brand:Rokok A": 5},
            {},
            qris_amount=2000,
            cash_amount=5000,
        )

        self.assertEqual(team["closing_report"]["cash_reported"], 2000)
        self.assertEqual(team["closing_report"]["qris_reported"], 1000)
        self.assertEqual(_reported_payments(team), (5000, 2000))
        self.assertEqual(_expected_total_sales(team), 7000)


if __name__ == "__main__":
    unittest.main()
