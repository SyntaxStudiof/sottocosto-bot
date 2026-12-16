import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from contextlib import nullcontext
from unittest.mock import patch, MagicMock

import channel_discovery as d

NOW = datetime.now(timezone.utc)
CHANNEL = d.CHANNELS[0]
KEY = d.PERMISSION_PREFIX + CHANNEL.lower()
ASIN = "B012345678"
ENV = {"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/main",
       "GITHUB_WORKFLOW": "Ricerca prodotti da fonti autorizzate", "GITHUB_EVENT_NAME": "schedule"}
PERMIT = {"authorized": True, "scope": "product_identifier_discovery", "channel": CHANNEL,
          "channel_id": 123, "permission_ref": "synthetic consent fixture",
          "platform_review_ref": "synthetic platform review", "checked_at": (NOW - timedelta(days=1)).isoformat(),
          "expires_at": (NOW + timedelta(days=2)).isoformat()}


class DiscoveryTests(unittest.TestCase):
    def test_expanded_sources_are_unique_and_expected(self):
        self.assertEqual(len(d.CHANNELS), 11)
        self.assertEqual(len({name.lower() for name in d.CHANNELS}), 11)
        self.assertTrue({"scontiamolo", "tecnofferte", "offertepuntotech", "giutech"}.issubset(d.CHANNELS))

    def test_pause_no_telegram_or_writes(self):
        with patch.object(d, "get_settings", return_value={d.PAUSE: "1"}), patch.object(d, "open_client") as client, patch.object(d, "set_states") as write:
            self.assertEqual(d.run(ENV, NOW)["state"], "paused")
            client.assert_not_called()
            write.assert_not_called()

    def test_permission_scope_and_expiration(self):
        self.assertIsNotNone(d.permission({KEY: json.dumps(PERMIT)}, CHANNEL, NOW))
        for change in ({"scope": "all"}, {"permission_ref": ""}, {"platform_review_ref": ""},
                       {"expires_at": NOW.isoformat()}, {"channel_id": True}):
            self.assertIsNone(d.permission({KEY: json.dumps({**PERMIT, **change})}, CHANNEL, NOW))

    def test_direct_links_without_price_text_or_images(self):
        message = SimpleNamespace(text="100 € https://www.amazon.it/dp/" + ASIN + "?tag=other-21", entities=[])
        with patch.object(d, "resolve_product_link") as resolver:
            self.assertEqual(d.extract_asins(message, [5]), {ASIN})
            resolver.assert_not_called()

    def test_canonical_identity_and_private_metadata_only(self):
        settings = {KEY: json.dumps(PERMIT)}
        client = MagicMock()
        client.get_entity.return_value = SimpleNamespace(id=123, username=CHANNEL, broadcast=True)
        client.iter_messages.return_value = [SimpleNamespace(id=10, date=NOW - timedelta(minutes=1),
            text="Notebook Pro 16\nPassa da 100,00€ a 75,00€\nhttps://www.amazon.it/dp/" + ASIN, entities=[])]
        with patch.object(d, "get_settings", side_effect=lambda **kw: dict(settings)), patch.object(d, "get_all_rows", return_value=([], None)), patch.object(d, "open_client", return_value=nullcontext(client)), patch.object(d, "set_states", side_effect=lambda values, **kw: settings.update(values)):
            self.assertEqual(d.run(ENV, NOW)["new"], 1)
            self.assertEqual(d.run(ENV, NOW)["new"], 0)
        record = json.loads(settings[d.INBOX])[ASIN]
        self.assertEqual(set(record), {"source", "observed_at", "published_at", "price", "reference", "discount", "label", "category"})
        self.assertEqual((record["price"], record["reference"], record["discount"]), ("75,00", "100,00", 25))
        self.assertEqual(record["published_at"], (NOW - timedelta(minutes=1)).isoformat())
        self.assertNotIn("Passa da", settings[d.INBOX])
        self.assertEqual(settings[d.CURSOR_PREFIX + CHANNEL.lower()], "10")

    def test_reassigned_username_not_read(self):
        client = MagicMock()
        client.get_entity.return_value = SimpleNamespace(id=999, username=CHANNEL, broadcast=True)
        with patch.object(d, "get_settings", return_value={KEY: json.dumps(PERMIT)}), patch.object(d, "get_all_rows", return_value=([], None)), patch.object(d, "open_client", return_value=nullcontext(client)), patch.object(d, "set_states") as write:
            self.assertEqual(d.run(ENV, NOW)["errors"], len(d.CHANNELS))
            client.iter_messages.assert_not_called()
            write.assert_not_called()

    def test_public_unprotected_source_without_permission(self):
        settings = {}
        client = MagicMock()
        client.get_entity.side_effect = lambda channel: SimpleNamespace(id=d.CHANNELS.index(channel)+1, username=channel, broadcast=True)
        client.iter_messages.side_effect = lambda entity, **kw: [SimpleNamespace(id=10, date=NOW - timedelta(minutes=1),
            text="Passa da 100,00€ a 75,00€\nhttps://www.amazon.it/dp/" + ASIN, entities=[])] if entity.username == CHANNEL else []
        with patch.object(d, "get_settings", side_effect=lambda **kw: dict(settings)), patch.object(d, "get_all_rows", return_value=([], None)), patch.object(d, "open_client", return_value=nullcontext(client)), patch.object(d, "set_states", side_effect=lambda values, **kw: settings.update(values)):
            self.assertEqual(d.run(ENV, NOW)["new"], 1)
            self.assertEqual(d.run(ENV, NOW)["new"], 0)
        self.assertEqual(settings[d.PIN_PREFIX + CHANNEL.lower()], "1")
        self.assertEqual(len(d.load_inbox(settings, NOW)), 1)

    def test_protected_private_or_reassigned_channel_skipped(self):
        for entity in (SimpleNamespace(id=123, username=None, broadcast=True),
                       SimpleNamespace(id=123, username=CHANNEL, broadcast=True, noforwards=True),
                       SimpleNamespace(id=123, username=CHANNEL, broadcast=True, restricted=True),
                       SimpleNamespace(id=999, username=CHANNEL, broadcast=True)):
            with self.subTest(entity=entity):
                client = MagicMock()
                client.get_entity.return_value = entity
                settings = {d.PIN_PREFIX + CHANNEL.lower(): "123"}
                with patch.object(d, "get_settings", return_value=settings), patch.object(d, "get_all_rows", return_value=([], None)), patch.object(d, "open_client", return_value=nullcontext(client)), patch.object(d, "set_states") as write:
                    d.run(ENV, NOW)
                    client.iter_messages.assert_not_called()
                    write.assert_not_called()

    def test_invalid_documented_permission_is_not_bypassed(self):
        self.assertFalse(d.selected({KEY: "{}"}, CHANNEL, NOW))
        self.assertTrue(d.selected({}, CHANNEL, NOW))

    def test_freshest_only_and_no_backlog(self):
        settings = {d.CURSOR_PREFIX + CHANNEL.lower(): "1"}
        client = MagicMock()
        client.get_entity.side_effect = lambda channel: SimpleNamespace(id=d.CHANNELS.index(channel)+1, username=channel, broadcast=True)
        fresh = SimpleNamespace(id=50, date=NOW-timedelta(minutes=2), text="Passa da 100,00€ a 75,00€\nhttps://www.amazon.it/dp/"+ASIN, entities=[])
        stale = SimpleNamespace(id=40, date=NOW-timedelta(hours=13), text="https://www.amazon.it/dp/B000000001", entities=[])
        client.iter_messages.side_effect = lambda entity, **kw: [fresh, stale] if entity.username == CHANNEL else []
        with patch.object(d,"get_settings",side_effect=lambda **kw:dict(settings)), patch.object(d,"get_all_rows",return_value=([],None)), patch.object(d,"open_client",return_value=nullcontext(client)), patch.object(d,"set_states",side_effect=lambda values,**kw:settings.update(values)):
            counts = d.run(ENV,NOW)
        self.assertEqual(counts["new"],1)
        self.assertEqual(counts["stale"],1)
        self.assertEqual(set(d.load_inbox(settings,NOW)),{ASIN})
        self.assertEqual(settings[d.CURSOR_PREFIX+CHANNEL.lower()],"50")
        self.assertNotIn("reverse",client.iter_messages.call_args_list[0].kwargs)
        self.assertEqual(d.load_inbox(settings,NOW+timedelta(hours=12)),{})
        self.assertIn(ASIN,d.seen_asins(settings,NOW+timedelta(hours=1)))

    def test_same_product_different_channels_and_short_link_after_restart(self):
        settings = {}
        client = MagicMock()
        client.get_entity.side_effect = lambda channel: SimpleNamespace(id=d.CHANNELS.index(channel)+1, username=channel, broadcast=True)
        def messages(entity, **kw):
            if entity.username == d.CHANNELS[0]:
                return [SimpleNamespace(id=1, date=NOW-timedelta(minutes=2), text="Passa da 100,00€ a 75,00€\nhttps://www.amazon.it/dp/"+ASIN+"?tag=first", entities=[])]
            if entity.username == d.CHANNELS[1]:
                return [SimpleNamespace(id=2, date=NOW-timedelta(minutes=1), text="Passa da 100,00€ a 75,00€\nhttps://amzn.to/example", entities=[])]
            return []
        client.iter_messages.side_effect = messages
        with patch.object(d,"get_settings",side_effect=lambda **kw:dict(settings)), patch.object(d,"get_all_rows",return_value=([],None)), patch.object(d,"open_client",return_value=nullcontext(client)), patch.object(d,"set_states",side_effect=lambda values,**kw:settings.update(values)), patch.object(d,"resolve_product_link",return_value=(ASIN,"https://www.amazon.it/gp/product/"+ASIN+"?tag=second")):
            result = d.run(ENV,NOW)
            self.assertEqual(result["new"],1)
            self.assertEqual(result["duplicates"],1)
            self.assertEqual(len(d.load_inbox(settings,NOW)),1)
            later = NOW+timedelta(hours=1)
            client.iter_messages.side_effect = lambda entity, **kw: [SimpleNamespace(id=3,date=later-timedelta(minutes=1),text="Passa da 100,00€ a 75,00€\nhttps://www.amazon.it/dp/"+ASIN+"?tag=third",entities=[])] if entity.username == d.CHANNELS[2] else []
            self.assertEqual(d.run(ENV,later)["new"],0)
            self.assertEqual(set(d.load_inbox(settings,later)),{ASIN})
            self.assertIn(ASIN,d.seen_asins(settings,later))

    def test_full_recent_ledger_never_evicts(self):
        past = NOW-timedelta(hours=1)
        settings = {d.SEEN_KEY:json.dumps({"B%09d"%i:past.isoformat() for i in range(d.MAX_SEEN)})}
        client = MagicMock()
        client.get_entity.side_effect = lambda channel: SimpleNamespace(id=d.CHANNELS.index(channel)+1, username=channel, broadcast=True)
        client.iter_messages.side_effect = lambda entity, **kw: [SimpleNamespace(id=10,date=NOW-timedelta(minutes=1),text="Passa da 100,00€ a 75,00€\nhttps://www.amazon.it/dp/"+ASIN,entities=[])] if entity.username==CHANNEL else []
        with patch.object(d,"get_settings",side_effect=lambda **kw:dict(settings)), patch.object(d,"get_all_rows",return_value=([],None)), patch.object(d,"open_client",return_value=nullcontext(client)), patch.object(d,"set_states",side_effect=lambda values,**kw:settings.update(values)):
            result=d.run(ENV,NOW)
        self.assertEqual(result["new"],0)
        self.assertEqual(result["capacity_skips"],1)
        self.assertEqual(len(d.seen_asins(settings,NOW)),d.MAX_SEEN)
        self.assertNotIn(ASIN,d.seen_asins(settings,NOW))

    def test_old_schema_not_fresh(self):
        settings = {d.INBOX:json.dumps({ASIN:{"source":CHANNEL,"observed_at":NOW.isoformat()}}),
                    d.PIN_PREFIX+CHANNEL.lower():"123"}
        self.assertEqual(d.load_inbox(settings,NOW),{})

    def test_wrong_context_no_reads(self):
        with patch.object(d, "get_settings") as read:
            self.assertEqual(d.run({**ENV, "GITHUB_REF": "refs/heads/test"}, NOW)["state"], "disabled")
            read.assert_not_called()


    def test_short_factual_label_single_product(self):
        message=SimpleNamespace(text="Notebook Pro 16\nPrezzo in offerta: 75 €\nhttps://www.amazon.it/dp/"+ASIN)
        self.assertEqual(d.factual_label(message,{ASIN}),{"label":"Notebook Pro 16","category":"Informatica"})
        self.assertIsNone(d.factual_label(message,{ASIN,"B000000001"}))
        self.assertIsNone(d.factual_label(SimpleNamespace(text="Notebook fantastico\nhttps://www.amazon.it/dp/"+ASIN),{ASIN}))


    def test_realistic_multiline_format_and_general_categories(self):
        message=SimpleNamespace(text="‼️ Minimo Storico\nBrand X Cuffie Wireless Over Ear, controlli tattili e custodia inclusa\n💰 Passa da 159,00€ a 99,99€\n⭐ 297 Recensioni: 4.6 / 5.0\nVenduto e spedito da Amazon\nhttps://www.amazon.it/dp/"+ASIN)
        self.assertEqual(d.factual_label(message,{ASIN}),{"label":"Brand X Cuffie Wireless Over Ear","category":"Audio e TV"})
        message=SimpleNamespace(text="Brand Y Batterie Alcaline Plus (Confezione da 36), 1.5V LR06\n💰 Passa da 32,69€ a 26,99€\nhttps://www.amazon.it/dp/"+ASIN)
        self.assertEqual(d.factual_label(message,{ASIN}),{"label":"Brand Y Batterie Alcaline Plus (Confezione da 36)","category":"Altro"})

    def test_ambiguous_title_or_multiple_product_links_not_published(self):
        message=SimpleNamespace(text="Notebook Pro 16\nCustodia rigida\nPrezzo 75 €\nhttps://www.amazon.it/dp/"+ASIN)
        self.assertIsNone(d.factual_label(message,{ASIN}))
        message=SimpleNamespace(text="Notebook Pro 16\nPrezzo 75 €\nhttps://www.amazon.it/dp/"+ASIN+"\nhttps://amzn.to/second")
        self.assertIsNone(d.factual_label(message,{ASIN}))
