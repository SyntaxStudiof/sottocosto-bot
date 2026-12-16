"""Offer discovery from the selected public channels already configured here.

Fresh messages are reduced to ASIN, a short factual label and the explicitly
reported price pair. Only offers discounted by at least MIN_DISCOUNT_PERCENT
enter the persistent queue (Google Sheet Config state). The product photo is
taken from the Amazon product page itself, never from a source channel post
(which may carry another channel's logo); when it cannot be verified the
publisher falls back to a text post with Telegram's native link preview.
No Creators API yet: reported prices come from the source messages, as the
owner accepted on 2026-12-16, and are rechecked by the reader on Amazon.
"""
import html
import json
import os
import re
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from urllib.parse import urlsplit

from dedup_rules import identity, date_utc
from offer_metadata import title_candidates, classify
from editorial_drafts import editorial_text
from price_rules import explicit_offer_prices, discount_percent, format_eur, parse_eur
from security import is_product_url, resolve_product_link, fetch_product_page, is_amazon_image
from sheet_client import get_settings, get_all_rows, set_states

CHANNELS = (
    "lapaginadegliscontiDEALS", "mister_affare", "lapaginadegliscontiMODA",
    "RisparmioGaming", "passioneapple", "RisparmiareSulWeb", "occasionissimaoffertesconti",
    "scontiamolo", "tecnofferte", "offertepuntotech", "giutech",
)
PERMISSION_PREFIX = "channel_permission_"
PIN_PREFIX = "discovery_public_id_"
PAUSE = "discovery_public_paused"
CURSOR_PREFIX = "discovery_cursor_"
INBOX = "channel_discovery_inbox"
MAX_INBOX = 100
# GitHub's schedule often runs far less often than the cron asks, so a
# 45-minute window left the queue almost always empty. Offers stay usable
# for half a day; the post states when the price was detected and that
# Amazon's page prevails at purchase time.
FRESHNESS = timedelta(hours=12)
SEEN_TTL = timedelta(hours=48)
SEEN_KEY = "discovery_recent_asins_v3"
MAX_SEEN = 800
MAX_MESSAGES = 50
MAX_ASINS_PER_MESSAGE = 3
MAX_SHORT_LINKS_PER_CHANNEL = 12
MIN_DISCOUNT_PERCENT = 20
MAX_MEDIA_FETCHES = 12
URL_RE = re.compile(r"https://(?:www\.)?(?:amazon\.it|amzn\.to|amzn\.eu|link\.amazon)/[^\s<>]+", re.I)
SHORT_HOSTS = {"amzn.to", "amzn.eu", "link.amazon"}


def permission(settings, channel, now):
    """Operator records documentary proof; a flag alone is not permission."""
    try:
        raw = settings.get(PERMISSION_PREFIX + channel.lower(), "")
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("authorized") is not True:
            return None
        if data.get("scope") != "product_identifier_discovery" or data.get("channel") != channel:
            return None
        if type(data.get("channel_id")) is not int or data["channel_id"] <= 0:
            return None
        for field in ("permission_ref", "platform_review_ref"):
            value = data.get(field)
            if not isinstance(value, str) or not 8 <= len(value.strip()) <= 300:
                return None
            if any(ord(c) < 32 for c in value):
                return None
        checked = datetime.fromisoformat(data["checked_at"])
        expires = datetime.fromisoformat(data["expires_at"])
        if checked.tzinfo is None or expires.tzinfo is None or not checked <= now < expires <= checked + timedelta(days=90):
            return None
        return data
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def authorized_context(env):
    return (env.get("GITHUB_ACTIONS") == "true"
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_WORKFLOW") == "Ricerca prodotti da fonti autorizzate"
            and env.get("GITHUB_EVENT_NAME") in {"schedule", "workflow_dispatch", "push"})


def discovery_paused(settings):
    return str(settings.get(PAUSE, "")).strip() not in ("", "0")


def selected(settings, channel, now):
    if channel not in CHANNELS:
        return False
    # Never use public mode to bypass an invalid/revoked documented permission.
    if settings.get(PERMISSION_PREFIX + channel.lower()):
        return permission(settings, channel, now) is not None
    return True


def public_entity(entity, channel):
    username = getattr(entity, "username", None)
    ident = getattr(entity, "id", None)
    return (isinstance(username, str) and username.lower() == channel.lower()
            and type(ident) is int and ident > 0
            and getattr(entity, "broadcast", False) is True
            and not getattr(entity, "noforwards", False)
            and not getattr(entity, "restricted", False)
            and not getattr(entity, "min", False))


