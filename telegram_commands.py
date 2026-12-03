import re
import math
import json
import html as html_module
import requests
from datetime import datetime, timedelta, timezone
from bs4 import BeautifulSoup

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHANNEL_ID, AUTO_APPROVAL_ENABLED, AFFILIATE_TAG
from security import is_product_url, is_amazon_image, fetch_product_page, is_asin
from urllib.parse import urlsplit
from offer_images import lookup_authorized_image
from auto_approval import extract_asin
from sheet_client import get_state, set_state, delete_state, delete_states, get_state_json, set_state_json, append_product_row, get_all_rows
from auto_approval import arricchisci_dati, valida_offerta, prodotti_recenti_dal_foglio

API_URL = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "it-IT,it;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


PROMPTS = {
    "titolo": "Non sono riuscito a recuperare il titolo, potresti scriverlo?",
    "immagine": "Mandami il link HTTPS dell’immagine del prodotto, solo se hai il diritto di pubblicarla. /annulla per interrompere.",
    "prezzo_scontato": "Qual è il prezzo scontato? (es: 23.14)",
    "prezzo_pieno": "Qual è il prezzo pieno originale? (es: 29.99)",
}


def add_affiliate_tag(url):
    if "tag=" in url:
        url = re.sub(r"tag=[^&]+", f"tag={AFFILIATE_TAG}", url)
    else:
        separator = "&" if "?" in url else "?"
        url = f"{url}{separator}tag={AFFILIATE_TAG}"
    return url


def _immagine_alta_qualita(url):
    if not url:
        return url
    return re.sub(r'\._[A-Za-z0-9_,]+_\.', '.', url)


def send_message(chat_id, text, reply_markup=None, parse_mode=None):
    data = {"chat_id": chat_id, "text": text}
    if reply_markup:
        data["reply_markup"] = reply_markup
    if parse_mode:
        data["parse_mode"] = parse_mode
    return requests.post(f"{API_URL}/sendMessage", data=data, timeout=15)


def answer_callback(callback_id, text=""):
    requests.post(f"{API_URL}/answerCallbackQuery", data={
        "callback_query_id": callback_id,
        "text": text,
    }, timeout=15)


def edit_message(chat_id, message_id, text):
    requests.post(f"{API_URL}/editMessageText", data={
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
    }, timeout=15)


def delete_message(chat_id, message_id):
    try:
        requests.post(f"{API_URL}/deleteMessage", data={
            "chat_id": chat_id,
            "message_id": message_id,
        }, timeout=10)
    except Exception:
        pass


def resolve_and_extract_asin(link):
    final_url, html = fetch_product_page(link, headers=HEADERS, timeout=20)
    match = re.search(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})(?:/|$)", urlsplit(final_url).path, re.ASCII)
    asin = match.group(1) if match else ""
    return asin, html, final_url


def extract_title(html):
    soup = BeautifulSoup(html, 'html.parser')

    if soup.find('form', {'action': '/errors/validateCaptcha'}):
        return ""

    titolo = ""
    h1_tag = soup.find('h1', id='title')
    if h1_tag:
        titolo = h1_tag.get_text(strip=True)
        titolo = re.sub(r'\s*[–|-]\s*Amazon\.(it|com|co\.uk)$', '', titolo, flags=re.IGNORECASE)
        return titolo.strip()

    og_title = soup.find('meta', property='og:title')
    if og_title and og_title.get('content'):
        titolo = og_title['content']
        titolo = re.sub(r'\s*[–|-]\s*Amazon\.(it|com|co\.uk)$', '', titolo, flags=re.IGNORECASE)
        return titolo.strip()

    tw_title = soup.find('meta', attrs={'name': 'twitter:title'})
    if tw_title and tw_title.get('content'):
        titolo = tw_title['content']
        titolo = re.sub(r'\s*[–|-]\s*Amazon\.(it|com|co\.uk)$', '', titolo, flags=re.IGNORECASE)
        return titolo.strip()

    title_tag = soup.find('title')
    if title_tag:
        titolo = title_tag.get_text(strip=True)
        titolo = re.sub(r'\s*:\s*Amazon\.it$', '', titolo, flags=re.IGNORECASE)
        titolo = re.sub(r'\s*[–|-]\s*Amazon\.(it|com|co\.uk)$', '', titolo, flags=re.IGNORECASE)
        return titolo.strip()

    return ""


