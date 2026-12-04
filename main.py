"""Single publisher: GitHub Actions. Render is only a webhook/health service."""
import asyncio
import logging
import os
from datetime import datetime, timezone

from amazon_products import pick_next_product
from dedup_rules import date_utc
from publication_rules import in_window, cooldown_ready, publisher_context
from telegram_poster import post_product
from sheet_client import mark_row, now_iso, get_state, set_state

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
    except Exception:
        log.exception("Invio o conferma non riusciti: verificare IN_PUBBLICAZIONE")
        raise


async def pubblica_prodotto():
    if not publisher_context(os.environ):
        log.warning("Pubblicazione disabilitata fuori dal workflow main autorizzato")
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
    await _send_and_record(product, sheet_ref)
    log.info("Pubblicata una offerta: %s", product["title"])
    return True


async def main():
    await pubblica_prodotto()


if __name__ == "__main__":
    asyncio.run(main())