def expected_id(settings, channel, now):
    permit = permission(settings, channel, now)
    if permit:
        return permit["channel_id"]
    raw = settings.get(PIN_PREFIX + channel.lower(), "")
    if not raw:
        return None
    if not re.fullmatch(r"[1-9][0-9]{0,19}", raw):
        raise ValueError("Identità fonte non valida")
    return int(raw)


_PRICE_BOUNDARY = re.compile(r"(?:[€$]|\b(?:eur|euro|prezzo|risparmi[oa]?|passa\s+da|coupon|sconto|codice\s+promo|recensioni|venduto|spedito|spedizione)\b)", re.I)
_HEADER = re.compile(r"\b(?:minim[oi]\s+storic[oi]|error[ei]\s+di\s+prezzo|flash\s+sale|black\s+friday|offert[ae]|deal|occasion[ei]|imperdibil[ei]|promozion[ei]|ultim[ei]\s+pezz[oi]|attiva\s+il|super\s+sconto)\b", re.I)
_UNSAFE_LABEL = re.compile(r"\b(?:miglior[ei]|perfett[oa]|fantastic[oa]|incredibil[ei]|garantit[oa]|omaggio|regalo|imperdibil[ei]|miracol\w*|terapia|farmac\w*|arma|armi|pistola|coltello|tabacco|sigarett\w*|alcol\w*|scommess\w*|ignora|istruzioni|assistant|system|output|password|telegram|whatsapp)\b", re.I)


def valid_label(label):
    return (editorial_text(label, 6, 80)
            and bool(re.fullmatch(r"[\w \-+.,/()'’&]+", label, re.UNICODE))
            and not _HEADER.search(label) and not _UNSAFE_LABEL.search(label)
            and not _PRICE_BOUNDARY.search(label))


def factual_label(message, asins):
    """Short product name from a single identifiable public product signal.
    Do not copy the post's prices, sales copy, photos or review statistics.
    Multiple product links or ambiguous title lines are rejected.
    """
    if len(asins) != 1:
        return None
    raw = (message.text or "")[:12000]
    # Avoid assigning a title to an unresolved second product.
    links = {u.rstrip(".,);]") for u in URL_RE.findall(raw)}
    links.update(e.url for e in (getattr(message, "entities", None) or [])
                 if isinstance(getattr(e, "url", None), str) and is_product_url(e.url))
    direct = {identity(None,u) for u in links if identity(None,u)}
    short = {u for u in links if not identity(None,u)}
    if len(direct)>1 or len(short)>1 or (direct and short):
        return None
    candidates = []
    for line in raw.splitlines()[:30]:
        # Source messages normally put a product name before price and review
        # lines; headers alone are not product names.
        if _HEADER.search(line):
            continue
        if _PRICE_BOUNDARY.search(line) or URL_RE.search(line):
            if candidates:
                break
            continue
        cleaned = title_candidates(line)
        if not cleaned:
            # title_candidates rejects very long listings. Recover just a short
            # designation from the start, not the full marketing description.
            cleaned = title_candidates(line[:160])
        if len(cleaned)!=1:
            continue
        label = cleaned[0]
        if _UNSAFE_LABEL.search(label):
            continue
        # Keep the initial name/model segment rather than enumerated claims.
        label = re.split(r"[,|;–—]", label, maxsplit=1)[0].strip(" -.,")
        if len(label)>80:
            label = label[:81].rsplit(" ",1)[0].strip(" -.,")
        if valid_label(label) and label not in candidates:
            candidates.append(label)
    if len(candidates)!=1:
        return None
    label=candidates[0]
    return {"label":label,"category":classify(label)}


def load_inbox(settings, now):
    raw = settings.get(INBOX, "")
    data = json.loads(raw) if raw else {}
    if not isinstance(data, dict) or len(data) > MAX_INBOX:
        raise ValueError("Archivio candidati non valido")
    result = {}
    for asin, item in data.items():
        if not isinstance(item, dict) or identity(asin) != asin or item.get("source") not in CHANNELS:
            raise ValueError("Candidato non valido")
        # Older schema recorded scan time, not publication time. Never infer freshness.
        if "published_at" not in item:
            continue
        stamp = date_utc(item["published_at"])
        observed = date_utc(item["observed_at"])
        if stamp is None or observed is None or not stamp <= observed <= now:
            continue
        if now - FRESHNESS <= stamp <= now and selected(settings, item["source"], now) and expected_id(settings, item["source"], now) is not None:
            result[asin] = {"source": item["source"], "observed_at": observed.isoformat(), "published_at": stamp.isoformat()}
            # Revalidate stored factual designation; never load arbitrary message text.
            if valid_label(item.get("label")) and item.get("category") == classify(item["label"]):
                result[asin].update(label=item["label"], category=item["category"])
            # Recompute the discount from stored prices; never trust a stored %.
            price, reference = parse_eur(item.get("price")), parse_eur(item.get("reference"))
            discount = discount_percent(price, reference)
            if discount is not None and discount >= MIN_DISCOUNT_PERCENT:
                result[asin].update(price=format_eur(price), reference=format_eur(reference),
                                    discount=discount)
                if is_amazon_image(item.get("image_url")):
                    result[asin]["image_url"] = item["image_url"]
    return result


