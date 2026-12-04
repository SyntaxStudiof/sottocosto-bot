import unittest
from unittest.mock import AsyncMock, patch
from datetime import datetime, timezone

import webhook_app
import main
from admin_rules import PAUSE_KEY


class WebhookTests(unittest.TestCase):
    def setUp(self):
        self.client = webhook_app.app.test_client()
        self.addCleanup(patch.stopall)
        patch.object(webhook_app, "get_state", return_value="").start()
        patch.object(webhook_app, "set_states").start()
        self.update = {"update_id": 12345, "message": {"chat": {"id": 123, "type": "private"},
                                   "from": {"id": 123, "is_bot": False},
                                   "text": "/start"}}

    def test_health_has_no_side_effect(self):
        with patch.object(webhook_app, "handle_start") as start:
            self.assertEqual(self.client.get("/").status_code, 200)
            start.assert_not_called()

    def test_secret_required(self):
        with patch.object(webhook_app, "handle_start") as start:
            self.assertEqual(self.client.post("/webhook", json=self.update).status_code, 403)
            start.assert_not_called()

    def test_owner_only(self):
        headers = {"X-Telegram-Bot-Api-Secret-Token": "qa_dummy_not_a_real_secret"}
        with patch.object(webhook_app, "handle_start") as start:
            self.assertEqual(self.client.post("/webhook", json=self.update, headers=headers).status_code, 200)
            start.assert_called_once_with(123)
            self.update["message"]["from"]["id"] = 456
            self.assertEqual(self.client.post("/webhook", json=self.update, headers=headers).status_code, 200)
            self.assertEqual(start.call_count, 1)


class PublisherTests(unittest.IsolatedAsyncioTestCase):
    async def test_pause_prevents_selection(self):
        with patch.object(main, "publisher_context", return_value=True), patch.object(main, "get_settings", return_value={PAUSE_KEY: "1"}), patch.object(main, "pick_next_product") as pick:
            self.assertFalse(await main.pubblica_prodotto())
            pick.assert_not_called()

    async def test_branch_guard(self):
        with patch.object(main, "publisher_context", return_value=False), patch.object(main, "get_settings") as settings:
            self.assertFalse(await main.pubblica_prodotto())
            settings.assert_not_called()

    async def test_uncertain_send_is_not_marked_published(self):
        with patch.object(main, "set_state"), patch.object(main, "mark_row") as mark, patch.object(main, "post_product", new_callable=AsyncMock, side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                await main._send_and_record({}, ("sheet", 2))
            mark.assert_called_once_with("sheet", 2, stato="IN_PUBBLICAZIONE")
