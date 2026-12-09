import unittest
from datetime import datetime, timezone
from unittest.mock import patch
import candidate_review as review
import telegram_commands as cmd

NOW = datetime(2026, 12, 8, 20, tzinfo=timezone.utc)


class CandidateReviewTests(unittest.TestCase):
    def test_catalog_valid_and_expired(self):
        facts = review.catalog(NOW)
        self.assertGreaterEqual(len(facts), 10)
        self.assertEqual(review.catalog(datetime(2027, 2, 1, tzinfo=timezone.utc)), {})
        self.assertTrue(all(len(f["sources"]) >= 2 for f in facts.values()))

    def test_only_current_inbox_matches(self):
        facts = review.catalog(NOW)
        asin = next(iter(facts))
        inbox = {asin: {"source": "fixture", "observed_at": NOW.isoformat()},
                 "B000000000": {"source": "fixture", "observed_at": NOW.isoformat(), "published_at": NOW.replace(hour=19).isoformat()}}
        records = review.review_items(inbox, facts, set())
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["asin"], asin)
        self.assertIsNone(review.preview(records[1]))
        content = review.preview(records[0])
        self.assertIn("https://www.amazon.it/dp/" + asin, content)
        self.assertNotIn("?tag=", content)
        self.assertNotIn("€", content)

    def test_private_card_no_writes_or_publisher(self):
        facts = review.catalog(NOW)
        asin = next(iter(facts))
        items = review.review_items({asin: {"source": "fixture", "observed_at": NOW.isoformat()}}, facts, set())
        with patch.object(cmd, "candidate_items", return_value=items), patch.object(cmd, "_menu") as menu, patch.object(cmd, "set_states") as writes:
            cmd.show_candidate_card(123, asin)
            self.assertIn("NON PUBBLICATA", menu.call_args.args[1])
            self.assertIn("Nessun prezzo", menu.call_args.args[1])
            writes.assert_not_called()

    def test_review_pagination(self):
        facts = review.catalog(NOW)
        items = review.review_items({asin: {"source": "fixture", "observed_at": NOW.isoformat()} for asin in facts}, facts, set())
        with patch.object(cmd, "candidate_items", return_value=items), patch.object(cmd, "_menu") as menu:
            cmd.show_candidate_review(123, 0)
            self.assertIn("Pagina 1/", menu.call_args.args[1])
            self.assertIn("adm_review_1", str(menu.call_args))
