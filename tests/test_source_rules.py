import json
import unittest
from datetime import datetime, timezone
from source_rules import parse_record, source_candidates, source_enabled, channels_enabled


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
        self.record = {"authorized": True, "marketplace": "IT", "source": "Fixture",
                       "permission_ref": "Test only", "asin": "B012345678", "title": "Notebook Pro",
                       "price": "75,00", "reference": "100,00",
                       "checked_at": "2026-12-04T10:00:00+00:00",
                       "expires_at": "2026-12-04T14:00:00+00:00"}

    def parse(self, **updates):
        return parse_record("source_offer_test", json.dumps({**self.record, **updates}), now=self.now)

    def test_valid(self):
        self.assertEqual(self.parse()["discount"], 25)
        self.assertEqual(self.parse()["price"], "75,00")
        self.assertLess(len("approva_" + self.parse()["id"]), 64)

    def test_authorization(self):
        for updates in ({"authorized": "true"}, {"authorized": False}, {"permission_ref": ""}, {"marketplace": "US"}):
            self.assertIsNone(self.parse(**updates))

    def test_freshness(self):
        for updates in ({"expires_at": "2026-12-04T11:00:00+00:00"},
                        {"checked_at": "2026-12-04T13:00:00+00:00"},
                        {"expires_at": "2026-12-05T10:00:00+00:00"},
                        {"checked_at": "2026-12-04T10:00:00"}):
            self.assertIsNone(self.parse(**updates))

    def test_invalid_prices(self):
        for price in ("80,01", "-1", "NaN", "100"):
            self.assertIsNone(self.parse(price=price))

    def test_dedup(self):
        raw = json.dumps(self.record)
        rows = source_candidates({"source_offer_a": raw, "source_offer_b": raw}, now=self.now)
        self.assertEqual(len(rows), 1)

    def test_defaults(self):
        self.assertFalse(source_enabled({}))
        self.assertTrue(channels_enabled({}))
        self.assertTrue(source_enabled({"admin_source_enabled": "1"}))
        self.assertFalse(channels_enabled({"admin_channels_paused": "1"}))

    def test_bad_input(self):
        self.assertIsNone(parse_record("bad_key", json.dumps(self.record), now=self.now))
        self.assertIsNone(parse_record("source_offer_test", "{bad", now=self.now))
        self.assertIsNone(self.parse(asin="fake"))
