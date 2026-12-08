"""Real bot functions with in-memory Sheets and fake Telegram transport."""
import asyncio
import json
import re
import unittest
from collections import Counter
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from contextlib import ExitStack

import sheet_client as sc
import telegram_commands as cmd
import webhook_app
import telethon_monitor as monitor
import telegram_poster
import main
import source_ingest
from admin_rules import row_token, PAUSE_KEY, HIDE_PREFIX
from source_rules import SOURCE_ENABLED
from report_rules import summarize

ASIN = "B012345678"
LINK = "https://www.amazon.it/dp/" + ASIN
IMAGE = "https://m.media-amazon.com/images/fixture.jpg"
TEXT = "Notebook Pro 16\nPrezzo in offerta: 75,00 €\nPrezzo consigliato: 100,00 €\n" + LINK
HEADERS = ["titolo", "prezzo", "prezzo_originale", "sconto_percento", "link_affiliato",
           "immagine_url", "ASIN", "fonte", "stato", "aggiunto_il", "scade_il", "pubblicato_il"]


class MemoryWorksheet:
    def __init__(self, title, header):
        self.title = title
        self.values = [list(header)]
        self.lose_append_response = False
        self.status_history = []

    def get_all_values(self):
        return [list(row) for row in self.values]

    def row_values(self, number):
        return list(self.values[number - 1])

    def append_rows(self, rows, **kwargs):
        start = len(self.values) + 1
        self.values.extend([["" if v is None else str(v) for v in row] for row in rows])
        return {"updates": {"updatedRange": f"{self.title}!A{start}:B{len(self.values)}"}}

    def append_row(self, row, **kwargs):
        self.append_rows([row], **kwargs)
        if self.lose_append_response:
            self.lose_append_response = False
            raise TimeoutError("simulated lost response after append")

    def batch_update(self, updates, **kwargs):
        for update in updates:
            match = re.fullmatch(r"([A-Z]+)([0-9]+)", update["range"])
            if not match:
                raise AssertionError("Unexpected A1 range")
            col = 0
            for letter in match.group(1):
                col = col * 26 + ord(letter) - 64
            row = int(match.group(2)) - 1
            value = str(update["values"][0][0])
            if self.title == "Foglio1" and self.values[0][col - 1] == "stato":
                self.status_history.append(value)
            self.values[row][col - 1] = value


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.products = MemoryWorksheet("Foglio1", HEADERS)
        self.settings = MemoryWorksheet("Config", ["chiave", "valore"])
        for attr in ("_HEADER_CACHE", "_ROWS_CACHE", "_CONFIG_CACHE"):
            self.stack.enter_context(patch.object(sc, attr, None))
        self.stack.enter_context(patch.object(sc, "_get_worksheet", return_value=self.products))
        self.stack.enter_context(patch.object(sc, "_get_config_worksheet", return_value=self.settings))
        self.sent = []
        def fake_post(url, data=None, **kwargs):
            self.sent.append((url.rsplit("/", 1)[-1], dict(data or {})))
            response = MagicMock()
            response.json.return_value = {"ok": True, "result": {"message_id": len(self.sent)}}
            return response
        self.stack.enter_context(patch("requests.post", side_effect=fake_post))
        self.bot = MagicMock()
        self.bot.send_photo = AsyncMock()
        self.stack.enter_context(patch.object(telegram_poster, "Bot", return_value=self.bot))
        self.stack.enter_context(patch.object(cmd, "MANUAL_STAGE", False))
        self.stack.enter_context(patch.object(main, "publisher_context", return_value=True))
        self.stack.enter_context(patch.object(main, "in_window", return_value=True))
        self.stack.enter_context(patch.object(monitor, "AUTO_APPROVAL_ENABLED", True))
        self.client = webhook_app.app.test_client()
        self.uid = 1000
        self.headers = {"X-Telegram-Bot-Api-Secret-Token": "qa_dummy_not_a_real_secret"}

    def update(self, text=None, callback=None, update_id=None):
        self.uid += 1
        chat = {"id": 123, "type": "private"}
        sender = {"id": 123, "is_bot": False}
        payload = {"update_id": update_id if update_id is not None else self.uid}
        if callback:
            payload["callback_query"] = {"id": str(self.uid), "data": callback,
                                         "from": sender, "message": {"chat": chat, "message_id": 9}}
        else:
            payload["message"] = {"from": sender, "chat": chat, "text": text}
        self.assertEqual(self.client.post("/webhook", json=payload, headers=self.headers).status_code, 200)

    def rows(self):
        return sc.get_all_rows(fresh=True)[0]

    def scan(self, channel="fixture_a", message_id=1):
        client = MagicMock()
        client.iter_messages.return_value = [SimpleNamespace(id=message_id, date=datetime.now(timezone.utc), text=TEXT)]
        stats = Counter()
        count = monitor.process_channel(client, channel, self.rows(), stats)
        return count, stats

    def proposal(self):
        count, stats = self.scan()
        self.assertEqual(count, 1)
        self.assertEqual(stats["proposals"], 1)
        notifications = [data for action, data in self.sent if action == "sendMessage" and data.get("reply_markup")]
        return json.loads(notifications[-1]["reply_markup"])["inline_keyboard"][0][0]["callback_data"]

    def approve(self, lose_response=False):
        callback = self.proposal()
        self.update(callback=callback)
        self.assertEqual(sc.get_state_json("pending_123")["queue"], ["immagine", "prezzo_scontato", "prezzo_pieno"])
        self.update(text=IMAGE)
        self.update(text="75,00", update_id=9000)
        self.update(text="75,00", update_id=9000)
        self.assertEqual(sc.get_state_json("pending_123")["queue"], ["prezzo_pieno"])
        self.products.lose_append_response = lose_response
        self.update(text="100,00")
        self.assertEqual(len(self.rows()), 1)
        if lose_response:
            self.assertTrue(sc.get_state_json("pending_123").get("save_timestamp"))
            self.update(text="/riprova")
        self.assertFalse(sc.get_state_json("pending_123"))
        self.assertEqual(len(self.rows()), 1)
        self.update(callback=callback)
        self.assertEqual(len(self.rows()), 1)

    def publish(self):
        return asyncio.run(main.pubblica_prodotto())

    def test_monitor_to_owner_to_channel_and_report(self):
        self.approve()
        self.assertEqual(self.rows()[0]["stato"], "APPROVATO")
        self.assertEqual(self.scan("fixture_b", 2)[0], 0)
        self.assertTrue(self.publish())
        row = self.rows()[0]
        self.assertEqual(row["stato"], "PUBBLICATO")
        self.assertTrue(row["pubblicato_il"])
        self.assertEqual(self.products.status_history, ["IN_PUBBLICAZIONE", "PUBBLICATO"])
        self.bot.send_photo.assert_awaited_once()
        caption = self.bot.send_photo.call_args.kwargs["caption"]
        self.assertIn("75,00", caption)
        self.assertIn("25%", caption)
        self.assertIn("Link affiliato", caption)
        self.assertFalse(self.publish())
        report = summarize(self.rows(), sc.get_settings(fresh=True), datetime.now(timezone.utc))
        self.assertEqual(report["rows"]["published"], 1)
        self.assertEqual(report["categories"]["Informatica"], 1)
        self.update(text="/statistiche")
        self.assertIn("Pubblicate: 1", self.sent[-1][1]["text"])

    def test_lost_append_response_retry_does_not_duplicate(self):
        self.approve(lose_response=True)

    def test_pause_hide_and_restore(self):
        self.approve()
        token = row_token(self.rows()[0])
        self.update(callback="adm_pub_off")
        self.assertEqual(sc.get_state(PAUSE_KEY), "1")
        self.assertFalse(self.publish())
        self.update(callback="adm_pub_on")
        self.update(callback="adm_hide_" + token)
        self.assertEqual(sc.get_state(HIDE_PREFIX + token), "1")
        self.assertFalse(self.publish())
        self.update(callback="adm_show_" + token)
        self.assertTrue(self.publish())
        self.bot.send_photo.assert_awaited_once()

    def test_uncertain_send_reconciliation(self):
        self.approve()
        self.bot.send_photo.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.publish()
        row = self.rows()[0]
        self.assertEqual(row["stato"], "IN_PUBBLICAZIONE")
        sc.set_state(main.ULTIMA_PUBBLICAZIONE_KEY, "")
        self.assertFalse(self.publish())
        token = row_token(row)
        self.update(callback="adm_check_" + token)
        self.update(callback="adm_confirm_" + token)
        self.assertFalse(self.publish())
        self.assertEqual(self.rows()[0]["stato"], "PUBBLICATO")
        self.bot.send_photo.assert_awaited_once()

    def test_editorial_draft_private_only_and_duplicate_safe(self):
        link = LINK + "?tag=" + cmd.AFFILIATE_TAG
        message = "/bozza\n" + link + "\nNotebook per lo studio\nUtile per scrittura e navigazione."
        with patch.object(cmd, "MANUAL_STAGE", True):
            self.update(text=message)
            self.assertIn("ANTEPRIMA PRIVATA", self.sent[-1][1]["text"])
            self.assertTrue(self.sent[-1][1]["disable_web_page_preview"])
            self.assertEqual(len(self.rows()), 0)
            record = sc.get_state("editorial_draft_" + ASIN)
            self.assertTrue(record)
            self.update(text=message)
            self.assertIn("Esiste già", self.sent[-1][1]["text"])
            self.assertEqual(sc.get_state("editorial_draft_" + ASIN), record)
            self.update(text="/bozze")
            self.assertIn("Bozze editoriali private", self.sent[-1][1]["text"])
            self.update(callback="draft_askdelete_" + ASIN)
            self.assertTrue(sc.get_state("editorial_draft_" + ASIN))
            self.update(callback="draft_delete_" + ASIN)
            self.assertFalse(sc.get_state("editorial_draft_" + ASIN))
            self.update(callback="approva_legacyfixture")
            self.assertFalse(sc.get_state_json("pending_123"))
        self.bot.send_photo.assert_not_awaited()
        self.assertTrue(all(str(data.get("chat_id", 123)) == "123" for _, data in self.sent))

    def test_manual_menu_invalid_link_preserves_prompt(self):
        self.update(callback="menu_aggiungi")
        self.update(text="not a link")
        self.assertTrue(sc.get_state_json("pending_123")["waiting_for_link"])
        self.update(text=LINK)
        self.assertEqual(sc.get_state_json("pending_123")["queue"][0], "titolo")
        self.update(text="Notebook Pro 16")
        self.update(text=IMAGE)
        self.update(text="75")
        self.update(text="100")
        self.assertEqual(len(self.rows()), 1)

    def test_authorized_source_to_approval(self):
        now = datetime.now(timezone.utc)
        record = {"authorized": True, "marketplace": "IT", "source": "fixture",
                  "permission_ref": "synthetic test only", "asin": ASIN, "title": "Notebook Pro 16",
                  "price": "75", "reference": "100", "checked_at": (now - timedelta(minutes=1)).isoformat(),
                  "expires_at": (now + timedelta(hours=2)).isoformat()}
        sc.set_states({SOURCE_ENABLED: "1", "source_offer_fixture": json.dumps(record)})
        stats = Counter()
        self.assertEqual(source_ingest.scan_sources([], stats, monitor.send_proposal), 1)
        self.assertEqual(source_ingest.scan_sources([], stats, monitor.send_proposal), 0)
        data = self.sent[-1][1]
        callback = json.loads(data["reply_markup"])["inline_keyboard"][0][0]["callback_data"]
        self.update(callback=callback)
        self.update(text=IMAGE)
        self.update(text="75")
        self.update(text="100")
        row = self.rows()[0]
        self.assertEqual(row["fonte"], "fonte_autorizzata")
        self.assertEqual(row["scade_il"], record["expires_at"])
        self.assertTrue(self.publish())

    def test_auto_approval_with_authorized_image(self):
        now = datetime.now(timezone.utc)
        sc.set_state_json("authorized_image_" + ASIN, {
            "asin": ASIN, "authorized": True, "source": "fixture", "url": IMAGE,
            "checked_at": (now - timedelta(minutes=1)).isoformat(),
            "expires_at": (now + timedelta(hours=2)).isoformat(),
        })
        count, stats = self.scan()
        self.assertEqual(count, 1)
        self.assertEqual(stats["auto"], 1)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows()[0]["stato"], "APPROVATO")
        self.assertTrue(self.publish())
