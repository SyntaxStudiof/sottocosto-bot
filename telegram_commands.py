import re
import math
import json
import html as html_module
import requests
from datetime import datetime, timedelta, timezone
from bs4 import BeautifulSoup

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHANNEL_ID, AUTO_APPROVAL_ENABLED, AFFILIATE_TAG
from release_mode import MANUAL_STAGE
import editorial_drafts as editorial
import channel_discovery as discovery
import candidate_review as review
from security import is_product_url, is_amazon_image, fetch_product_page, is_asin, resolve_product_link
from urllib.parse import urlsplit
from offer_images import lookup_authorized_image
from price_rules import parse_eur, format_eur, discount_percent
from config import MIN_DISCOUNT_PERCENT, DEDUP_ORE
from dedup_rules import duplicate_reason, identity, date_utc
from publication_rules import ITALY
from offer_metadata import classify
from amazon_products import eligible_products
from admin_rules import PAUSE_KEY, MONITOR_KEY, HIDE_PREFIX, CONFIRM_PREFIX, paused, hidden_tokens, row_token, find_unique_row, page_items, can_hide, can_confirm, status
from telegram_poster import format_message
from report_rules import summarize, format_report, DISCARD_PREFIX
from source_rules import SOURCE_ENABLED, CHANNELS_PAUSED, SEEN_PREFIX, source_enabled, channels_enabled, source_candidates
from auto_approval import extract_asin
from sheet_client import get_state, set_state, delete_state, delete_states, get_state_json, set_state_json, append_product_row, get_all_rows, get_settings, set_states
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
    "prezzo_scontato": "Qual è il prezzo finale attuale verificato, senza condizioni non dichiarate? (es: 23,14)",
    "prezzo_pieno": "Qual è il prezzo di riferimento documentato? (es: 29,99). Non stimarlo.",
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
    data = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if reply_markup:
        data["reply_markup"] = reply_markup
    if parse_mode:
        data["parse_mode"] = parse_mode
    response = requests.post(f"{API_URL}/sendMessage", data=data, timeout=15)
    response.raise_for_status()
    if not response.json().get("ok"):
        raise RuntimeError("Telegram non ha confermato il messaggio")
    return response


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
    asin, final_url = resolve_product_link(link)
    return asin, "", final_url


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

def _button(label, data):
    return {"text": label, "callback_data": data}


def _menu(chat_id, text, buttons):
    return send_message(chat_id, text, reply_markup=json.dumps({"inline_keyboard": buttons}))


def handle_start(chat_id):
    if MANUAL_STAGE:
        _menu(chat_id, "SOTTOCOSTO | Amministrazione\n"
              "Modalità: MANUALE (fase 1)\n"
              "Pubblicazioni: DISABILITATE\n"
              "Monitor: DISABILITATO (commerciale)\n"
              "Ricerca prodotti: programmata, stato in Fonti offerte.\n"
              "Prezzi e foto disabilitati. Segnalazioni testuali temporanee senza affiliazione se destinazione Amazon non documentata.",
              [[_button("🔎 Prodotti individuati", "adm_discovery")],
               [_button("✍️ Nuova bozza", "menu_draft"), _button("🗓 Bozze", "draft_list_0")],
               [_button("➕ Aggiungi", "menu_aggiungi"), _button("📋 Coda", "adm_queue_0")],
               [_button("⚠ Invii incerti", "adm_uncertain_0"), _button("📦 Escluse", "adm_hidden_0")],
               [_button("📊 Statistiche", "adm_stats_1"), _button("📋 Riepilogo", "menu_recap")],
               [_button("🔎 Fonti offerte", "adm_sources"), _button("Stato invio testuale", "adm_text_status")],
               [_button("🔄 Aggiorna", "menu_back")]])
        return
    settings = get_settings(fresh=True)
    pub = paused(settings.get(PAUSE_KEY))
    mon = paused(settings.get(MONITOR_KEY))
    _menu(chat_id, "SOTTOCOSTO | Amministrazione\n"
          f"Pubblicazioni: {'IN PAUSA' if pub else 'ATTIVE'}\n"
          f"Monitor: {'IN PAUSA' if mon else 'ATTIVO'}",
          [[_button("➕ Aggiungi", "menu_aggiungi"), _button("📋 Coda", "adm_queue_0")],
           [_button("▶ Riprendi post" if pub else "⏸ Pausa post", "adm_pub_on" if pub else "adm_pub_off")],
           [_button("▶ Riprendi monitor" if mon else "⏸ Pausa monitor", "adm_mon_on" if mon else "adm_mon_off")],
           [_button("⚠ Invii incerti", "adm_uncertain_0"), _button("📦 Escluse", "adm_hidden_0")],
           [_button("📊 Statistiche", "adm_stats_1"), _button("📋 Riepilogo", "menu_recap")],
           [_button("🔎 Fonti offerte", "adm_sources")],
           [_button("🔄 Aggiorna", "menu_back")]])


