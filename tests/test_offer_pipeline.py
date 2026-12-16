"""Hourly discounted-offer pipeline: >=20% filter, dedup, window, photo."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from contextlib import nullcontext
from unittest.mock import patch, MagicMock
from zoneinfo import ZoneInfo

import channel_discovery as d
import text_publisher as p
from price_rules import explicit_offer_prices
from post_layout import format_post, send_payload
from publication_rules import in_window

NOW = datetime.now(timezone.utc)
ASIN = "B012345678"
ENV = {"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/main",
       "GITHUB_WORKFLOW": "Ricerca prodotti da fonti autorizzate",
       "GITHUB_EVENT_NAME": "schedule"}


def discovery_run(messages, settings=None):
    settings = settings if settings is not None else {}
    client = MagicMock()
    client.get_entity.side_effect = lambda channel: SimpleNamespace(
        id=d.CHANNELS.index(channel) + 1, username=channel, broadcast=True)
    client.iter_messages.side_effect = lambda entity, **kw: (
        messages if entity.username == d.CHANNELS[0] else [])
    with patch.object(d, "get_settings", side_effect=lambda **kw: dict(settings)), \
         patch.object(d, "get_all_rows", return_value=([], None)), \
         patch.object(d, "open_client", return_value=nullcontext(client)), \
         patch.object(d, "product_media", return_value=("https://m.media-amazon.com/images/x.jpg", None)), \
         patch.object(d, "set_states", side_effect=lambda values, **kw: settings.update(values)):
        result = d.run(ENV, NOW)
    return result, settings


def message(text, mid=10, minutes=2):
    return SimpleNamespace(id=mid, date=NOW - timedelta(minutes=minutes),
                           text=text, entities=[])


class PricePhrasingTests(unittest.TestCase):
    def test_source_channel_phrasings(self):
        self.assertEqual(
            explicit_offer_prices("Passa da 159,00€ a 99,99€"),
            (Decimal("99.99"), Decimal("159.00")))
        self.assertEqual(
            explicit_offer_prices("99,99 € invece di 159,00 €"),
            (Decimal("99.99"), Decimal("159.00")))
        self.assertEqual(
            explicit_offer_prices("Prezzo in offerta: 19,99 €\nPrezzo consigliato: € 29,99"),
            (Decimal("19.99"), Decimal("29.99")))

    def test_conditional_or_ambiguous_still_rejected(self):
        for text in ("Passa da 159,00€ a 99,99€ con coupon",
                     "Passa da 159,00€ a 99,99€\nSpedizione 4,99€",
                     "99,99€ 159,00€",
                     "Passa da 159,00€ a 99,99€ solo per utenti Prime",
                     # Savings amount inconsistent with the pair: unsafe.
                     "Passa da 267,36€ a 109,99€\nRisparmi: 10,00€"):
            self.assertEqual(explicit_offer_prices(text), (None, None))

    def test_real_channel_formats(self):
        # scontiamolo: pair plus a labelled savings amount.
        self.assertEqual(
            explicit_offer_prices("Passa da 267,36€ a 109,99€\nRisparmi: 157,37€"),
            (Decimal("109.99"), Decimal("267.36")))
        # Prime mentioned for shipping does not block an attributable pair.
        self.assertEqual(
            explicit_offer_prices("A 56,99€ invece di 79,99€\nSpedizione Prime gratuita"),
            (Decimal("56.99"), Decimal("79.99")))
        self.assertEqual(
            explicit_offer_prices("56,99€ anziché 79,99€"),
            (Decimal("56.99"), Decimal("79.99")))


class DiscoveryFilterTests(unittest.TestCase):
    def test_discount_below_20_not_queued(self):
        result, settings = discovery_run([message(
            "Notebook Pro 16\nPassa da 100,00€ a 81,00€\nhttps://www.amazon.it/dp/" + ASIN)])
        self.assertEqual(result["new"], 0)
        self.assertEqual(result["below_discount"], 1)
        self.assertEqual(d.load_inbox(settings, NOW), {})

    def test_exactly_20_queued_with_prices_and_photo(self):
        result, settings = discovery_run([message(
            "Notebook Pro 16\nPassa da 100,00€ a 80,00€\nhttps://www.amazon.it/dp/" + ASIN)])
        self.assertEqual(result["new"], 1)
        item = d.load_inbox(settings, NOW)[ASIN]
        self.assertEqual((item["price"], item["reference"], item["discount"]),
                         ("80,00", "100,00", 20))
        self.assertEqual(item["image_url"], "https://m.media-amazon.com/images/x.jpg")

    def test_no_prices_not_queued_and_duplicate_asin_once(self):
        result, settings = discovery_run([
            message("Notebook Pro 16\nhttps://www.amazon.it/dp/" + ASIN, mid=12),
            message("Notebook Pro 16\nPassa da 100,00€ a 70,00€\nhttps://www.amazon.it/dp/" + ASIN, mid=11),
            message("Notebook Pro 16\nPassa da 100,00€ a 60,00€\nhttps://www.amazon.it/dp/" + ASIN, mid=10),
        ])
        self.assertEqual(result["new"], 1)
        self.assertEqual(len(d.load_inbox(settings, NOW)), 1)


class RealFormatDiscoveryTests(unittest.TestCase):
    def test_link_amazon_resolved(self):
        with patch.object(d, "resolve_product_link",
                          return_value=(ASIN, "https://www.amazon.it/dp/" + ASIN)):
            result, settings = discovery_run([message(
                "Notebook Pro 16\nPassa da 100,00€ a 70,00€\n"
                "https://link.amazon/B0abc123")])
        self.assertEqual(result["new"], 1)
        self.assertIn(ASIN, d.load_inbox(settings, NOW))

    def test_multi_product_message_split_by_block(self):
        text = (
            "Notebook Pro 16\nPassa da 100,00€ a 70,00€\n"
            "https://www.amazon.it/dp/B000000001\n\n"
            "Cuffie Wireless X\nA 40,00€ invece di 80,00€\n"
            "https://www.amazon.it/dp/B000000002\n\n"
            "Mouse Gaming Y\nPassa da 50,00€ a 45,00€\n"
            "https://www.amazon.it/dp/B000000003")
        result, settings = discovery_run([message(text)])
        inbox = d.load_inbox(settings, NOW)
        # Third block is only -10%: queued are the two >=20% blocks, each
        # with its own prices.
        self.assertEqual(result["new"], 2)
        self.assertEqual(inbox["B000000001"]["price"], "70,00")
        self.assertEqual(inbox["B000000002"]["price"], "40,00")
        self.assertNotIn("B000000003", inbox)

    def test_queue_survives_hours_not_minutes(self):
        result, settings = discovery_run([message(
            "Notebook Pro 16\nPassa da 100,00€ a 70,00€\n"
            "https://www.amazon.it/dp/" + ASIN, minutes=180)])
        self.assertEqual(result["new"], 1)
        self.assertIn(ASIN, d.load_inbox(settings, NOW + timedelta(hours=6)))
        self.assertEqual(d.load_inbox(settings, NOW + timedelta(hours=13)), {})


class PublisherRuleTests(unittest.TestCase):
    def test_hourly_interval_and_window(self):
        self.assertEqual(p.MIN_INTERVAL, timedelta(minutes=60))
        italy = ZoneInfo("Europe/Rome")
        for hour, expected in ((7, False), (8, True), (21, True), (22, False)):
            stamp = datetime(2026, 12, 16, hour, 9, tzinfo=italy)
            self.assertEqual(in_window(stamp), expected, hour)
            summer = datetime(2026, 7, 16, hour, 9, tzinfo=italy)
            self.assertEqual(in_window(summer), expected, ("summer", hour))

    def test_eligible_requires_20_percent_and_sorts_by_discount(self):
        source = d.CHANNELS[0]
        inbox = {}
        for asin, price, label in (("B000000001", "85,00", "Prodotto Uno"),
                                   ("B000000002", "50,00", "Prodotto Due"),
                                   ("B000000003", "75,00", "Prodotto Tre")):
            inbox[asin] = {"source": source, "label": label, "category": "Altro",
                           "published_at": (NOW - timedelta(minutes=5)).isoformat(),
                           "observed_at": (NOW - timedelta(minutes=4)).isoformat(),
                           "price": price, "reference": "100,00"}
        settings = {d.INBOX: json.dumps(inbox), d.PIN_PREFIX + source.lower(): "123"}
        records = p.eligible(settings, [], NOW, "sottocostoclu-21")
        self.assertEqual([r["asin"] for r in records], ["B000000002", "B000000003"])

    def test_post_text_and_photo_payload(self):
        record = {"asin": ASIN, "title": "Notebook Pro 16", "price": "75,00",
                  "reference": "100,00", "checked_at": NOW.isoformat(),
                  "link": "https://www.amazon.it/dp/" + ASIN + "?tag=sottocostoclu-21",
                  "image_url": "https://m.media-amazon.com/images/x.jpg"}
        text = format_post(record)
        self.assertIn("<b>75,00 €</b>", text)
        self.assertIn("<s>100,00 €</s>", text)
        self.assertIn("-25%", text)
        self.assertIn("Link affiliato", text)
        method, payload = send_payload(record, "-100123456789")
        self.assertEqual(method, "sendPhoto")
        self.assertEqual(payload["photo"], record["image_url"])
        # Without a clean photo: native Amazon preview, affiliate CTA.
        method, payload = send_payload({k: v for k, v in record.items()
                                        if k != "image_url"}, "-100123456789")
        self.assertEqual(method, "sendMessage")
        self.assertEqual(payload["link_preview_options"]["url"],
                         "https://www.amazon.it/dp/" + ASIN)
        self.assertIn("tag=sottocostoclu-21",
                      payload["reply_markup"]["inline_keyboard"][0][0]["url"])


if __name__ == "__main__":
    unittest.main()
