"""Validate operator-provided, licensed source records; never fetch web pages."""
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

from price_rules import parse_eur, discount_percent, format_eur
from admin_rules import paused
from dedup_rules import identity

SOURCE_PREFIX = "source_offer_"
SEEN_PREFIX = "source_seen_"
SOURCE_ENABLED = "admin_source_enabled"
CHANNELS_PAUSED = "admin_channels_paused"
MAX_PER_SCAN = 10


def source_enabled(settings):
    return settings.get(SOURCE_ENABLED) == "1"


def channels_enabled(settings):
    return not paused(settings.get(CHANNELS_PAUSED))


def parse_record(key, raw, now=None, min_discount=20):
    now = now or datetime.now(timezone.utc)
    if not re.fullmatch(r"source_offer_[A-Za-z0-9_-]{1,64}", key):
        return None
    if not isinstance(raw, str) or len(raw) > 10000:
        return None
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("authorized") is not True or data.get("marketplace") != "IT":
            return None
        source = data.get("source")
        permission = data.get("permission_ref")
        title = data.get("title")
        asin = data.get("asin")
        if not isinstance(asin, str) or identity(asin) != asin:
            return None
        if not all(isinstance(v, str) and v.strip() for v in (source, permission, title)):
            return None
        if len(source) > 120 or len(permission) > 200 or not 6 <= len(title.strip()) <= 200:
            return None
        if any(ord(c) < 32 for c in source + permission + title):
            return None
        checked = datetime.fromisoformat(data["checked_at"].replace("Z", "+00:00"))
        expires = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00"))
        if checked.tzinfo is None or expires.tzinfo is None or not checked <= now < expires <= checked + timedelta(hours=6):
            return None
        price = parse_eur(data.get("price"))
        reference = parse_eur(data.get("reference"))
        discount = discount_percent(price, reference)
        if discount is None or discount < min_discount:
            return None
        # One identity per ASIN, price and observation, independent of feed key.
        token = hashlib.sha256(json.dumps([asin, format_eur(price), format_eur(reference),
                                          checked.astimezone(timezone.utc).isoformat()]).encode()).hexdigest()[:24]
        return {"id": "src_" + token, "asin": asin, "title": title.strip(),
                "price": format_eur(price), "reference": format_eur(reference),
                "discount": discount, "source": source.strip(), "expires_at": expires.isoformat()}
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return None


def source_candidates(settings, now=None, min_discount=20):
    records = []
    seen_ids = set()
    for key, raw in settings.items():
        if not key.startswith(SOURCE_PREFIX):
            continue
        record = parse_record(key, raw, now=now, min_discount=min_discount)
        if record and record["id"] not in seen_ids:
            seen_ids.add(record["id"])
            records.append(record)
    return sorted(records, key=lambda r: (-r["discount"], r["expires_at"], r["id"]))
