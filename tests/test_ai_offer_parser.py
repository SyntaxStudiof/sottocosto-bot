import unittest
from unittest.mock import AsyncMock, patch
import ai_offer_parser as parser

LINK = "https://www.amazon.it/dp/B012345678"
PRICES = "\nPrezzo in offerta: 19,99 €\nPrezzo consigliato: 29,99 €\n"


class ParserTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        parser.reset_scan_budget()

    async def test_clear_title_no_ai(self):
        with patch.object(parser, "_select_with_groq", new_callable=AsyncMock) as ai:
            result = await parser.parse_offerta_da_testo("Cuffie Bluetooth X100" + PRICES + LINK, allow_ai=True)
            ai.assert_not_awaited()
        self.assertEqual(result["titolo"], "Cuffie Bluetooth X100")
        self.assertEqual(result["sconto_percent"], 33)
        self.assertEqual(result["asin"], "B012345678")
        self.assertIsNone(result["immagine_url"])

    async def test_manual_when_ai_not_allowed(self):
        with patch.object(parser, "_select_with_groq", new_callable=AsyncMock) as ai:
            result = await parser.parse_offerta_da_testo("Cuffie X100\nCustodia rigida" + PRICES + LINK)
            ai.assert_not_awaited()
        self.assertIsNone(result["titolo"])

    async def test_multiple_links_no_ai(self):
        with patch.object(parser, "_select_with_groq", new_callable=AsyncMock) as ai:
            result = await parser.parse_offerta_da_testo("Cuffie X100" + PRICES + LINK + "\nhttps://www.amazon.it/dp/B012345679", allow_ai=True)
            ai.assert_not_awaited()
        self.assertIsNone(result["titolo"])
        self.assertIsNone(result["asin"])

    async def test_budget_exhausted(self):
        with patch.object(parser, "GROQ_API_KEY", "test"), patch.object(parser, "_calls", parser.MAX_CALLS_PER_SCAN):
            self.assertIsNone(await parser._select_with_groq(["Cuffie X100", "Custodia rigida"]))

    async def test_circuit_open(self):
        with patch.object(parser, "GROQ_API_KEY", "test"), patch.object(parser, "_circuit_open", True):
            self.assertIsNone(await parser._select_with_groq(["Cuffie X100", "Custodia rigida"]))
