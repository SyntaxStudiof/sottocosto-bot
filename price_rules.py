"""Conservative EUR parsing and exact discount calculation."""
import re
from decimal import Decimal, InvalidOperation

# A bare separator is decimal only with one or two trailing digits.
# Thousands separators require an explicit decimal separator.
_SIMPLE = re.compile(r"[0-9]{1,9}(?:[.,][0-9]{1,2})?", re.ASCII)
_ITALIAN = re.compile(r"[0-9]{1,3}(?:\.[0-9]{3}){1,2},[0-9]{2}", re.ASCII)
_ENGLISH = re.compile(r"[0-9]{1,3}(?:,[0-9]{3}){1,2}\.[0-9]{2}", re.ASCII)


def parse_eur(value):
    """Return a positive Decimal with exactly two places, or None."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if text.startswith("€"):
        text = text[1:].strip()
    elif text.endswith("€"):
        text = text[:-1].strip()
    if _ITALIAN.fullmatch(text):
        text = text.replace(".", "").replace(",", ".")
    elif _ENGLISH.fullmatch(text):
        text = text.replace(",", "")
    elif _SIMPLE.fullmatch(text):
        text = text.replace(",", ".")
    else:
        return None
    try:
        amount = Decimal(text)
        if not amount.is_finite() or amount <= 0:
            return None
        return amount.quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def format_eur(value):
    amount = parse_eur(value)
    return format(amount, ".2f").replace(".", ",") if amount is not None else None


def discount_percent(current, reference):
    """Integer floor, using cents: never round an offer up to the threshold."""
    current, reference = parse_eur(current), parse_eur(reference)
    if current is None or reference is None or current >= reference:
        return None
    current_cents, reference_cents = int(current * 100), int(reference * 100)
    return (reference_cents - current_cents) * 100 // reference_cents


# Only an explicitly labelled EUR pair can be used without manual confirmation.
_AMOUNT = r"([0-9][0-9.,]*)"
_CONDITIONS = re.compile(
    r"\b(?:coupon|codice|codici|voucher|prime|abbonamento|iscriviti|"
    r"ricaricabile|cashback|sconto\s+extra|spedizione|al\s+mese|"
    r"rate|a\s+partire\s+da|fino\s+a|acquista\s+e\s+risparmia|"
    r"solo\s+per|anzich[eé]\s+con)\b", re.I
)


def explicit_offer_prices(text):
    """Return (current, reference) from one unambiguous reported pair.

    No min/max guessing, AI-only values, currency conversion or conditional
    promotions. Values are reported by a source, not a live Amazon check.
    """
    if not isinstance(text, str) or _CONDITIONS.search(text):
        return None, None
    def labelled(label):
        pattern = rf"\b(?:{label})[ \t]*[:=]?[ \t]*(?:€[ \t]*{_AMOUNT}|{_AMOUNT}[ \t]*€)(?![0-9.,])"
        matches = re.findall(pattern, text, re.I)
        amounts = [parse_eur(a or b) for a, b in matches]
        return amounts[0] if len(amounts) == 1 and amounts[0] is not None else None
    current = labelled(r"prezzo\s+(?:in\s+offerta|scontato|attuale)|prezzo\s+offerta")
    reference = labelled(r"prezzo\s+(?:consigliato|originale|pieno|precedente|di\s+riferimento)")
    # Extra monetary amounts make attribution uncertain (shipping, variants, etc.).
    euro_values = re.findall(r"€[ \t]*([0-9][0-9.,]*)|(?<![0-9.,])([0-9][0-9.,]*)[ \t]*€", text)
    if len(euro_values) != 2 or discount_percent(current, reference) is None:
        return None, None
    return current, reference


def normalize_offer_prices(data):
    """Keep JSON-compatible values; discard supplied or invented percentages."""
    current = parse_eur(data.get("prezzo_scontato"))
    reference = parse_eur(data.get("prezzo_pieno"))
    data["prezzo_scontato"] = float(current) if current is not None else None
    data["prezzo_pieno"] = float(reference) if reference is not None else None
    data["prezzo_scontato_eur"] = format_eur(current)
    data["prezzo_pieno_eur"] = format_eur(reference)
    data["sconto_percent"] = discount_percent(current, reference)
    return data
