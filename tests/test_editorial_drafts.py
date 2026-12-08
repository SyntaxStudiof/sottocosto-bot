import unittest
from datetime import datetime, timedelta, timezone
from editorial_drafts import make_draft, read_draft, drafts, preview, PREFIX

TAG = "fixture-21"
ASIN = "B012345678"
LINK = f"https://www.amazon.it/dp/{ASIN}?tag={TAG}"
INPUT = LINK + "\nNotebook per lo studio\nUtile da valutare per scrittura e navigazione."
NOW = datetime(2026, 12, 8, 18, tzinfo=timezone.utc)


class EditorialDraftTests(unittest.TestCase):
    def test_original_link_preserved_and_no_price_image(self):
        draft = make_draft(INPUT, TAG, NOW)
        self.assertEqual(draft["link"], LINK)
        self.assertEqual(draft["planned_at"], NOW.isoformat())
        self.assertNotIn("price", draft)
        self.assertNotIn("image", draft)
        self.assertIn("Link affiliato", preview(draft))
        self.assertIn(LINK, preview(draft))

    def test_wrong_tag_short_link_and_untrusted_host_rejected(self):
        for link in (LINK.replace(TAG, "other-21"), "https://amzn.to/example",
                     LINK.replace("www.amazon.it", "other.example"),
                     LINK + "&tag=other-21"):
            with self.subTest(link=link), self.assertRaises(ValueError):
                make_draft(INPUT.replace(LINK, link), TAG, NOW)

    def test_price_and_promo_claims_rejected(self):
        for text in ("Costa solamente 25 euro.", "Sconto incredibile del 20%.",
                     "Disponibile a partire da oggi.", "Visita https://example.org per dettagli."):
            with self.subTest(text=text), self.assertRaises(ValueError):
                make_draft(LINK + "\nNotebook per lo studio\n" + text, TAG, NOW)

    def test_schedule_italy_and_range(self):
        draft = make_draft(INPUT + "\n09/12/2026 09:00", TAG, NOW)
        self.assertEqual(draft["planned_at"], "2026-12-09T08:00:00+00:00")
        for stamp in ("07/12/2026 09:00", "10/02/2027 09:00", "domani"):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                make_draft(INPUT + "\n" + stamp, TAG, NOW)

    def test_corrupt_record_and_wrong_key_ignored(self):
        import json
        raw = json.dumps(make_draft(INPUT, TAG, NOW))
        self.assertIsNotNone(read_draft(PREFIX + ASIN, raw, TAG))
        self.assertIsNone(read_draft(PREFIX + "B000000000", raw, TAG))
        self.assertEqual(len(drafts({PREFIX + ASIN: raw, PREFIX + "broken": "{}"}, TAG)), 1)
