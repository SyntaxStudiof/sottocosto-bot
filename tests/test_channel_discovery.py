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
    def test_empty_registry_no_telegram_or_writes(self):
        with patch.object(d, "get_settings", return_value={}), patch.object(d, "open_client") as client, patch.object(d, "set_states") as write:
            self.assertEqual(d.run(ENV, NOW)["state"], "no_authorized_sources")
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
        client.get_entity.return_value = SimpleNamespace(id=123, broadcast=True)
        client.iter_messages.return_value = [SimpleNamespace(id=10, date=NOW - timedelta(minutes=1),
            text="Copied description 100 € https://www.amazon.it/dp/" + ASIN, entities=[])]
        with patch.object(d, "get_settings", side_effect=lambda **kw: dict(settings)), patch.object(d, "get_all_rows", return_value=([], None)), patch.object(d, "open_client", return_value=nullcontext(client)), patch.object(d, "set_states", side_effect=lambda values, **kw: settings.update(values)):
            self.assertEqual(d.run(ENV, NOW)["new"], 1)
            self.assertEqual(d.run(ENV, NOW)["new"], 0)
        record = json.loads(settings[d.INBOX])[ASIN]
        self.assertEqual(set(record), {"source", "observed_at"})
        self.assertNotIn("Copied", settings[d.INBOX])
        self.assertEqual(settings[d.CURSOR_PREFIX + CHANNEL.lower()], "10")

    def test_reassigned_username_not_read(self):
        client = MagicMock()
        client.get_entity.return_value = SimpleNamespace(id=999, broadcast=True)
        with patch.object(d, "get_settings", return_value={KEY: json.dumps(PERMIT)}), patch.object(d, "get_all_rows", return_value=([], None)), patch.object(d, "open_client", return_value=nullcontext(client)), patch.object(d, "set_states") as write:
            self.assertEqual(d.run(ENV, NOW)["errors"], 1)
            client.iter_messages.assert_not_called()
            write.assert_not_called()

    def test_wrong_context_no_reads(self):
        with patch.object(d, "get_settings") as read:
            self.assertEqual(d.run({**ENV, "GITHUB_REF": "refs/heads/test"}, NOW)["state"], "disabled")
            read.assert_not_called()
