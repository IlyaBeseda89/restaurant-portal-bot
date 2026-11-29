"""Rich HTML for product and training cards; all table values stay escaped."""
from html import escape
import os

from aiogram.types import InputRichMessage

# Единая визуальная тема Rich Messages. Telegram не позволяет задавать произвольные
# цвета HTML-карточки, поэтому палитра передаётся через акцентные эмодзи, семантику
# кнопок и одинаковую структуру экранов.
THEME = {
    "name": "Hospitality Premium",
    "graphite": "#252525",
    "cream": "#F7F3ED",
    "terracotta": "#B85C38",
    "gold": "#C69A5B",
    "green": "#30483B",
}


def enabled() -> bool:
    return os.getenv("RICH_MESSAGES", "1") == "1"


def paragraphs(text: str) -> str:
    # Input is already escaped Telegram HTML from the existing formatters.
    return "".join("<p>" + p.replace("\n", "<br>") + "</p>" for p in text.split("\n\n") if p)


def buttons(rows) -> str:
    result = []
    for row in rows:
        items = []
        for title, data in row:
            style = button_style(title, data)
            items.append(f'<tg-button type="callback_data" style="{style}" data="{escape(data, quote=True)}">{escape(title)}</tg-button>')
        result.append("<tg-button-row>" + "".join(items) + "</tg-button-row>")
    return "".join(result)


def button_style(title: str, data: str) -> str:
    """Семантические стили Telegram вместо попытки задавать несуществующие CSS-цвета."""
    if data.startswith(("tr:un:", "nw:h:", "ad:mx:", "ad:px:")) or "отмен" in title.lower():
        return "danger"
    if data.startswith(("tr:en:", "pr:ok:", "nw:go:", "ad:mb:")) or any(
        word in title.lower() for word in ("отправить", "опубликовать", "изучил", "принять", "сохранить")
    ):
        return "success"
    if title.startswith(("⬅", "Назад", "К списку", "К разделам")):
        return "link"
    return "primary"


def screen(title: str, body: str, rows) -> InputRichMessage:
    return InputRichMessage(html=f"<h2>🍽 {title}</h2><hr>{body}{buttons(rows)}")


def frame(title: str, body: str) -> InputRichMessage:
    """Рамка Hospitality Premium для сложных карточек, собираемых обработчиком."""
    return InputRichMessage(html=f"<h2>🍽 {title}</h2><hr>{body}")


async def show_training(message, text, markup, *, edit=False):
    if isinstance(text, InputRichMessage):
        if edit:
            return await message.edit_text(rich_message=text, parse_mode=None)
        return await message.bot.send_rich_message(chat_id=message.chat.id, rich_message=text)
    if edit:
        return await message.edit_text(text, reply_markup=markup)
    return await message.answer(text, reply_markup=markup)
