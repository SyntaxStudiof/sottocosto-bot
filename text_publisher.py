"""Hourly affiliate publisher for the queued discounted offers.

One post per hour, 08:00-22:00 Europe/Rome, only offers discounted by at
least 20% with previous and current price. Photo when a clean Amazon product
image was queued, otherwise a compact text post with Telegram's native link
preview. Prices are those reported by the source channels until the Amazon
Creators API is available (owner decision, 2026-12-16); the post states when
they were detected and that Amazon's page prevails at purchase time.
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from admin_rules import PAUSE_KEY, paused
from channel_discovery import authorized_context, discovery_paused, load_inbox
from config import AFFILIATE_TAG
from dedup_rules import identity, date_utc
from editorial_drafts import drafts, DISCLOSURE, editorial_text
from open_catalog import facts as exact_facts
from candidate_review import available_facts
from security import is_asin
from editorial_digest import api
from post_layout import commercial_data, format_post, send_payload
from price_rules import discount_percent
from publication_rules import in_window, ITALY
from sheet_client import get_settings, get_all_rows, set_states

DESTINATION = "text_publication_destination_v1"
SENT_PREFIX = "text_publication_asin_"
LAST = "text_publication_last_attempt"
MIN_INTERVAL = timedelta(minutes=60)
MIN_DISCOUNT_PERCENT = 20
NEUTRAL_PAUSE = "text_neutral_paused"
AFFILIATE_PAUSE = "text_affiliate_paused"
RELEASE_CHECK = "text_recovery_20261212_attempt"
RELEASE_VALUE = "recovery-20261212"
DECLARED_SITE = "https://t.me/SottoCosto_Club"
DECLARED_USERNAME = "sottocosto_club"
DECLARED_TAG = "sottocostoclu-21"
CATEGORY_GUIDANCE = {
    "Smartphone e tablet": "Confronta memoria, compatibilità, garanzia e aggiornamenti.",
    "Informatica": "Controlla compatibilità, porte e dotazione in base al tuo utilizzo.",
    "Gaming": "Verifica piattaforma, edizione e compatibilità prima di scegliere.",
    "Audio e TV": "Valuta connessioni, dimensioni e compatibilità con i tuoi dispositivi.",
    "Casa ed elettrodomestici": "Controlla misure, consumi e accessori inclusi.",
    "Moda": "Confronta taglie, materiali e condizioni di reso.",
    "Bellezza e cura": "Controlla ingredienti, formato e istruzioni del produttore.",
    "Sport e tempo libero": "Valuta misure, materiali e caratteristiche adatte al tuo utilizzo.",
    "Giochi e infanzia": "Controlla età consigliata, dotazione e indicazioni di sicurezza.",
    "Altro": "Controlla formato, caratteristiche e variante prima di scegliere.",
}


def destination(settings, now):
    try:
        data = json.loads(settings.get(DESTINATION) or "{}")
        if not isinstance(data, dict) or data.get("approved") is not True:
            return None
        channel = data.get("channel_id")
        username = data.get("username")
        reference = data.get("approval_ref")
        if not isinstance(channel, str) or not re.fullmatch(r"-100[0-9]{5,17}", channel):
            return None
        if not isinstance(username, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", username):
            return None
        if not isinstance(reference, str) or not 8 <= len(reference.strip()) <= 300 or any(ord(c)<32 for c in reference):
            return None
        checked = datetime.fromisoformat(data["checked_at"])
        if checked.tzinfo is None or not checked <= now:
            return None
        if data.get("site") != "https://t.me/" + username:
            return None
        return data
    except (TypeError, ValueError, KeyError, OverflowError):
        return None


def declared_destination(env, settings):
    """User's screenshot records declaration, not Amazon approval."""
    # Do not ignore a documented decision, malformed record, or revocation.
    return (env.get("SOTTOCOSTO_DECLARED_SITE") == DECLARED_SITE
            and not settings.get(DESTINATION)
            and not paused(settings.get(AFFILIATE_PAUSE)))


