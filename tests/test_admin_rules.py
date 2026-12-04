import unittest
from datetime import datetime, timezone
from admin_rules import (row_token, find_unique_row, paused, hidden_tokens, page_items,
                         can_hide, can_confirm, parse_confirmation, HIDE_PREFIX)


class AdminRulesTests(unittest.TestCase):
    def setUp(self):
        self.row = {"ASIN": "B012345678", "aggiunto_il": "2026-12-04T10:00:00+00:00",
                    "stato": "APPROVATO", "_row_number": 2}

    def test_token_stable(self):
        token = row_token(self.row)
        self.assertEqual(len(token), 24)
        self.assertEqual(token, row_token({**self.row, "_row_number": 7, "prezzo": "12"}))
        self.assertIsNone(row_token({**self.row, "ASIN": "wrong"}))

    def test_unique_only(self):
        token = row_token(self.row)
        self.assertEqual(find_unique_row([self.row], token), self.row)
        self.assertIsNone(find_unique_row([self.row, self.row], token))
        self.assertIsNone(find_unique_row([self.row], "bad"))

    def test_pause_defaults(self):
        self.assertFalse(paused(""))
        self.assertFalse(paused("0"))
        self.assertTrue(paused("1"))
        self.assertTrue(paused("unknown"))

    def test_hidden(self):
        token = row_token(self.row)
        self.assertEqual(hidden_tokens({HIDE_PREFIX + token: "1", HIDE_PREFIX + "x": "0"}), {token})

    def test_pages(self):
        self.assertEqual(page_items(list(range(7)), 100), ([5, 6], 1, 1))
        self.assertEqual(page_items([], -1), ([], 0, 0))

    def test_status_permissions(self):
        self.assertTrue(can_hide(self.row))
        uncertain = {**self.row, "stato": "IN_PUBBLICAZIONE"}
        self.assertFalse(can_hide(uncertain))
        self.assertTrue(can_confirm(uncertain))
        self.assertFalse(can_confirm(self.row))

    def test_confirmation_time(self):
        now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
        self.assertEqual(parse_confirmation(now.isoformat(), now), now)
        self.assertIsNone(parse_confirmation("2026-12-04T13:00:00+00:00", now))
        self.assertIsNone(parse_confirmation("2026-12-04T10:00:00", now))
