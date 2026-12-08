import json
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
import editorial_digest as d
from editorial_drafts import make_draft, PREFIX

NOW = datetime(2026, 12, 9, 8, 7, tzinfo=timezone.utc)
TAG = "fixture-21"
ASIN = "B012345678"
ENV = {"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/main",
       "GITHUB_WORKFLOW": "Promemoria bozze private", "GITHUB_EVENT_NAME": "schedule",
       "TELEGRAM_BOT_TOKEN": "dummy", "TELEGRAM_OWNER_CHAT_ID": "123", "AFFILIATE_TAG": TAG}
RAW = "https://www.amazon.it/dp/" + ASIN + "?tag=" + TAG + "\nNotebook per lo studio\nUtile per scrittura e navigazione."

class EditorialDigestTests(unittest.TestCase):
    def setUp(self):
        self.record = make_draft(RAW, TAG, NOW - timedelta(hours=1))
        self.settings = {PREFIX + ASIN: json.dumps(self.record)}
        self.calls = []
    def api(self, token, method, payload):
        self.calls.append((method, payload))
        if method == "getChat":
            return {"id": 123, "type": "private"}
        return {"message_id": 42}
    def writes(self, values, **kwargs):
        self.settings.update(values)
    def test_due_only_private_single_attempt(self):
        with patch.object(d, "get_settings", side_effect=lambda **kw: dict(self.settings)), patch.object(d, "set_states", side_effect=self.writes), patch.object(d, "api", side_effect=self.api):
            self.assertEqual(d.run(ENV, NOW), "sent")
            self.assertEqual(d.run(ENV, NOW), "already_attempted")
        self.assertEqual([x[0] for x in self.calls], ["getChat", "sendMessage"])
        payload = self.calls[1][1]
        self.assertEqual(payload["chat_id"], "123")
        self.assertNotIn("https://", payload["text"])
        self.assertIn("Bozze da rivedere: 1", payload["text"])
        self.assertEqual(self.settings[d.LAST_SENT], "2026-12-09")
    def test_empty_and_future_do_not_send(self):
        for settings in ({}, {PREFIX + ASIN: json.dumps({**self.record, "planned_at": (NOW + timedelta(days=1)).isoformat()})}):
            with patch.object(d, "get_settings", return_value=settings), patch.object(d, "api") as api, patch.object(d, "set_states") as write:
                self.assertEqual(d.run(ENV, NOW), "empty")
                api.assert_not_called()
                write.assert_not_called()
    def test_wrong_context_and_time_no_reads(self):
        with patch.object(d, "get_settings") as get:
            self.assertEqual(d.run({**ENV, "GITHUB_REF": "refs/heads/test"}, NOW), "disabled")
            self.assertEqual(d.run(ENV, NOW - timedelta(hours=2)), "outside_window")
            get.assert_not_called()
    def test_channel_rejected(self):
        with patch.object(d, "get_settings", return_value=self.settings), patch.object(d, "api", return_value={"id": 123, "type": "channel"}) as api, patch.object(d, "set_states") as write:
            with self.assertRaises(ValueError):
                d.run(ENV, NOW)
            self.assertEqual(api.call_count, 1)
            write.assert_not_called()
    def test_uncertain_delivery_not_repeated(self):
        def fail(token, method, payload):
            if method == "sendMessage":
                raise TimeoutError()
            return {"id": 123, "type": "private"}
        with patch.object(d, "get_settings", side_effect=lambda **kw: dict(self.settings)), patch.object(d, "set_states", side_effect=self.writes), patch.object(d, "api", side_effect=fail) as api:
            with self.assertRaises(TimeoutError):
                d.run(ENV, NOW)
            self.assertEqual(d.run(ENV, NOW), "already_attempted")
            self.assertEqual(api.call_count, 2)
        self.assertNotIn(d.LAST_SENT, self.settings)