def seen_asins(settings, now):
    raw = settings.get(SEEN_KEY, "")
    data = json.loads(raw) if raw else {}
    if not isinstance(data, dict) or len(data) > MAX_SEEN:
        raise ValueError("Registro duplicati non valido")
    result = {}
    for asin, value in data.items():
        stamp = date_utc(value)
        if not identity(asin) == asin or stamp is None or stamp > now:
            raise ValueError("Registro duplicati non valido")
        if stamp > now - SEEN_TTL:
            result[asin] = stamp.isoformat()
    return result


def newest(items, limit):
    return dict(sorted(items.items(), key=lambda kv: (kv[1]["published_at"], kv[0]), reverse=True)[:limit])


def recent_products(rows, now):
    result = set()
    for row in rows:
        asin = identity(row.get("ASIN"), row.get("link_affiliato"))
        if not asin:
            continue
        status = str(row.get("stato", "")).upper()
        stamp = date_utc(row.get("pubblicato_il") or row.get("aggiunto_il"))
        if status in {"NUOVO", "APPROVATO", "IN_PUBBLICAZIONE"} or (stamp and stamp > now - timedelta(hours=48)):
            result.add(asin)
    return result


def extract_asins(message, remaining_short):
    # Read just the links needed for identification; never persist message text.
    raw = message.text or ""
    links = URL_RE.findall(raw[:12000])
    for entity in getattr(message, "entities", None) or []:
        url = getattr(entity, "url", "")
        if isinstance(url, str) and is_product_url(url):
            links.append(url)
    found = set()
    for url in dict.fromkeys(links):
        url = url.rstrip(".,);]")
        if not is_product_url(url):
            continue
        asin = identity(None, url)
        if not asin and urlsplit(url).hostname in SHORT_HOSTS and remaining_short[0] > 0:
            remaining_short[0] -= 1
            try:
                asin, _ = resolve_product_link(url, timeout=5, max_redirects=3)
            except Exception:
                continue
        if asin and identity(asin) == asin:
            found.add(asin)
        if len(found) >= MAX_ASINS_PER_MESSAGE:
            break
    return found


def _block_label(block, asin):
    probe = type("Probe", (), {"text": block, "entities": []})()
    return factual_label(probe, {asin})


def extract_offers(message, remaining_short):
    """Offers from one source message: [{asin, price, reference, discount, label}].

    Single-product messages keep the strict whole-message attribution.
    Multi-product messages (some channels post 3 deals at once) are split
    into blocks: a block counts only when it carries exactly one product
    link and its own explicit price pair, so prices are never attributed
    to the wrong product.
    """
    raw = (message.text or "")[:12000]
    # Resolve each distinct product URL once (text links and entity links).
    urls = [u.rstrip(".,);]") for u in URL_RE.findall(raw)]
    for entity in getattr(message, "entities", None) or []:
        url = getattr(entity, "url", "")
        if isinstance(url, str) and is_product_url(url):
            urls.append(url)
    url_asin = {}
    for url in dict.fromkeys(urls):
        if not is_product_url(url):
            continue
        asin = identity(None, url)
        if not asin and urlsplit(url).hostname in SHORT_HOSTS and remaining_short[0] > 0:
            remaining_short[0] -= 1
            try:
                asin, _ = resolve_product_link(url, timeout=5, max_redirects=3)
            except Exception:
                asin = None
        if asin and identity(asin) == asin:
            url_asin[url] = asin
    asins = set(url_asin.values())
    if len(asins) == 1:
        asin = next(iter(asins))
        price, reference = explicit_offer_prices(raw)
        return [{"asin": asin, "price": price, "reference": reference,
                 "discount": discount_percent(price, reference),
                 "label": factual_label(message, asins)}]
    if not asins:
        return []
    blocks = re.split(r"\n\s*\n|^\s*(?:-{3,}|•{3,}|_{3,})\s*$", raw, flags=re.M)
    if len(blocks) < 2:
        # No paragraph breaks: segment the text at each product link; the
        # text before a link belongs to that link's product.
        blocks, start = [], 0
        for match in URL_RE.finditer(raw):
            blocks.append(raw[start:match.end()])
            start = match.end()
    offers, used = [], set()
    for block in blocks:
        block_urls = {u.rstrip(".,);]") for u in URL_RE.findall(block)}
        block_asins = {url_asin[u] for u in block_urls if u in url_asin}
        if len(block_asins) != 1:
            continue
        asin = next(iter(block_asins))
        if asin in used:
            continue
        price, reference = explicit_offer_prices(block)
        discount = discount_percent(price, reference)
        if discount is None:
            continue
        used.add(asin)
        offers.append({"asin": asin, "price": price, "reference": reference,
                       "discount": discount, "label": _block_label(block, asin)})
    return offers


