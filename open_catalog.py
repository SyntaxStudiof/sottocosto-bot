"""Independent CC0 Wikidata exact ASIN matching, for private product review.
Never retrieves Amazon pages, prices, availability, images or AI output.
A missing or ambiguous result must not create a product claim.
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone

import requests
from security import is_asin
from editorial_drafts import editorial_text
from sheet_client import get_settings, set_states

ENDPOINT = "https://query.wikidata.org/sparql"
USER_AGENT = "SottocostoProductReview/1.0 (https://github.com/SyntaxStudiof/sottocosto-bot)"
KEY = "open_catalog_matches_v1"
LAST_ATTEMPT = "open_catalog_last_attempt"
MAX_BATCH = 30
MAX_RECORDS = 100
MAX_RESPONSE = 1024 * 1024
TTL = timedelta(days=7)


def load(settings, now):
    raw = settings.get(KEY, "")
    try:
        data = json.loads(raw) if raw else {}
        if not isinstance(data, dict) or len(data) > MAX_RECORDS:
            return {}
        result = {}
        for asin, item in data.items():
            if not is_asin(asin) or not isinstance(item, dict):
                continue
            checked = datetime.fromisoformat(item["checked_at"])
            if checked.tzinfo is None or not now - TTL < checked <= now:
                continue
            if item.get("status") == "unmatched":
                result[asin] = {"status": "unmatched", "checked_at": checked.isoformat()}
            elif (item.get("status") == "matched" and
                  re.fullmatch(r"Q[1-9][0-9]*", item.get("qid", "")) and
                  editorial_text(item.get("title"), 6, 120)):
                result[asin] = {"status": "matched", "checked_at": checked.isoformat(),
                                "qid": item["qid"], "title": item["title"]}
        return result
    except (TypeError, KeyError, ValueError, AttributeError, OverflowError):
        return {}


def facts(settings, now):
    result = {}
    for asin, entry in load(settings, now).items():
        if entry["status"] != "matched":
            continue
        result[asin] = {
            "title": entry["title"],
            "description": "Controlla modello, variante e caratteristiche nella scheda del prodotto prima di scegliere.",
            "sources": ["https://www.wikidata.org/wiki/" + entry["qid"]],
            "checked_at": entry["checked_at"],
            "basis": "Wikidata CC0 — corrispondenza esatta ASIN, variante Amazon da verificare",
        }
    return result


def query(asins):
    asins = list(dict.fromkeys(asins))
    if not asins or len(asins) > MAX_BATCH or not all(is_asin(x) for x in asins):
        raise ValueError("Invalid ASIN batch")
    values = " ".join('"' + asin + '"' for asin in asins)
    sparql = ("SELECT DISTINCT ?asin ?item ?label WHERE { VALUES ?asin { " + values +
              " } ?item wdt:P5749 ?asin . OPTIONAL { ?item rdfs:label ?label . "
              'FILTER(LANG(?label) = "it" || LANG(?label) = "en") } } LIMIT 500')
    # Fixed endpoint; no redirects, no secrets, no retry or scraping.
    with requests.get(ENDPOINT, params={"query": sparql, "format": "json"},
                      headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"},
                      timeout=(5, 20), allow_redirects=False, stream=True) as response:
        if response.status_code != 200:
            raise RuntimeError("Open data endpoint unavailable")
        data = bytearray()
        for chunk in response.iter_content(chunk_size=16384):
            data.extend(chunk)
            if len(data) > MAX_RESPONSE:
                raise ValueError("Response exceeds budget")
        bindings = json.loads(data)["results"]["bindings"]
    if not isinstance(bindings, list) or len(bindings) >= 500:
        raise ValueError("Incomplete open data response")
    return bindings


def match(asins, bindings, now):
    grouped = {asin: {} for asin in asins}
    for row in bindings:
        asin = row.get("asin", {}).get("value")
        if asin not in grouped:
            continue
        uri = row.get("item", {}).get("value", "")
        m = re.fullmatch(r"https?://www\.wikidata\.org/entity/(Q[1-9][0-9]*)", uri)
        if not m:
            continue
        labels = grouped[asin].setdefault(m.group(1), {"it": set(), "en": set()})
        label = row.get("label", {})
        lang, title = label.get("xml:lang"), label.get("value")
        if lang in labels and editorial_text(title, 6, 120):
            labels[lang].add(title.strip())
    result = {}
    for asin, entities in grouped.items():
        row = {"status": "unmatched", "checked_at": now.isoformat()}
        if len(entities) == 1:
            qid, labels = next(iter(entities.items()))
            chosen = labels["it"] or labels["en"]
            if len(chosen) == 1:
                row.update(status="matched", qid=qid, title=next(iter(chosen)))
        result[asin] = row
    return result


def run(env, now=None):
    from channel_discovery import authorized_context, load_inbox, discovery_paused
    from candidate_review import catalog
    if not authorized_context(env):
        return {"state": "disabled"}
    now = now or datetime.now(timezone.utc)
    settings = get_settings(fresh=True)
    if discovery_paused(settings):
        return {"state": "paused"}
    previous = settings.get(LAST_ATTEMPT, "")
    day = now.date().isoformat()
    if previous and datetime.strptime(previous, "%Y-%m-%d").date() >= now.date():
        return {"state": "already_attempted"}
    inbox = load_inbox(settings, now)
    old = load(settings, now)
    # Look up only unknown current candidates. Keep the static catalog as a
    # separately sourced review hint; don't query known candidates needlessly.
    existing = catalog(now)
    pending = sorted(set(inbox) - set(old) - set(existing),
                     key=lambda asin: (inbox[asin]["observed_at"], asin), reverse=True)[:MAX_BATCH]
    if not pending:
        return {"state": "no_unknown_candidates", "matched": 0}
    # Reserve before request, limiting the public endpoint to one batch/day.
    set_states({LAST_ATTEMPT: day}, fresh=True)
    matches = match(pending, query(pending), now)
    latest = get_settings(fresh=True)
    if discovery_paused(latest):
        return {"state": "paused_after_lookup"}
    current = load_inbox(latest, datetime.now(timezone.utc))
    cache = {asin: record for asin, record in old.items() if asin in current}
    cache.update({asin: record for asin, record in matches.items() if asin in current})
    set_states({KEY: json.dumps(cache, ensure_ascii=False, separators=(",", ":"))}, fresh=True)
    return {"state": "ok", "requested": len(pending),
            "matched": sum(r["status"] == "matched" for r in matches.values())}


if __name__ == "__main__":
    try:
        print("Open catalog counters: " + json.dumps(run(os.environ)))
    except Exception as exc:
        # Fail independently; the discovery inbox remains valid.
        print("Open catalog unavailable: " + type(exc).__name__)
        raise SystemExit(1) from None
