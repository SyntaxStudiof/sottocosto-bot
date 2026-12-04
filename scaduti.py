"""Expiry maintenance, serialized with the publisher by GitHub Actions."""
from datetime import datetime, timezone
import os
from dedup_rules import date_utc
from sheet_client import get_all_rows, mark_row


def expiry_context(env):
    return (env.get("GITHUB_ACTIONS") == "true" and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_WORKFLOW") == "Controlla prodotti scaduti"
            and env.get("GITHUB_EVENT_NAME") in {"schedule", "workflow_dispatch"})


def controlla_scaduti():
    if not expiry_context(os.environ):
        return 0
    righe, ws = get_all_rows(fresh=True)
    now = datetime.now(timezone.utc)
    count = 0
    for row in righe:
        if str(row.get("stato") or "").strip().upper() not in {"APPROVATO", "NUOVO"}:
            continue
        expiry = date_utc(row.get("scade_il"))
        if expiry is not None and expiry <= now:
            mark_row(ws, row["_row_number"], "SCADUTO")
            count += 1
    print(f"Prodotti scaduti: {count}")
    return count


if __name__ == "__main__":
    controlla_scaduti()
