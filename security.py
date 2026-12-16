"""Security checks shared by administrative and product ingestion paths."""
import hmac
import re
from urllib.parse import urlsplit, urljoin

import requests

PRODUCT_HOSTS = frozenset({"amazon.it", "www.amazon.it", "amzn.to", "amzn.eu", "link.amazon"})
IMAGE_HOSTS = frozenset({
    "m.media-amazon.com",
    "images-na.ssl-images-amazon.com",
    "images-eu.ssl-images-amazon.com",
})
ASIN_RE = re.compile(r"^[A-Z0-9]{10}$", re.ASCII)


def allowed_https_url(url, hosts):
    if not isinstance(url, str) or not url or len(url) > 4096:
        return False
    if any(ord(c) <= 32 or ord(c) == 127 for c in url) or "\\" in url:
        return False
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https"
            and parts.hostname in hosts
            and parts.username is None
            and parts.password is None
            and parts.port in (None, 443)
        )
    except (ValueError, UnicodeError):
        return False


def is_product_url(url):
    return allowed_https_url(url, PRODUCT_HOSTS)


def is_amazon_image(url):
    return allowed_https_url(url, IMAGE_HOSTS)


def is_asin(value):
    return isinstance(value, str) and ASIN_RE.fullmatch(value) is not None


def fetch_product_page(url, headers=None, timeout=10, max_redirects=5):
    """Validate every redirect before requesting it; bound response size."""
    for _ in range(max_redirects + 1):
        if not is_product_url(url):
            raise ValueError("URL prodotto non autorizzato")
        with requests.get(url, headers=headers, allow_redirects=False,
                          timeout=timeout, stream=True) as resp:
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("Location")
                if not location:
                    raise ValueError("Redirect senza destinazione")
                url = urljoin(url, location)
                continue
            resp.raise_for_status()
            if urlsplit(url).hostname not in {"amazon.it", "www.amazon.it"}:
                raise ValueError("Destinazione finale non autorizzata")
            data = bytearray()
            for chunk in resp.iter_content(chunk_size=65536):
                data.extend(chunk)
                if len(data) > 8 * 1024 * 1024:
                    raise ValueError("Risposta troppo grande")
            return url, data.decode(resp.encoding or "utf-8", errors="replace")
    raise ValueError("Troppi redirect")


def valid_webhook_secret(expected, supplied):
    if not isinstance(expected, str) or not isinstance(supplied, str) or not expected or not supplied:
        return False
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", expected):
        return False
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", supplied):
        return False
    return hmac.compare_digest(expected, supplied)


def owner_update(update, owner_id):
    """Only private, owner-authored messages and callbacks are accepted."""
    if not isinstance(update, dict) or not str(owner_id).isdigit():
        return False
    if "callback_query" in update:
        cb = update["callback_query"]
        if not isinstance(cb, dict):
            return False
        sender = cb.get("from")
        message = cb.get("message")
    else:
        message = update.get("message")
        sender = message.get("from") if isinstance(message, dict) else None
    if not isinstance(message, dict) or not isinstance(sender, dict):
        return False
    chat = message.get("chat")
    return (
        isinstance(chat, dict)
        and chat.get("type") == "private"
        and str(chat.get("id")) == str(owner_id)
        and str(sender.get("id")) == str(owner_id)
        and sender.get("is_bot") is not True
    )


def resolve_product_link(url, timeout=10, max_redirects=5):
    """Resolve short links only; do not download Amazon product-page content."""
    from dedup_rules import identity
    for _ in range(max_redirects + 1):
        if not is_product_url(url):
            raise ValueError("URL prodotto non autorizzato")
        asin = identity(None, url)
        if asin:
            return asin, url
        if urlsplit(url).hostname not in {"amzn.to", "amzn.eu", "link.amazon"}:
            raise ValueError("Link diretto senza ASIN")
        with requests.get(url, allow_redirects=False, timeout=timeout, stream=True) as response:
            if response.status_code not in (301, 302, 303, 307, 308) or not response.headers.get("Location"):
                raise ValueError("Short link senza redirect valido")
            url = urljoin(url, response.headers["Location"])
    raise ValueError("Troppi redirect")