def show_admin_list(chat_id, kind, page=0):
    rows, _ = get_all_rows(fresh=True)
    settings = get_settings(fresh=True)
    hidden = hidden_tokens(settings)
    if kind == "queue":
        items = eligible_products(rows, hidden=hidden)
    elif kind == "uncertain":
        items = [r for r in rows if status(r) == "IN_PUBBLICAZIONE"]
    else:
        items = [r for r in rows if row_token(r) in hidden and status(r) == "APPROVATO"]
    visible, page, last = page_items(items, page)
    text = f"{'Coda pubblicazioni' if kind == 'queue' else 'Invii da verificare' if kind == 'uncertain' else 'Offerte escluse'} · {len(items)}\nPagina {page + 1}/{last + 1}"
    buttons = []
    for i, row in enumerate(visible, 1):
        token = row_token(row)
        title = str(row.get("titolo") or "Senza titolo")[:90]
        text += f"\n\n{i}. {title}\n{row.get('prezzo', '?')} € · {status(row)}"
        if token and find_unique_row(rows, token):
            buttons.append([_button(f"{i}. Dettaglio", f"adm_view_{token}")])
    nav = []
    if page > 0:
        nav.append(_button("◀", f"adm_{kind}_{page - 1}"))
    if page < last:
        nav.append(_button("▶", f"adm_{kind}_{page + 1}"))
    if nav:
        buttons.append(nav)
    buttons.append([_button("🔙 Menu", "menu_back")])
    _menu(chat_id, text, buttons)


def admin_detail(chat_id, token):
    rows, _ = get_all_rows(fresh=True)
    row = find_unique_row(rows, token)
    if not row:
        send_message(chat_id, "Offerta non identificabile. Aggiorna la lista.")
        return
    settings = get_settings(fresh=True)
    text = (f"{row.get('titolo', '')}\nASIN: {row.get('ASIN', '')}\n"
            f"Stato: {status(row)}\nPrezzo: {row.get('prezzo', '')} €\n"
            f"Riferimento: {row.get('prezzo_originale', '')} €\n"
            f"Scadenza: {row.get('scade_il', '')}\n{row.get('link_affiliato', '')}")
    buttons = []
    if can_hide(row):
        is_hidden = token in hidden_tokens(settings)
        buttons.append([_button("Reincludi in coda" if is_hidden else "Escludi dalla coda",
                                f"adm_show_{token}" if is_hidden else f"adm_hide_{token}")])
        buttons.append([_button("Anteprima post", f"adm_preview_{token}")])
    elif can_confirm(row):
        if settings.get(CONFIRM_PREFIX + token):
            text += ("\nConferma registrata; elaborazione sospesa in fase 1." if MANUAL_STAGE
                     else "\nConferma in attesa del workflow.")
        else:
            buttons.append([_button("Ho verificato: già pubblicato", f"adm_check_{token}")])
    buttons.append([_button("🔙 Menu", "menu_back")])
    _menu(chat_id, text[:3500], buttons)


def show_statistics(chat_id, days=1):
    rows, _ = get_all_rows(fresh=True)
    settings = get_settings(fresh=True)
    report = summarize(rows, settings, datetime.now(timezone.utc), days)
    _menu(chat_id, format_report(report),
          [[_button("Oggi", "adm_stats_1"), _button("Ultimi 7 giorni", "adm_stats_7")],
           [_button("🔙 Menu", "menu_back")]])


