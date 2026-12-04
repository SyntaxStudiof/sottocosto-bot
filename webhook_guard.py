"""Webhook authentication and bounded replay journal; no new key required."""
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

JOURNAL_KEY = "webhook_recent_updates"
MAX_RECENT = 512


def expected_secret(env):
    configured = env.get("TELEGRAM_WEBHOOK_SECRET", "")
    if configured:
        return configured
    token = env.get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        return ""
    # Domain separation: never transmit the bot token as the webhook secret.
    return hmac.new(token.encode(), b"sottocosto:telegram-webhook:v1", hashlib.sha256).hexdigest()


def reserve_update(raw, update_id, now=None):
    """Return new journal JSON, or None if already reserved.

    Reserve before processing. A lost/failed handler requires owner review,
    not blind replay of a mutation. Journal is not a distributed lock.
    """
    if type(update_id) is not int or update_id < 0:
        raise ValueError("Update ID non valido")
    now = now or datetime.now(timezone.utc)
    previous = json.loads(raw) if raw else {}
    if not isinstance(previous, dict):
        raise ValueError("Registro webhook non valido")
    current = {}
    for key, stamp in previous.items():
        if not isinstance(key, str) or not key.isascii() or not key.isdigit():
            raise ValueError("Registro webhook non valido")
        dt = datetime.fromisoformat(stamp)
        if dt.tzinfo is None:
            raise ValueError("Registro webhook non valido")
        if dt >= now - timedelta(days=2):
            current[key] = stamp
    if str(update_id) in current:
        return None
    current[str(update_id)] = now.isoformat()
    if len(current) > MAX_RECENT:
        # Do not silently evict live replay protection.
        raise ValueError("Registro webhook pieno: attendere la scadenza")
    return json.dumps(current, separators=(",", ":"))
