import unittest
from unittest.mock import patch, MagicMock

from security import is_product_url, is_amazon_image, valid_webhook_secret, owner_update, fetch_product_page


class SecurityTests(unittest.TestCase):
    def test_allowed_hosts(self):
        self.assertTrue(is_product_url("https://www.amazon.it/dp/B012345678"))
        self.assertTrue(is_product_url("https://amzn.to/example"))
        self.assertTrue(is_amazon_image("https://m.media-amazon.com/images/example.jpg"))

    def test_reject_other_destinations(self):
        for url in (
            "http://www.amazon.it/dp/B012345678",
            "https://amazon.it.example.invalid/x",
            "https://amazon.it@example.invalid/x",
            "https://example.invalid/?url=amazon.it",
            "https://amazon.it:444/x",
            "https://amazon.it\\@example.invalid/x",
            "https://127.0.0.1/x",
        ):
            with self.subTest(url=url):
                self.assertFalse(is_product_url(url))
        self.assertFalse(is_amazon_image("https://example.invalid/m.media-amazon.com/x"))

    def test_secret(self):
        self.assertTrue(valid_webhook_secret("abc_123", "abc_123"))
        self.assertFalse(valid_webhook_secret("", ""))
        self.assertFalse(valid_webhook_secret("abc_123", "wrong"))
        self.assertFalse(valid_webhook_secret("abc_123", "à"))

    def test_private_owner(self):
        update = {"message": {"from": {"id": 123}, "chat": {"id": 123, "type": "private"}}}
        self.assertTrue(owner_update(update, "123"))
        self.assertFalse(owner_update(update, "456"))
        self.assertFalse(owner_update(update, ""))
        update["message"]["chat"]["type"] = "group"
        self.assertFalse(owner_update(update, "123"))

    def test_owner_callback(self):
        update = {"callback_query": {"from": {"id": 123}, "message": {"chat": {"id": 123, "type": "private"}}}}
        self.assertTrue(owner_update(update, "123"))
        update["callback_query"]["from"]["id"] = 456
        self.assertFalse(owner_update(update, "123"))
        self.assertFalse(owner_update({"callback_query": None}, "123"))

    @patch("security.requests.get")
    def test_reject_redirect_before_request(self, get):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status_code = 302
        response.headers = {"Location": "https://example.invalid/"}
        get.return_value = response
        with self.assertRaises(ValueError):
            fetch_product_page("https://amzn.to/example")
        self.assertEqual(get.call_count, 1)

    @patch("security.requests.get")
    def test_allowed_redirect(self, get):
        first, second = MagicMock(), MagicMock()
        first.__enter__.return_value = first
        first.status_code = 302
        first.headers = {"Location": "https://www.amazon.it/dp/B012345678"}
        second.__enter__.return_value = second
        second.status_code = 200
        second.encoding = "utf-8"
        second.iter_content.return_value = [b"test"]
        get.side_effect = [first, second]
        url, html = fetch_product_page("https://amzn.to/example")
        self.assertEqual(url, "https://www.amazon.it/dp/B012345678")
        self.assertEqual(html, "test")


if __name__ == "__main__":
    unittest.main()
