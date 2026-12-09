"""Derive private review cards from current candidates and independently checked facts.
No network, price claims, copying messages, AI calls or publication.
Catalog records are review hints, not proof of the current Amazon listing.
"""
import json
from pathlib import Path
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from security import is_asin
from editorial_drafts import editorial_text

CATALOG = Path(__file__).with_name("review_catalog.json")


def catalog(now):
    raw = json.loads(CATALOG.read_text(encoding="utf-8"))
    result = {}
    for asin, item in raw.items():
        try:
            if not is_asin(asin):
                continue
            checked = datetime.fromisoformat(item["checked_at"]).date()
            if not now.date() - timedelta(days=30) <= checked <= now.date():
                continue
            if not editorial_text(item["title"], 6, 120) or not editorial_text(item["description"], 15, 500):
                continue
            sources = item["sources"]
            if not isinstance(sources, list) or not 2 <= len(sources) <= 5:
                continue
            hosts = set()
            for source in sources:
                url = urlsplit(source)
                if url.scheme != "https" or not url.hostname or url.username or url.password:
                    raise ValueError("Invalid source")
                if url.hostname in ("t.me", "telegram.me", "telegram.org"):
                    raise ValueError("No Telegram content")
                hosts.add(url.hostname.removeprefix("www."))
            if len(hosts) < 2:
                continue
            result[asin] = item
        except (TypeError, KeyError, ValueError, AttributeError):
            continue
    return result


def available_facts(settings, now):
    from open_catalog import facts as open_facts
    # Exact open-data matches take precedence over static review hints.
    return {**catalog(now), **open_facts(settings, now)}


def review_items(inbox, facts, existing):
    return sorted(
        [{"asin": asin, **item, "fact": facts.get(asin), "draft": asin in existing}
         for asin, item in inbox.items()],
        key=lambda item: (item.get("published_at", item["observed_at"]), item["fact"] is not None, item["asin"]),
        reverse=True,
    )


def preview(item):
    fact = item["fact"]
    if not fact:
        return None
    return (fact["title"] + "\n\n" + fact["description"] + "\n\n"
            "Consulta la scheda del prodotto:\nhttps://www.amazon.it/dp/" + item["asin"])
