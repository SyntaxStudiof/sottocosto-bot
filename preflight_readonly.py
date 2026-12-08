"""Read-only production compatibility checks; never log IDs, secrets or rows."""
import hashlib
import json
import os
import re
import sys

import requests
import gspread
from google.oauth2.service_account import Credentials

EXPECTED_WEBHOOK = "https://sottocosto-bot.onrender.com/webhook"
REQUIRED_COLUMNS = {
    "titolo", "prezzo", "prezzo_originale", "sconto_percento",
    "link_affiliato", "immagine_url", "ASIN", "fonte", "stato",
    "aggiunto_il", "scade_il", "pubblicato_il",
}
REQUIRED_KEYS = (
    "TELEGRAM_BOT_TOKEN", "TELEGRAM_OWNER_CHAT_ID", "TELEGRAM_CHANNEL_ID",
    "GOOGLE_SHEET_ID", "GOOGLE_SERVICE_ACCOUNT_JSON", "TELEGRAM_API_ID",
    "TELEGRAM_API_HASH", "TELEGRAM_SESSION_STRING", "GROQ_API_KEY",
)
FAILED = []


def result(label, passed, blocking=True):
    print(f"{'PASS' if passed else 'FAIL' if blocking else 'WARN'} {label}", flush=True)
    if not passed and blocking:
        FAILED.append(label)


def telegram(method, params=None):
    if method not in {"getMe", "getWebhookInfo", "getChat", "getChatMember"}:
        raise ValueError("Read-only method required")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    # No redirects: do not forward token-bearing request to another host.
    resp = requests.get(f"https://api.telegram.org/bot{token}/{method}",
                        params=params, timeout=12, allow_redirects=False)
    if resp.status_code != 200:
        raise RuntimeError("Telegram read failed")
    data = resp.json()
    if not data.get("ok"):
        raise RuntimeError("Telegram read not confirmed")
    return data["result"]


def check_telegram():
    try:
        bot = telegram("getMe")
        result("Telegram bot token accepted", bool(bot.get("is_bot")))
    except Exception:
        result("Telegram bot token accepted", False)
        return
    try:
        owner = os.environ.get("TELEGRAM_OWNER_CHAT_ID", "")
        valid = bool(re.fullmatch(r"[1-9][0-9]{0,19}", owner))
        result("Owner ID is numeric and positive", valid)
        if valid:
            chat = telegram("getChat", {"chat_id": owner})
            result("Existing owner ID resolves to a private chat",
                   chat.get("type") == "private" and str(chat.get("id")) == owner)
    except Exception:
        result("Existing owner ID resolves to a private chat", False)
    try:
        channel = os.environ.get("TELEGRAM_CHANNEL_ID", "")
        chat = telegram("getChat", {"chat_id": channel})
        result("Configured destination is a channel", chat.get("type") == "channel")
        member = telegram("getChatMember", {"chat_id": channel, "user_id": bot["id"]})
        result("Bot can post to configured channel",
               member.get("status") == "creator" or
               (member.get("status") == "administrator" and member.get("can_post_messages") is True))
    except Exception:
        result("Configured destination and posting permissions readable", False)
    try:
        hook = telegram("getWebhookInfo")
        result("Webhook uses expected existing Render URL", hook.get("url") == EXPECTED_WEBHOOK)
        result("Webhook has no queued updates", hook.get("pending_update_count") == 0, blocking=False)
        result("Webhook already uses a single connection", hook.get("max_connections") == 1, blocking=False)
        # Telegram does not reveal the secret_token in getWebhookInfo.
        print("INFO Webhook secret cannot be verified by getWebhookInfo")
    except Exception:
        result("Webhook information readable", False)


def check_sheets():
    try:
        creds = Credentials.from_service_account_info(
            json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"]),
            scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
        )
        client = gspread.authorize(creds)
        client.set_timeout(15)
        sheet = client.open_by_key(os.environ["GOOGLE_SHEET_ID"])
        result("Google Sheets read-only access", True)
        result("Production sheet matches verified backup source",
               hashlib.sha256(sheet.id.encode()).hexdigest() ==
               "c1ad13a5c080dea6050c57d5fdc1fbf4af17111c6870c5e8b29ff17529c8d79c")
    except Exception:
        result("Google Sheets read-only access", False)
        return
    try:
        header = sheet.worksheet("Foglio1").row_values(1)
        result("Products schema includes every required column",
               REQUIRED_COLUMNS.issubset(header) and len(header) == len(set(header)))
    except Exception:
        result("Products schema readable", False)
    try:
        header = sheet.worksheet("Config").row_values(1)
        result("Config schema compatible", header[:2] == ["chiave", "valore"])
    except Exception:
        result("Config schema readable", False)


def main():
    for key in REQUIRED_KEYS:
        result("Existing GitHub secret " + key, bool(os.environ.get(key, "").strip()))
    result("Optional Groq model configured", bool(os.environ.get("GROQ_MODEL", "").strip()), blocking=False)
    check_telegram()
    check_sheets()
    print("INFO No production writes, messages, registrations, backups or deployments performed")
    print("INFO Presence of Groq and Telethon keys does not verify API access")
    print("INFO Render secret values and Google Sheets write permissions remain unverified")
    print(f"SUMMARY {len(FAILED)} blocking checks failed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
