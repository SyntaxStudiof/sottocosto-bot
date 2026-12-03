from telegram import Bot
from html import escape
from security import is_product_url, is_amazon_image
from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHANNEL_ID, MIN_DISCOUNT_PERCENT
from price_rules import parse_eur, format_eur, discount_percent


def format_message(product: dict) -> str:
    if not is_product_url(product.get("affiliate_link")):
        raise ValueError("Link affiliato non valido")
    current, reference = parse_eur(product.get("price")), parse_eur(product.get("old_price"))
    discount = discount_percent(current, reference)
    if discount is None or discount < MIN_DISCOUNT_PERCENT:
        raise ValueError("Prezzi o sconto non validi")
    risparmio = reference - current
    title = escape(str(product["title"]))
    link = escape(product["affiliate_link"], quote=True)
    return (
        f"🔥 <b>OFFERTA IMPERDIBILE</b> 🔥\n\n"
        f"<b>{title}</b>\n\n"
        f"Prezzo segnalato: <b>{format_eur(current)} €</b>\n"
        f"Riferimento segnalato: {format_eur(reference)} €\n"
        f"💥 Differenza: {discount}% ({format_eur(risparmio)} €)\n"
        f"<i>Prezzi segnalati, non verificati in tempo reale; possono cambiare. Controlla prima dell'acquisto.</i>\n\n"
        f'👉 <a href="{link}">Acquista ora</a>\n\n'
        f'<i>Link affiliato Amazon: potremmo ricevere una piccola commissione, '
        f'senza costi aggiuntivi per te.</i>'
    )


async def post_product(product: dict):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHANNEL_ID:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN o TELEGRAM_CHANNEL_ID non configurati."
        )

    if not is_amazon_image(product.get("image_url")):
        raise ValueError("Immagine non autorizzata")
    bot = Bot(token=TELEGRAM_BOT_TOKEN)
    testo = format_message(product)

    await bot.send_photo(
        chat_id=TELEGRAM_CHANNEL_ID,
        photo=product["image_url"],
        caption=testo,
        parse_mode="HTML",
    )
