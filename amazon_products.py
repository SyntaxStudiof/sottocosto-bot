"""Build the actual publication queue; shared with the owner recap."""
from datetime import datetime, timezone

from config import MIN_DISCOUNT_PERCENT, DEDUP_ORE
from dedup_rules import identity, publication_duplicate_reason, date_utc
from price_rules import parse_eur, discount_percent
from publication_rules import priority_key
from security import is_product_url, is_amazon_image
from sheet_client import get_all_rows, get_settings
from admin_rules import row_token, hidden_tokens


def eligible_products(rows, min_discount=MIN_DISCOUNT_PERCENT, now=None, hidden=None):
    now = now or datetime.now(timezone.utc)
    candidates = {}
    hidden = hidden or set()
    for row in rows:
        if row_token(row) in hidden:
            continue
        if not str(row.get("titolo") or "").strip():
            continue
        if str(row.get("stato") or "").strip().upper() != "APPROVATO":
            continue
        expiry = date_utc(row.get("scade_il"))
        if expiry is None or expiry <= now:
            continue
        if not is_amazon_image(str(row.get("immagine_url") or "").strip()):
            continue
        if not is_product_url(str(row.get("link_affiliato") or "").strip()):
            continue
        discount = discount_percent(row.get("prezzo"), row.get("prezzo_originale"))
        if discount is None or discount < min_discount:
            continue
        asin = identity(row.get("ASIN"), row.get("link_affiliato"))
        if not asin or identity(None, row.get("link_affiliato")) != asin:
            continue
        if publication_duplicate_reason(asin, row.get("prezzo"), rows, hours=DEDUP_ORE, now=now):
            continue
        previous = candidates.get(asin)
        if previous is None or (parse_eur(row["prezzo"]), priority_key(row, now)) < (parse_eur(previous["prezzo"]), priority_key(previous, now)):
            candidates[asin] = row
    return sorted(candidates.values(), key=lambda row: priority_key(row, now))


def pick_next_product(min_discount=MIN_DISCOUNT_PERCENT):
    rows, ws = get_all_rows(fresh=True)
    candidates = eligible_products(rows, min_discount=min_discount, hidden=hidden_tokens(get_settings(fresh=True)))
    if not candidates:
        return None, None
    chosen = candidates[0]
    product = {
        "title": chosen["titolo"].strip(),
        "price": parse_eur(chosen["prezzo"]),
        "old_price": parse_eur(chosen["prezzo_originale"]),
        "discount_percent": discount_percent(chosen["prezzo"], chosen["prezzo_originale"]),
        "image_url": chosen["immagine_url"].strip(),
        "affiliate_link": chosen["link_affiliato"].strip(),
        "expires_at": chosen["scade_il"],
        "row_token": row_token(chosen),
    }
    return product, (ws, chosen["_row_number"])
