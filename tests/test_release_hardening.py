import json
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

from webhook_guard import expected_secret, reserve_update
from security import resolve_product_link
import webhook_app
import scaduti
import telegram_commands as commands
from amazon_products import eligible_products


class ReleaseTests(unittest.TestCase):
    def test_reuse_and_derive(self):
        self.assertEqual(expected_secret({"TELEGRAM_WEBHOOK_SECRET": "existing", "TELEGRAM_BOT_TOKEN": "fake"}), "existing")
        derived = expected_secret({"TELEGRAM_BOT_TOKEN": "fake"})
        self.assertEqual(len(derived), 64)
        self.assertNotEqual(derived, "fake")
        self.assertNotEqual(derived, expected_secret({"TELEGRAM_BOT_TOKEN": "different"}))
        self.assertEqual(expected_secret({}), "")

    def test_replay_journal(self):
        now = datetime(2026, 12, 4, tzinfo=timezone.utc)
        raw = reserve_update("", 100, now)
        self.assertIsNone(reserve_update(raw, 100, now))
        self.assertIn("99", json.loads(reserve_update(raw, 99, now)))
        self.assertIsNotNone(reserve_update(raw, 100, now + timedelta(days=3)))

    def test_direct_link_never_downloaded(self):
        with patch("security.requests.get") as get:
            self.assertEqual(resolve_product_link("https://www.amazon.it/dp/B012345678")[0], "B012345678")
            get.assert_not_called()

    def test_short_link_only_redirect(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status_code = 302
        response.headers = {"Location": "https://www.amazon.it/dp/B012345678"}
        with patch("security.requests.get", return_value=response) as get:
            self.assertEqual(resolve_product_link("https://amzn.to/test")[0], "B012345678")
            get.assert_called_once()
            response.iter_content.assert_not_called()

    def test_webhook_repeat_and_unknown_command(self):
        client = webhook_app.app.test_client()
        headers = {"X-Telegram-Bot-Api-Secret-Token": "qa_dummy_not_a_real_secret"}
        update = {"update_id": 100, "message": {"chat": {"id": 123, "type": "private"}, "from": {"id": 123}, "text": "/start"}}
        journal = {}
        with patch.object(webhook_app, "get_state", side_effect=lambda *a, **k: journal.get("webhook_recent_updates", "")), patch.object(webhook_app, "set_states", side_effect=lambda d, **k: journal.update(d)), patch.object(webhook_app, "handle_start") as start, patch.object(webhook_app, "handle_pending_reply") as reply:
            self.assertEqual(client.post("/webhook", json=update, headers=headers).status_code, 200)
            self.assertEqual(client.post("/webhook", json=update, headers=headers).status_code, 200)
            start.assert_called_once()
            update["update_id"] = 101
            update["message"]["text"] = "/unknown"
            self.assertEqual(client.post("/webhook", json=update, headers=headers).status_code, 200)
            reply.assert_not_called()

    def test_webhook_storage_error_does_not_dispatch(self):
        client = webhook_app.app.test_client()
        update = {"update_id": 100, "message": {"chat": {"id": 123, "type": "private"}, "from": {"id": 123}, "text": "/start"}}
        with patch.object(webhook_app, "get_state", side_effect=RuntimeError("sensitive")), patch.object(webhook_app, "handle_start") as start:
            response = client.post("/webhook", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": "qa_dummy_not_a_real_secret"})
            self.assertEqual(response.status_code, 503)
            start.assert_not_called()

    def test_expiry_does_not_touch_uncertain_or_published(self):
        rows = [{"_row_number": i, "stato": state, "scade_il": "2020-01-01T00:00:00"} for i, state in enumerate(("APPROVATO", "NUOVO", "IN_PUBBLICAZIONE", "PUBBLICATO"), 2)]
        with patch.object(scaduti, "expiry_context", return_value=True), patch.object(scaduti, "get_all_rows", return_value=(rows, "sheet")), patch.object(scaduti, "mark_row") as mark:
            self.assertEqual(scaduti.controlla_scaduti(), 2)
            self.assertEqual([call.args[1] for call in mark.call_args_list], [2, 3])

    def test_manual_title_validation(self):
        state = {"queue": ["titolo"]}
        with patch.object(commands, "get_state_json", return_value=state), patch.object(commands, "send_message"), patch.object(commands, "set_state_json") as save:
            self.assertTrue(commands.handle_pending_reply(123, "x"))
            save.assert_not_called()

    def test_queue_rejects_mismatched_or_short_link(self):
        now = datetime(2026, 12, 4, tzinfo=timezone.utc)
        row = {"_row_number": 2, "ASIN": "B012345678", "stato": "APPROVATO", "titolo": "Notebook Pro",
               "prezzo": "75", "prezzo_originale": "100", "aggiunto_il": now.isoformat(),
               "scade_il": (now + timedelta(hours=1)).isoformat(),
               "immagine_url": "https://m.media-amazon.com/test.jpg"}
        self.assertEqual(eligible_products([{**row, "link_affiliato": "https://amzn.to/test"}], now=now), [])
        self.assertEqual(eligible_products([{**row, "link_affiliato": "https://www.amazon.it/dp/B012345679"}], now=now), [])
        self.assertEqual(len(eligible_products([{**row, "link_affiliato": "https://www.amazon.it/dp/B012345678"}], now=now)), 1)
