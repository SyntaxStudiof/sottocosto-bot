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
    r"\b(?:coupon|codice|codici|voucher|abbonamento|iscriviti|"
    r"ricaricabile|cashback|sconto\s+extra|al\s+mese|"
    r"rate|a\s+partire\s+da|fino\s+a|acquista\s+e\s+risparmia|"
    r"solo\s+per|anzich[eé]\s+con)\b", re.I
)
# "Prime" alone does not make a labelled price pair conditional (channels
# routinely write "spedizione Prime gratuita"); "solo per ... Prime" is
# still rejected via "solo per" above.
# A labelled savings amount ("Risparmi: 157,37€") is a third EUR value that
# real channels add next to the pair; it is checked against the pair and
# then removed so it cannot be mistaken for a price.
_SAVINGS = re.compile(
    r"\b(?:risparmi[oa]?|risparmio\s+di)\b[ \t]*[:=]?[ \t]*"
    r"(?:€[ \t]*([0-9][0-9.,]*)|([0-9][0-9.,]*)[ \t]*€)(?![0-9.,])", re.I)


def explicit_offer_prices(text):
    """Return (current, reference) from one unambiguous reported pair.

    No min/max guessing, AI-only values, currency conversion or conditional
    promotions. Values are reported by a source, not a live Amazon check.
    """
    if not isinstance(text, str) or _CONDITIONS.search(text):
        return None, None
    savings = [parse_eur(a or b) for a, b in _SAVINGS.findall(text)]
    if len(savings) > 1 or (savings and savings[0] is None):
        return None, None
    savings = savings[0] if savings else None
    text = _SAVINGS.sub(" ", text)

    def checked(current, reference):
        if discount_percent(current, reference) is None:
            return None, None
        # The labelled savings, when present, must match the pair (1 cent
        # tolerance for channel rounding); otherwise attribution is unsafe.
        if savings is not None and abs((reference - current) - savings) > Decimal("0.01"):
            return None, None
        return current, reference

    def labelled(label):
        pattern = rf"\b(?:{label})[ \t]*[:=]?[ \t]*(?:€[ \t]*{_AMOUNT}|{_AMOUNT}[ \t]*€)(?![0-9.,])"
        matches = re.findall(pattern, text, re.I)
        amounts = [parse_eur(a or b) for a, b in matches]
        return amounts[0] if len(amounts) == 1 and amounts[0] is not None else None
    current = labelled(r"prezzo\s+(?:in\s+offerta|scontato|attuale)|prezzo\s+offerta")
    reference = labelled(r"prezzo\s+(?:consigliato|originale|pieno|precedente|di\s+riferimento)")
    # Extra monetary amounts make attribution uncertain (shipping, variants, etc.).
    euro_values = re.findall(r"€[ \t]*([0-9][0-9.,]*)|(?<![0-9.,])([0-9][0-9.,]*)[ \t]*€", text)
    if len(euro_values) != 2:
        return None, None
    pair = checked(current, reference)
    if pair != (None, None):
        return pair
    # Common source-channel phrasings with an explicit direction, e.g.
    # "Passa da 159,00€ a 99,99€" or "99,99 € invece di 159,00 €".
    # Still exactly two EUR amounts and no conditional-promotion words.
    amount = rf"(?:€[ \t]*{_AMOUNT}|{_AMOUNT}[ \t]*€)"
    patterns = (
        (rf"\b(?:passa|scende|cala|ribassat[oa])\s+da[ \t]*{amount}[ \t]+a[ \t]*{amount}", True),
        (rf"{amount}[ \t]+(?:invece\s+di|anzich[eé])\s*{amount}", False),
        (rf"\bda[ \t]*{amount}[ \t]+a\s+sol[io][ \t]*{amount}", True),
        (rf"\bda[ \t]*{amount}[ \t]+a[ \t]*{amount}", True),
    )
    for pattern, reference_first in patterns:
        matches = re.findall(pattern, text, re.I)
        if len(matches) != 1:
            continue
        values = [parse_eur(value) for value in matches[0] if value]
        if len(values) != 2 or None in values:
            continue
        reference, current = values if reference_first else values[::-1]
        pair = checked(current, reference)
        if pair != (None, None):
            return pair
    return None, None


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
