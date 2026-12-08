"""Private editorial planning without API, images, prices or public sends."""
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, parse_qs
from publication_rules import ITALY
from security import is_product_url, is_asin
from dedup_rules import identity

PREFIX = "editorial_draft_"
MAX_DRAFTS = 100
PAGE_SIZE = 5
DISCLOSURE = "In qualità di Affiliato Amazon io ricevo un guadagno dagli acquisti idonei."
# Conservative guard against obvious price, availability and promo claims.
# Human editorial and destination review is still mandatory.
CLAIMS = re.compile(r"€|%|\b(?:eur|euro|prezzo|prezzi|scont[oi]|offert[ae]|promozion[ei]|coupon|voucher|disponibil[ei]|scorte|gratis|gratuit[oa]|ribasso)\b|https?://|www\.", re.I)


def editorial_text(value, minimum, maximum):
    return (isinstance(value, str) and minimum <= len(value.strip()) <= maximum
            and not any(ord(c) < 32 or ord(c) == 127 for c in value)
            and not CLAIMS.search(value))


def sitestripe_asin(link, tag):
    if not is_product_url(link) or not isinstance(tag, str) or not tag:
        return None
    try:
        parsed = urlsplit(link)
        if parsed.hostname not in ("amazon.it", "www.amazon.it") or parsed.fragment:
            return None
        if parse_qs(parsed.query, keep_blank_values=True).get("tag") != [tag]:
            return None
        return identity(None, link)
    except ValueError:
        return None


def planned_time(value, now):
    if not value or value.lower() == "ora":
        return now
    if not re.fullmatch(r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}", value):
        raise ValueError("Data: usa GG/MM/AAAA HH:MM (ora italiana), oppure ora.")
    naive = datetime.strptime(value, "%d/%m/%Y %H:%M")
    first = naive.replace(tzinfo=ITALY, fold=0)
    second = naive.replace(tzinfo=ITALY, fold=1)
    if first.utcoffset() != second.utcoffset():
        raise ValueError("Orario ambiguo o inesistente per il cambio dell'ora.")
    stamp = first.astimezone(timezone.utc)
    if stamp < now or stamp > now + timedelta(days=30):
        raise ValueError("Scegli una data futura entro 30 giorni.")
    return stamp


def make_draft(raw, tag, now=None):
    now = now or datetime.now(timezone.utc)
    lines = raw.strip().splitlines()
    if len(lines) not in (3, 4):
        raise ValueError("Inserisci link, titolo, testo originale e (facoltativa) data su righe separate.")
    link, title, description = (s.strip() for s in lines[:3])
    asin = sitestripe_asin(link, tag)
    if not asin:
        raise ValueError("Usa il link completo SiteStripe Amazon.it del tuo account; non un link breve.")
    if not editorial_text(title, 6, 120) or not editorial_text(description, 15, 500):
        raise ValueError("Titolo 6-120 caratteri e testo originale 15-500: niente prezzi, sconti, disponibilità o altri link.")
    stamp = planned_time(lines[3].strip() if len(lines) == 4 else "", now)
    return {"asin": asin, "link": link, "title": title, "description": description,
            "created_at": now.isoformat(), "planned_at": stamp.isoformat()}


def read_draft(key, raw, tag):
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or set(data) != {"asin", "link", "title", "description", "created_at", "planned_at"}:
            return None
        asin = data["asin"]
        if not is_asin(asin) or key != PREFIX + asin or sitestripe_asin(data["link"], tag) != asin:
            return None
        if not editorial_text(data["title"], 6, 120) or not editorial_text(data["description"], 15, 500):
            return None
        for field in ("created_at", "planned_at"):
            if datetime.fromisoformat(data[field]).tzinfo is None:
                return None
        return data
    except (TypeError, ValueError, KeyError, OverflowError):
        return None


def drafts(settings, tag):
    records = [r for key, raw in settings.items() if key.startswith(PREFIX) and raw
               for r in [read_draft(key, raw, tag)] if r is not None]
    return sorted(records, key=lambda r: (datetime.fromisoformat(r["planned_at"]), r["asin"]))


def local_label(record):
    return datetime.fromisoformat(record["planned_at"]).astimezone(ITALY).strftime("%d/%m/%Y %H:%M")


def preview(record):
    return (f'{record["title"]}\n\n{record["description"]}\n\n'
            f'Consulta i dettagli su Amazon:\n{record["link"]}\n\n'
            f'Link affiliato. {DISCLOSURE}')
