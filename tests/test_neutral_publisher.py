import json
import unittest
from unittest.mock import patch
from datetime import datetime,timedelta,timezone
import text_publisher as p
from channel_discovery import INBOX, PIN_PREFIX, CHANNELS

NOW=datetime(2026,12,11,11,tzinfo=timezone.utc)
ASIN="B012345678"
CHANNEL="-100123456789"
ENV={"GITHUB_ACTIONS":"true","GITHUB_REF":"refs/heads/main",
     "GITHUB_WORKFLOW":"Ricerca prodotti da fonti autorizzate","GITHUB_EVENT_NAME":"schedule",
     "TELEGRAM_BOT_TOKEN":"dummy","TELEGRAM_CHANNEL_ID":CHANNEL,
     "SOTTOCOSTO_NEUTRAL_FALLBACK":"1"}
FACT={ASIN:{"title":"Notebook da studio","description":"Controlla le caratteristiche."}}

class NeutralPublisherTests(unittest.TestCase):
    def setUp(self):
        source=CHANNELS[0]
        self.settings={INBOX:json.dumps({ASIN:{"source":source,"published_at":(NOW-timedelta(minutes=5)).isoformat(),"observed_at":(NOW-timedelta(minutes=4)).isoformat()}}),
                       PIN_PREFIX+source.lower():"123"}
        self.calls=[]
    def api(self,token,method,payload):
        self.calls.append((method,payload))
        if method=="getChat":
            return {"id":int(CHANNEL),"type":"channel","username":"fixture_channel"}
        return {"message_id":42,"chat":{"id":int(CHANNEL)}}
    def execute(self,env=ENV,rows=None,facts=FACT,now=NOW):
        with patch.object(p,"get_settings",side_effect=lambda **kw:dict(self.settings)),patch.object(p,"get_all_rows",return_value=(rows or [],None)),patch.object(p,"set_states",side_effect=lambda values,**kw:self.settings.update(values)),patch.object(p,"api",side_effect=self.api),patch.object(p,"available_facts",return_value=facts):
            return p.run(env,lambda:now)
    def test_neutral_no_tag_and_once(self):
        self.assertEqual(self.execute(),"neutral_sent")
        sent=[x[1] for x in self.calls if x[0]=="sendMessage"]
        self.assertEqual(len(sent),1)
        self.assertEqual(sent[0]["reply_markup"]["inline_keyboard"][0][0]["url"],"https://www.amazon.it/dp/"+ASIN)
        self.assertIn("non affiliato",sent[0]["text"])
        self.assertNotIn("€",sent[0]["text"])
        self.settings.pop(p.LAST)
        self.assertEqual(self.execute(),"no_fresh_identified_neutral_candidates")
    def test_no_unknown_stale_or_history(self):
        self.assertEqual(self.execute(facts={}),"no_fresh_identified_neutral_candidates")
        inbox=json.loads(self.settings[INBOX]); inbox[ASIN]["published_at"]=(NOW-timedelta(hours=13)).isoformat(); self.settings[INBOX]=json.dumps(inbox)
        self.assertEqual(self.execute(),"no_fresh_identified_neutral_candidates")
        self.assertEqual(self.execute(rows=[{"ASIN":ASIN,"stato":"PUBBLICATO"}]),"no_fresh_identified_neutral_candidates")
        self.assertFalse(any(x[0]=="sendMessage" for x in self.calls))
    def test_pause_and_push(self):
        self.settings[p.NEUTRAL_PAUSE]="1"
        self.assertEqual(self.execute(),"neutral_paused")
        self.assertEqual(self.calls,[])
        self.settings.pop(p.NEUTRAL_PAUSE)
        self.assertEqual(self.execute({**ENV,"GITHUB_EVENT_NAME":"push"}),"neutral_destination_verified_no_send")
        self.assertFalse(any(x[0]=="sendMessage" for x in self.calls))