def extract_image(html):
    soup = BeautifulSoup(html, 'html.parser')

    if soup.find('form', {'action': '/errors/validateCaptcha'}):
        return ""

    main_img = soup.find('img', id='landingImage')
    if main_img and main_img.get('src'):
        return _immagine_alta_qualita(main_img['src'])

    old_hires = soup.find('img', attrs={'data-old-hires': True})
    if old_hires and old_hires.get('data-old-hires'):
        return _immagine_alta_qualita(old_hires['data-old-hires'])

    dynamic_img = soup.find('img', attrs={'data-a-dynamic-image': True})
    if dynamic_img:
        raw = dynamic_img['data-a-dynamic-image']
        try:
            data = json.loads(html_module.unescape(raw))
            if data:
                return _immagine_alta_qualita(list(data.keys())[0])
        except Exception:
            pass

    og_image = soup.find('meta', property='og:image')
    if og_image and og_image.get('content'):
        return _immagine_alta_qualita(og_image['content'])

    tw_image = soup.find('meta', attrs={'name': 'twitter:image'})
    if tw_image and tw_image.get('content'):
        return _immagine_alta_qualita(tw_image['content'])

    return ""


def extract_price(html):
    match = re.search(r'<span class="a-price-whole">(\d+[.,]?\d*)</span>', html)
    if match:
        return match.group(1).replace(".", ",")
    return None


def extract_price_pieno(html):
    patterns = [
        r'<span class="a-price a-text-price"[^>]*>\s*<span class="a-offscreen">[^€]*€\s*(\d+[.,]\d{2})',
        r'(?:Prezzo consigliato|Prezzo precedente|List price|Prezzo pieno)[:\s]*€?\s*(\d+[.,]\d{2})',
        r'a-text-price[^>]*>€\s*(\d+[.,]\d{2})<',
    ]
    for p in patterns:
        m = re.search(p, html, re.IGNORECASE)
        if m:
            return m.group(1).replace(".", ",")
    return None


def _pending_key(chat_id):
    return f"pending_{chat_id}"


# ================= MENU CON PULSANTI =================

def handle_start(chat_id):
    keyboard = {
        "inline_keyboard": [[
            {"text": "➕ Aggiungi offerta", "callback_data": "menu_aggiungi"},
            {"text": "📋 Coda pubblicazioni", "callback_data": "menu_recap"},
        ]]
    }
    send_message(chat_id, "👋 Cosa vuoi fare?", reply_markup=json.dumps(keyboard))


def _ora_italiana(dt_utc):
    return dt_utc + timedelta(hours=2)


