import unittest
from datetime import datetime, timedelta, timezone
from publication_rules import in_window, cooldown_ready, priority_key, publisher_context


class PublicationRulesTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
        self.row = {"prezzo": "75", "prezzo_originale": "100",
                    "scade_il": (self.now + timedelta(hours=3)).isoformat(),
                    "aggiunto_il": self.now.isoformat(), "_row_number": 2}

    def test_winter_window(self):
        for hour, allowed in ((6, False), (7, True), (20, True), (21, False)):
            self.assertEqual(in_window(self.now.replace(hour=hour)), allowed)

    def test_summer_window(self):
        day = datetime(2026, 7, 4, tzinfo=timezone.utc)
        for hour, allowed in ((5, False), (6, True), (19, True), (20, False)):
            self.assertEqual(in_window(day.replace(hour=hour)), allowed)

    def test_cooldown(self):
        self.assertTrue(cooldown_ready("", self.now))
        self.assertFalse(cooldown_ready("invalid", self.now))
        self.assertFalse(cooldown_ready((self.now + timedelta(minutes=1)).isoformat(), self.now))
        self.assertFalse(cooldown_ready((self.now - timedelta(minutes=54)).isoformat(), self.now))
        self.assertTrue(cooldown_ready((self.now - timedelta(minutes=55)).isoformat(), self.now))

    def test_urgent_before_larger_discount(self):
        urgent = {**self.row, "scade_il": (self.now + timedelta(minutes=30)).isoformat()}
        better = {**self.row, "prezzo": "40"}
        self.assertLess(priority_key(urgent, self.now), priority_key(better, self.now))

    def test_discount_and_saving(self):
        better = {**self.row, "prezzo": "60"}
        same_discount_more_saving = {**self.row, "prezzo": "150", "prezzo_originale": "200"}
        self.assertLess(priority_key(better, self.now), priority_key(self.row, self.now))
        self.assertLess(priority_key(same_discount_more_saving, self.now), priority_key(self.row, self.now))

    def test_expired_and_invalid(self):
        for row in ({**self.row, "scade_il": self.now.isoformat()}, {**self.row, "prezzo": "0"}):
            with self.assertRaises(ValueError):
                priority_key(row, self.now)

    def test_publisher_context(self):
        env = {"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/main",
               "GITHUB_WORKFLOW": "Pubblica offerta", "GITHUB_EVENT_NAME": "schedule"}
        self.assertTrue(publisher_context(env))
        self.assertTrue(publisher_context({**env, "GITHUB_EVENT_NAME": "workflow_dispatch"}))
        self.assertFalse(publisher_context({}))
        self.assertFalse(publisher_context({**env, "GITHUB_REF": "refs/heads/test"}))
        self.assertFalse(publisher_context({**env, "GITHUB_EVENT_NAME": "push"}))
        self.assertFalse(publisher_context({**env, "GITHUB_WORKFLOW": "Monitora canali offerte"}))


if __name__ == "__main__":
    unittest.main()
