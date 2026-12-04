"""Pipeline di arricchimento, validazione e approvazione automatica delle offerte.

Non chiama Gemini: lavora sui dati estratti da ai_offer_parser e applica
link affiliato, arricchimento mirato e regole di approvazione automatica.
REGOLA IMMAGINI: si accettano SOLO immagini dai CDN Amazon.
ANTI-DUPLICATI: controllo globale su ASIN o link negli ultimi 7 giorni.
"""

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
from security import is_amazon_image, is_product_url, is_asin, fetch_product_page
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
from offer_images import lookup_authorized_image
from price_rules import normalize_offer_prices, discount_percent
from dedup_rules import duplicate_reason, identity

import config
from utils import clean_title

log = logging.getLogger("auto_approval")

AFFILIATE_TAG = getattr(config, "AFFILIATE_TAG", "sottocostoclu-21")
MIN_DISCOUNT = getattr(config, "MIN_DISCOUNT_PERCENT", 20)
AUTO_APPROVAL_ENABLED = getattr(config, "AUTO_APPROVAL_ENABLED", True)
DEDUP_ORE = getattr(config, "DEDUP_ORE", 168)  # 7 giorni = 168 ore

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
ASIN_RE = re.compile(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})", re.IGNORECASE)

# --- WHITELIST IMMAGINI: solo CDN Amazon ---
AMAZON_IMG_DOMAINS = (
    "m.media-amazon.com",
    "images-na.ssl-images-amazon.com",
    "images-eu.ssl-images-amazon.com",
)


def _is_amazon_image(url: Optional[str]) -> bool:
    return is_amazon_image(url)


def _http_get(url: str, timeout: int = 10) -> Optional[bytes]:
    try:
        _, html = fetch_product_page(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "it-IT,it;q=0.9"}, timeout=timeout)
        return html.encode("utf-8")
    except Exception as e:
        log.warning("HTTP GET fallita su %s: %s", url, e)
        return None


def extract_asin(url: str) -> Optional[str]:
    if not is_product_url(url):
        return None
    m = ASIN_RE.search(urlsplit(url).path)
    return m.group(1).upper() if m else None


def resolve_short_link(url: str) -> Optional[str]:
    try:
        final_url, _ = fetch_product_page(url, headers={"User-Agent": USER_AGENT})
        return final_url
    except Exception as e:
        log.warning("Risoluzione short link fallita per %s: %s", url, e)
        return None


def build_affiliate_link(url_or_asin: Optional[str]) -> Optional[str]:
    if not url_or_asin:
        return None
    s = url_or_asin.strip()
    if re.fullmatch(r"[A-Z0-9]{10}", s, re.IGNORECASE):
        asin = s.upper()
    else:
        asin = extract_asin(s)
    if not asin:
        return None
    return f"https://www.amazon.it/dp/{asin}?tag={AFFILIATE_TAG}"


def _immagine_alta_qualita(url: str) -> str:
    if not url:
        return url
    return re.sub(r'\._[A-Za-z0-9_,]+_\.', '.', url)


def estrai_dati_da_html(html: str) -> Dict[str, Optional[str]]:
    """Estrae il titolo dall’HTML già disponibile; non estrae immagini."""
    out = {"immagine_url": None, "titolo": None}
    if not html:
        return out

    soup = BeautifulSoup(html, 'html.parser')

    h1 = soup.find('h1', id='title')
    if h1:
        out["titolo"] = h1.get_text(strip=True)
    else:
        og = soup.find('meta', property='og:title')
        if og and og.get('content'):
            out["titolo"] = og['content']


    return out


def fetch_amazon_meta(asin: str) -> Dict[str, Optional[str]]:
    out = {"immagine_url": None, "titolo": None}
    if not is_asin(asin):
        return out
    html_bytes = _http_get(f"https://www.amazon.it/dp/{asin}")
    if not html_bytes:
        return out
    return estrai_dati_da_html(html_bytes.decode("utf-8", errors="ignore"))


def _aggiorna_eur(res: Dict[str, Any]) -> None:
    if res.get("prezzo_scontato") is not None:
        res["prezzo_scontato_eur"] = f"{res['prezzo_scontato']:.2f}".replace(".", ",")
    if res.get("prezzo_pieno") is not None:
        res["prezzo_pieno_eur"] = f"{res['prezzo_pieno']:.2f}".replace(".", ",")


