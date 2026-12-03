import unittest
from decimal import Decimal
from price_rules import parse_eur, format_eur, discount_percent, explicit_offer_prices, normalize_offer_prices


class PriceRulesTests(unittest.TestCase):
    def test_exact_cents_and_locale(self):
        for value, expected in (("19,99", "19.99"), ("19.99", "19.99"),
                                ("1.299,90 €", "1299.90"), ("€ 1,299.90", "1299.90"),
                                (23, "23.00"), ("23,1", "23.10")):
            with self.subTest(value=value):
                self.assertEqual(parse_eur(value), Decimal(expected))
        self.assertEqual(format_eur("19.99"), "19,99")

    def test_invalid_prices(self):
        for value in (None, True, 0, -2, "NaN", "Infinity", "1e3", "1.234",
                      "19,999", "12 USD", "€€12", "19,99-29,99"):
            with self.subTest(value=value):
                self.assertIsNone(parse_eur(value))

    def test_discount_never_rounds_up(self):
        self.assertEqual(discount_percent("80,01", "100"), 19)
        self.assertEqual(discount_percent("80,00", "100"), 20)
        self.assertEqual(discount_percent("19,99", "29,99"), 33)

    def test_invalid_pair(self):
        for current, reference in (("10", "10"), ("20", "10"), ("0", "10"), ("10", None)):
            self.assertIsNone(discount_percent(current, reference))

    def test_explicit_report(self):
        self.assertEqual(explicit_offer_prices("Prezzo in offerta: 19,99 €\nPrezzo consigliato: € 29,99"),
                         (Decimal("19.99"), Decimal("29.99")))

    def test_ambiguous_reports(self):
        for text in (
            "19,99 € 29,99 €",
            "Prezzo in offerta: 29,99 €\nPrezzo consigliato: 19,99 €",
            "Prezzo in offerta: 19,99 €\nPrezzo consigliato: 29,99 €\nCoupon",
            "Prezzo in offerta: 19,99 €\nPrezzo consigliato: 29,99 €\n9,99 €",
            "Prezzo in offerta: 19,999 €\nPrezzo consigliato: 29,99 €",
            "Prezzo in offerta: 19,99\nPrezzo consigliato: 29,99",
        ):
            with self.subTest(text=text):
                self.assertEqual(explicit_offer_prices(text), (None, None))

    def test_no_invented_reference_or_discount(self):
        self.assertIsNone(normalize_offer_prices({"prezzo_scontato": 20, "sconto_percent": 70})["prezzo_pieno"])
        self.assertEqual(normalize_offer_prices({"prezzo_scontato": "80,01", "prezzo_pieno": 100, "sconto_percent": 90})["sconto_percent"], 19)


if __name__ == "__main__":
    unittest.main()
