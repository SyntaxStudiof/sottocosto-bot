import json
import unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
import text_publisher as p
from channel_discovery import INBOX,PIN_PREFIX,CHANNELS
from editorial_drafts import PREFIX,make_draft

NOW=datetime(2026,12,9,12,tzinfo=timezone.utc)
ASIN="B012345678"
TAG="fixture-21"
CHANNEL="-100123456789"
USERNAME="fixture_channel"
ENV={"GITHUB_ACTIONS":"true","GITHUB_REF":"refs/heads/main",
     "GITHUB_WORKFLOW":"Ricerca prodotti da fonti autorizzate","GITHUB_EVENT_NAME":"schedule",
     "TELEGRAM_BOT_TOKEN":"dummy","TELEGRAM_CHANNEL_ID":CHANNEL,"AFFILIATE_TAG":TAG}
RAW="https://www.amazon.it/dp/"+ASIN+"?tag="+TAG+"\nNotebook da studio\nUtile per scrivere e navigare."
APPROVAL={"approved":True,"channel_id":CHANNEL,"username":USERNAME,"site":"https://t.me/"+USERNAME,
          "approval_ref":"synthetic fixture approval","checked_at":(NOW-timedelta(days=1)).isoformat()}

class TextPublisherTests(unittest.TestCase):
    def setUp(self):
        self.record=make_draft(RAW,TAG,NOW-timedelta(minutes=1))
        source=CHANNELS[0]
        self.settings={p.DESTINATION:json.dumps(APPROVAL),
                       PREFIX+ASIN:json.dumps(self.record),
                       INBOX:json.dumps({ASIN:{"source":source,"published_at":(NOW-timedelta(minutes=5)).isoformat(),"observed_at":(NOW-timedelta(minutes=4)).isoformat(),"price":"75,00","reference":"100,00","discount":25}}),
                       PIN_PREFIX+source.lower():"123"}
        self.calls=[]
    def api(self,token,method,payload):
        self.calls.append((method,payload))
        if method=="getChat":
            return {"id":int(CHANNEL),"type":"channel","username":USERNAME}
        return {"message_id":42,"chat":{"id":int(CHANNEL)}}
    def run_fixture(self,env=ENV,rows=None,side_effect=None,clock=lambda:NOW):
        with patch.object(p,"get_settings",side_effect=lambda **kw:dict(self.settings)), patch.object(p,"get_all_rows",return_value=(rows or [],None)), patch.object(p,"set_states",side_effect=lambda values,**kw:self.settings.update(values)), patch.object(p,"api",side_effect=side_effect or self.api):
            return p.run(env,clock)
    def test_missing_approval_never_contacts_telegram(self):
        self.settings.pop(p.DESTINATION)
        self.assertEqual(self.run_fixture(),"destination_not_documented")
        self.assertEqual(self.calls,[])
    def test_push_no_public_send(self):
        self.assertEqual(self.run_fixture({**ENV,"GITHUB_EVENT_NAME":"push"}),"destination_verified_no_send")
        self.assertEqual([c[0] for c in self.calls],["getChat"])
    def test_text_post_once_with_original_link_and_native_preview(self):
        self.assertEqual(self.run_fixture(),"sent")
        self.assertEqual(self.run_fixture(),"cooldown")
        sends=[data for method,data in self.calls if method=="sendMessage"]
        self.assertEqual(len(sends),1)
        self.assertEqual(sends[0]["chat_id"],CHANNEL)
        self.assertIn("<b>75,00 €</b>",sends[0]["text"])
        self.assertIn("<s>100,00 €</s>",sends[0]["text"])
        self.assertIn("-25%",sends[0]["text"])
        self.assertIn("Link affiliato",sends[0]["text"])
        self.assertFalse(sends[0]["link_preview_options"]["is_disabled"])
        self.assertEqual(sends[0]["link_preview_options"]["url"],"https://www.amazon.it/dp/"+ASIN)
        self.assertTrue(sends[0]["link_preview_options"]["prefer_large_media"])
        self.assertEqual(sends[0]["reply_markup"]["inline_keyboard"][0][0]["url"],self.record["link"])
        self.assertEqual(json.loads(self.settings[p.SENT_PREFIX+ASIN])["state"],"sent")
    def test_stale_or_historical_duplicate(self):
        self.assertEqual(self.run_fixture(rows=[{"ASIN":ASIN,"stato":"SCADUTO","pubblicato_il":"2025-01-01"}]),"no_eligible_reviewed_drafts")
        inbox=json.loads(self.settings[INBOX]); inbox[ASIN]["published_at"]=(NOW-timedelta(hours=13)).isoformat(); self.settings[INBOX]=json.dumps(inbox)
        self.assertEqual(self.run_fixture(),"no_eligible_reviewed_drafts")
        self.assertFalse(any(method=="sendMessage" for method,_ in self.calls))
    def test_wrong_destination(self):
        self.assertEqual(self.run_fixture({**ENV,"TELEGRAM_CHANNEL_ID":"-100999999999"}),"destination_mismatch")
        self.assertEqual(self.calls,[])
    def test_ambiguous_delivery_never_retried(self):
        def failing(token,method,payload):
            if method=="sendMessage":
                raise TimeoutError()
            return self.api(token,method,payload)
        with self.assertRaises(TimeoutError):
            self.run_fixture(side_effect=failing)
        self.assertEqual(json.loads(self.settings[p.SENT_PREFIX+ASIN])["state"],"reserved")
        self.settings.pop(p.LAST)
        self.assertEqual(self.run_fixture(),"no_eligible_reviewed_drafts")


    def test_declared_site_uses_tag_without_approval_or_draft(self):
        self.settings.pop(p.DESTINATION)
        self.settings.pop(PREFIX+ASIN)
        item=json.loads(self.settings[INBOX])
        item[ASIN].update(label="Notebook Pro 16",category="Informatica")
        self.settings[INBOX]=json.dumps(item)
        env={**ENV,"AFFILIATE_TAG":p.DECLARED_TAG,"SOTTOCOSTO_DECLARED_SITE":p.DECLARED_SITE}
        def real_channel(token,method,payload):
            result=self.api(token,method,payload)
            if method=="getChat":
                result["username"]="SottoCosto_Club"
            return result
        self.assertEqual(self.run_fixture(env,side_effect=real_channel),"sent")
        send=[x[1] for x in self.calls if x[0]=="sendMessage"][0]
        self.assertIn("<b>Notebook Pro 16</b>",send["text"])
        self.assertNotIn("Nome segnalato:",send["text"])
        self.assertNotIn("Controlla compatibilità",send["text"])
        self.assertIn("Link affiliato",send["text"])
        self.assertEqual(send["reply_markup"]["inline_keyboard"][0][0]["url"],"https://www.amazon.it/dp/"+ASIN+"?tag="+p.DECLARED_TAG)
        self.assertEqual(json.loads(self.settings[p.SENT_PREFIX+ASIN])["mode"],"affiliate_declared")
        self.assertNotIn(p.DESTINATION,self.settings)

    def test_declared_wrong_username_or_revocation(self):
        self.settings.pop(p.DESTINATION)
        env={**ENV,"AFFILIATE_TAG":p.DECLARED_TAG,"SOTTOCOSTO_DECLARED_SITE":p.DECLARED_SITE}
        self.assertEqual(self.run_fixture(env),"destination_mismatch")
        self.settings[p.DESTINATION]='{"approved":false}'
        self.assertEqual(self.run_fixture(env),"destination_not_documented")
        self.assertFalse(any(m=="sendMessage" for m,_ in self.calls))

    def test_declared_push_verifies_even_outside_hours(self):
        self.settings.pop(p.DESTINATION)
        env={**ENV,"AFFILIATE_TAG":p.DECLARED_TAG,"SOTTOCOSTO_DECLARED_SITE":p.DECLARED_SITE,"GITHUB_EVENT_NAME":"push"}
        def real_channel(token,method,payload):
            result=self.api(token,method,payload)
            result["username"]="SottoCosto_Club"
            return result
        self.assertEqual(self.run_fixture(env,side_effect=real_channel,clock=lambda:NOW.replace(hour=2)),"declared_destination_verified_no_send")
        self.assertEqual([m for m,_ in self.calls],["getChat"])


    def test_one_time_recovery_push_and_generic_category(self):
        self.settings.pop(p.DESTINATION)
        self.settings.pop(PREFIX+ASIN)
        item=json.loads(self.settings[INBOX])
        item[ASIN].update(label="Brand Y Batterie Alcaline",category="Altro")
        self.settings[INBOX]=json.dumps(item)
        env={**ENV,"AFFILIATE_TAG":p.DECLARED_TAG,"SOTTOCOSTO_DECLARED_SITE":p.DECLARED_SITE,"GITHUB_EVENT_NAME":"push","SOTTOCOSTO_RELEASE_CHECK":p.RELEASE_VALUE}
        def real_channel(token,method,payload):
            result=self.api(token,method,payload)
            if method=="getChat":
                result["username"]="SottoCosto_Club"
            return result
        self.assertEqual(self.run_fixture(env,side_effect=real_channel),"sent")
        self.assertEqual(self.run_fixture(env,side_effect=real_channel),"release_already_attempted")
        self.assertEqual(len([m for m,_ in self.calls if m=="sendMessage"]),1)
