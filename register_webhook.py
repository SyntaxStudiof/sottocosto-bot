"""Explicit release-only helper: reuse current webhook URL and existing credentials."""
import os
from urllib.parse import urlsplit
import requests
from webhook_guard import expected_secret
from security import valid_webhook_secret


def register():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    secret = expected_secret(os.environ)
    if not token or not valid_webhook_secret(secret, secret):
        raise RuntimeError("Credenziali webhook non valide")
    base = f"https://api.telegram.org/bot{token}"
    try:
        info = requests.get(base + "/getWebhookInfo", timeout=15)
        info.raise_for_status()
        payload = info.json()
        url = payload["result"]["url"] if payload.get("ok") else ""
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValueError("URL webhook esistente assente o non valido")
        response = requests.post(base + "/setWebhook", json={
            "url": url, "secret_token": secret, "max_connections": 1,
            "drop_pending_updates": False,
        }, timeout=15)
        response.raise_for_status()
        if not response.json().get("ok"):
            raise ValueError("Registrazione non confermata")
    except Exception:
        raise RuntimeError("Registrazione webhook non confermata; verificare la configurazione") from None
    print("Registrazione webhook confermata (nessun segreto mostrato)")


if __name__ == "__main__":
    if os.environ.get("CONFIRM_WEBHOOK_REGISTRATION") != "yes":
        raise SystemExit("Eseguire solo durante il rilascio con conferma esplicita")
    register()