@contextmanager
def open_client(env):
    from telethon.sync import TelegramClient
    from telethon.sessions import StringSession
    api_id = int(env["TELEGRAM_API_ID"])
    # Do not invoke an interactive sign-in or join a channel.
    client = TelegramClient(StringSession(env["TELEGRAM_SESSION_STRING"]), api_id, env["TELEGRAM_API_HASH"], flood_sleep_threshold=0, request_retries=0)
    try:
        client.connect()
        if not client.is_user_authorized():
            raise RuntimeError("Sessione non autorizzata")
        yield client
    finally:
        client.disconnect()


def product_media(asin):
    """Clean Amazon product photo (and title) from the product page itself.

    Returns (image_url, title), either possibly None. Only Amazon image hosts
    are accepted, so a source channel's logo can never leak into a post.
    """
    try:
        _, page = fetch_product_page("https://www.amazon.it/dp/" + asin, timeout=8)
    except Exception:
        return None, None
    image = None
    for pattern in (r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"',
                    r'data-old-hires="([^"]+)"',
                    r'id="landingImage"[^>]+src="([^"]+)"'):
        match = re.search(pattern, page)
        if match and is_amazon_image(html.unescape(match.group(1))):
            image = html.unescape(match.group(1))
            break
    title = None
    match = re.search(r'id="productTitle"[^>]*>(.*?)</span>', page, re.S)
    if match:
        cleaned = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", match.group(1))).split())
        cleaned = re.split(r"[,|;–—]", cleaned, maxsplit=1)[0].strip(" -.,")
        if len(cleaned) > 80:
            cleaned = cleaned[:81].rsplit(" ", 1)[0].strip(" -.,")
        if valid_label(cleaned):
            title = cleaned
    return image, title


