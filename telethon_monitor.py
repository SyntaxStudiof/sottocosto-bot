import os
import re
import json
import asyncio
import requests
import html as html_module
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from telethon.sync import TelegramClient
from telethon.sessions import StringSession
from utils import clean_title, split_multiple_offers
from sheet_client import get_state, get_state_json, set_state, set_states, get_all_rows, append_product_row
from gspread.exceptions import APIError
from config import AUTO_APPROVAL_ENABLED, DEDUP_ORE, MIN_DISCOUNT_PERCENT
from admin_rules import MONITOR_KEY, paused
from report_store import record_run, run_id
from source_ingest import scan_sources
from source_rules import channels_enabled
from sheet_client import get_settings
from collections import Counter
from dedup_rules import duplicate_reason, proposal_id, proposal_key, repeated_proposal
from security import is_product_url, fetch_product_page, resolve_product_link
from urllib.parse import urlsplit
from price_rules import explicit_offer_prices, format_eur, normalize_offer_prices, discount_percent
from offer_images import lookup_authorized_image
from offer_metadata import classify
from dedup_rules import identity
from ai_offer_parser import parse_offerta_da_testo, reset_scan_budget, scan_stats
from auto_approval import arricchisci_dati_da_html, valida_offerta, prodotti_recenti_dal_foglio

API_ID = int(os.environ["TELEGRAM_API_ID"])
API_HASH = os.environ["TELEGRAM_API_HASH"]
SESSION_STRING = os.environ["TELEGRAM_SESSION_STRING"]
BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
OWNER_CHAT_ID = os.environ["TELEGRAM_OWNER_CHAT_ID"]

BOT_API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"

CHANNELS = [
    "lapaginadegliscontiDEALS",
    "mister_affare",
    "lapaginadegliscontiMODA",
    "RisparmioGaming",
    "passioneapple",
    "RisparmiareSulWeb",
    "occasionissimaoffertesconti",
]

AMAZON_URL_RE = re.compile(r'https?://(?:www\.)?(?:amazon\.[a-z.]+|amzn\.to|amzn\.eu)/\S+')
PRICE_RE = re.compile(r'(\d+[.,]\d{2})\s*€')
PRIME_KEYWORDS = ["tryprime", "gp/prime", "primevideo", "amazonprime", "primeday", "gp/video"]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "it-IT,it;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

_executor = ThreadPoolExecutor(max_workers=1)


def _run_async(coro, timeout=90):
    """Esegue una coroutine in un thread separato (compatibile con telethon.sync)."""
    return _executor.submit(asyncio.run, coro).result(timeout=timeout)


def resolve_and_extract_asin(link):
    try:
        asin, final_url = resolve_product_link(link)
        return asin, "", final_url
    except (ValueError, requests.RequestException):
        return "", "", link


def extract_title(html):
    match = re.search(r'<meta property="og:title" content="([^"]+)"', html)
    if match:
        return match.group(1)
    match = re.search(r"<title>([^<]+)</title>", html)
    if match:
        return match.group(1).replace(" : Amazon.it", "").strip()
    return ""


def extract_price(html):
    match = re.search(r'<span class="a-price-whole">(\d+[.,]?\d*)</span>', html)
    if match:
        return match.group(1).replace(".", ",")
    return None


def find_product_link(text):
    all_links = AMAZON_URL_RE.findall(text)
    for link in all_links:
        link = link.rstrip(").,]")
        if not is_product_url(link):
            continue
        link_lower = link.lower()
        if any(keyword in link_lower for keyword in PRIME_KEYWORDS):
            continue
        if "/dp/" in link_lower or "amzn.to" in link_lower or "amzn.eu" in link_lower or "gp/product" in link_lower:
            return link
    return None


def send_proposal(candidate_id, testo_originale, link, prezzo_scontato, prezzo_originale):
    keyboard = {
        "inline_keyboard": [[
            {"text": "✅ Approva", "callback_data": f"approva_{candidate_id}"},
            {"text": "❌ Scarta", "callback_data": f"scarta_{candidate_id}"},
        ]]
    }
    titolo = testo_originale[:400] or "Titolo da verificare"
    testo = f"🆕 Offerta trovata:\n\n{titolo}\n\n📂 {classify(testo_originale)}\n"
    testo += f"🔗 {link}\n"
    if prezzo_scontato:
        testo += f"💰 Prezzo scontato: {prezzo_scontato}€\n"
    if prezzo_originale:
        testo += f"💰 Prezzo originale: {prezzo_originale}€\n"

    response = requests.post(f"{BOT_API_URL}/sendMessage", data={
        "chat_id": OWNER_CHAT_ID,
        "text": testo,
        "reply_markup": json.dumps(keyboard),
    }, timeout=15)
    response.raise_for_status()
    if not response.json().get("ok"):
        raise RuntimeError("Telegram non ha confermato la proposta")


