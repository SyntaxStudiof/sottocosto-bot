"""Compact Telegram layouts; no fabricated prices, photos or product claims."""
import json
import re
from html import escape
from datetime import timedelta
from editorial_drafts import DISCLOSURE
from dedup_rules import date_utc
from price_rules import parse_eur, format_eur, discount_percent
from offer_images import authorized_image
from source_rules import SOURCE_PREFIX, parse_record
from publication_rules import ITALY

MAX_TITLE = 65
PRICE_BASES = {"creators_api", "pa_api", "amazon_price_display_link"}


def compact_title(value):
    title = re.sub(r"^Nome segnalato:\s*", "", str(value), flags=re.I)
    title = " ".join(title.split())
    title = re.split(r"\s+(?:[-–—]\s+)?(?:senza calorie|senza zucchero|perfett[oa] per|ideale per)\b", title, maxsplit=1, flags=re.I)[0].rstrip(" -–—,;")
    if len(title) > MAX_TITLE:
        head = title[:MAX_TITLE-1]
        cut = head.rsplit(" ",1)[0] if " " in head else head
        title = cut.rstrip(" -–—,;") + "…"
    return title


def commercial_data(settings, asin, now):
    """Use only current documented Amazon-origin prices and authorized images.
    An operator flag does not itself establish actual rights or API access.
    """
    candidates = []
    for key, raw in settings.items():
        if not key.startswith(SOURCE_PREFIX) or not raw:
            continue
        try:
            item = json.loads(raw)
            if not isinstance(item,dict) or item.get("asin") != asin or item.get("price_basis") not in PRICE_BASES:
                continue
            if item.get("price_basis")=="amazon_price_display_link" and not item.get("amazon_price_display_ref"):
                continue
            checked = date_utc(item.get("checked_at"))
            if checked is None or not now-timedelta(minutes=45)<=checked<=now:
                continue
            record = parse_record(key,raw,now=now,min_discount=20)
            if record:
                candidates.append((checked,record))
        except (ValueError,TypeError,AttributeError):
            continue
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    data = {}
    if candidates:
        checked,record = candidates[0]
        data.update(price=record["price"],reference=record["reference"],
                    checked_at=checked.isoformat(), price_title=record["title"])
    try:
        photo = authorized_image(json.loads(settings.get("authorized_image_"+asin) or "{}"),asin,now)
    except (ValueError,TypeError):
        photo = None
    if photo:
        data["image_url"]=photo
    return data


def format_post(record):
    title = escape(compact_title(record.get("price_title") or record["title"]))
    current, reference = parse_eur(record.get("price")), parse_eur(record.get("reference"))
    discount = discount_percent(current,reference)
    stamp = date_utc(record.get("checked_at"))
    if current is not None and discount is not None and stamp is not None:
        text = (f"🔥 <b>{title}</b>\n\n"
                f"💰 <b>{format_eur(current)} €</b>  <s>{format_eur(reference)} €</s> · <b>-{discount}%</b>\n"
                f"<i>Rilevato {stamp.astimezone(ITALY):%d/%m %H:%M} (Italia). "
                "Prezzo e disponibilità possono cambiare; vale quanto indicato su Amazon all’acquisto.</i>")
    else:
        text = f"🛍 <b>{title}</b>\n\n💰 Prezzo da verificare su Amazon"
    return text + "\n\n<i>Pubblicità · Link affiliato.\n" + escape(DISCLOSURE) + "</i>"


def send_payload(record, chat_id):
    common = {"chat_id":chat_id,"parse_mode":"HTML",
              "reply_markup":{"inline_keyboard":[[{"text":"🛒 Vedi su Amazon","url":record["link"]}]]}}
    text = format_post(record)
    if record.get("image_url"):
        return "sendPhoto",{**common,"photo":record["image_url"],"caption":text}
    # Telegram may generate a native preview from the retailer's own public
    # page. Use a neutral URL for the preview; only the CTA carries our tag.
    # No scraping or uploading a third party's photo, and no guarantee of media.
    if not record.get("price"):
        return "sendMessage",{**common,"text":text,"link_preview_options":{
            "is_disabled":False,"url":"https://www.amazon.it/dp/"+record["asin"],
            "prefer_large_media":True,"show_above_text":True}}
    return "sendMessage",{**common,"text":text,"link_preview_options":{"is_disabled":True}}
