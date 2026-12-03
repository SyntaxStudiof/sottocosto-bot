import unittest
from datetime import datetime, timezone

from offer_images import authorized_image


class AuthorizedImagesTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)
        self.asin = "B012345678"
        self.record = {
            "asin": self.asin,
            "authorized": True,
            "source": "authorized test fixture",
            "url": "https://m.media-amazon.com/images/test._AC_SX300_.jpg",
            "checked_at": "2026-12-03T10:00:00+00:00",
            "expires_at": "2026-12-03T16:00:00+00:00",
        }

    def test_exact_url_preserved(self):
        self.assertEqual(authorized_image(self.record, self.asin, self.now), self.record["url"])

    def test_missing_and_wrong_asin(self):
        self.assertIsNone(authorized_image({}, self.asin, self.now))
        self.assertIsNone(authorized_image(self.record, "B012345679", self.now))

    def test_authorization_and_source_required(self):
        for changed in ({"authorized": False}, {"source": ""}, {"authorized": "true"}):
            self.assertIsNone(authorized_image({**self.record, **changed}, self.asin, self.now))

    def test_reject_expired_or_invalid_times(self):
        for changed in (
            {"expires_at": "2026-12-03T11:00:00+00:00"},
            {"expires_at": "2026-12-05T10:00:00+00:00"},
            {"checked_at": "2026-12-03T13:00:00+00:00"},
            {"checked_at": "2026-12-03T10:00:00"},
        ):
            self.assertIsNone(authorized_image({**self.record, **changed}, self.asin, self.now))

    def test_reject_untrusted_image(self):
        self.assertIsNone(authorized_image({**self.record, "url": "https://example.invalid/img.jpg"}, self.asin, self.now))


if __name__ == "__main__":
    unittest.main()