def process_channel(client, channel_username, righe, stats):
    last_id_key = f"monitor_lastid_{channel_username}"
    last_id = int(get_state(last_id_key, "0") or "0")
    max_id_seen = last_id

    processed_asin_key = f"processed_messages_v2_{channel_username}"
    processed_asins_str = get_state(processed_asin_key, "")
    processed_asins = processed_asins_str.split(",") if processed_asins_str else []
    processed_asins = processed_asins[-200:]

    def remember(candidate_id):
        processed_asins.append(candidate_id)
        del processed_asins[:-200]
        set_state(processed_asin_key, ",".join(processed_asins))

    offers_found_here = 0
    now = datetime.now(timezone.utc)

    try:
        if last_id:
            messages = client.iter_messages(channel_username, min_id=last_id, reverse=True, limit=100)
        else:
            messages = reversed(list(client.iter_messages(channel_username, limit=20)))
        for message in messages:
            stats['messages'] += 1

            message_date = message.date.replace(tzinfo=timezone.utc)
            if message_date < now - timedelta(hours=24):
                max_id_seen = message.id
                continue

            text = message.text or ""
            text_parts = split_multiple_offers(text)

            for part_index, single_offer_text in enumerate(text_parts):
                candidate_id = proposal_id(channel_username, message.id, part_index)
                if candidate_id in processed_asins:
                    continue

                product_link = find_product_link(single_offer_text)
                if not product_link:
                    continue
                stats['candidates'] += 1
                asin = identity(None, product_link)
                html_page = ""
                if not asin:
                    asin, html_page, _ = resolve_and_extract_asin(product_link)

                # Reported prices must have explicit labels; ambiguity goes to manual review.
                current, reference = explicit_offer_prices(single_offer_text)
                prezzo_scontato = format_eur(current)
                prezzo_originale = format_eur(reference)

                if asin:
                    reason = duplicate_reason(asin, current, righe, hours=DEDUP_ORE)
                    if reason:
                        print(f"[dedup] {candidate_id}: {reason}")
                        stats["duplicates"] += 1
                        remember(candidate_id)
                        continue
                    key = proposal_key(asin)
                    if repeated_proposal(get_state_json(key), current, hours=DEDUP_ORE):
                        stats['duplicates'] += 1
                        remember(candidate_id)
                        continue

                discount = discount_percent(current, reference)
                image = lookup_authorized_image(asin) if AUTO_APPROVAL_ENABLED and asin and discount is not None and discount >= MIN_DISCOUNT_PERCENT else None
                parsed = _run_async(parse_offerta_da_testo(single_offer_text, allow_ai=bool(image)))
                title_cleaned = parsed.get("titolo") or ""

                # --- Tentativo di approvazione automatica con HTML già scaricato ---
                auto_done = False
                append_attempted = False
                if AUTO_APPROVAL_ENABLED and image and title_cleaned:
                    try:
                        dati = dict(parsed)
                        dati["prezzo_scontato"] = current
                        dati["prezzo_pieno"] = reference
                        normalize_offer_prices(dati)
                        if not dati.get("titolo"):
                            dati["titolo"] = title_cleaned
                        # Do not let AI replace the identity of the resolved product.
                        dati["asin"] = asin or None
                        dati["link_originale"] = product_link
                        from auto_approval import build_affiliate_link
                        dati["immagine_url"] = image
                        dati["link_affiliato"] = build_affiliate_link(asin)
                        ok, motivi = valida_offerta(dati, prodotti_recenti_dal_foglio(righe))
                        if ok:
                            now_auto = datetime.now(timezone.utc)
                            product_row = {
                                "titolo": dati["titolo"],
                                "prezzo": dati["prezzo_scontato_eur"],
                                "prezzo_originale": dati["prezzo_pieno_eur"],
                                "sconto_percento": dati["sconto_percent"],
                                "link_affiliato": dati["link_affiliato"],
                                "immagine_url": dati["immagine_url"],
                                "ASIN": dati["asin"],
                                "fonte": "canale_terzo",
                                "stato": "APPROVATO",
                                "aggiunto_il": now_auto.isoformat(),
                                "scade_il": (now_auto + timedelta(hours=6)).isoformat(),
                                "pubblicato_il": "",
                            }
                            append_attempted = True
                            append_product_row(product_row)
                            righe.append(product_row)
                            auto_done = True
                            stats['auto'] += 1
                            requests.post(f"{BOT_API_URL}/sendMessage", data={
                                "chat_id": OWNER_CHAT_ID,
                                "text": f"🤖 Auto-approvata: {dati['titolo']}\n💰 {dati['prezzo_scontato_eur']}€ invece di {dati['prezzo_pieno_eur']}€ (−{dati['sconto_percent']}%)",
                            }, timeout=15)
                        else:
                            print(f"[auto] Non approvata ({candidate_id}): {motivi}")
                    except APIError:
                        raise
                    except Exception as e:
                        if append_attempted and not auto_done:
                            # On uncertain append, stop. Next scan reads the actual rows
                            # before deciding whether this product can be proposed again.
                            raise
                        print(f"[auto] Errore pipeline o notifica: {type(e).__name__}")

                if auto_done:
                    remember(candidate_id)
                    offers_found_here += 1
                    continue

                # --- Flusso manuale esistente (fallback) ---
                set_states({
                    f"pending_candidate_link_{candidate_id}": product_link,
                    f"pending_candidate_testo_{candidate_id}": title_cleaned,
                    f"pending_candidate_prezzo_scontato_{candidate_id}": prezzo_scontato,
                    f"pending_candidate_prezzo_originale_{candidate_id}": prezzo_originale,
                    f"pending_candidate_creato_il_{candidate_id}": datetime.now(timezone.utc).isoformat(),
                })

                send_proposal(candidate_id, title_cleaned, product_link, prezzo_scontato, prezzo_originale)
                stats['proposals'] += 1
                if asin:
                    set_state(proposal_key(asin), json.dumps({"at": datetime.now(timezone.utc).isoformat(), "price": prezzo_scontato}))
                remember(candidate_id)

                offers_found_here += 1

            # Advance only after all offers in this message were handled.
            max_id_seen = message.id

    finally:
        if max_id_seen > last_id:
            set_state(last_id_key, str(max_id_seen))

    return offers_found_here


