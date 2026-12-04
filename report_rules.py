"""Read-only report calculations from stored rows and daily run records."""
import json
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from admin_rules import status, row_token, hidden_tokens
from dedup_rules import date_utc
from offer_metadata import classify

ITALY = ZoneInfo("Europe/Rome")
MONITOR_PREFIX = "stats_monitor_"
PUBLISH_PREFIX = "stats_publish_"
DISCARD_PREFIX = "stats_discard_"
MONITOR_FIELDS = ("scans", "messages", "candidates", "duplicates", "auto", "proposals",
                  "channel_errors", "errors", "paused", "ai_calls", "ai_errors", "ai_selected", "local",
                  "source_valid", "source_duplicates", "source_proposals", "source_errors")
PUBLISH_FIELDS = ("runs", "sent", "errors", "skipped")


def local_day(value):
    dt = date_utc(value)
    return dt.astimezone(ITALY).date() if dt else None


def read_day(raw):
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Registro statistiche non valido")
    return data


def store_run(raw, run_id, counts, fields):
    records = read_day(raw)
    if not isinstance(run_id, str) or not run_id or len(run_id) > 80:
        raise ValueError("ID esecuzione non valido")
    clean = {key: int(counts.get(key, 0)) for key in fields}
    if any(value < 0 for value in clean.values()):
        raise ValueError("Contatore negativo")
    records[run_id] = clean
    result = json.dumps(records, separators=(",", ":"))
    if len(result) > 45000:
        raise ValueError("Registro giornaliero troppo grande")
    return result


def collect_runs(settings, prefix, days, fields):
    totals = Counter()
    covered = 0
    invalid = 0
    for day in days:
        raw = settings.get(prefix + day.isoformat())
        if not raw:
            continue
        try:
            records = read_day(raw)
            subtotal = Counter()
            for run in records.values():
                if not isinstance(run, dict):
                    raise ValueError("Record non valido")
                for key in fields:
                    value = run.get(key, 0)
                    if type(value) is not int or value < 0:
                        raise ValueError("Contatore non valido")
                    subtotal[key] += value
            totals.update(subtotal)
            if records:
                covered += 1
        except (ValueError, TypeError):
            invalid += 1
    return dict(totals), covered, invalid


def summarize(rows, settings, now, days=1):
    if days not in (1, 7):
        raise ValueError("Periodo non supportato")
    today = now.astimezone(ITALY).date()
    dates = {today - timedelta(days=i) for i in range(days)}
    start = min(dates)
    counts = Counter()
    categories = Counter()
    hidden = hidden_tokens(settings)
    for row in rows:
        state = status(row)
        added = date_utc(row.get("aggiunto_il"))
        sent = date_utc(row.get("pubblicato_il"))
        expiry = date_utc(row.get("scade_il"))
        if added and added <= now and added.astimezone(ITALY).date() in dates:
            counts["added"] += 1
        if state == "PUBBLICATO" and sent and sent <= now and sent.astimezone(ITALY).date() in dates:
            counts["published"] += 1
            categories[classify(row.get("titolo"))] += 1
        if state in ("SCADUTO", "APPROVATO", "NUOVO") and expiry and expiry <= now and expiry.astimezone(ITALY).date() in dates:
            counts["expired_unpublished"] += 1
        if state == "IN_PUBBLICAZIONE":
            counts["uncertain_now"] += 1
        if state == "APPROVATO" and row_token(row) in hidden:
            counts["hidden_now"] += 1
        if state == "PUBBLICATO" and not sent:
            counts["missing_sent_date"] += 1
    counts["discarded"] = sum(
        1 for key, value in settings.items()
        if key.startswith(DISCARD_PREFIX) and local_day(value) in dates
        and date_utc(value) <= now
    )
    monitor, monitor_days, invalid_monitor = collect_runs(settings, MONITOR_PREFIX, dates, MONITOR_FIELDS)
    publisher, publisher_days, invalid_publisher = collect_runs(settings, PUBLISH_PREFIX, dates, PUBLISH_FIELDS)
    return {"start": start.isoformat(), "end": today.isoformat(), "days": days,
            "rows": dict(counts), "categories": dict(categories.most_common()),
            "monitor": monitor, "publisher": publisher, "monitor_days": monitor_days,
            "publisher_days": publisher_days, "invalid_days": invalid_monitor + invalid_publisher}


def format_report(report):
    r, m, p = report["rows"], report["monitor"], report["publisher"]
    lines = [
        f"SOTTOCOSTO | Statistiche {report['start']} — {report['end']} (Italia)",
        "", "Offerte registrate nel foglio",
        f"Inserite: {r.get('added', 0)}",
        f"Pubblicate: {r.get('published', 0)}",
        f"Scadute senza pubblicazione: {r.get('expired_unpublished', 0)}",
        f"Scarti manuali registrati: {r.get('discarded', 0)}",
        f"Invii incerti adesso: {r.get('uncertain_now', 0)}",
        f"Escluse adesso: {r.get('hidden_now', 0)}",
        "", f"Monitor: dati presenti in {report['monitor_days']}/{report['days']} giorni",
    ]
    if report["monitor_days"]:
        lines += [f"Scansioni registrate: {m.get('scans', 0)} · messaggi: {m.get('messages', 0)}",
                  f"Candidati: {m.get('candidates', 0)} · duplicati: {m.get('duplicates', 0)}",
                  f"Auto-approvate: {m.get('auto', 0)} · proposte inviate: {m.get('proposals', 0)}",
                  f"Errori canale: {m.get('channel_errors', 0)} · scansioni fallite: {m.get('errors', 0)}",
                  f"Groq: {m.get('ai_calls', 0)} chiamate · {m.get('ai_errors', 0)} errori",
                  f"Titoli locali: {m.get('local', 0)} · selezionati da AI: {m.get('ai_selected', 0)}",
                  f"Fonti indipendenti: {m.get('source_proposals', 0)} proposte · {m.get('source_duplicates', 0)} duplicati · {m.get('source_errors', 0)} errori"]
    else:
        lines.append("Nessun dato di monitoraggio registrato.")
    lines += ["", f"Pubblicatore: dati presenti in {report['publisher_days']}/{report['days']} giorni"]
    if report["publisher_days"]:
        lines.append(f"Esecuzioni: {p.get('runs', 0)} · errori: {p.get('errors', 0)} · senza invio: {p.get('skipped', 0)}")
    lines += ["", "Categorie delle offerte pubblicate"]
    lines += [f"{name}: {count}" for name, count in report["categories"].items()] or ["Nessuna pubblicazione nel periodo."]
    if r.get("missing_sent_date"):
        lines.append(f"Righe pubblicate senza data, non conteggiate nel periodo: {r['missing_sent_date']}")
    if report["invalid_days"]:
        lines.append(f"Registri giornalieri illeggibili: {report['invalid_days']}")
    lines.append("Dati operativi, non clic, ordini o commissioni Amazon. I contatori iniziano con il rilascio; giorni presenti non garantiscono copertura completa.")
    return "\n".join(lines)
