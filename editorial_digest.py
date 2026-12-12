"""Owner-only review reminder; no affiliate links, scraping or channel sends."""
import os
import re
from datetime import datetime, timezone

import requests
from editorial_drafts import drafts, local_label
from publication_rules import ITALY
from sheet_client import get_settings, set_states

LAST_ATTEMPT = "editorial_digest_last_attempt"
LAST_SENT = "editorial_digest_last_sent"


def authorized_context(env):
    return (env.get("GITHUB_ACTIONS") == "true"
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_WORKFLOW") == "Promemoria bozze private"
            and env.get("GITHUB_EVENT_NAME") in {"schedule", "workflow_dispatch"})


def build_digest(records, now):
    due = [r for r in records if datetime.fromisoformat(r["planned_at"]) <= now]
    if not due:
        return None
    lines = ["SOTTOCOSTO | Promemoria privato", f"Bozze da rivedere: {len(due)}",
             "Nessuna pubblicazione automatica."]
    for r in due[:10]:
        # No affiliate links or product claims in the reminder.
        lines.append(f"• {r['title']} — {local_label(r)}")
    if len(due) > 10:
        lines.append(f"Altre {len(due) - 10} bozze nell'archivio.")
    lines.append("Apri /bozze per rivederle. Date in ora italiana.")
    return "\n".join(lines)


def candidate_summary(settings, now, tag):
    from channel_discovery import load_inbox
    from candidate_review import available_facts
    inbox = load_inbox(settings, now)
    if not inbox:
        return None
    facts = available_facts(settings, now)
    matched = sum(asin in facts for asin in inbox)
    existing = {record["asin"] for record in drafts(settings, tag)}
    prepared = sum(asin in existing for asin in inbox)
    return (f"Prodotti individuati: {len(inbox)}\n"
            f"Identità con riscontri: {matched}\n"
            f"Da identificare: {len(inbox)-matched}\n"
            f"Bozze editoriali presenti: {prepared}\n"
            "Prezzi e disponibilità non verificati. Nessuna pubblicazione commerciale.\n"
            "Apri /prepara per rivedere i prodotti.")


def api(token, method, payload):
    if method not in ("getChat", "sendMessage", "sendPhoto"):
        raise ValueError("Metodo non consentito")
    response = requests.post(f"https://api.telegram.org/bot{token}/{method}",
                             json=payload, timeout=15, allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError("Telegram non ha confermato")
    data = response.json()
    if data.get("ok") is not True:
        raise RuntimeError("Telegram non ha confermato")
    return data.get("result")


def run(env, now=None):
    if not authorized_context(env):
        return "disabled"
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(ITALY)
    # Two UTC triggers cover winter/summer time; a late job is allowed until noon.
    if not 9 <= local.hour < 12:
        return "outside_window"
    token, owner = env.get("TELEGRAM_BOT_TOKEN", ""), env.get("TELEGRAM_OWNER_CHAT_ID", "")
    tag = env.get("AFFILIATE_TAG", "sottocostoclu-21")
    if not token or not re.fullmatch(r"[1-9][0-9]{0,19}", owner) or not tag:
        raise ValueError("Configurazione amministratore incompleta")
    day = local.date().isoformat()
    settings = get_settings(fresh=True)
    previous = settings.get(LAST_ATTEMPT, "")
    if previous:
        # Invalid or future journal state fails closed.
        stamp = datetime.strptime(previous, "%Y-%m-%d").date()
        if stamp >= local.date():
            return "already_attempted"
    text = build_digest(drafts(settings, tag), now)
    summary = candidate_summary(settings, now, tag)
    if text is None and summary is None:
        return "empty"
    if summary:
        text = (text + "\n\n" if text else "SOTTOCOSTO | Riepilogo privato\n\n") + summary
    chat = api(token, "getChat", {"chat_id": owner})
    if not isinstance(chat, dict) or chat.get("type") != "private" or str(chat.get("id")) != owner:
        raise ValueError("Destinazione privata non verificata")
    # Workflow concurrency serializes reminders. Reserve BEFORE sending:
    # a timeout after send must not cause duplicate notifications.
    set_states({LAST_ATTEMPT: day}, fresh=True)
    sent = api(token, "sendMessage", {"chat_id": owner, "text": text,
                                      "link_preview_options": {"is_disabled": True}})
    if not isinstance(sent, dict) or type(sent.get("message_id")) is not int:
        raise RuntimeError("Invio non confermato")
    set_states({LAST_SENT: day}, fresh=True)
    return "sent"


if __name__ == "__main__":
    try:
        print("Editorial reminder: " + run(os.environ))
    except Exception as exc:
        print("Editorial reminder not confirmed: " + type(exc).__name__)
        raise SystemExit(1) from None
