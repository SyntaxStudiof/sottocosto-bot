"""Single publisher: GitHub Actions. Render is only a webhook/health service."""
import asyncio
import logging
import os
from datetime import datetime, timezone

from amazon_products import pick_next_product
from dedup_rules import date_utc, identity, publication_duplicate_reason
from config import DEDUP_ORE
from price_rules import parse_eur
from publication_rules import in_window, cooldown_ready, publisher_context
from telegram_poster import post_product
from sheet_client import mark_row, now_iso, get_state, set_state, get_settings, get_all_rows, set_states
from admin_rules import PAUSE_KEY, CONFIRM_PREFIX, paused, hidden_tokens, find_unique_row, can_confirm, parse_confirmation
from report_store import record_run, run_id

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("amazon_bot")
ULTIMA_PUBBLICAZIONE_KEY = "ultima_pubblicazione"


async def _send_and_record(product, sheet_ref):
    if not sheet_ref:
        raise RuntimeError("Riferimento foglio mancante")
    ws, row_number = sheet_ref
    # Reserve the publication slot before sending, even on ambiguous failure.
    set_state(ULTIMA_PUBBLICAZIONE_KEY, now_iso())
    mark_row(ws, row_number, stato="IN_PUBBLICAZIONE")
    try:
        await post_product(product)
        stamp = now_iso()
        mark_row(ws, row_number, stato="PUBBLICATO", extra_updates={"pubblicato_il": stamp})
        set_state(ULTIMA_PUBBLICAZIONE_KEY, stamp)
    except Exception as exc:
        log.error("Invio o conferma non riusciti (%s): verificare IN_PUBBLICAZIONE", type(exc).__name__)
        raise


def apply_confirmed_sends(settings):
    # The single publisher is the only process changing uncertain send states.
    pending = [(key, value) for key, value in settings.items()
               if key.startswith(CONFIRM_PREFIX) and value]
    if not pending:
        return False
    rows, ws = get_all_rows(fresh=True)
    for key, value in pending[:10]:
        row = find_unique_row(rows, key[len(CONFIRM_PREFIX):])
        dt = parse_confirmation(value)
        if row and can_confirm(row) and dt:
            # Confirmation time is conservative: it may postpone the next post.
            mark_row(ws, row["_row_number"], stato="PUBBLICATO", extra_updates={"pubblicato_il": dt.isoformat()})
        else:
            log.warning("Richiesta di conferma non applicabile")
        set_states({key: ""}, fresh=True)
    return True


async def pubblica_prodotto():
    if not publisher_context(os.environ):
        log.warning("Pubblicazione disabilitata fuori dal workflow main autorizzato")
        return False
    settings = get_settings(fresh=True)
    if apply_confirmed_sends(settings):
        # No new send in the run that reconciles a prior uncertain send.
        set_state(ULTIMA_PUBBLICAZIONE_KEY, now_iso())
        return False
    if paused(settings.get(PAUSE_KEY)):
        log.info("Pubblicazioni sospese dal proprietario")
        return False
    now = datetime.now(timezone.utc)
    if not in_window(now):
        log.info("Fuori fascia 08-22 Italia")
        return False
    last = get_state(ULTIMA_PUBBLICAZIONE_KEY, "", fresh=True)
    if not cooldown_ready(last, now):
        log.info("Intervallo minimo non trascorso o stato non valido")
        return False
    product, sheet_ref = pick_next_product()
    if product is None:
        log.info("Nessuna offerta idonea")
        return False
    # Recheck time and expiry after potentially slow Sheets calls.
    now = datetime.now(timezone.utc)
    expiry = date_utc(product.get("expires_at"))
    if not in_window(now) or expiry is None or expiry <= now:
        log.info("Finestra chiusa o offerta scaduta durante la selezione")
        return False
    settings = get_settings(fresh=True)
    if paused(settings.get(PAUSE_KEY)) or product.get("row_token") in hidden_tokens(settings):
        log.info("Invio annullato: pausa o esclusione amministrativa")
        return False
    # A second fresh read before sending: row moves, newly published duplicates
    # and uncertain sends must never bypass the queue's first decision.
    rows, ws = get_all_rows(fresh=True)
    row = find_unique_row(rows, product.get("row_token"))
    asin = identity(None, product.get("affiliate_link"))
    if (row is None or str(row.get("stato") or "").strip().upper() != "APPROVATO"
            or identity(row.get("ASIN"), row.get("link_affiliato")) != asin
            or row.get("link_affiliato", "").strip() != product["affiliate_link"]
            or parse_eur(row.get("prezzo")) != product["price"]
            or parse_eur(row.get("prezzo_originale")) != product["old_price"]
            or row.get("immagine_url", "").strip() != product["image_url"]
            or row.get("titolo", "").strip() != product["title"]
            or row.get("scade_il") != product["expires_at"]
            or publication_duplicate_reason(asin, product["price"], rows, hours=DEDUP_ORE)):
        log.info("Invio annullato: riga modificata o offerta già pubblicata")
        return False
    now = datetime.now(timezone.utc)
    if not in_window(now) or date_utc(row["scade_il"]) <= now:
        return False
    settings = get_settings(fresh=True)
    if paused(settings.get(PAUSE_KEY)) or product["row_token"] in hidden_tokens(settings):
        return False
    await _send_and_record(product, (ws, row["_row_number"]))
    log.info("Pubblicata una offerta: %s", product["title"])
    return True


async def main():
    if not publisher_context(os.environ):
        log.warning("Avvio non autorizzato; nessuna statistica scritta")
        return
    started, identifier = datetime.now(timezone.utc), run_id()
    counts = {"runs": 1}
    try:
        sent = await pubblica_prodotto()
        counts["sent" if sent else "skipped"] = 1
    except Exception as exc:
        counts["errors"] = 1
        raise RuntimeError("Pubblicazione non confermata: " + type(exc).__name__) from None
    finally:
        record_run("publish", started, identifier, counts)


if __name__ == "__main__":
    asyncio.run(main())
