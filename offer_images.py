"""Image selection from explicitly authorized, ASIN-specific sources."""
from datetime import datetime, timedelta, timezone
from security import is_asin, is_amazon_image


def authorized_image(record, asin, now=None):
    """Return original URL only for a matching, current authorization record.

    The record is operator-managed; it does not prove or grant legal rights.
    Do not infer the image from AI output or rewrite image URLs.
    """
    if not is_asin(asin) or not isinstance(record, dict):
        return None
    if record.get("asin") != asin or record.get("authorized") is not True:
        return None
    if not isinstance(record.get("source"), str) or not record["source"].strip():
        return None
    url = record.get("url")
    if not is_amazon_image(url):
        return None
    try:
        checked = datetime.fromisoformat(record["checked_at"].replace("Z", "+00:00"))
        expires = datetime.fromisoformat(record["expires_at"].replace("Z", "+00:00"))
        if checked.tzinfo is None or expires.tzinfo is None:
            return None
        now = now or datetime.now(timezone.utc)
        if not checked <= now < expires <= checked + timedelta(hours=24):
            return None
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return None
    return url


def lookup_authorized_image(asin):
    if not is_asin(asin):
        return None
    from sheet_client import get_state_json
    # Optional catalog, using the existing Config sheet and credentials.
    return authorized_image(get_state_json("authorized_image_" + asin), asin)