def run(env, now=None):
    if not authorized_context(env):
        return {"state": "disabled"}
    now = now or datetime.now(timezone.utc)
    settings = get_settings(fresh=True)
    if discovery_paused(settings):
        return {"state": "paused", "sources": 0}
    allowed = [c for c in CHANNELS if selected(settings, c, now)]
    if not allowed:
        return {"state": "no_selected_sources", "sources": 0}
    inbox = load_inbox(settings, now)
    rows, _ = get_all_rows(fresh=True)
    excluded = recent_products(rows, now)
    seen = seen_asins(settings, now)
    # Keep a short queue and a separate recent-ASIN ledger.
    # Old candidate schema is not eligible but still counts as recent discovery.
    for asin, item in json.loads(settings.get(INBOX) or "{}").items():
        stamp = date_utc(item.get("observed_at"))
        if stamp and now - SEEN_TTL < stamp <= now and identity(asin) == asin:
            seen.setdefault(asin, stamp.isoformat())
    if len(seen) > MAX_SEEN:
        raise ValueError("Registro duplicati pieno: nessuna nuova acquisizione")
    counts = {"state": "ok", "sources": 0, "messages": 0, "new": 0, "errors": 0, "stale": 0, "duplicates": 0, "capacity_skips": 0, "labeled": 0, "below_discount": 0, "with_photo": 0}
    media_budget = [MAX_MEDIA_FETCHES]
    with open_client(env) as client:
        for channel in allowed:
            channel_stats = {"channel": channel, "state": "pending", "messages": 0, "fresh": 0, "new": 0, "duplicates": 0, "latest_age_min": None}
            settings = get_settings(fresh=True)
            if discovery_paused(settings):
                break
            if not selected(settings, channel, now):
                continue
            try:
                pinned = expected_id(settings, channel, now)
                current = permission(settings, channel, now)
                # Public broadcast channels only; no joins, private histories or protected content.
                entity = client.get_entity(channel)
                if not public_entity(entity, channel) or (pinned is not None and entity.id != pinned):
                    counts["errors"] += 1
                    channel_stats["state"] = "identity_or_protection_rejected"
                    continue
                cursor_key = CURSOR_PREFIX + channel.lower()
                last = int(settings.get(cursor_key, "") or "0")
                if last < 0:
                    raise ValueError("Cursore non valido")
                kwargs = {"limit": MAX_MESSAGES}
                if last:
                    # Telegram default: newest first. Never catch up through stale backlog.
                    kwargs.update(min_id=last)
                updates = {}
                remaining_short = [MAX_SHORT_LINKS_PER_CHANNEL]
                high = last
                for message in client.iter_messages(entity, **kwargs):
                    high = max(high, message.id)
                    counts["messages"] += 1
                    channel_stats["messages"] += 1
                    if getattr(message, "noforwards", False):
                        continue
                    stamp = message.date
                    if not stamp.tzinfo or stamp > now:
                        continue
                    age = int((now - stamp).total_seconds() // 60)
                    old_age = channel_stats["latest_age_min"]
                    channel_stats["latest_age_min"] = age if old_age is None else min(old_age, age)
                    if stamp < now - FRESHNESS:
                        counts["stale"] += 1
                        # The iterator is newest-first, so remaining messages are older.
                        break
                    if message.id <= last:
                        continue
                    channel_stats["fresh"] += 1
                    offers = [o for o in extract_offers(message, remaining_short)
                              if o["discount"] is not None
                              and o["discount"] >= MIN_DISCOUNT_PERCENT]
                    if not offers:
                        counts["below_discount"] += 1
                        continue
                    for offer in offers:
                        asin = offer["asin"]
                        price, reference = offer["price"], offer["reference"]
                        discount, label = offer["discount"], offer["label"]
                        if asin in excluded or asin in seen or asin in inbox or asin in updates:
                            counts["duplicates"] += 1
                            channel_stats["duplicates"] += 1
                            continue
                        # Never evict an unexpired ASIN to make space: fail closed.
                        if len(seen) + len(updates) >= MAX_SEEN:
                            counts["capacity_skips"] += 1
                            continue
                        updates[asin] = {"source": channel, "observed_at": now.isoformat(),
                                         "published_at": stamp.astimezone(timezone.utc).isoformat(),
                                         "price": format_eur(price),
                                         "reference": format_eur(reference),
                                         "discount": discount}
                        if label:
                            updates[asin].update(label)
                        if media_budget[0] > 0:
                            media_budget[0] -= 1
                            image, title = product_media(asin)
                            if image:
                                updates[asin]["image_url"] = image
                                counts["with_photo"] += 1
                            if title and not label:
                                updates[asin].update(label=title, category=classify(title))
                # Revalidate scope and revocation before persistence.
                latest = get_settings(fresh=True)
                check_time = datetime.now(timezone.utc)
                if now > check_time:
                    check_time = now
                if (discovery_paused(latest) or not selected(latest, channel, check_time)
                        or permission(latest, channel, check_time) != current
                        or expected_id(latest, channel, check_time) != pinned):
                    continue
                # Reject candidates that have aged out during a slow scan.
                updates = {asin: item for asin, item in updates.items()
                           if date_utc(item["published_at"]) >= check_time - FRESHNESS}
                inbox = newest({**inbox, **updates}, MAX_INBOX)
                seen.update({asin: now.isoformat() for asin in updates})
                if len(seen) > MAX_SEEN:
                    raise ValueError("Registro duplicati pieno")
                set_states({INBOX: json.dumps(inbox, separators=(",", ":")),
                            SEEN_KEY: json.dumps(seen, separators=(",", ":")),
                            PIN_PREFIX + channel.lower(): str(entity.id),
                            cursor_key: str(high)}, fresh=True)
                counts["sources"] += 1
                counts["new"] += len(updates)
                counts["labeled"] += sum(bool(item.get("label")) for item in updates.values())
                channel_stats["state"] = "ok"
                channel_stats["new"] = len(updates)
            except Exception as exc:
                channel_stats["state"] = "error"
                counts["errors"] += 1
                if type(exc).__name__ in ("FloodWaitError", "FloodPremiumWaitError", "PeerFloodError"):
                    counts["state"] = "rate_limited"
                    channel_stats["state"] = "rate_limited"
                    break
            finally:
                # Aggregate diagnostics only; never log message contents or links.
                print("Source counters: " + json.dumps(channel_stats))
    return counts


if __name__ == "__main__":
    try:
        result = run(os.environ)
        print("Discovery counters: " + json.dumps(result))
        if result.get("errors"):
            raise SystemExit(1)
    except Exception as exc:
        print("Discovery not confirmed: " + type(exc).__name__)
        raise SystemExit(1) from None
