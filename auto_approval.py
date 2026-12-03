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
    """Estrae titolo e immagine dall'HTML già scaricato (senza richieste HTTP)."""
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

    main_img = soup.find('img', id='landingImage')
    if main_img and main_img.get('src'):
        out["immagine_url"] = main_img['src']
    else:
        og_img = soup.find('meta', property='og:image')
        if og_img and og_img.get('content'):
            out["immagine_url"] = og_img['content']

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
    """Accetta SOLO immagini Amazon; altrimenti prova dalla pagina; se nulla, None."""
    if not _is_amazon_image(res.get("immagine_url")):
        res["immagine_url"] = None
    if not res.get("immagine_url") and res.get("asin"):
        meta = estrai_dati_da_html(html) if html else fetch_amazon_meta(res["asin"])
        cand = meta.get("immagine_url")
        if _is_amazon_image(cand):
            res["immagine_url"] = _immagine_alta_qualita(cand)
    if not _is_amazon_image(res.get("immagine_url")):
        res["immagine_url"] = None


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

    if res.get("prezzo_pieno") is None and res.get("prezzo_scontato") and res.get("sconto_percent") and res["sconto_percent"] < 100:
        res["prezzo_pieno"] = round(res["prezzo_scontato"] / (1 - res["sconto_percent"] / 100), 2)

    if res.get("sconto_percent") is None and res.get("prezzo_scontato") and res.get("prezzo_pieno") and res["prezzo_pieno"] > 0:
        res["sconto_percent"] = round((1 - res["prezzo_scontato"] / res["prezzo_pieno"]) * 100)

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

    if res.get("prezzo_pieno") is None and res.get("prezzo_scontato") and res.get("sconto_percent") and res["sconto_percent"] < 100:
        res["prezzo_pieno"] = round(res["prezzo_scontato"] / (1 - res["sconto_percent"] / 100), 2)

    if res.get("sconto_percent") is None and res.get("prezzo_scontato") and res.get("prezzo_pieno") and res["prezzo_pieno"] > 0:
        res["sconto_percent"] = round((1 - res["prezzo_scontato"] / res["prezzo_pieno"]) * 100)

    if res.get("asin") and not res.get("titolo"):
        meta = estrai_dati_da_html(html)
        if meta.get("titolo"):
            res["titolo"] = clean_title(meta["titolo"])

    # Immagine: SOLO Amazon, presa dall'HTML già scaricato
    _pulisci_immagine(res, html)

    _aggiorna_eur(res)
    return res


def prodotti_recenti_dal_foglio(righe: List[Dict[str, Any]], ore: int = DEDUP_ORE) -> Tuple[Set[str], Set[str]]:
    """Ritorna (set_asin, set_link_affiliato) per prodotti negli ultimi `ore` ore.
    
    Include TUTTI gli stati (NUOVO, APPROVATO, PUBBLICATO, SCADUTO) per evitare duplicati.
    """
    asin_set: Set[str] = set()
    link_set: Set[str] = set()
    soglia = datetime.now(timezone.utc) - timedelta(hours=ore)
    
    for r in righe:
        # Controlla timestamp
        try:
            dt = datetime.fromisoformat((r.get("aggiunto_il") or "").replace("Z", "+00:00"))
            if dt < soglia:
                continue
        except Exception:
            continue
        
        # Aggiungi ASIN al set
        asin = (r.get("ASIN") or "").strip().upper()
        if asin:
            asin_set.add(asin)
        
        # Aggiungi link affiliato normalizzato al set
        link = (r.get("link_affiliato") or "").strip()
        if link:
            # Estrai ASIN dal link per normalizzare
            link_asin = extract_asin(link)
            if link_asin:
                asin_set.add(link_asin.upper())
            else:
                link_set.add(link)
    
    return asin_set, link_set


def valida_offerta(dati: Dict[str, Any], righe_recenti: Tuple[Set[str], Set[str]]) -> Tuple[bool, List[str]]:
    """Regole d'oro per l'approvazione automatica. Restituisce (ok, motivi)."""
    motivi: List[str] = []
    asin_set, link_set = righe_recenti
    
    if not AUTO_APPROVAL_ENABLED:
        motivi.append("auto-approvazione disabilitata")
    if len((dati.get("titolo") or "").strip()) < 6:
        motivi.append("titolo mancante o troppo corto")
    
    # Controllo duplicati: ASIN o link già presente
    asin = (dati.get("asin") or "").upper()
    if asin and asin in asin_set:
        motivi.append(f"duplicato (ASIN {asin} già presente negli ultimi {DEDUP_ORE}h)")
    elif not asin:
        # Se manca ASIN, controlla il link affiliato
        link = (dati.get("link_affiliato") or "").strip()
        if link and link in link_set:
            motivi.append("duplicato (link già presente)")
    
    if not dati.get("link_affiliato"):
        motivi.append("link affiliato non costruibile")
    ps, pp = dati.get("prezzo_scontato"), dati.get("prezzo_pieno")
    if not ps or ps <= 0:
        motivi.append("prezzo scontato mancante")
    if not pp or pp <= 0:
        motivi.append("prezzo pieno mancante")
    if ps and pp and ps >= pp:
        motivi.append("prezzo scontato non inferiore al pieno")
    sconto = dati.get("sconto_percent")
    if sconto is None or sconto < MIN_DISCOUNT:
        motivi.append("sconto sotto soglia (%d%%)" % MIN_DISCOUNT)
    if not _is_amazon_image(dati.get("immagine_url")):
        motivi.append("immagine Amazon mancante")
    return (len(motivi) == 0, motivi)


async def processa_testo_offerta(
    testo: str, righe_foglio: List[Dict[str, Any]], fonte: str = "canale_terzo"
) -> Dict[str, Any]:
    from ai_offer_parser import parse_offerta_da_testo

    dati = await parse_offerta_da_testo(testo)
    dati = await asyncio.to_thread(arricchisci_dati, dati)
    righe_recenti = prodotti_recenti_dal_foglio(righe_foglio)
    ok, motivi = valida_offerta(dati, righe_recenti)
    return {"auto_approvata": ok, "motivi": motivi, "dati": dati, "fonte": fonte}
