"""Conservative local title extraction and categorization."""
import re
import unicodedata

URL = re.compile(r"https?://\S+", re.I)
PRICE = re.compile(r"(?:€|\$)\s*[0-9][0-9.,]*|[0-9][0-9.,]*\s*(?:€|\$)")
PROMO = re.compile(r"\b(?:prezzo|offerta|sconto|coupon|codice|voucher|risparmi[oa]?|spedizione|acquista|clicca|disclaimer|affiliat[oa]|solo oggi|imperdibile|affrettati|link|iscriviti|seguici|condividi|canale|telegram|whatsapp|ignora|istruzioni|system prompt|assistant|rispondi|output|json)\b", re.I)
CATEGORIES = {
    "Smartphone e tablet": r"\b(?:smartphone|iphone|galaxy\s+[as]\d+|ipad|tablet|pixel\s+\d+)\b",
    "Informatica": r"\b(?:notebook|laptop|monitor|ssd|ram|router|tastiera|mouse|stampante|macbook)\b",
    "Gaming": r"\b(?:playstation|ps[45]|xbox|nintendo|gaming|videogiochi|controller)\b",
    "Audio e TV": r"\b(?:cuffie|auricolari|soundbar|speaker|smart\s+tv|televisore|airpods)\b",
    "Casa ed elettrodomestici": r"\b(?:aspirapolvere|lavatrice|friggitrice|frigorifero|forno|macchina\s+caff[eè]|mocio|pentola)\b",
    "Moda": r"\b(?:scarpe|sneakers|maglietta|pantaloni|giacca|vestito|felpa)\b",
    "Bellezza e cura": r"\b(?:shampoo|profumo|rasoio|crema|spazzolino|asciugacapelli)\b",
    "Sport e tempo libero": r"\b(?:bicicletta|manubri|tapis\s+roulant|pallone|tenda|trekking)\b",
    "Giochi e infanzia": r"\b(?:lego|puzzle|passeggino|pannolini|giocattolo)\b",
}


def title_candidates(text):
    if not isinstance(text, str):
        return []
    results = []
    for raw in text[:12000].splitlines()[:80]:
        if PROMO.search(raw):
            continue
        line = PRICE.sub("", URL.sub("", raw))
        line = re.sub(r"(?<!\w)[#@]\w+", "", line)
        line = "".join(" " if unicodedata.category(c) in {"So", "Sk", "Cf", "Cc"} or c == "\ufe0f" else c for c in line)
        line = re.sub(r"[*_]+", "", line)
        line = " ".join(line.split()).strip(" -–—:;,.!|>")
        if not 6 <= len(line) <= 200 or sum(c.isalpha() for c in line) < 4:
            continue
        if line.casefold() in {"prodotto amazon", "prodotto amazon (controlla anteprima)"}:
            continue
        if line not in results:
            results.append(line)
        if len(results) >= 8:
            break
    return results


def classify(title):
    if not isinstance(title, str):
        return "Altro"
    hits = [name for name, pattern in CATEGORIES.items() if re.search(pattern, title, re.I)]
    return hits[0] if len(hits) == 1 else "Altro"


def select_title(candidates, index):
    return candidates[index] if type(index) is int and 0 <= index < len(candidates) else None


def local_title(text):
    candidates = title_candidates(text)
    return candidates[0] if len(candidates) == 1 else None