def show_recap(chat_id):
    try:
        righe, _ = get_all_rows()
        now = datetime.now(timezone.utc)

        coda = []
        for r in righe:
            stato = (r.get("stato") or "").strip().upper()
            if stato not in ("NUOVO", "APPROVATO"):
                continue
            scade = (r.get("scade_il") or "").strip()
            if scade:
                try:
                    if datetime.fromisoformat(scade.replace("Z", "+00:00")) < now:
                        continue
                except Exception:
                    pass
            coda.append(r)

        keyboard = {
            "inline_keyboard": [[
                {"text": "🔄 Aggiorna", "callback_data": "menu_refresh"},
                {"text": "🔙 Menu", "callback_data": "menu_back"},
            ]]
        }

        if not coda:
            send_message(
                chat_id,
                "📭 <b>Coda vuota</b>\nNessuna offerta in attesa di pubblicazione.",
                reply_markup=json.dumps(keyboard),
                parse_mode="HTML",
            )
            return

        def sort_key(r):
            try:
                return datetime.fromisoformat((r.get("aggiunto_il") or "").replace("Z", "+00:00"))
            except Exception:
                return datetime.max.replace(tzinfo=timezone.utc)

        coda.sort(key=sort_key)

        approvate = sum(1 for r in coda if (r.get("stato") or "").strip().upper() == "APPROVATO")
        nuove = len(coda) - approvate

        parti = []
        parti.append("📋 <b>CODA PUBBLICAZIONI</b>")
        parti.append("")
        parti.append(f"✅ Pronte: <b>{len(coda)}</b>   (approvate {approvate} · nuove {nuove})")
        parti.append("")
        parti.append("⏭ <b>Prossime uscite:</b>")

        for i, r in enumerate(coda[:5], 1):
            titolo = html_module.escape((r.get("titolo") or "Senza titolo").strip()[:70])
            prezzo = html_module.escape(str(r.get("prezzo", "?")))
            sconto = html_module.escape(str(r.get("sconto_percento", "?")))
            try:
                scade_it = _ora_italiana(
                    datetime.fromisoformat((r.get("scade_il") or "").replace("Z", "+00:00"))
                )
                scade_fmt = scade_it.strftime("%d/%m ore %H:%M")
            except Exception:
                scade_fmt = "—"
            parti.append("")
            parti.append(f"<b>{i}.</b> {titolo}")
            parti.append(f"💰 {prezzo} € · −{sconto}% · ⏰ {scade_fmt}")

        if len(coda) > 5:
            parti.append("")
            parti.append(f"<i>…e altre {len(coda) - 5} in coda.</i>")

        send_message(
            chat_id,
            "\n".join(parti),
            reply_markup=json.dumps(keyboard),
            parse_mode="HTML",
        )

    except Exception as e:
        send_message(chat_id, f"❌ Errore nel recupero della coda: {str(e)[:100]}")


def handle_menu_aggiungi(chat_id):
    if get_state_json(_pending_key(chat_id)):
        send_message(chat_id, "Completa o annulla prima la modifica in corso con /annulla.")
        return
    set_state_json(_pending_key(chat_id), {"waiting_for_link": True})
    send_message(chat_id, "🔗 Mandami il link Amazon dell'offerta:")


def handle_pending_link(chat_id, text):
    state = get_state_json(_pending_key(chat_id))
    if state.get("waiting_for_link"):
        delete_state(_pending_key(chat_id))
        handle_aggiungi(chat_id, text)
        return True
    return False


# ================= FINE MENU =================


def ask_next(chat_id):
    state = get_state_json(_pending_key(chat_id))
    queue = state.get("queue", [])
    if not queue:
        finalize(chat_id)
        return
    next_field = queue[0]
    send_message(chat_id, PROMPTS[next_field])