def _pulisci_immagine(res: Dict[str, Any], html: str) -> None:
    """Use only the optional authorized ASIN catalog; ignore AI/HTML images."""
    res["immagine_url"] = lookup_authorized_image(res.get("asin"))


def arricchisci_dati(dati: Dict[str, Any]) -> Dict[str, Any]:
    """Versione con eventuale richiesta HTTP (usata da /aggiungi su Render)."""
    res = dict(dati)

    if not res.get("asin") and res.get("link_originale"):
        link = res["link_originale"]
        asin = extract_asin(link)
        if not asin and ("amzn.to" in link or "amzn.eu" in link):
            finale = resolve_short_link(link)
            if finale:
                asin = extract_asin(finale)
        res["asin"] = asin

    res["link_affiliato"] = build_affiliate_link(res.get("asin"))

    normalize_offer_prices(res)

    # Titolo mancante -> dalla pagina Amazon
    if res.get("asin") and not res.get("titolo"):
        meta = fetch_amazon_meta(res["asin"])
        if meta.get("titolo"):
            res["titolo"] = clean_title(meta["titolo"])

    # Immagine: SOLO Amazon
    _pulisci_immagine(res, "")

    _aggiorna_eur(res)
    return res


def arricchisci_dati_da_html(dati: Dict[str, Any], html: str) -> Dict[str, Any]:
    """Versione che usa l'HTML già scaricato (usata dal monitor su Actions)."""
    res = dict(dati)

    if not res.get("asin") and res.get("link_originale"):
        link = res["link_originale"]
        asin = extract_asin(link)
        if not asin and ("amzn.to" in link or "amzn.eu" in link):
            finale = resolve_short_link(link)
            if finale:
                asin = extract_asin(finale)
        res["asin"] = asin

    res["link_affiliato"] = build_affiliate_link(res.get("asin"))

    normalize_offer_prices(res)

    if res.get("asin") and not res.get("titolo"):
        meta = estrai_dati_da_html(html)
        if meta.get("titolo"):
            res["titolo"] = clean_title(meta["titolo"])

    # Immagine: SOLO Amazon, presa dall'HTML già scaricato
    _pulisci_immagine(res, html)

    _aggiorna_eur(res)
    return res


def prodotti_recenti_dal_foglio(righe: List[Dict[str, Any]], ore: int = DEDUP_ORE):
    # Keep price and status history, rather than throwing them away in a set.
    return (righe, ore)


def valida_offerta(dati: Dict[str, Any], righe_recenti) -> Tuple[bool, List[str]]:
    """Regole d'oro per l'approvazione automatica. Restituisce (ok, motivi)."""
    motivi: List[str] = []
    rows, hours = righe_recenti
    
    if not AUTO_APPROVAL_ENABLED:
        motivi.append("auto-approvazione disabilitata")
    if not clean_title(dati.get("titolo") or ""):
        motivi.append("titolo mancante o troppo corto")
    
    asin = identity(dati.get("asin"), dati.get("link_affiliato"))
    reason = duplicate_reason(asin, dati.get("prezzo_scontato"), rows, hours=hours)
    if reason:
        motivi.append(reason)

    if not dati.get("link_affiliato"):
        motivi.append("link affiliato non costruibile")
    sconto = discount_percent(dati.get("prezzo_scontato"), dati.get("prezzo_pieno"))
    if sconto is None:
        motivi.append("prezzi mancanti, non validi o non confrontabili")
    elif sconto < MIN_DISCOUNT:
        motivi.append("sconto sotto soglia (%d%%)" % MIN_DISCOUNT)
    if sconto != dati.get("sconto_percent"):
        motivi.append("percentuale non coerente con i prezzi")
    if not _is_amazon_image(dati.get("immagine_url")):
        motivi.append("immagine Amazon mancante")
    return (len(motivi) == 0, motivi)


async def processa_testo_offerta(
    testo: str, righe_foglio: List[Dict[str, Any]], fonte: str = "canale_terzo"
) -> Dict[str, Any]:
    from ai_offer_parser import parse_offerta_da_testo

    dati = await parse_offerta_da_testo(testo, allow_ai=False)
    dati["link_affiliato"] = build_affiliate_link(dati.get("asin"))
    dati["immagine_url"] = await asyncio.to_thread(lookup_authorized_image, dati.get("asin"))
    righe_recenti = prodotti_recenti_dal_foglio(righe_foglio)
    ok, motivi = valida_offerta(dati, righe_recenti)
    return {"auto_approvata": ok, "motivi": motivi, "dati": dati, "fonte": fonte}
