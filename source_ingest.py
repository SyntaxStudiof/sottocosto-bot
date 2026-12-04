"""Independent intake from existing Config; no Amazon requests or AI calls."""
import json
from datetime import datetime, timezone

from config import DEDUP_ORE, MIN_DISCOUNT_PERCENT
from admin_rules import MONITOR_KEY, paused
from dedup_rules import duplicate_reason, proposal_key, repeated_proposal
from source_rules import source_enabled, source_candidates, SEEN_PREFIX, MAX_PER_SCAN
from sheet_client import get_settings, set_states


def scan_sources(rows, stats, send_proposal):
    settings = get_settings(fresh=True)
    if paused(settings.get(MONITOR_KEY)) or not source_enabled(settings):
        return 0
    records = source_candidates(settings, min_discount=MIN_DISCOUNT_PERCENT)
    stats["source_valid"] += len(records)
    sent = 0
    attempted = 0
    for record in records:
        if attempted >= MAX_PER_SCAN:
            break
        settings = get_settings(fresh=True)
        if paused(settings.get(MONITOR_KEY)) or not source_enabled(settings):
            break
        candidate_id = record["id"]
        marker = SEEN_PREFIX + candidate_id
        if settings.get(marker):
            continue
        # Revalidate source permission and freshness before persisting.
        current = {r["id"]: r for r in source_candidates(settings, min_discount=MIN_DISCOUNT_PERCENT)}
        if current.get(candidate_id) != record:
            continue
        asin, price = record["asin"], record["price"]
        recent = settings.get(proposal_key(asin), "")
        try:
            recent = json.loads(recent) if recent else {}
        except (ValueError, TypeError):
            recent = {}
        if duplicate_reason(asin, price, rows, hours=DEDUP_ORE) or repeated_proposal(recent, price, hours=DEDUP_ORE):
            stats["source_duplicates"] += 1
            continue
        attempted += 1
        stamp = datetime.now(timezone.utc).isoformat()
        link = f"https://www.amazon.it/dp/{asin}"
        # Reserve before notification. An ambiguous send is not retried blindly.
        set_states({
            marker: "reserved",
            f"pending_candidate_link_{candidate_id}": link,
            f"pending_candidate_testo_{candidate_id}": record["title"],
            f"pending_candidate_prezzo_scontato_{candidate_id}": price,
            f"pending_candidate_prezzo_originale_{candidate_id}": record["reference"],
            f"pending_candidate_creato_il_{candidate_id}": stamp,
            f"pending_candidate_fonte_{candidate_id}": "fonte_autorizzata",
            f"pending_candidate_source_expiry_{candidate_id}": record["expires_at"],
            proposal_key(asin): json.dumps({"at": stamp, "price": price}),
        }, fresh=True)
        try:
            send_proposal(candidate_id, record["title"], link, price, record["reference"])
        except Exception:
            stats["source_errors"] += 1
            raise
        set_states({marker: "sent"}, fresh=True)
        stats["source_proposals"] += 1
        sent += 1
    return sent