def finalize(chat_id):
    state = get_state_json(_pending_key(chat_id))
    link = state.get("link", "")
    titolo = state.get("titolo", "")
    immagine = state.get("immagine", "")
    asin = state.get("asin", "")
    prezzo_scontato = state.get("prezzo_scontato", "")
    prezzo_pieno = state.get("prezzo_pieno", "")

    if not is_asin(asin) or not is_product_url(link) or not is_amazon_image(immagine):
        send_message(chat_id, "❌ Dati prodotto non validi. Ricomincia con /aggiungi.")
        delete_state(_pending_key(chat_id))
        return

    try:
        prezzo_scontato_f = float(str(prezzo_scontato).replace(",", "."))
        prezzo_pieno_f = float(str(prezzo_pieno).replace(",", "."))
        if not (math.isfinite(prezzo_scontato_f) and math.isfinite(prezzo_pieno_f) and 0 < prezzo_scontato_f < prezzo_pieno_f):
            raise ValueError("Prezzi non validi")
    except ValueError:
        state["queue"] = ["prezzo_scontato", "prezzo_pieno"]
        set_state_json(_pending_key(chat_id), state)
        send_message(chat_id, "❌ Prezzi non validi. Inserisci di nuovo entrambi.")
        ask_next(chat_id)
        return

    # Keep a stable timestamp as an idempotency marker across manual retries.
    # This reduces duplicates if Sheets committed a write but the response failed.
    stamp = state.get("save_timestamp")
    if not stamp:
        stamp = datetime.now(timezone.utc).isoformat()
        state["save_timestamp"] = stamp
        set_state_json(_pending_key(chat_id), state)

    try:
        now = datetime.fromisoformat(stamp)
        righe, _ = get_all_rows(fresh=True)
        already_saved = any(
            row.get("ASIN") == asin and row.get("aggiunto_il") == stamp
            for row in righe
        )
        sconto_percento = round((1 - prezzo_scontato_f / prezzo_pieno_f) * 100)
        if not already_saved:
            append_product_row({
                "titolo": titolo,
                "prezzo": str(prezzo_scontato_f).replace(".", ","),
                "prezzo_originale": str(prezzo_pieno_f).replace(".", ","),
                "sconto_percento": sconto_percento,
                "link_affiliato": link,
                "immagine_url": immagine,
                "ASIN": asin,
                "fonte": state.get("fonte", "manuale"),
                "stato": "APPROVATO",
                "aggiunto_il": stamp,
                "scade_il": (now + timedelta(hours=6)).isoformat(),
                "pubblicato_il": "",
            })
        candidate_id = state.get("candidate_id")
        if candidate_id:
            delete_states([f"pending_candidate_{campo}_{candidate_id}" for campo in ("link", "testo", "prezzo_scontato", "prezzo_originale", "creato_il")])
        delete_state(_pending_key(chat_id))
    except Exception:
        send_message(chat_id, "❌ Salvataggio non confermato. I dati restano disponibili: /riprova verifica prima se l'offerta esiste già.")
        return

    # A Telegram notification failure must not turn a saved offer into a retry.
    send_message(chat_id, f"✅ Aggiunto e approvato: {titolo}\nSconto: {sconto_percento}%")