def _scan(stats):
    total_offers_found = 0
    if paused(get_state(MONITOR_KEY, fresh=True)):
        print('Monitor sospeso dal proprietario')
        stats['paused'] += 1
        return

    righe, _ = get_all_rows(fresh=True)
    failed_channels = []
    total_offers_found += scan_sources(righe, stats, send_proposal)
    if not channels_enabled(get_settings(fresh=True)):
        print("Canali terzi sospesi; importazione indipendente completata")
        return

    with TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH) as client:
        for channel in CHANNELS:
            if paused(get_state(MONITOR_KEY, fresh=True)):
                print('Monitor sospeso; scansione interrotta tra canali')
                stats['paused'] += 1
                return
            try:
                offers_found = process_channel(client, channel, righe, stats)
                total_offers_found += offers_found
            except Exception as e:
                print(f"Errore su {channel}: {type(e).__name__}")
                stats["channel_errors"] += 1
                failed_channels.append(channel)

    if failed_channels:
        raise RuntimeError("Scansione incompleta: " + ", ".join(failed_channels))

    if total_offers_found == 0:
        requests.post(f"{BOT_API_URL}/sendMessage", data={
            "chat_id": OWNER_CHAT_ID,
            "text": "🔍 Scansione completata: nessuna nuova offerta trovata in tutti i canali."
        })


def main():
    started, identifier = datetime.now(timezone.utc), run_id()
    stats = Counter(scans=1)
    reset_scan_budget()
    try:
        _scan(stats)
    except Exception:
        stats["errors"] += 1
        raise
    finally:
        ai = scan_stats()
        stats.update({k: ai.get(k, 0) for k in ("ai_calls", "ai_errors", "ai_selected", "local")})
        print("[scan_stats] " + json.dumps(dict(stats), ensure_ascii=False))
        record_run("monitor", started, identifier, stats)


if __name__ == "__main__":
    main()
