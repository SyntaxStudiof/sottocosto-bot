"""Pure rules for owner dashboard controls."""
import hashlib
import json
import re
from datetime import datetime, timezone

PAUSE_KEY = "admin_publication_paused"
MONITOR_KEY = "admin_monitor_paused"
HIDE_PREFIX = "admin_hidden_"
CONFIRM_PREFIX = "admin_confirm_sent_"
TOKEN_RE = re.compile(r"[a-f0-9]{24}", re.ASCII)
PAGE_SIZE = 5


def row_token(row):
    # Stable identity across row moves; do not depend on mutable prices/status.
    asin = str(row.get("ASIN") or "").strip().upper()
    stamp = str(row.get("aggiunto_il") or "").strip()
    if not re.fullmatch(r"[A-Z0-9]{10}", asin, re.ASCII) or not stamp:
        return None
    return hashlib.sha256(json.dumps([asin, stamp]).encode()).hexdigest()[:24]


def find_unique_row(rows, token):
    if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
        return None
    matches = [row for row in rows if row_token(row) == token]
    return matches[0] if len(matches) == 1 else None


def paused(value):
    # Unexpected values fail closed; empty is legacy enabled.
    return str(value or "").strip() not in ("", "0")


def hidden_tokens(settings):
    return {key[len(HIDE_PREFIX):] for key, value in settings.items()
            if key.startswith(HIDE_PREFIX) and paused(value)}


def page_items(rows, page):
    last = max(0, (len(rows) - 1) // PAGE_SIZE)
    page = min(max(0, page), last)
    return rows[page * PAGE_SIZE:(page + 1) * PAGE_SIZE], page, last


def status(row):
    return str(row.get("stato") or "").strip().upper()


def can_hide(row):
    return status(row) == "APPROVATO" and row_token(row) is not None


def can_confirm(row):
    return status(row) == "IN_PUBBLICAZIONE" and row_token(row) is not None


def parse_confirmation(value, now=None):
    """A verified sent timestamp, not permission to retry an uncertain send."""
    try:
        dt = datetime.fromisoformat(value)
        now = now or datetime.now(timezone.utc)
        if dt.tzinfo is None or dt > now:
            return None
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None
