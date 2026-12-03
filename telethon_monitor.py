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
from sheet_client import get_state, set_state, set_states, get_all_rows, append_product_row
from gspread.exceptions import APIError
from config import AUTO_APPROVAL_ENABLED
from security import is_product_url, fetch_product_page
from urllib.parse import urlsplit
from ai_offer_parser import parse_offerta_da_testo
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
        final_url, html = fetch_product_page(link, headers=HEADERS, timeout=10)
        match = re.search(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})(?:/|$)", urlsplit(final_url).path, re.ASCII)
        asin = match.group(1) if match else ""
        return asin, html, final_url
    except:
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
    testo = f"🆕 Offerta trovata:\n\n{testo_originale[:400]}\n\n"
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


def process_channel(client, channel_username, righe):
    last_id_key = f"monitor_lastid_{channel_username}"
    last_id = int(get_state(last_id_key, "0") or "0")
    max_id_seen = last_id

    processed_asin_key = f"processed_asins_{channel_username}"
    processed_asins_str = get_state(processed_asin_key, "")
    processed_asins = processed_asins_str.split(",") if processed_asins_str else []
    if len(processed_asins) > 100:
        processed_asins = processed_asins[-50:]

    offers_found_here = 0
    now = datetime.now(timezone.utc)

    try:
        if last_id:
            messages = client.iter_messages(channel_username, min_id=last_id, reverse=True, limit=100)
        else:
            messages = reversed(list(client.iter_messages(channel_username, limit=20)))
        for message in messages:

            message_date = message.date.replace(tzinfo=timezone.utc)
            if message_date < now - timedelta(hours=24):
                max_id_seen = message.id
                continue

            text = message.text or ""
            text_parts = split_multiple_offers(text)

            for single_offer_text in text_parts:
                product_link = find_product_link(single_offer_text)
                if not product_link:
                    continue

                asin, html_page, _ = resolve_and_extract_asin(product_link)
                if asin:
                    candidate_id = f"{channel_username}_{asin}"
                else:
                    candidate_id = f"{channel_username}_{message.id}"

                if candidate_id in processed_asins:
                    continue

                # --- ESTRAZIONE PREZZI (versione robusta) ---
                prezzi_scontati = re.findall(r'[Pp]rezzo\s*in\s*offerta\s*[:.]?\s*(\d+[.,]\d{2})', single_offer_text)
                prezzi_originali = re.findall(r'[Pp]rezzo\s*consigliato\s*[:.]?\s*(\d+[.,]\d{2})', single_offer_text)

                prezzo_scontato = None
                prezzo_originale = None

                if prezzi_scontati:
                    prezzo_scontato = prezzi_scontati[0]

                if prezzi_originali:
                    prezzo_originale = prezzi_originali[0]

                if prezzo_scontato is None or prezzo_originale is None:
                    all_prices = PRICE_RE.findall(single_offer_text)
                    if all_prices:
                        float_prices = sorted([float(p.replace(',', '.')) for p in all_prices])
                        if prezzo_scontato is None and len(float_prices) >= 1:
                            prezzo_scontato = str(float_prices[0]).replace('.', ',')
                        if prezzo_originale is None and len(float_prices) > 1:
                            prezzo_originale = str(float_prices[-1]).replace('.', ',')

                # Sanity check: se i prezzi sono invertiti, scambiali
                if prezzo_scontato and prezzo_originale:
                    try:
                        p_s = float(prezzo_scontato.replace(",", "."))
                        p_o = float(prezzo_originale.replace(",", "."))
                        if p_s >= p_o:
                            prezzo_scontato, prezzo_originale = prezzo_originale, prezzo_scontato
                    except ValueError:
                        pass

                if prezzo_scontato is None:
                    try:
                        scraped_price = extract_price(html_page)
                        if scraped_price:
                            prezzo_scontato = scraped_price
                    except:
                        pass

                title_cleaned = clean_title(single_offer_text)

                # --- Tentativo di approvazione automatica con HTML già scaricato ---
                auto_done = False
                if AUTO_APPROVAL_ENABLED:
                    try:
                        dati = _run_async(parse_offerta_da_testo(single_offer_text))
                        if not dati.get("prezzo_scontato") and prezzo_scontato:
                            dati["prezzo_scontato"] = float(str(prezzo_scontato).replace(",", "."))
                        if not dati.get("prezzo_pieno") and prezzo_originale:
                            dati["prezzo_pieno"] = float(str(prezzo_originale).replace(",", "."))
                        if not dati.get("titolo"):
                            dati["titolo"] = title_cleaned
                        if not dati.get("asin") and asin:
                            dati["asin"] = asin
                        if not dati.get("link_originale"):
                            dati["link_originale"] = product_link
                        dati = arricchisci_dati_da_html(dati, html_page)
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
                            append_product_row(product_row)
                            righe.append(product_row)
                            auto_done = True
                            requests.post(f"{BOT_API_URL}/sendMessage", data={
                                "chat_id": OWNER_CHAT_ID,
                                "text": f"🤖 Auto-approvata: {dati['titolo']}\n💰 {dati['prezzo_scontato_eur']}€ invece di {dati['prezzo_pieno_eur']}€ (−{dati['sconto_percent']}%)",
                            }, timeout=15)
                        else:
                            print(f"[auto] Non approvata ({candidate_id}): {motivi}")
                    except APIError:
                        raise
                    except Exception as e:
                        print(f"[auto] Errore pipeline: {type(e).__name__}")

                if auto_done:
                    processed_asins.append(candidate_id)
                    if len(processed_asins) > 50:
                        processed_asins = processed_asins[-50:]
                    set_state(processed_asin_key, ",".join(processed_asins))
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

                processed_asins.append(candidate_id)
                if len(processed_asins) > 50:
                    processed_asins = processed_asins[-50:]
                set_state(processed_asin_key, ",".join(processed_asins))

                offers_found_here += 1

            # Advance only after all offers in this message were handled.
            max_id_seen = message.id

    finally:
        if max_id_seen > last_id:
            set_state(last_id_key, str(max_id_seen))

    return offers_found_here


def main():
    total_offers_found = 0

    righe, _ = get_all_rows(fresh=True)
    failed_channels = []

    with TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH) as client:
        for channel in CHANNELS:
            try:
                offers_found = process_channel(client, channel, righe)
                total_offers_found += offers_found
            except Exception as e:
                print(f"Errore su {channel}: {type(e).__name__}: {e}")
                failed_channels.append(channel)

    if failed_channels:
        raise RuntimeError("Scansione incompleta: " + ", ".join(failed_channels))

    if total_offers_found == 0:
        requests.post(f"{BOT_API_URL}/sendMessage", data={
            "chat_id": OWNER_CHAT_ID,
            "text": "🔍 Scansione completata: nessuna nuova offerta trovata in tutti i canali."
        })


if __name__ == "__main__":
    main()