def historical_asins(rows):
    result = set()
    for row in rows:
        state = str(row.get("stato") or "").strip().upper()
        if state in {"PUBBLICATO", "IN_PUBBLICAZIONE"} or row.get("pubblicato_il"):
            # Include both valid identifiers in case a historical row disagrees.
            for asin in (identity(row.get("ASIN")), identity(None,row.get("link_affiliato"))):
                if asin:
                    result.add(asin)
    return result


def eligible(settings, rows, now, tag):
    if paused(settings.get(PAUSE_KEY)) or discovery_paused(settings) or paused(settings.get(AFFILIATE_PAUSE)):
        return []
    inbox = load_inbox(settings, now)
    prior = historical_asins(rows)
    result = []
    for record in drafts(settings, tag):
        asin = record["asin"]
        if asin not in inbox or asin in prior or settings.get(SENT_PREFIX + asin):
            continue
        created = date_utc(record["created_at"])
        planned = date_utc(record["planned_at"])
        stamp = date_utc(inbox[asin]["published_at"])
        if created is None or planned is None or stamp is None or not stamp <= created <= now or planned > now:
            continue
        result.append(record)
    existing = {r["asin"] for r in result}
    # Amazon permits properly formatted self-created Special Links. Do not
    # claim these are SiteStripe links. Only exact, independently sourced facts.
    if isinstance(tag, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", tag):
        for asin, item in exact_facts(settings, now).items():
            if asin not in inbox or asin in existing or asin in prior or settings.get(SENT_PREFIX+asin):
                continue
            if not editorial_text(item.get("title"),6,120):
                continue
            result.append({"asin":asin,"title":item["title"],
                           "description":"Controlla modello e variante nella scheda prima di scegliere.",
                           "link":"https://www.amazon.it/dp/"+asin+"?tag="+tag})
    existing = {r["asin"] for r in result}
    if isinstance(tag, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", tag):
        for asin, item in inbox.items():
            if asin in existing or asin in prior or settings.get(SENT_PREFIX+asin):
                continue
            category = item.get("category")
            label = item.get("label")
            if category not in CATEGORY_GUIDANCE or not editorial_text(label, 6, 80):
                continue
            result.append({"asin":asin,"title":"Nome segnalato: "+label,
                           "description":CATEGORY_GUIDANCE[category]+" Verifica il modello nella scheda Amazon.",
                           "link":"https://www.amazon.it/dp/"+asin+"?tag="+tag})
    for record in result:
        item = inbox[record["asin"]]
        if item.get("price") and item.get("reference"):
            record.update(price=item["price"], reference=item["reference"],
                          checked_at=item["published_at"])
            if item.get("image_url"):
                record["image_url"] = item["image_url"]
        # Documented Amazon-origin data, when present, wins over reported prices.
        record.update(commercial_data(settings,record["asin"],now))
    # Only real discounted offers go out: previous + current price, >=20% off.
    result = [r for r in result
              if (discount_percent(r.get("price"), r.get("reference")) or 0) >= MIN_DISCOUNT_PERCENT]
    # Biggest discount first, then photo, then freshest.
    return sorted(result,key=lambda r:(discount_percent(r.get("price"),r.get("reference")) or 0,
                  bool(r.get("image_url")),
                  inbox[r["asin"]]["published_at"],r["asin"]),reverse=True)


def neutral_eligible(settings, rows, now):
    if paused(settings.get(PAUSE_KEY)) or discovery_paused(settings) or paused(settings.get(NEUTRAL_PAUSE)):
        return []
    inbox = load_inbox(settings, now)
    prior = historical_asins(rows)
    facts = available_facts(settings, now)
    records = []
    for asin, item in inbox.items():
        fact = facts.get(asin)
        if asin in prior or settings.get(SENT_PREFIX+asin) or not fact or not is_asin(asin):
            continue
        if not editorial_text(fact.get("title"), 6, 120):
            continue
        # The static catalog is a preliminary identification, not an offer.
        records.append({"asin":asin,"title":fact["title"],
                        "link":"https://www.amazon.it/dp/"+asin,
                        "published_at":item["published_at"]})
    return sorted(records,key=lambda r:(r["published_at"],r["asin"]),reverse=True)


def neutral_post(record):
    return ("SOTTOCOSTO | Segnalazione da verificare\n\n" + record["title"]
            + "\n\nControlla il modello, il prezzo e la disponibilità sulla scheda. "
            "La convenienza non è stata verificata.\n\nLink diretto non affiliato.")


def neutral_run(env, now_fn):
    now = now_fn()
    settings = get_settings(fresh=True)
    if destination(settings, now) is not None:
        return "affiliate_destination_configured"
    if paused(settings.get(PAUSE_KEY)) or discovery_paused(settings) or paused(settings.get(NEUTRAL_PAUSE)):
        return "neutral_paused"
    if not in_window(now):
        return "outside_window"
    token, channel = env.get("TELEGRAM_BOT_TOKEN",""),env.get("TELEGRAM_CHANNEL_ID","").strip()
    if not token or not re.fullmatch(r"(?:-100[0-9]{5,17}|@[A-Za-z][A-Za-z0-9_]{4,31})",channel):
        return "destination_mismatch"
    chat = api(token,"getChat",{"chat_id":channel})
    if not isinstance(chat,dict) or chat.get("type")!="channel" or type(chat.get("id")) is not int:
        return "destination_mismatch"
    chat_id = str(chat["id"])
    if channel.startswith("@"):
        if "@"+str(chat.get("username","")).lower()!=channel.lower():
            return "destination_mismatch"
    elif chat_id!=channel:
        return "destination_mismatch"
    if env.get("GITHUB_EVENT_NAME")=="push":
        return "neutral_destination_verified_no_send"
    for value in (settings.get(LAST),settings.get("ultima_pubblicazione")):
        if value:
            stamp=date_utc(value)
            if stamp is None or now-stamp<MIN_INTERVAL:
                return "cooldown"
    rows,_=get_all_rows(fresh=True)
    records=neutral_eligible(settings,rows,now)
    if not records:
        return "no_fresh_identified_neutral_candidates"
    record=records[0]
    settings=get_settings(fresh=True)
    rows,_=get_all_rows(fresh=True)
    now=now_fn()
    if not in_window(now) or destination(settings,now) is not None or record not in neutral_eligible(settings,rows,now):
        return "changed_before_send"
    for value in (settings.get(LAST),settings.get("ultima_pubblicazione")):
        if value:
            stamp=date_utc(value)
            if stamp is None or now-stamp<MIN_INTERVAL:
                return "cooldown"
    key=SENT_PREFIX+record["asin"]
    marker={"state":"reserved","at":now.isoformat(),"channel_id":chat_id,"mode":"neutral"}
    set_states({key:json.dumps(marker),LAST:now.isoformat()},fresh=True)
    sent=api(token,"sendMessage",{"chat_id":chat_id,"text":neutral_post(record),
        "link_preview_options":{"is_disabled":True},
        "reply_markup":{"inline_keyboard":[[{"text":"Verifica su Amazon","url":record["link"]}]]}})
    if not isinstance(sent,dict) or type(sent.get("message_id")) is not int or str((sent.get("chat") or {}).get("id"))!=chat_id:
        raise RuntimeError("Invio non confermato")
    marker.update(state="sent",message_id=sent["message_id"])
    set_states({key:json.dumps(marker)},fresh=True)
    return "neutral_sent"


def run(env, clock=None):
    if not authorized_context(env):
        return "disabled"
    now_fn = clock or (lambda: datetime.now(timezone.utc))
    now = now_fn()
    settings = get_settings(fresh=True)
    approval = destination(settings, now)
    declared = approval is None and declared_destination(env, settings)
    if approval is None and not declared:
        if env.get("SOTTOCOSTO_NEUTRAL_FALLBACK") == "1" and not env.get("SOTTOCOSTO_DECLARED_SITE"):
            return neutral_run(env, now_fn)
        return "destination_not_documented"
    if paused(settings.get(PAUSE_KEY)) or discovery_paused(settings) or paused(settings.get(AFFILIATE_PAUSE)):
        return "paused"
    # Verify destination even outside publication hours on a deployment.
    token = env.get("TELEGRAM_BOT_TOKEN", "")
    channel = env.get("TELEGRAM_CHANNEL_ID", "").strip()
    tag = env.get("AFFILIATE_TAG", AFFILIATE_TAG)
    if not token or not re.fullmatch(r"(?:-100[0-9]{5,17}|@[A-Za-z][A-Za-z0-9_]{4,31})",channel):
        return "destination_mismatch"
    if declared:
        if tag != DECLARED_TAG or (channel.startswith("@") and channel.lower() != "@"+DECLARED_USERNAME):
            return "destination_mismatch"
    elif channel.lower() not in {approval["channel_id"], "@" + approval["username"].lower()}:
        return "destination_mismatch"
    chat = api(token, "getChat", {"chat_id": channel})
    if not isinstance(chat, dict) or chat.get("type") != "channel" or type(chat.get("id")) is not int:
        return "destination_mismatch"
    chat_id = str(chat["id"])
    username = str(chat.get("username", "")).lower()
    if declared:
        if username != DECLARED_USERNAME or (not channel.startswith("@") and chat_id != channel):
            return "destination_mismatch"
    elif chat_id != approval["channel_id"] or username != approval["username"].lower():
        return "destination_mismatch"
    # Explicit, one-off recovery check requested by the owner. Regular pushes
    # never publish; the normal schedule still follows 08:00–22:00.
    release_check = (declared and env.get("GITHUB_EVENT_NAME")=="push"
                     and env.get("SOTTOCOSTO_RELEASE_CHECK")==RELEASE_VALUE)
    if env.get("GITHUB_EVENT_NAME") == "push" and not release_check:
        return "declared_destination_verified_no_send" if declared else "destination_verified_no_send"
    if release_check and settings.get(RELEASE_CHECK):
        return "release_already_attempted"
    def allowed_time(stamp):
        local = stamp.astimezone(ITALY)
        return in_window(stamp) or (release_check and local.date().isoformat()=="2026-12-12"
                                   and local.hour==7 and local.minute>=45)
    if not allowed_time(now):
        return "outside_window"
    for value in (settings.get(LAST),settings.get("ultima_pubblicazione")):
        if value:
            stamp = date_utc(value)
            if stamp is None or now-stamp < MIN_INTERVAL:
                return "cooldown"
    rows, _ = get_all_rows(fresh=True)
    records = eligible(settings, rows, now, tag)
    if not records:
        return "no_eligible_reviewed_drafts"
    record = records[0]
    # Revalidate source freshness, draft, destination and history after network calls.
    settings = get_settings(fresh=True)
    rows, _ = get_all_rows(fresh=True)
    now = now_fn()
    if not allowed_time(now) or (release_check and settings.get(RELEASE_CHECK)) or destination(settings,now) != approval or (declared and not declared_destination(env,settings)) or record not in eligible(settings,rows,now,tag):
        return "changed_before_send"
    for value in (settings.get(LAST),settings.get("ultima_pubblicazione")):
        if value:
            stamp=date_utc(value)
            if stamp is None or now-stamp < MIN_INTERVAL:
                return "cooldown"
    key = SENT_PREFIX + record["asin"]
    marker = {"state":"reserved", "at":now.isoformat(), "channel_id":chat_id,
              "mode":"affiliate_declared" if declared else "affiliate_approved",
              "layout":"photo" if record.get("image_url") else "compact",
              "has_price":bool(record.get("price"))}
    # The discovery workflow serializes runs. Any ambiguous attempt is permanent
    # until reconciled by a human; do not retry blindly.
    states={key:json.dumps(marker),LAST:now.isoformat()}
    if release_check:
        states[RELEASE_CHECK]=now.isoformat()
    set_states(states,fresh=True)
    method, payload = send_payload(record,chat_id)
    sent = api(token,method,payload)
    if (not isinstance(sent,dict) or type(sent.get("message_id")) is not int
            or str((sent.get("chat") or {}).get("id")) != chat_id):
        raise RuntimeError("Invio non confermato")
    marker.update(state="sent",message_id=sent["message_id"])
    set_states({key:json.dumps(marker)},fresh=True)
    return "sent"


if __name__ == "__main__":
    try:
        print("Text publisher: " + run(os.environ))
    except Exception as exc:
        print("Text publisher not confirmed: " + type(exc).__name__)
        raise SystemExit(1) from None
