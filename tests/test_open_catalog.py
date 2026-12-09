import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import open_catalog as c
from channel_discovery import INBOX, PIN_PREFIX, CHANNELS

NOW = datetime.now(timezone.utc)
ASIN = "B012345678"
OTHER = "B000000001"
ENV = {"GITHUB_ACTIONS":"true", "GITHUB_REF":"refs/heads/main",
       "GITHUB_WORKFLOW":"Ricerca prodotti da fonti autorizzate", "GITHUB_EVENT_NAME":"push"}


def binding(asin=ASIN, qid="Q123", label="Notebook per lo studio", lang="it"):
    return {"asin":{"value":asin}, "item":{"value":"http://www.wikidata.org/entity/"+qid},
            "label":{"value":label,"xml:lang":lang}}


class OpenCatalogTests(unittest.TestCase):
    def test_exact_unique_italian_label(self):
        matches = c.match([ASIN, OTHER], [binding(), binding(label="Notebook computer",lang="en")], NOW)
        self.assertEqual(matches[ASIN]["title"], "Notebook per lo studio")
        self.assertEqual(matches[OTHER]["status"], "unmatched")
        facts = c.facts({c.KEY:json.dumps(matches)}, NOW)
        self.assertEqual(facts[ASIN]["sources"], ["https://www.wikidata.org/wiki/Q123"])
        self.assertNotIn("price", facts[ASIN])

    def test_ambiguous_and_invalid_label_do_not_match(self):
        self.assertEqual(c.match([ASIN], [binding(), binding(qid="Q456")], NOW)[ASIN]["status"], "unmatched")
        self.assertEqual(c.match([ASIN], [binding(label="Prezzo 50 euro")], NOW)[ASIN]["status"], "unmatched")

    def test_cache_expiry(self):
        matches = c.match([ASIN], [binding()], NOW)
        self.assertEqual(c.load({c.KEY:json.dumps(matches)}, NOW+timedelta(days=8)), {})

    def test_one_daily_batch_and_separate_inbox(self):
        channel = CHANNELS[0]
        settings = {INBOX:json.dumps({ASIN:{"source":channel,"observed_at":(NOW-timedelta(minutes=1)).isoformat(),"published_at":(NOW-timedelta(minutes=2)).isoformat()}}),
                    PIN_PREFIX+channel.lower():"123"}
        original = settings[INBOX]
        with patch.object(c,"get_settings",side_effect=lambda **kw:dict(settings)), patch.object(c,"set_states",side_effect=lambda values,**kw:settings.update(values)), patch.object(c,"query",return_value=[binding()]) as query:
            self.assertEqual(c.run(ENV,NOW)["matched"],1)
            self.assertEqual(c.run(ENV,NOW)["state"],"already_attempted")
            query.assert_called_once_with([ASIN])
        self.assertEqual(settings[INBOX],original)

    def test_no_query_when_paused_or_wrong_context(self):
        with patch.object(c,"get_settings",return_value={"discovery_public_paused":"1"}), patch.object(c,"query") as query:
            self.assertEqual(c.run(ENV,NOW)["state"],"paused")
            self.assertEqual(c.run({},NOW)["state"],"disabled")
            query.assert_not_called()
