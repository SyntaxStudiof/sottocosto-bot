import json
import unittest
from datetime import datetime,timedelta,timezone
from post_layout import compact_title, commercial_data, format_post, send_payload

NOW=datetime(2026,12,12,10,tzinfo=timezone.utc)
ASIN="B012345678"
ROW={"asin":ASIN,"title":"Nome segnalato: Notebook Pro 16 & accessori","link":"https://www.amazon.it/dp/"+ASIN+"?tag=fixture-21"}
class LayoutTests(unittest.TestCase):
    def test_compact_escaped(self):
        text=format_post(ROW)
        self.assertIn("<b>Notebook Pro 16 &amp; accessori</b>",text)
        self.assertNotIn("Nome segnalato:",text)
        self.assertNotIn("€",text)
        self.assertIn("Link affiliato",text)
        self.assertLess(len(text),250)
        self.assertLessEqual(len(compact_title("Nome segnalato: "+("Nome lunghissimo "*10))),65)
    def test_price_provenance_and_photo(self):
        offer={"authorized":True,"marketplace":"IT","asin":ASIN,"title":"Notebook Pro 16",
               "source":"fixture API","permission_ref":"fixture permission","price":"75","reference":"100",
               "checked_at":NOW.isoformat(),"expires_at":(NOW+timedelta(minutes=30)).isoformat()}
        image={"authorized":True,"asin":ASIN,"source":"fixture","url":"https://m.media-amazon.com/images/fixture.jpg",
               "checked_at":NOW.isoformat(),"expires_at":(NOW+timedelta(minutes=30)).isoformat()}
        settings={"source_offer_fixture":json.dumps(offer),"authorized_image_"+ASIN:json.dumps(image)}
        self.assertNotIn("price",commercial_data(settings,ASIN,NOW))
        offer["price_basis"]="creators_api"
        settings["source_offer_fixture"]=json.dumps(offer)
        data=commercial_data(settings,ASIN,NOW)
        method,payload=send_payload({**ROW,**data},"-100123456789")
        self.assertEqual(method,"sendPhoto")
        self.assertEqual(payload["photo"],image["url"])
        self.assertIn("<b>75,00 €</b>",payload["caption"])
        self.assertIn("<s>100,00 €</s>",payload["caption"])
        self.assertIn("-25%",payload["caption"])
        self.assertIn("Rilevato",payload["caption"])
        self.assertEqual(commercial_data(settings,ASIN,NOW+timedelta(minutes=46)),{})
    def test_no_fake_discount(self):
        self.assertNotIn("-25%",format_post({**ROW,"price":"75","reference":"100"}))
        self.assertEqual(send_payload(ROW,"-100123456789")[0],"sendMessage")

    def test_native_preview_is_untagged_and_cta_affiliate(self):
        method,payload=send_payload(ROW,"-100123456789")
        self.assertEqual(method,"sendMessage")
        self.assertEqual(payload["link_preview_options"]["url"],"https://www.amazon.it/dp/"+ASIN)
        self.assertTrue(payload["link_preview_options"]["show_above_text"])
        self.assertEqual(payload["reply_markup"]["inline_keyboard"][0][0]["url"],ROW["link"])
