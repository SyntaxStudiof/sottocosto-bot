import re
import random
from datetime import datetime, timezone

from config import MIN_DISCOUNT_PERCENT, DEDUP_ORE
from dedup_rules import identity, duplicate_reason
from price_rules import parse_eur, discount_percent
from security import is_product_url, is_amazon_image
from sheet_client import get_all_rows, mark_row, now_iso


def _immagine_alta_qualita(url):
    """Toglie il codice di 'dimensione piccola' che Amazon mette nei link
    delle immagini (es. "._AC_SX300_"), così Telegram carica la versione
    grande e nitida invece di quella sgranata. Fatto anche qui come rete
    di sicurezza, nel caso nel foglio ci sia già un link piccolo salvato."""
    if not url:
        return url
    return re.sub(r'\._[A-Za-z0-9_,]+_\.', '.', url)


def _is_valid(row):
    stato = row.get("stato", "").strip().upper()
    if stato != "APPROVATO":
        return False
    scade_il = row.get("scade_il", "").strip()
    if not scade_il:
        return False
    if scade_il:
        try:
            scadenza = datetime.fromisoformat(scade_il)
            if scadenza.tzinfo is None:
                scadenza = scadenza.replace(tzinfo=timezone.utc)
            if scadenza < datetime.now(timezone.utc):
                return False
        except ValueError:
            return False  # invalid expiry must not permit publication
    return True


def _data_aggiunta(row):
    """Legge la colonna 'aggiunto_il' e la trasforma in una data leggibile
    da Python, così possiamo ordinare i prodotti dal più vecchio al più nuovo.
    Se la data manca o è scritta male, la mettiamo in fondo alla lista
    (così non blocca la pubblicazione degli altri prodotti)."""
    valore = row.get("aggiunto_il", "").strip()
    if not valore:
        return datetime.max.replace(tzinfo=timezone.utc)
    try:
        data = datetime.fromisoformat(valore)
        if data.tzinfo is None:
            data = data.replace(tzinfo=timezone.utc)
        return data
    except ValueError:
        return datetime.max.replace(tzinfo=timezone.utc)


def pick_next_product(min_discount=MIN_DISCOUNT_PERCENT):
    rows, ws = get_all_rows(fresh=True)
    candidates = {}
    for row in rows:
        if not row.get("titolo"):
            continue

        # --- CONTROLLO FONDAMENTALE: Salta le offerte senza immagine ---
        if not is_amazon_image(row.get("immagine_url", "").strip()) or not is_product_url(row.get("link_affiliato", "").strip()):
            continue

        sconto = discount_percent(row.get("prezzo"), row.get("prezzo_originale"))
        if sconto is None or sconto < min_discount:
            continue
        if not _is_valid(row):
            continue

        asin = identity(row.get("ASIN"), row.get("link_affiliato"))
        if not asin or duplicate_reason(asin, row.get("prezzo"), rows, hours=DEDUP_ORE, include_queue=False):
            continue
        previous = candidates.get(asin)
        if previous is None or (parse_eur(row["prezzo"]), _data_aggiunta(row)) < (parse_eur(previous["prezzo"]), _data_aggiunta(previous)):
            candidates[asin] = row

    if not candidates:
        return None, None

    # --- SCELTA DEL PRODOTTO: il più vecchio (aggiunto_il) va pubblicato per primo ---
    chosen = min(candidates.values(), key=_data_aggiunta)

    product = {
        "title": chosen.get("titolo", "").strip(),
        "price": parse_eur(chosen.get("prezzo")),
        "old_price": parse_eur(chosen.get("prezzo_originale")),
        "discount_percent": discount_percent(chosen.get("prezzo"), chosen.get("prezzo_originale")),
        "image_url": chosen.get("immagine_url", "").strip(),
        "affiliate_link": chosen.get("link_affiliato", "").strip(),
    }
    return product, (ws, chosen["_row_number"])
