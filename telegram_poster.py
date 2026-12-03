from telegram import Bot
from html import escape
from security import is_product_url, is_amazon_image
from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHANNEL_ID


def format_message(product: dict) -> str:
    if not is_product_url(product.get("affiliate_link")):
        raise ValueError("Link affiliato non valido")
    risparmio = product["old_price"] - product["price"]
    title = escape(str(product["title"]))
    link = escape(product["affiliate_link"], quote=True)
    return (
        f"🔥 <b>OFFERTA IMPERDIBILE</b> 🔥\n\n"
        f"<b>{title}</b>\n\n"
        f"<s>{product['old_price']:.2f}€</s>  ➜  <b>{product['price']:.2f}€</b>\n"
        f"💥 Sconto del {product['discount_percent']}% (risparmi {risparmio:.2f}€)\n\n"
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