def handle_aggiungi(chat_id, args):
    if get_state_json(_pending_key(chat_id)):
        send_message(chat_id, "Completa o annulla prima la modifica in corso con /annulla.")
        return
    link = args.strip()
    if not is_product_url(link):
        send_message(chat_id, "Mandami un link Amazon valido dopo /aggiungi")
        return

    try:
        asin, html, final_url = resolve_and_extract_asin(link)
    except (ValueError, requests.RequestException):
        send_message(chat_id, "❌ Non riesco a verificare il link Amazon.it. Riprova con il link diretto del prodotto.")
        return
    if not is_asin(asin):
        send_message(chat_id, "❌ Link prodotto Amazon.it non valido.")
        return
    titolo = extract_title(html)
    immagine = lookup_authorized_image(asin) or ""
    prezzo_scontato = extract_price(html)
    prezzo_pieno = extract_price_pieno(html)
    link_con_tag = f"https://www.amazon.it/dp/{asin}?tag={AFFILIATE_TAG}"

    # --- Tentativo di auto-completamento e approvazione ---
    if AUTO_APPROVAL_ENABLED and asin:
        try:
            dati = {
                "titolo": titolo or None,
                "prezzo_scontato": float(str(prezzo_scontato).replace(",", ".")) if prezzo_scontato else None,
                "prezzo_pieno": float(str(prezzo_pieno).replace(",", ".")) if prezzo_pieno else None,
                "sconto_percent": None,
                "asin": asin,
                "immagine_url": immagine or None,
                "link_originale": final_url,
            }
            dati = arricchisci_dati(dati)
            righe, _ = get_all_rows()
            ok, motivi = valida_offerta(dati, prodotti_recenti_dal_foglio(righe))
            if ok:
                now = datetime.now(timezone.utc)
                append_product_row({
                    "titolo": dati["titolo"],
                    "prezzo": dati["prezzo_scontato_eur"],
                    "prezzo_originale": dati["prezzo_pieno_eur"],
                    "sconto_percento": dati["sconto_percent"],
                    "link_affiliato": dati["link_affiliato"],
                    "immagine_url": dati["immagine_url"],
                    "ASIN": dati["asin"],
                    "fonte": "manuale",
                    "stato": "APPROVATO",
                    "aggiunto_il": now.isoformat(),
                    "scade_il": (now + timedelta(hours=6)).isoformat(),
                    "pubblicato_il": "",
                })
                send_message(chat_id, f"🤖 Aggiunto automaticamente: {dati['titolo']}\n💰 {dati['prezzo_scontato_eur']}€ invece di {dati['prezzo_pieno_eur']}€ (−{dati['sconto_percent']}%)")
                return
            else:
                send_message(chat_id, "ℹ️ Dati incompleti, procedo con le domande: " + "; ".join(motivi))
        except Exception as e:
            send_message(chat_id, f"⚠️ Auto-completamento non riuscito, procedo con le domande.")

    # --- Flusso interattivo esistente (fallback) ---
    queue = []
    if not titolo:
        queue.append("titolo")
    if not immagine:
        queue.append("immagine")
    queue.append("prezzo_scontato")
    queue.append("prezzo_pieno")

    state = {
        "link": link_con_tag,
        "titolo": titolo,
        "immagine": immagine,
        "asin": asin,
        "prezzo_scontato": "",
        "prezzo_pieno": "",
        "queue": queue,
    }
    set_state_json(_pending_key(chat_id), state)

    trovati = []
    if titolo:
        trovati.append(f"📦 {titolo}")
    if immagine:
        trovati.append("🖼 immagine trovata")
    if trovati:
        send_message(chat_id, "\n".join(trovati))

    ask_next(chat_id)


def handle_cancel(chat_id):
    delete_state(_pending_key(chat_id))
    send_message(chat_id, "Modifica annullata. Le proposte monitorate restano disponibili.")


def handle_retry(chat_id):
    state = get_state_json(_pending_key(chat_id))
    if state and not state.get("waiting_for_link"):
        ask_next(chat_id)
    else:
        send_message(chat_id, "Nessuna offerta da riprendere.")


def handle_pending_reply(chat_id, text):
    state = get_state_json(_pending_key(chat_id))
    queue = state.get("queue", [])
    if not queue:
        return False

    current_field = queue[0]
    value = text.strip()

    if current_field in ("prezzo_scontato", "prezzo_pieno"):
        try:
            number = float(value.replace(",", "."))
            if not math.isfinite(number) or number <= 0:
                raise ValueError("Prezzo non valido")
        except ValueError:
            send_message(chat_id, "Deve essere un numero, es: 23.14. Riprova:")
            return True

    if current_field == "immagine" and not is_amazon_image(value):
        send_message(chat_id, "Usa un URL HTTPS di un CDN Amazon e solo se autorizzato per questo prodotto.")
        return True

    state[current_field] = value
    state["queue"] = queue[1:]
    set_state_json(_pending_key(chat_id), state)

    if state["queue"]:
        ask_next(chat_id)
    else:
        finalize(chat_id)

    return True


