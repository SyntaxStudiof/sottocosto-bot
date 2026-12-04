"""Google Sheets access with bounded quota retries and batched writes."""
import json
import logging
import os
import random
import re
import threading
import time
from datetime import datetime, timezone

import gspread
from gspread.exceptions import APIError
from gspread.utils import rowcol_to_a1
from google.oauth2.service_account import Credentials

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
SHEET_ID = os.environ.get("GOOGLE_SHEET_ID", "")
CREDS_JSON = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "")
log = logging.getLogger(__name__)
_LOCK = threading.RLock()
_CLIENT_CACHE = None
_SHEET_CACHE = None
_WORKSHEETS = {}
_HEADER_CACHE = None
_CONFIG_CACHE = None
_CONFIG_CACHE_TIME = 0
_CONFIG_CACHE_TTL = 60
_ROWS_CACHE = None
_ROWS_CACHE_TIME = 0
_ROWS_CACHE_TTL = 60


def _get_client():
    global _CLIENT_CACHE
    if _CLIENT_CACHE is None:
        creds = Credentials.from_service_account_info(json.loads(CREDS_JSON), scopes=SCOPES)
        _CLIENT_CACHE = gspread.authorize(creds)
    return _CLIENT_CACHE


def _with_retry(fn, *args, retries=5, **kwargs):
    # Retry only explicit quota rejection, not ambiguous network/write failures.
    for attempt in range(retries):
        try:
            return fn(*args, **kwargs)
        except APIError as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            if code != 429 or attempt == retries - 1:
                raise
            delay = min(60, 5 * (2 ** attempt)) + random.uniform(0, 1)
            retry_after = getattr(exc.response, "headers", {}).get("Retry-After")
            if retry_after:
                try:
                    delay = max(delay, min(120, float(retry_after)))
                except ValueError:
                    pass
            log.warning("Google Sheets quota 429; retry %d/%d in %.1fs", attempt + 1, retries - 1, delay)
            time.sleep(delay)


def _get_sheet():
    global _SHEET_CACHE
    if _SHEET_CACHE is None:
        _SHEET_CACHE = _with_retry(_get_client().open_by_key, SHEET_ID)
    return _SHEET_CACHE


def _get_worksheet():
    if "Foglio1" not in _WORKSHEETS:
        _WORKSHEETS["Foglio1"] = _with_retry(_get_sheet().worksheet, "Foglio1")
    return _WORKSHEETS["Foglio1"]


def _get_header():
    global _HEADER_CACHE
    if _HEADER_CACHE is None:
        _HEADER_CACHE = _with_retry(_get_worksheet().row_values, 1)
    return _HEADER_CACHE


def get_all_rows(fresh=False):
    """Return worksheet even on cache hits, plus a copy of cached rows."""
    global _ROWS_CACHE, _ROWS_CACHE_TIME, _HEADER_CACHE
    with _LOCK:
        ws = _get_worksheet()
        if fresh or _ROWS_CACHE is None or time.monotonic() - _ROWS_CACHE_TIME >= _ROWS_CACHE_TTL:
            values = _with_retry(ws.get_all_values)
            if not values:
                raise RuntimeError("Foglio1 privo di intestazioni")
            header = values[0]
            if len(set(header)) != len(header) or "stato" not in header:
                raise RuntimeError("Intestazioni Foglio1 non valide")
            _HEADER_CACHE = header
            _ROWS_CACHE = []
            for number, cells in enumerate(values[1:], 2):
                row = dict(zip(header, (cells + [""] * len(header))[:len(header)]))
                row["_row_number"] = number
                _ROWS_CACHE.append(row)
            _ROWS_CACHE_TIME = time.monotonic()
        return [dict(row) for row in _ROWS_CACHE], ws


def _invalidate_rows_cache():
    global _ROWS_CACHE, _ROWS_CACHE_TIME
    _ROWS_CACHE = None
    _ROWS_CACHE_TIME = 0