def show_sources(chat_id):
    settings = get_settings(fresh=True)
    independent = source_enabled(settings)
    third_party = channels_enabled(settings)
    records = source_candidates(settings, min_discount=MIN_DISCOUNT_PERCENT)
    reservations = sum(1 for r in records if settings.get(SEEN_PREFIX + r["id"]) == "reserved")
    if MANUAL_STAGE:
        now = datetime.now(timezone.utc)
        source_lines = []
        for channel in discovery.CHANNELS:
            if not discovery.selected(settings, channel, now):
                label = "ESCLUSA"
            elif discovery.permission(settings, channel, now):
                label = "PERMESSO REGISTRATO"
            elif settings.get(discovery.PIN_PREFIX + channel.lower()):
                label = "PUBBLICO VERIFICATO"
            else:
                label = "DA VERIFICARE"
            source_lines.append("@" + channel + ": " + label)
        try:
            count = len(discovery.load_inbox(settings, now))
        except (TypeError, ValueError, KeyError):
            count = None
        _menu(chat_id, "Fonti offerte | Modalità manuale\n"
              "Importazione automatica: DISABILITATA\n"
              "Monitoraggio commerciale: DISABILITATO\n"
              f"Ricerca ASIN pubblici: {'IN PAUSA' if discovery.discovery_paused(settings) else 'OGNI 30 MINUTI'}\n"
              "Finestra di freschezza: ultimi 45 minuti dalla pubblicazione.\n"
              f"Record validi presenti: {len(records)}\n"
              f"Notifiche da verificare: {reservations}\n"
              f"Candidati da fonti pubbliche: {count if count is not None else 'da verificare'}\n\n"
              + "\n".join(source_lines) + "\n\n"
              "Ricerca limitata ai link di prodotto nei canali pubblici selezionati. Nessun prezzo, immagine o post copiato. "
              "Nessun collegamento live ad Amazon.",
              [[_button("📋 Prodotti individuati", "adm_discovery")],
               [_button("Riprendi ricerca ASIN" if discovery.discovery_paused(settings) else "Sospendi ricerca ASIN",
                        "adm_discovery_on" if discovery.discovery_paused(settings) else "adm_discovery_off")],
               [_button("🔙 Menu", "menu_back")]])
        return
    _menu(chat_id, "Fonti offerte\n"
          f"Importazione dati autorizzati: {'ATTIVA' if independent else 'DISATTIVA'}\n"
          f"Canali terzi: {'ATTIVI' if third_party else 'IN PAUSA'}\n"
          f"Record validi presenti: {len(records)}\n"
          f"Notifiche da verificare: {reservations}\n"
          "L'importazione legge Config; non è un collegamento live ad Amazon.",
          [[_button("Disattiva importazione" if independent else "Attiva importazione",
                    "adm_source_off" if independent else "adm_source_on")],
           [_button("Sospendi canali terzi" if third_party else "Riprendi canali terzi",
                    "adm_channels_off" if third_party else "adm_channels_on")],
           [_button("🔙 Menu", "menu_back")]])


def candidate_items():
    now = datetime.now(timezone.utc)
    settings = get_settings(fresh=True)
    inbox = discovery.load_inbox(settings, now)
    facts = review.available_facts(settings, now)
    existing = {r["asin"] for r in editorial.drafts(settings, AFFILIATE_TAG)}
    return review.review_items(inbox, facts, existing)