def handle_callback_query(callback_query):
    callback_id = callback_query["id"]
    data = callback_query.get("data", "")
    chat_id = callback_query["message"]["chat"]["id"]
    message_id = callback_query["message"]["message_id"]

    # --- PULSANTI MENU ---
    if data == "menu_aggiungi":
        answer_callback(callback_id)
        handle_menu_aggiungi(chat_id)
        return

    if data == "menu_recap":
        answer_callback(callback_id)
        show_recap(chat_id)
        return

    if data == "menu_refresh":
        answer_callback(callback_id)
        delete_message(chat_id, message_id)
        show_recap(chat_id)
        return

    if data == "menu_back":
        answer_callback(callback_id)
        delete_message(chat_id, message_id)
        handle_start(chat_id)
        return

    # --- FLUSSO ESISTENTE: Approva/Scarta offerte monitorate ---
    if data.startswith("approva_"):
        candidate_id = data[len("approva_"):]
        link = get_state(f"pending_candidate_link_{candidate_id}", "")
        titolo = get_state(f"pending_candidate_testo_{candidate_id}", "")
        prezzo_scontato_str = get_state(f"pending_candidate_prezzo_scontato_{candidate_id}", "")
        prezzo_pieno_str = get_state(f"pending_candidate_prezzo_originale_{candidate_id}", "")

        if not link:
            answer_callback(callback_id, "Candidato non trovato o già gestito.")
            return

        prezzo_scontato = None
        prezzo_pieno = None
        try:
            if prezzo_scontato_str:
                prezzo_scontato = float(prezzo_scontato_str.replace(",", "."))
            if prezzo_pieno_str:
                prezzo_pieno = float(prezzo_pieno_str.replace(",", "."))
        except ValueError:
            answer_callback(callback_id, "Errore nel formato dei prezzi.")
            return

        # A missing image must never discard the proposal. Keep the candidate
        # and carry over its known data into the owner-only editing flow.
        current = get_state_json(_pending_key(chat_id))
        if current:
            if current.get("candidate_id") == candidate_id:
                answer_callback(callback_id, "Offerta già in modifica.")
                ask_next(chat_id)
            else:
                answer_callback(callback_id, "Completa o annulla prima l'offerta in modifica.")
            return

        asin = extract_asin(link)
        if not is_asin(asin):
            try:
                asin, _, _ = resolve_and_extract_asin(link)
            except (ValueError, requests.RequestException):
                answer_callback(callback_id, "Link Amazon non verificabile.")
                return
        if not is_asin(asin):
            answer_callback(callback_id, "Prodotto Amazon non valido.")
            return

        immagine_url = lookup_authorized_image(asin) or ""
        link_con_tag = f"https://www.amazon.it/dp/{asin}?tag={AFFILIATE_TAG}"
        titolo_finale = titolo or ""
        queue = []
        if not titolo_finale:
            queue.append("titolo")
        if not immagine_url:
            queue.append("immagine")

        # Ask again if a price is missing, invalid or the proposal is old.
        try:
            created = datetime.fromisoformat(get_state(f"pending_candidate_creato_il_{candidate_id}", ""))
            recent = timedelta(0) <= datetime.now(timezone.utc) - created < timedelta(hours=6)
        except (ValueError, TypeError):
            recent = False
        valid_prices = (
            prezzo_scontato is not None and prezzo_pieno is not None
            and math.isfinite(prezzo_scontato) and math.isfinite(prezzo_pieno)
            and 0 < prezzo_scontato < prezzo_pieno
        )
        if not recent or not valid_prices:
            queue.extend(["prezzo_scontato", "prezzo_pieno"])

        set_state_json(_pending_key(chat_id), {
            "candidate_id": candidate_id,
            "fonte": "canale_terzo",
            "link": link_con_tag,
            "titolo": titolo_finale,
            "immagine": immagine_url,
            "asin": asin,
            "prezzo_scontato": prezzo_scontato if valid_prices else "",
            "prezzo_pieno": prezzo_pieno if valid_prices else "",
            "queue": queue,
        })
        answer_callback(callback_id, "Completa i dati mancanti.")
        ask_next(chat_id)

    elif data.startswith("scarta_"):
        candidate_id = data[len("scarta_"):]
        if get_state_json(_pending_key(chat_id)).get("candidate_id") == candidate_id:
            delete_state(_pending_key(chat_id))
        delete_states([f"pending_candidate_{campo}_{candidate_id}" for campo in ("link", "testo", "prezzo_scontato", "prezzo_originale", "creato_il")])
        answer_callback(callback_id, "Scartato.")
        edit_message(chat_id, message_id, "❌ Scartato.")
