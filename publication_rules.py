"""Pure scheduling and ranking rules, with no external calls."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from dedup_rules import date_utc
from price_rules import parse_eur, discount_percent

ITALY = ZoneInfo("Europe/Rome")
MIN_INTERVAL = timedelta(minutes=55)
URGENT_WINDOW = timedelta(minutes=60)


def in_window(now):
    return 8 <= now.astimezone(ITALY).hour < 22


def cooldown_ready(last, now):
    if not last:
        return True
    dt = date_utc(last)
    return dt is not None and now - dt >= MIN_INTERVAL


def priority_key(row, now):
    """Urgency first, then higher discount and greater absolute saving."""
    expiry = date_utc(row.get("scade_il"))
    added = date_utc(row.get("aggiunto_il")) or datetime.max.replace(tzinfo=timezone.utc)
    current = parse_eur(row.get("prezzo"))
    reference = parse_eur(row.get("prezzo_originale"))
    discount = discount_percent(current, reference)
    if expiry is None or expiry <= now or discount is None:
        raise ValueError("Offerta non idonea")
    urgent = expiry - now <= URGENT_WINDOW
    return (0 if urgent else 1, expiry if urgent else datetime.max.replace(tzinfo=timezone.utc),
            -discount, -(reference - current), expiry, added, row.get("_row_number", 0))


def publisher_context(env):
    """Only the scheduled main-branch GitHub workflow may send offers."""
    return (env.get("GITHUB_ACTIONS") == "true"
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_WORKFLOW") == "Pubblica offerta"
            and env.get("GITHUB_EVENT_NAME") in {"schedule", "workflow_dispatch"})
