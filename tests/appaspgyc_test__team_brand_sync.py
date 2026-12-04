import unittest

import reportspg
from team_brand_sync import resolve_team_allowed_brands


BRANDS = [
    "D.Super 12",
    "D.Super Kretek 12",
    "MLD Fresh Cola 16",
    "D.76 Apel 12",
    "D.76 Apel Royal 12",
    "Djarum 76 Aksara 12",
    "Forte Fuji Apple 20",
    "Black Matcha K12",
    "Black Matcha Siro 16",
    "Black Matcha Kuro 16",
    "LA Lights 16",
    "LA Ice 16",
    "LA Ice Purple Boost 16",
    "LA Ice Mangoboost 16",
    "LA Bold 16",
    "LA Bold 20",
    "LA Bold 16 - Venue Shamrock",
    "LA Bold 20 - Venue Shamrock",
]


class TeamBrandSyncTests(unittest.TestCase):
    def allowed_for(self, team_name):
        return resolve_team_allowed_brands(
            team_name,
            all_brands=BRANDS,
            team_brands_map={},
            team_names_map={},
        )

    def test_apel_team_only_gets_apel_variants(self):
        self.assertEqual(
            self.allowed_for("Tim Apel"),
            ["D.76 Apel 12", "D.76 Apel Royal 12"],
        )

    def test_super_team_only_gets_super_variants(self):
        self.assertEqual(
            self.allowed_for("Team Super"),
            ["D.Super 12", "D.Super Kretek 12"],
        )

    def test_matcha_team_only_gets_matcha_variants(self):
        self.assertEqual(
            self.allowed_for("Team Matcha"),
            ["Black Matcha K12", "Black Matcha Siro 16", "Black Matcha Kuro 16"],
        )

    def test_la_family_team_only_gets_la_lights_and_ice(self):
        self.assertEqual(
            self.allowed_for("Team LA Family"),
            [
                "LA Lights 16",
                "LA Ice 16",
                "LA Ice Purple Boost 16",
                "LA Ice Mangoboost 16",
            ],
        )

    def test_bold_team_excludes_venue_variants(self):
        self.assertEqual(
            self.allowed_for("Team Bold"),
            ["LA Bold 16", "LA Bold 20"],
        )

    def test_event_venue_team_can_choose_every_active_brand(self):
        self.assertEqual(
            self.allowed_for("Team Venue/Event LA Bold - Shamrock"),
            BRANDS,
        )

    def test_login_team_options_include_scheduled_team_names(self):
        self.assertEqual(
            reportspg._merge_login_team_names(
                {"Team SPG 1": "Team Apel"},
                ["Team Venue/Event LA Bold - Shamrock", " team apel "],
            ),
            ["Team Apel", "Team Venue/Event LA Bold - Shamrock"],
        )


if __name__ == "__main__":
    unittest.main()
