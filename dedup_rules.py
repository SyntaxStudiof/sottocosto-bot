"""ASIN-based duplicate decisions; no network or external service calls."""
import hashlib
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from price_rules import parse_eur

_ASIN = re.compile(r"[A-Z0-9]{10}", re.ASCII)
_PATH = re.compile(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})(?:/|$)", re.I | re.ASCII)
_ACTIVE = {"NUOVO", "APPROVATO"}
_UNCERTAIN = {"IN_PUBBLICAZIONE"}


def identity(asin=None, link=None):
    raw = str(asin or "").strip().upper()
    if raw and not _ASIN.fullmatch(raw):
        return None
    from_link = None
    if link:
        try:
            parts = urlsplit(str(link))
            if (parts.scheme == "https" and parts.hostname in {"amazon.it", "www.amazon.it"}
                    and parts.username is None and parts.password is None and parts.port in (None, 443)):
                match = _PATH.search(parts.path)
                if match:
                    from_link = match.group(1).upper()
        except ValueError:
            return None
    if raw and from_link and raw != from_link:
        return None
    return raw or from_link or None


def date_utc(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def meaningful_drop(new_price, old_price):
    """At least one euro AND five percent below the previous lowest price."""
    new, old = parse_eur(new_price), parse_eur(old_price)
    if new is None or old is None:
        return False
    new_cents, old_cents = int(new * 100), int(old * 100)
    return old_cents - new_cents >= 100 and new_cents * 100 <= old_cents * 95


def duplicate_reason(asin, price, rows, hours=48, now=None, include_queue=True):
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=max(1, hours))
    if not identity(asin):
        return "ASIN non valido"
    prior = []
    for row in rows:
        if identity(row.get("ASIN"), row.get("link_affiliato")) != asin:
            continue
        state = str(row.get("stato") or "").strip().upper()
        if state in _UNCERTAIN:
            return "pubblicazione precedente da verificare"
        if state == "PUBBLICATO":
            dt = date_utc(row.get("pubblicato_il")) or date_utc(row.get("aggiunto_il"))
            if dt is not None and dt < cutoff:
                continue
        elif state in _ACTIVE and include_queue:
            expires = date_utc(row.get("scade_il"))
            if expires is not None and expires <= now:
                continue
        else:
            continue
        amount = parse_eur(row.get("prezzo"))
        if amount is None:
            return "prezzo precedente non verificabile"
        prior.append(amount)
    if prior and not meaningful_drop(price, min(prior)):
        return "duplicato: prezzo non migliorato di almeno 5% e 1 euro"
    return None


def proposal_id(channel, message_id, part_index):
    raw = f"{channel}:{message_id}:{part_index}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def proposal_key(asin):
    return "recent_proposal_" + asin if identity(asin) else None


def repeated_proposal(record, price, hours=48, now=None):
    if not isinstance(record, dict):
        return False
    now = now or datetime.now(timezone.utc)
    dt = date_utc(record.get("at"))
    if dt is None or not (now - timedelta(hours=max(1, hours)) <= dt <= now):
        return False
    old = parse_eur(record.get("price"))
    if old is None:
        return parse_eur(price) is None
    return not meaningful_drop(price, old)


def publication_duplicate_reason(asin, price, rows, hours=48, now=None):
    """Global publication guard, including expired rows with a sent timestamp.

    A previously published exact ASIN/price is never repeated, even after the
    normal cooldown. A different offer needs at least EUR 1 AND 5% improvement
    over the lowest relevant recent price; a prior uncertain send always blocks.
    """
    now = now or datetime.now(timezone.utc)
    asin = identity(asin)
    amount = parse_eur(price)
    if not asin or amount is None:
        return "identificativo o prezzo non valido"
    cutoff = now - timedelta(hours=max(1, hours))
    recent = []
    for row in rows:
        if identity(row.get("ASIN"), row.get("link_affiliato")) != asin:
            continue
        state = str(row.get("stato") or "").strip().upper()
        if state == "IN_PUBBLICAZIONE":
            return "invio precedente da verificare"
        sent_raw = str(row.get("pubblicato_il") or "").strip()
        if state != "PUBBLICATO" and not sent_raw:
            continue
        previous = parse_eur(row.get("prezzo"))
        if previous is None:
            return "prezzo storico non verificabile"
        if amount == previous:
            return "ASIN e prezzo già pubblicati"
        stamp = date_utc(sent_raw) or date_utc(row.get("aggiunto_il"))
        if stamp is None or stamp >= cutoff:
            recent.append(previous)
    if recent and not meaningful_drop(amount, min(recent)):
        return "duplicato recente: prezzo non migliorato di almeno 5% e 1 euro"
    return None
