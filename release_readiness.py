"""Authenticated release handshake; no credential or business data returned."""
import hashlib
import hmac
import os

RELEASE_MARKER = "sottocosto-hardening-stage1-v2"
TARGET_URL = "https://sottocosto-bot.onrender.com"
WEBHOOK_PATH = "/webhook"
SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"


def proof(secret, label, value):
    if not isinstance(secret, str) or not secret or not isinstance(value, str) or not value:
        return ""
    return hmac.new(secret.encode(), (label + ":" + value).encode(), hashlib.sha256).hexdigest()


def configuration_checks(payload, secret, owner_id, env=None):
    env = os.environ if env is None else env
    if not isinstance(payload, dict):
        payload = {}
    checks = {}
    for label, value in (("owner", owner_id), ("sheet", env.get("GOOGLE_SHEET_ID", "")),
                         ("channel", env.get("TELEGRAM_CHANNEL_ID", ""))):
        # Normalize accidental whitespace without changing the identifier.
        expected = proof(secret, label, value.strip())
        supplied = payload.get(label)
        checks[label] = bool(expected and isinstance(supplied, str) and
                             len(supplied) == 64 and supplied.isascii() and
                             hmac.compare_digest(expected, supplied))
        if label == "owner":
            checks[label] = checks[label] and value.isascii() and value.isdigit()
    return checks


def configuration_matches(payload, secret, owner_id, env=None):
    return all(configuration_checks(payload, secret, owner_id, env).values())


def handshake_payload(secret, env):
    values = {"owner": env.get("TELEGRAM_OWNER_CHAT_ID", ""),
              "sheet": env.get("GOOGLE_SHEET_ID", ""),
              "channel": env.get("TELEGRAM_CHANNEL_ID", "")}
    if not all(values.values()):
        raise ValueError("Configurazione incompleta")
    return {label: proof(secret, label, value.strip()) for label, value in values.items()}


def canonical_channel(token, channel):
    """Resolve only through Telegram; do not log raw identifiers or responses."""
    import requests
    if not token or not channel or not channel.strip():
        raise ValueError("Missing channel")
    response = requests.post(
        f"https://api.telegram.org/bot{token}/getChat",
        json={"chat_id": channel.strip()}, timeout=12, allow_redirects=False)
    if response.status_code != 200:
        raise ValueError("Channel lookup failed")
    data = response.json()
    chat = data.get("result", {})
    if not data.get("ok") or chat.get("type") != "channel" or type(chat.get("id")) is not int:
        raise ValueError("Channel not verified")
    return str(chat["id"])
