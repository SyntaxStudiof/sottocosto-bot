"""Authenticated release handshake; no credential or business data returned."""
import hashlib
import hmac
import os

RELEASE_MARKER = "sottocosto-hardening-stage1-v1"
TARGET_URL = "https://sottocosto-bot.onrender.com"
WEBHOOK_PATH = "/webhook"
SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"


def proof(secret, label, value):
    if not isinstance(secret, str) or not secret or not isinstance(value, str) or not value:
        return ""
    return hmac.new(secret.encode(), (label + ":" + value).encode(), hashlib.sha256).hexdigest()


def configuration_matches(payload, secret, owner_id, env=None):
    env = os.environ if env is None else env
    if not isinstance(payload, dict) or not owner_id.isascii() or not owner_id.isdigit():
        return False
    for label, value in (("owner", owner_id), ("sheet", env.get("GOOGLE_SHEET_ID", "")),
                         ("channel", env.get("TELEGRAM_CHANNEL_ID", ""))):
        expected = proof(secret, label, value)
        supplied = payload.get(label)
        if not expected or not isinstance(supplied, str) or len(supplied) != 64:
            return False
        if not supplied.isascii() or not hmac.compare_digest(expected, supplied):
            return False
    return True


def handshake_payload(secret, env):
    values = {"owner": env.get("TELEGRAM_OWNER_CHAT_ID", ""),
              "sheet": env.get("GOOGLE_SHEET_ID", ""),
              "channel": env.get("TELEGRAM_CHANNEL_ID", "")}
    if not all(values.values()):
        raise ValueError("Configurazione incompleta")
    return {label: proof(secret, label, value) for label, value in values.items()}
