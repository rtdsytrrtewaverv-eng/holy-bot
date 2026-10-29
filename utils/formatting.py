# ==================== utils/formatting.py ====================
"""
Единое форматирование: подсказка по HTML-разметке и безопасная отправка,
чтобы разметка работала везде и не ломала сообщения при ошибках в тегах.
"""

import html
import logging
import re

from aiogram.exceptions import TelegramBadRequest

logger = logging.getLogger(__name__)


# Подсказка: какие теги поддерживаются (можно вставлять в любые тексты)
HINT = (
    "🎨 <b>Форматирование (HTML):</b>\n"
    "<b>жирный</b> · <i>курсив</i> · <u>подчёркнутый</u> · <s>зачёркнутый</s> · "
    "<code>код</code> · <a href='https://t.me'>ссылка</a> · <tg-spoiler>спойлер</tg-spoiler>"
)

HINT_SHORT = "🎨 Можно использовать HTML: <b>жирный</b>, <i>курсив</i>, <u>подчёркнутый</u>, <code>код</code>, <a href='https://t.me'>ссылка</a>"


def hint(short: bool = False) -> str:
    """Возвращает подсказку по форматированию."""
    return HINT_SHORT if short else HINT


# Регулярка для тегов Telegram HTML (для «мягкой» очистки при ошибке)
_TAG_RE = re.compile(r"</?(?:b|strong|i|em|u|ins|s|strike|del|code|pre|a|tg-spoiler|span|blockquote)(?:\s[^>]*)?>")


def strip_tags(text: str) -> str:
    """Убирает HTML-теги, оставляя только текст (для безопасного фолбэка)."""
    if not text:
        return ""
    return _TAG_RE.sub("", text)


def escape(text: str) -> str:
    """Экранирует текст, чтобы вставить его как есть (без разметки)."""
    return html.escape(text or "", quote=False)


async def send_safe(bot, chat_id: int, text: str = None, *, photo: str = None,
                    reply_markup=None, disable_web_page_preview: bool = True):
    """
    Отправляет сообщение с HTML и, если разметка битая, повторяет без разметки.
    Если задан photo — отправляет фото с подписью, иначе — текстовое сообщение.
    """
    if text is None:
        text = ""

    async def _try(parse_mode):
        if photo:
            return await bot.send_photo(
                chat_id=chat_id, photo=photo, caption=text,
                reply_markup=reply_markup, parse_mode=parse_mode
            )
        return await bot.send_message(
            chat_id=chat_id, text=text, reply_markup=reply_markup,
            parse_mode=parse_mode, disable_web_page_preview=disable_web_page_preview
        )

    try:
        return await _try("HTML")
    except TelegramBadRequest as e:
        if "can't parse entities" not in str(e) and "unsupported start tag" not in str(e):
            raise
        logger.warning("Битая HTML-разметка, отправляю без разметки: %s", e)
        return await _try(None)


async def edit_safe(message, text: str, reply_markup=None):
    """Редактирует текст сообщения, откатываясь к варианту без разметки при ошибке."""
    try:
        return await message.edit_text(text, reply_markup=reply_markup, parse_mode="HTML")
    except TelegramBadRequest as e:
        s = str(e)
        if "message is not modified" in s:
            return None
        if "can't parse entities" in s or "unsupported start tag" in s:
            logger.warning("Битая HTML-разметка (edit), отправляю без разметки: %s", e)
            return await message.edit_text(text, reply_markup=reply_markup)
        raise