def mark_row(ws, row_number, stato, extra_updates=None):
    """One batch write for all fields; never silently skip the status."""
    with _LOCK:
        ws = ws if ws is not None else _get_worksheet()
        header = _get_header()
        updates = {"stato": stato, **(extra_updates or {})}
        missing = set(updates) - set(header)
        if missing:
            raise RuntimeError("Colonne mancanti: " + ", ".join(sorted(missing)))
        data = [{"range": rowcol_to_a1(row_number, header.index(key) + 1),
                 "values": [[value]]} for key, value in updates.items()]
        try:
            _with_retry(ws.batch_update, data, value_input_option="RAW")
        finally:
            # Fresh read required after writes, including ambiguous errors.
            _invalidate_rows_cache()


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def _get_config_worksheet():
    if "Config" not in _WORKSHEETS:
        sheet = _get_sheet()
        try:
            ws = _with_retry(sheet.worksheet, "Config")
        except gspread.WorksheetNotFound:
            ws = _with_retry(sheet.add_worksheet, title="Config", rows=10, cols=2)
            _with_retry(ws.update, range_name="A1:B1", values=[["chiave", "valore"]], value_input_option="RAW")
        _WORKSHEETS["Config"] = ws
    return _WORKSHEETS["Config"]


def _load_config(fresh=False):
    global _CONFIG_CACHE, _CONFIG_CACHE_TIME
    if fresh or _CONFIG_CACHE is None or time.monotonic() - _CONFIG_CACHE_TIME >= _CONFIG_CACHE_TTL:
        values = _with_retry(_get_config_worksheet().get_all_values)
        if not values or values[0][:2] != ["chiave", "valore"]:
            raise RuntimeError("Intestazioni Config non valide")
        cache = {}
        for number, cells in enumerate(values[1:], 2):
            if cells and cells[0]:
                if cells[0] in cache:
                    log.warning("Chiave Config duplicata: usare la prima riga")
                    continue
                cache[cells[0]] = (number, cells[1] if len(cells) > 1 else "")
        _CONFIG_CACHE = cache
        _CONFIG_CACHE_TIME = time.monotonic()
    return _CONFIG_CACHE


def get_settings(fresh=False):
    """Read a consistent snapshot of Config values (no credentials here)."""
    with _LOCK:
        return {key: item[1] for key, item in _load_config(fresh).items()}


def get_state(key, default="", fresh=False):
    with _LOCK:
        item = _load_config(fresh).get(key)
        return item[1] if item and item[1] != "" else default


def set_states(values, existing_only=False, fresh=False):
    """Batch existing updates and append new keys in a single request each.

    Deletion clears the value instead of shifting rows, keeping cached indices
    stable across workers. Config must not be sorted or edited structurally
    while the bot is running.
    """
    global _CONFIG_CACHE
    with _LOCK:
        ws = _get_config_worksheet()
        cache = _load_config(fresh)
        data, new, changed = [], [], {}
        for key, value in values.items():
            value = "" if value is None else str(value)
            if key in cache:
                number, previous = cache[key]
                if previous != value:
                    data.append({"range": f"B{number}", "values": [[value]]})
                    changed[key] = (number, value)
            elif not existing_only:
                new.append([key, value])
        try:
            if data:
                _with_retry(ws.batch_update, data, value_input_option="RAW")
                cache.update(changed)
            if new:
                result = _with_retry(ws.append_rows, new, value_input_option="RAW",
                                     insert_data_option="INSERT_ROWS", table_range="A:B")
                updated = result.get("updates", {}).get("updatedRange", "") if isinstance(result, dict) else ""
                match = re.search(r"!\$?A\$?(\d+)(?::\$?B\$?(\d+))?$", updated)
                if match and (int(match.group(2) or match.group(1)) - int(match.group(1)) + 1 == len(new)):
                    start = int(match.group(1))
                    cache.update({key: (start + i, value) for i, (key, value) in enumerate(new)})
                else:
                    _CONFIG_CACHE = None
        except Exception:
            _CONFIG_CACHE = None
            raise


def set_state(key, value):
    set_states({key: value})


def delete_states(keys):
    set_states(dict.fromkeys(keys, ""), existing_only=True)


def delete_state(key):
    delete_states([key])


def get_state_json(key, default=None):
    raw = get_state(key, "")
    if raw:
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            pass
    return default if default is not None else {}


def set_state_json(key, data):
    set_state(key, json.dumps(data, ensure_ascii=False))


def append_product_row(product_dict):
    with _LOCK:
        ws = _get_worksheet()
        header = _get_header()
        missing = set(product_dict) - set(header)
        if missing:
            raise RuntimeError("Colonne mancanti: " + ", ".join(sorted(missing)))
        row = [product_dict.get(col, "") for col in header]
        try:
            _with_retry(ws.append_row, row, value_input_option="RAW")
        finally:
            _invalidate_rows_cache()
