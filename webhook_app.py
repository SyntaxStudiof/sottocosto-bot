import os
import logging
import threading

import requests
from flask import Flask, request

from config import TELEGRAM_BOT_TOKEN
from security import owner_update, valid_webhook_secret
from webhook_guard import expected_secret, reserve_update, JOURNAL_KEY
from release_readiness import RELEASE_MARKER, SECRET_HEADER, configuration_checks, canonical_channel, proof
from sheet_client import get_state, set_states
from telegram_commands import (
    handle_aggiungi,
    handle_pending_reply,
    handle_callback_query,
    handle_start,
    handle_pending_link,
    handle_cancel,
    handle_retry,
    show_statistics,
    handle_draft,
    show_drafts,
    show_candidate_review,
)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 256 * 1024

OWNER_CHAT_ID = os.environ.get("TELEGRAM_OWNER_CHAT_ID", "")
log = logging.getLogger(__name__)
_UPDATE_LOCK = threading.Lock()


def _notify_owner_error(err_text):
    """Manda l'errore in chat invece di lasciarlo sparire nei log di Render."""
    if not OWNER_CHAT_ID or not TELEGRAM_BOT_TOKEN:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            data={"chat_id": OWNER_CHAT_ID, "text": f"⚠️ Errore nel webhook:\n{err_text[:1500]}"},
            timeout=5,
        )
    except Exception:
        pass


def _dispatch(update):
    if "callback_query" in update:
        handle_callback_query(update["callback_query"])
        return
    message = update["message"]
    text = message.get("text") or ""
    if not isinstance(text, str) or not text:
        return
    chat_id = message["chat"]["id"]
    if text in ("/start", "/menu"):
        handle_start(chat_id)
    elif text == "/statistiche":
        show_statistics(chat_id)
    elif text == "/prepara":
        show_candidate_review(chat_id)
    elif text == "/bozze":
        show_drafts(chat_id)
    elif text == "/bozza" or text.startswith("/bozza ") or text.startswith("/bozza\n"):
        handle_draft(chat_id, text[len("/bozza"):].strip())
    elif text == "/annulla":
        handle_cancel(chat_id)
    elif text == "/riprova":
        handle_retry(chat_id)
    elif text == "/aggiungi" or text.startswith("/aggiungi "):
        handle_aggiungi(chat_id, text[len("/aggiungi"):].strip())
    elif text.startswith("/"):
        return  # Unknown commands must not become a title, price or link.
    elif not handle_pending_link(chat_id, text):
        handle_pending_reply(chat_id, text)


@app.route("/webhook", methods=["POST"])
def webhook():
    if not valid_webhook_secret(expected_secret(os.environ), request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")):
        return "", 403
    update = request.get_json(silent=True)
    if not owner_update(update, OWNER_CHAT_ID):
        return "", 200
    if type(update.get("update_id")) is not int or update["update_id"] < 0:
        return "", 400
    # Deploy with one Render worker and Telegram max_connections=1.
    with _UPDATE_LOCK:
        try:
            journal = reserve_update(get_state(JOURNAL_KEY, fresh=True), update["update_id"])
            if journal is None:
                return "", 200
            set_states({JOURNAL_KEY: journal}, fresh=True)
        except Exception as exc:
            log.warning("Impossibile riservare update (%s)", type(exc).__name__)
            return "", 503
        try:
            _dispatch(update)
        except Exception as exc:
            # Never emit raw exception text, request URLs, tracebacks or tokens.
            log.error("Gestione update non confermata (%s)", type(exc).__name__)
            _notify_owner_error("Operazione non confermata. Controlla lo stato e usa /riprova se appropriato.")
    return "", 200


@app.route("/release-ready", methods=["POST"])
def release_ready():
    # Does not touch Sheets, Telegram or the replay journal.
    secret = expected_secret(os.environ)
    if not valid_webhook_secret(secret, request.headers.get(SECRET_HEADER, "")):
        return "", 403
    payload = request.get_json(silent=True)
    checks = configuration_checks(payload, secret, OWNER_CHAT_ID)
    if not checks["owner"] or not checks["sheet"]:
        return {"release": RELEASE_MARKER, "checks": checks}, 409
    # Channel is not used by Render's administrative-only stage 1.
    # Resolve both representations when raw configuration differs; actual
    # disagreement must block later publication, not private administration.
    if not checks["channel"]:
        import hmac
        try:
            canonical = canonical_channel(TELEGRAM_BOT_TOKEN, os.environ.get("TELEGRAM_CHANNEL_ID", ""))
            supplied = payload.get("channel_canonical", "")
            checks["channel"] = bool(isinstance(supplied, str) and supplied.isascii() and
                                     hmac.compare_digest(proof(secret, "channel_canonical", canonical), supplied))
        except Exception:
            checks["channel"] = False
    return {"release": RELEASE_MARKER, "checks": checks}, 200


@app.route("/")
def health():
    # Public health check must never send Telegram posts or modify Sheets.
    return "Bot attivo", 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
