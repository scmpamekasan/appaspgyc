import tempfile
import unittest
from pathlib import Path

from event_mode import (
    _expected_sales,
    _pin_hash,
    request_team_cash_float,
    request_team_stock,
    resolve_team_request,
    _team_pin_matches,
    central_stock_balances,
    load_event_store,
    save_event_store,
    team_stock_balances,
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
        }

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


if __name__ == "__main__":
    unittest.main()
