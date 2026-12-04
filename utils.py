import re

# Regex per trovare il link Amazon
AMAZON_URL_RE = re.compile(r'https?://(?:www\.)?(?:amazon\.[a-z.]+|amzn\.to|amzn\.eu)/\S+')

def clean_title(raw_text: str) -> str:
    """Only return an unambiguous local title."""
    from offer_metadata import local_title
    return local_title(raw_text) or ""


def split_multiple_offers(text: str) -> list[str]:
    """Divide il messaggio in offerte multiple in modo intelligente."""
    parts = [p.strip() for p in re.split(r'\n\s*\n', text) if p.strip()]
    
    final_offers = []
    buffer = ""
    
    for part in parts:
        if AMAZON_URL_RE.search(part):
            if buffer:
                final_offers.append(f"{buffer}\n\n{part}")
                buffer = ""
            else:
                final_offers.append(part)
        else:
            buffer = f"{buffer}\n\n{part}" if buffer else part
    
    if buffer and final_offers:
        final_offers[-1] += f"\n\n{buffer}"
    elif buffer and not final_offers:
        final_offers.append(buffer)
            
    return final_offers