def show_candidate_review(chat_id, page=0):
    try:
        items = candidate_items()
    except (OSError, TypeError, ValueError, KeyError):
        send_message(chat_id, "Archivio candidati da verificare.")
        return
    identified = sum(item["fact"] is not None for item in items)
    visible, page, last = page_items(items, page)
    lines = [f"Prodotti individuati · {len(items)}",
             f"Identificati tramite riscontri esterni: {identified}",
             f"Da identificare: {len(items)-identified}",
             f"Pagina {page+1}/{last+1}",
             "Più recenti prima · solo ultimi 45 minuti dalla pubblicazione.",
             "Anteprime private: nessun prezzo o sconto verificato."]
    buttons = []
    for index, item in enumerate(visible, 1):
        label = item["fact"]["title"] if item["fact"] else item["asin"]
        state = "BOZZA ESISTENTE" if item["draft"] else ("TESTO PREPARATO" if item["fact"] else "DA IDENTIFICARE")
        stamp = date_utc(item.get("published_at"))
        age = max(0, int((datetime.now(timezone.utc)-stamp).total_seconds()//60)) if stamp else None
        lines.append(f"\n{index}. {label}\n{state}" + (f" · pubblicato {age} min fa" if age is not None else ""))
        buttons.append([_button(f"{index}. Apri", "adm_candidate_" + item["asin"])])
    nav = []
    if page > 0:
        nav.append(_button("◀", f"adm_review_{page-1}"))
    if page < last:
        nav.append(_button("▶", f"adm_review_{page+1}"))
    if nav:
        buttons.append(nav)
    buttons.append([_button("🔙 Fonti", "adm_sources")])
    _menu(chat_id, "\n".join(lines), buttons)


def show_candidate_card(chat_id, asin):
    try:
        item = next((r for r in candidate_items() if r["asin"] == asin), None)
    except (OSError, TypeError, ValueError, KeyError):
        item = None
    if item is None:
        send_message(chat_id, "Candidato non disponibile o scaduto.")
        return
    link = "https://www.amazon.it/dp/" + asin
    content = review.preview(item)
    if content:
        text = ("ANTEPRIMA EDITORIALE PRIVATA — NON PUBBLICATA\n"
                + item["fact"].get("basis", "Riscontro esterno preliminare; controllare la variante Amazon.") + "\n\n"
                + content + "\n\nFonti del riscontro:\n" + "\n".join(item["fact"]["sources"])
                + "\n\nNessun prezzo, disponibilità, immagine o sconto verificato. "
                "Link neutro. Usa SiteStripe solo per una destinazione ammessa.")
    else:
        text = "PRODOTTO DA IDENTIFICARE\n" + asin + "\n" + link + "\nNessun testo generato: mancano riscontri sufficienti."
    buttons = [[{"text": "Apri prodotto Amazon", "url": link}]]
    if item["draft"]:
        buttons.append([_button("Apri bozza esistente", "draft_view_" + asin)])
    buttons.append([_button("🔙 Prodotti", "adm_discovery")])
    _menu(chat_id, text, buttons)


def handle_admin_callback(chat_id, data):
    if data == "adm_text_status":
        from text_publisher import destination, eligible, neutral_eligible, NEUTRAL_PAUSE, SENT_PREFIX
        settings = get_settings(fresh=True)
        now = datetime.now(timezone.utc)
        approval = destination(settings, now)
        rows, _ = get_all_rows(fresh=True)
        ready = len(eligible(settings, rows, now, AFFILIATE_TAG))
        sent = sum(1 for key, value in settings.items() if key.startswith(SENT_PREFIX) and value)
        _menu(chat_id, "Pubblicazione testuale\n"
              + ("Destinazione affiliata documentata: verifica tecnica a ogni invio.\n" if approval else "Modalità temporanea senza affiliazione: " + ("IN PAUSA\n" if paused(settings.get(NEUTRAL_PAUSE)) else "PROGRAMMATA\n"))
              + f"Bozze affiliate fresche idonee: {ready}\nSegnalazioni neutre idonee: {len(neutral_eligible(settings, rows, now))}\nTentativi registrati: {sent}\n"
              "Nessun prezzo o immagine; non sono offerte verificate. Un ASIN già pubblicato non viene ripetuto.",
              [[_button("Riprendi segnalazioni neutre" if paused(settings.get(NEUTRAL_PAUSE)) else "Sospendi segnalazioni neutre", "adm_neutral_on" if paused(settings.get(NEUTRAL_PAUSE)) else "adm_neutral_off")], [_button("🔙 Menu", "menu_back")]])
        return
    if data in ("adm_neutral_on", "adm_neutral_off"):
        from text_publisher import NEUTRAL_PAUSE
        set_states({NEUTRAL_PAUSE: "1" if data.endswith("_off") else "0"}, fresh=True)
        handle_admin_callback(chat_id, "adm_text_status")
        return
    if data == "adm_sources":
        show_sources(chat_id)
        return
    if data in ("adm_discovery_on", "adm_discovery_off"):
        set_states({discovery.PAUSE: "1" if data.endswith("_off") else "0"}, fresh=True)
        show_sources(chat_id)
        return
    if data == "adm_discovery" or re.fullmatch(r"adm_review_\d{1,6}", data):
        show_candidate_review(chat_id, int(data.rsplit("_", 1)[-1]) if data.startswith("adm_review_") else 0)
        return
    match_review = re.fullmatch(r"adm_candidate_([A-Z0-9]{10})", data)
    if match_review:
        show_candidate_card(chat_id, match_review.group(1))
        return
    source_actions = {"adm_source_on": (SOURCE_ENABLED, "1"), "adm_source_off": (SOURCE_ENABLED, "0"),
                      "adm_channels_on": (CHANNELS_PAUSED, "0"), "adm_channels_off": (CHANNELS_PAUSED, "1")}
    if data in source_actions:
        if MANUAL_STAGE:
            send_message(chat_id, "Fonti automatiche disabilitate in fase 1. Nessuna modifica effettuata.")
            show_sources(chat_id)
            return
        key, value = source_actions[data]
        set_states({key: value}, fresh=True)
        show_sources(chat_id)
        return
    if data in ("adm_stats_1", "adm_stats_7"):
        show_statistics(chat_id, int(data[-1]))
        return
    toggles = {"adm_pub_on": (PAUSE_KEY, "0"), "adm_pub_off": (PAUSE_KEY, "1"),
               "adm_mon_on": (MONITOR_KEY, "0"), "adm_mon_off": (MONITOR_KEY, "1")}
    if data in toggles:
        if MANUAL_STAGE:
            send_message(chat_id, "Automazioni disabilitate in fase 1. Nessuna modifica effettuata.")
            handle_start(chat_id)
            return
        key, value = toggles[data]
        set_states({key: value}, fresh=True)
        send_message(chat_id, "Impostazione salvata. Un'operazione già in corso potrebbe terminare.")
        handle_start(chat_id)
        return
    match = re.fullmatch(r"adm_(queue|uncertain|hidden)_(\d{1,6})", data)
    if match:
        show_admin_list(chat_id, match.group(1), int(match.group(2)))
        return
    match = re.fullmatch(r"adm_(view|hide|show|preview|check|confirm)_([a-f0-9]{24})", data)
    if not match:
        send_message(chat_id, "Comando non valido.")
        return
    action, token = match.groups()
    if action == "view":
        admin_detail(chat_id, token)
        return
    rows, _ = get_all_rows(fresh=True)
    row = find_unique_row(rows, token)
    if not row:
        send_message(chat_id, "Offerta non identificabile.")
        return
    if action in ("hide", "show") and can_hide(row):
        set_states({HIDE_PREFIX + token: "1" if action == "hide" else "0"}, fresh=True)
        send_message(chat_id, "Preferenza salvata. Il prossimo controllo la applicherà; un invio già in corso non può essere annullato.")
    elif action == "preview" and can_hide(row):
        try:
            preview = format_message({"title": row.get("titolo"), "price": row.get("prezzo"),
                                      "old_price": row.get("prezzo_originale"),
                                      "affiliate_link": row.get("link_affiliato")})
        except ValueError:
            send_message(chat_id, "Offerta non valida per l'anteprima.")
            return
        send_message(chat_id, "<b>ANTEPRIMA PRIVATA — NON PUBBLICATA</b>\n\n" + preview, parse_mode="HTML")
        return
    elif action == "check" and can_confirm(row):
        _menu(chat_id, "Conferma solo se hai verificato sul canale che questa specifica offerta è stata effettivamente pubblicata. Non verrà reinviata.",
              [[_button("Confermo: presente sul canale", f"adm_confirm_{token}")],
               [_button("Annulla", f"adm_view_{token}")]])
        return
    elif action == "confirm" and can_confirm(row):
        settings = get_settings(fresh=True)
        if not settings.get(CONFIRM_PREFIX + token):
            set_states({CONFIRM_PREFIX + token: datetime.now(timezone.utc).isoformat()}, fresh=True)
        send_message(chat_id, ("Conferma registrata; elaborazione sospesa in fase 1. Nessun nuovo post." if MANUAL_STAGE
                               else "Conferma registrata. Il workflow aggiornerà lo stato; non verrà inviato un nuovo post."))
    else:
        send_message(chat_id, "Stato cambiato: azione non disponibile.")
    admin_detail(chat_id, token)


def _ora_italiana(dt_utc):
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    return dt_utc.astimezone(ITALY)


def show_recap(chat_id):
    try:
        righe, _ = get_all_rows(fresh=True)
        now = datetime.now(timezone.utc)
        coda = eligible_products(righe, now=now, hidden=hidden_tokens(get_settings(fresh=True)))
        uncertain = sum(str(r.get("stato") or "").strip().upper() == "IN_PUBBLICAZIONE" for r in righe)

        keyboard = {
            "inline_keyboard": [[
                {"text": "🔄 Aggiorna", "callback_data": "menu_refresh"},
                {"text": "🔙 Menu", "callback_data": "menu_back"},
            ]]
        }

        if not coda:
            send_message(
                chat_id,
                f"📭 <b>Coda idonea vuota</b>\nInvii da verificare: {uncertain}.",
                reply_markup=json.dumps(keyboard),
                parse_mode="HTML",
            )
            return

        parti = []
        parti.append("📋 <b>CODA PUBBLICAZIONI</b>")
        parti.append("")
        parti.append(f"✅ Idonee: <b>{len(coda)}</b> · Invii da verificare: {uncertain}")
        parti.append("")
        parti.append("⏭ <b>Prossime uscite:</b>")

        for i, r in enumerate(coda[:5], 1):
            titolo = html_module.escape((r.get("titolo") or "Senza titolo").strip()[:70])
            prezzo = html_module.escape(str(r.get("prezzo", "?")))
            sconto = str(discount_percent(r.get("prezzo"), r.get("prezzo_originale")))
            try:
                scade_it = _ora_italiana(
                    datetime.fromisoformat((r.get("scade_il") or "").replace("Z", "+00:00"))
                )
                scade_fmt = scade_it.strftime("%d/%m ore %H:%M")
            except Exception:
                scade_fmt = "—"
            parti.append("")
            categoria = html_module.escape(classify(r.get("titolo")))
            parti.append(f"<b>{i}.</b> {titolo} · {categoria}")
            expiry = date_utc(r.get("scade_il"))
            urgent = " · ⏳ Priorità" if expiry and expiry - now <= timedelta(hours=1) else ""
            parti.append(f"💰 {prezzo} € · −{sconto}% · ⏰ {scade_fmt}{urgent}")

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
        send_message(chat_id, "❌ Errore nel recupero della coda. Riprova.")


def handle_menu_aggiungi(chat_id):
    if get_state_json(_pending_key(chat_id)):
        send_message(chat_id, "Completa o annulla prima la modifica in corso con /annulla.")
        return
    set_state_json(_pending_key(chat_id), {"waiting_for_link": True})
    send_message(chat_id, "🔗 Mandami il link Amazon dell'offerta:")


def handle_pending_link(chat_id, text):
    state = get_state_json(_pending_key(chat_id))
    if state.get("waiting_for_link"):
        if not is_product_url(text.strip()):
            send_message(chat_id, "Mandami un link Amazon.it valido oppure usa /annulla.")
            return True
        delete_state(_pending_key(chat_id))
        handle_aggiungi(chat_id, text)
        if not get_state_json(_pending_key(chat_id)):
            set_state_json(_pending_key(chat_id), {"waiting_for_link": True})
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

    if not is_asin(asin) or identity(None, link) != asin or not is_product_url(link) or not is_amazon_image(immagine):
        send_message(chat_id, "❌ Dati prodotto non validi. Ricomincia con /aggiungi.")
        delete_state(_pending_key(chat_id))
        return

    if not isinstance(titolo, str) or not 6 <= len(titolo.strip()) <= 200 or any(ord(c) < 32 for c in titolo):
        state["queue"] = ["titolo"]
        set_state_json(_pending_key(chat_id), state)
        send_message(chat_id, "Titolo non valido: inserisci da 6 a 200 caratteri su una riga.")
        return
    prezzo_scontato_f = parse_eur(prezzo_scontato)
    prezzo_pieno_f = parse_eur(prezzo_pieno)
    sconto_percento = discount_percent(prezzo_scontato_f, prezzo_pieno_f)
    if sconto_percento is None or sconto_percento < MIN_DISCOUNT_PERCENT:
        state["queue"] = ["prezzo_scontato", "prezzo_pieno"]
        set_state_json(_pending_key(chat_id), state)
        send_message(chat_id, f"❌ Prezzi non validi o sconto inferiore al {MIN_DISCOUNT_PERCENT}%. Verifica entrambi oppure usa /annulla.")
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
        if not already_saved:
            expires = now + timedelta(hours=6)
            if expires <= datetime.now(timezone.utc):
                send_message(chat_id, "Bozza scaduta: verifica nuovamente i prezzi con /annulla e /aggiungi.")
                return
            if state.get("fonte") == "fonte_autorizzata":
                source_expiry = date_utc(state.get("source_expiry"))
                if not source_expiry or source_expiry <= datetime.now(timezone.utc):
                    send_message(chat_id, "Record fonte scaduto. Usa /annulla e attendi un nuovo dato.")
                    return
                expires = min(expires, source_expiry)
            reason = duplicate_reason(identity(asin, link), prezzo_scontato_f, righe, hours=DEDUP_ORE)
            if reason:
                state["queue"] = ["prezzo_scontato", "prezzo_pieno"]
                set_state_json(_pending_key(chat_id), state)
                send_message(chat_id, "⚠️ " + reason + ". Correggi i prezzi o usa /annulla.")
                ask_next(chat_id)
                return
            append_product_row({
                "titolo": titolo,
                "prezzo": format_eur(prezzo_scontato_f),
                "prezzo_originale": format_eur(prezzo_pieno_f),
                "sconto_percento": sconto_percento,
                "link_affiliato": link,
                "immagine_url": immagine,
                "ASIN": asin,
                "fonte": state.get("fonte", "manuale"),
                "stato": "APPROVATO",
                "aggiunto_il": stamp,
                "scade_il": expires.isoformat(),
                "pubblicato_il": "",
            })
        candidate_id = state.get("candidate_id")
        if candidate_id:
            delete_states([f"pending_candidate_{campo}_{candidate_id}" for campo in ("link", "testo", "prezzo_scontato", "prezzo_originale", "creato_il", "fonte", "source_expiry")])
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
    titolo = ""  # Owner supplies title; no unauthorized page extraction.
    immagine = lookup_authorized_image(asin) or ""
    link_con_tag = f"https://www.amazon.it/dp/{asin}?tag={AFFILIATE_TAG}"
    # Manual link entry requires owner-confirmed price data. No page-price guessing.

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

    if current_field == "titolo" and (not 6 <= len(value) <= 200 or any(ord(c) < 32 for c in value)):
        send_message(chat_id, "Inserisci un titolo da 6 a 200 caratteri su una sola riga.")
        return True

    if current_field in ("prezzo_scontato", "prezzo_pieno"):
        number = parse_eur(value)
        if number is None:
            send_message(chat_id, "Inserisci un importo positivo in euro con al massimo due decimali, es. 23,14.")
            return True
        value = format_eur(number)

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


def draft_help(chat_id):
    send_message(chat_id, "BOZZA EDITORIALE PRIVATA — SENZA API\n"
                 "Crea un link completo con SiteStripe, poi invia un unico messaggio così:\n\n"
                 "/bozza\n"
                 "Link completo SiteStripe del prodotto\n"
                 "Titolo originale del prodotto\n"
                 "Una breve descrizione originale e utile al lettore\n"
                 "GG/MM/AAAA HH:MM (facoltativo; ora italiana)\n\n"
                 "Non indicare prezzi, sconti o disponibilità. Nessuna immagine obbligatoria. "
                 "La data serve a organizzare le bozze: non programma un invio pubblico. "
                 "Prima di usare il testo verifica che la destinazione sia ammessa da Amazon.")


def handle_draft(chat_id, raw):
    if not raw.strip():
        draft_help(chat_id)
        return
    try:
        record = editorial.make_draft(raw, AFFILIATE_TAG)
    except ValueError as exc:
        send_message(chat_id, str(exc))
        return
    settings = get_settings(fresh=True)
    key = editorial.PREFIX + record["asin"]
    if settings.get(key):
        send_message(chat_id, "Esiste già una bozza per questo prodotto. Aprila da Bozze o eliminala prima di ricrearla.")
        return
    if sum(bool(value) for k, value in settings.items() if k.startswith(editorial.PREFIX)) >= editorial.MAX_DRAFTS:
        send_message(chat_id, "Archivio pieno: elimina una bozza non più necessaria.")
        return
    set_states({key: json.dumps(record, ensure_ascii=False)}, fresh=True)
    show_draft(chat_id, record["asin"])


def show_drafts(chat_id, page=0):
    records = editorial.drafts(get_settings(fresh=True), AFFILIATE_TAG)
    visible, page, last = page_items(records, page)
    now = datetime.now(timezone.utc)
    lines = [f"Bozze editoriali private · {len(records)}", f"Pagina {page + 1}/{last + 1}",
             "Date in ora italiana. Nessuna pubblicazione automatica. Promemoria privato mattutino se ci sono bozze da rivedere."]
    buttons = []
    for index, record in enumerate(visible, 1):
        due = datetime.fromisoformat(record["planned_at"]) <= now
        lines.append(f"\n{index}. {record['title']}\n{editorial.local_label(record)} · {'DA RIVEDERE' if due else 'PIANIFICATA'}")
        buttons.append([_button(f"{index}. Apri bozza", "draft_view_" + record["asin"])])
    nav = []
    if page > 0:
        nav.append(_button("◀", f"draft_list_{page - 1}"))
    if page < last:
        nav.append(_button("▶", f"draft_list_{page + 1}"))
    if nav:
        buttons.append(nav)
    buttons.extend([[_button("✍️ Nuova bozza", "menu_draft")], [_button("🔙 Menu", "menu_back")]])
    _menu(chat_id, "\n".join(lines), buttons)


def show_draft(chat_id, asin):
    key = editorial.PREFIX + asin
    record = editorial.read_draft(key, get_settings(fresh=True).get(key, ""), AFFILIATE_TAG)
    if record is None:
        send_message(chat_id, "Bozza non disponibile.")
        return
    _menu(chat_id, "ANTEPRIMA PRIVATA — NON PUBBLICATA\n"
          f"Data prevista (Italia): {editorial.local_label(record)}\n"
          "Rivedi testo e destinazione ammessa prima di usare il contenuto.\n\n"
          + editorial.preview(record),
          [[_button("Elimina bozza", "draft_askdelete_" + asin)],
           [_button("🗓 Bozze", "draft_list_0"), _button("🔙 Menu", "menu_back")]])


def handle_draft_callback(chat_id, data):
    page = re.fullmatch(r"draft_list_(\d{1,6})", data)
    if page:
        show_drafts(chat_id, int(page.group(1)))
        return
    match = re.fullmatch(r"draft_(view|askdelete|delete)_([A-Z0-9]{10})", data)
    if not match:
        send_message(chat_id, "Azione bozza non valida.")
        return
    action, asin = match.groups()
    if action == "view":
        show_draft(chat_id, asin)
    elif action == "askdelete":
        _menu(chat_id, "Eliminare definitivamente questa bozza privata? Le offerte e lo storico non cambiano.",
              [[_button("Conferma eliminazione", "draft_delete_" + asin)],
               [_button("Annulla", "draft_view_" + asin)]])
    else:
        set_states({editorial.PREFIX + asin: ""}, fresh=True)
        show_drafts(chat_id)


def handle_callback_query(callback_query):
    callback_id = callback_query["id"]
    data = callback_query.get("data", "")
    chat_id = callback_query["message"]["chat"]["id"]
    message_id = callback_query["message"]["message_id"]

    if not isinstance(data, str):
        return
    if data.startswith("adm_"):
        answer_callback(callback_id)
        handle_admin_callback(chat_id, data)
        return

    if data == "menu_draft" or data.startswith("draft_"):
        answer_callback(callback_id)
        if data == "menu_draft":
            draft_help(chat_id)
        else:
            handle_draft_callback(chat_id, data)
        return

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
        if MANUAL_STAGE:
            answer_callback(callback_id, "Vecchie proposte sospese. Crea una nuova bozza con /bozza.")
            return
        candidate_id = data[len("approva_"):]
        if not re.fullmatch(r"[A-Za-z0-9_]{1,56}", candidate_id):
            answer_callback(callback_id, "Candidato non valido.")
            return
        settings = get_settings(fresh=True)
        link = settings.get(f"pending_candidate_link_{candidate_id}", "")
        titolo = get_state(f"pending_candidate_testo_{candidate_id}", "")
        prezzo_scontato_str = get_state(f"pending_candidate_prezzo_scontato_{candidate_id}", "")
        prezzo_pieno_str = get_state(f"pending_candidate_prezzo_originale_{candidate_id}", "")

        if not link:
            answer_callback(callback_id, "Candidato non trovato o già gestito.")
            return

        source = settings.get(f"pending_candidate_fonte_{candidate_id}") or "canale_terzo"
        source_expiry = settings.get(f"pending_candidate_source_expiry_{candidate_id}", "")
        if source == "fonte_autorizzata" and (not date_utc(source_expiry) or date_utc(source_expiry) <= datetime.now(timezone.utc)):
            answer_callback(callback_id, "Record fonte scaduto: serve un nuovo dato autorizzato.")
            return
        prezzo_scontato = parse_eur(prezzo_scontato_str)
        prezzo_pieno = parse_eur(prezzo_pieno_str)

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

        # A manual approval confirms current and reference prices explicitly.
        # Do not silently accept old or ambiguously reported values.
        queue.extend(["prezzo_scontato", "prezzo_pieno"])

        set_state_json(_pending_key(chat_id), {
            "candidate_id": candidate_id,
            "fonte": source,
            "source_expiry": source_expiry,
            "link": link_con_tag,
            "titolo": titolo_finale,
            "immagine": immagine_url,
            "asin": asin,
            "prezzo_scontato": format_eur(prezzo_scontato) or "",
            "prezzo_pieno": format_eur(prezzo_pieno) or "",
            "queue": queue,
        })
        answer_callback(callback_id, "Completa i dati mancanti.")
        ask_next(chat_id)

    elif data.startswith("scarta_"):
        candidate_id = data[len("scarta_"):]
        if not re.fullmatch(r"[A-Za-z0-9_]{1,56}", candidate_id):
            answer_callback(callback_id, "Candidato non valido.")
            return
        settings = get_settings(fresh=True)
        if not settings.get(f"pending_candidate_link_{candidate_id}"):
            answer_callback(callback_id, "Candidato già gestito.")
            return
        if get_state_json(_pending_key(chat_id)).get("candidate_id") == candidate_id:
            delete_state(_pending_key(chat_id))
        updates = {f"pending_candidate_{campo}_{candidate_id}": "" for campo in ("link", "testo", "prezzo_scontato", "prezzo_originale", "creato_il", "fonte", "source_expiry")}
        key = DISCARD_PREFIX + candidate_id
        updates[key] = settings.get(key) or datetime.now(timezone.utc).isoformat()
        set_states(updates, fresh=True)
        answer_callback(callback_id, "Scartato.")
        edit_message(chat_id, message_id, "❌ Scartato.")
