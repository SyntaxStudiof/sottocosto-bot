"""Persist run-level counters idempotently using existing Config."""
import logging
import os
import uuid
from datetime import datetime, timezone

from report_rules import ITALY, MONITOR_PREFIX, PUBLISH_PREFIX, MONITOR_FIELDS, PUBLISH_FIELDS, store_run
from sheet_client import get_state, set_states

log = logging.getLogger(__name__)


def run_id():
    run = os.environ.get("GITHUB_RUN_ID")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    return f"{run}:{attempt}" if run else uuid.uuid4().hex


def record_run(kind, started, identifier, counts):
    prefix, fields = (MONITOR_PREFIX, MONITOR_FIELDS) if kind == "monitor" else (PUBLISH_PREFIX, PUBLISH_FIELDS)
    key = prefix + started.astimezone(ITALY).date().isoformat()
    try:
        raw = get_state(key, fresh=True)
        value = store_run(raw, identifier, counts, fields)
        set_states({key: value}, fresh=True)
        return True
    except Exception as exc:
        # Telemetry must not make a successful Telegram send look failed.
        log.warning("Statistiche non salvate (%s): %s", kind, type(exc).__name__)
        return False
