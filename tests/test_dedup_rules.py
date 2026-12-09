import unittest
from datetime import datetime, timedelta, timezone

from dedup_rules import identity, meaningful_drop, duplicate_reason, proposal_id, repeated_proposal, publication_duplicate_reason


class DedupTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 4, 9, tzinfo=timezone.utc)
        self.asin = "B012345678"
        self.row = {
            "ASIN": self.asin, "prezzo": "100,00", "stato": "APPROVATO",
            "aggiunto_il": (self.now - timedelta(hours=1)).isoformat(),
            "scade_il": (self.now + timedelta(hours=1)).isoformat(),
            "link_affiliato": "https://www.amazon.it/dp/B012345678?tag=test",
        }

    def test_identity(self):
        self.assertEqual(identity(None, self.row["link_affiliato"]), self.asin)
        self.assertEqual(identity("b012345678"), self.asin)
        self.assertIsNone(identity(self.asin, "https://www.amazon.it/dp/B012345679"))
        self.assertIsNone(identity(None, "https://amazon.it.example.invalid/dp/B012345678"))

    def test_drop_threshold(self):
        self.assertTrue(meaningful_drop("95", "100"))
        self.assertFalse(meaningful_drop("95,01", "100"))
        self.assertFalse(meaningful_drop("9,10", "10"))
        self.assertTrue(meaningful_drop("9", "10"))
        self.assertFalse(meaningful_drop(None, "10"))

    def test_active_and_expired(self):
        self.assertIsNotNone(duplicate_reason(self.asin, "100", [self.row], now=self.now))
        self.assertIsNone(duplicate_reason(self.asin, "95", [self.row], now=self.now))
        expired = {**self.row, "scade_il": self.now.isoformat()}
        self.assertIsNone(duplicate_reason(self.asin, "100", [expired], now=self.now))
        self.assertIsNone(duplicate_reason(self.asin, "100", [self.row], now=self.now, include_queue=False))

    def test_published_window(self):
        published = {**self.row, "stato": "PUBBLICATO", "pubblicato_il": self.now.isoformat()}
        self.assertIsNotNone(duplicate_reason(self.asin, "100", [published], now=self.now))
        self.assertIsNone(duplicate_reason(self.asin, "95", [published], now=self.now))
        published["pubblicato_il"] = (self.now - timedelta(hours=49)).isoformat()
        self.assertIsNone(duplicate_reason(self.asin, "100", [published], now=self.now))

    def test_lowest_previous_price(self):
        cheaper = {**self.row, "prezzo": "90"}
        self.assertIsNotNone(duplicate_reason(self.asin, "95", [self.row, cheaper], now=self.now))
        self.assertIsNone(duplicate_reason(self.asin, "85,50", [self.row, cheaper], now=self.now))

    def test_uncertain_send_blocks_every_price(self):
        row = {**self.row, "stato": "IN_PUBBLICAZIONE"}
        self.assertIsNotNone(duplicate_reason(self.asin, "1", [row], now=self.now, include_queue=False))

    def test_published_exact_price_even_after_expiry_and_different_tag(self):
        past = {**self.row, "stato": "SCADUTO",
                "pubblicato_il": (self.now - timedelta(days=30)).isoformat(),
                "link_affiliato": "https://www.amazon.it/gp/product/" + self.asin + "?tag=other"}
        self.assertIsNotNone(publication_duplicate_reason(self.asin, "100,00", [past], now=self.now))
        self.assertIsNone(publication_duplicate_reason(self.asin, "90", [past], now=self.now))

    def test_recent_expired_publication_and_uncertain(self):
        past = {**self.row, "stato": "SCADUTO", "pubblicato_il": self.now.isoformat()}
        self.assertIsNotNone(publication_duplicate_reason(self.asin, "99", [past], now=self.now))
        self.assertIsNone(publication_duplicate_reason(self.asin, "95", [past], now=self.now))
        self.assertIsNotNone(publication_duplicate_reason(self.asin, "1", [{**past, "stato": "IN_PUBBLICAZIONE"}], now=self.now))
        self.assertIsNone(publication_duplicate_reason(self.asin, "100", [{**self.row, "stato": "SCADUTO"}], now=self.now))

    def test_proposal_identity_and_window(self):
        self.assertEqual(proposal_id("a", 1, 0), proposal_id("a", 1, 0))
        self.assertNotEqual(proposal_id("a", 1, 0), proposal_id("a", 1, 1))
        self.assertLess(len("approva_" + proposal_id("a", 1, 0)), 64)
        rec = {"at": self.now.isoformat(), "price": "100"}
        self.assertTrue(repeated_proposal(rec, "99", now=self.now))
        self.assertFalse(repeated_proposal(rec, "95", now=self.now))
        self.assertFalse(repeated_proposal(rec, "99", now=self.now + timedelta(hours=49)))
        self.assertTrue(repeated_proposal({**rec, "price": None}, None, now=self.now))
        self.assertFalse(repeated_proposal({**rec, "price": None}, "95", now=self.now))


if __name__ == "__main__":
    unittest.main()
