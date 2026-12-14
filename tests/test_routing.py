from __future__ import annotations

import json
import unittest

from helpers import N1TestCase


class RoutingTests(N1TestCase):
    def test_sensitive_target_escalates_to_high_risk(self):
        result = json.loads(
            self.ok(
                "route", "--type", "repair", "--target", "auth/login.py"
            ).stdout
        )
        self.assertEqual(result["tier"], "high-risk")

    def test_explicit_risk_wins(self):
        result = json.loads(
            self.ok(
                "route",
                "--type",
                "repair",
                "--risk",
                "mechanical",
                "--target",
                "auth/login.py",
            ).stdout
        )
        self.assertEqual(result["tier"], "mechanical")

    def test_away_route_uses_away_model(self):
        result = json.loads(
            self.ok("route", "--type", "away", "--target", "docs/**").stdout
        )
        self.assertEqual(result["tier"], "standard")
        self.assertIn("nemotron", result["model"])

    def test_small_engage_is_mechanical(self):
        result = json.loads(
            self.ok("route", "--type", "engage", "--target", "README.md").stdout
        )
        self.assertEqual(result["tier"], "mechanical")


if __name__ == "__main__":
    unittest.main()
