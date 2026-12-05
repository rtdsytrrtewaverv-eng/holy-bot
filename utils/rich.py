# ==================== utils/rich.py ====================
"""
Отправка HTML-виджетов (rich messages) с автоматическим откатом:
если сервер не поддерживает sendRichMessage — отправляем обычное
сообщение с HTML-разметкой и фото.
"""

import logging

from aiogram.exceptions import TelegramBadRequest

logger = logging.getLogger(__name__)


def _rich_supported_error(e: Exception) -> bool:
    """Похоже ли, что ошибка из-за неподдержки rich-сообщений."""
    s = str(e).lower()
    return any(k in s for k in (
        "method not found", "not found", "not implemented",
        "unknown method", "unsupported", "wrong method",
    ))


async def send_widget(bot, chat_id: int, html: str, photo_id: str = "",
                      button_text: str = "", button_url: str = "",
                      reply_markup=None, fallback_text: str = None,
                      use_rich: bool = True):
    """
    Отправляет HTML-виджет. Сначала пробует send_rich_message (встроенный
    HTML-виджет Telegram), при неудаче — обычное сообщение с HTML и фото.

    fallback_text — готовый Telegram-HTML для отката (если None — конвертируем).
    use_rich — если False, сразу отправляем обычным сообщением.
    Возвращает True при успехе.
    """
    from aiogram.types import InputRichMessage, InlineKeyboardMarkup, InlineKeyboardButton

    html = html or ""
    # Соберём клавиатуру: либо переданную, либо из кнопки виджета
    markup = reply_markup
    if markup is None and button_text and button_url:
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=button_text, url=button_url)
        ]])

    # 1) Пробуем настоящий rich message
    if use_rich:
        try:
            await bot.send_rich_message(
                chat_id=chat_id,
                rich_message=InputRichMessage(html=html),
                reply_markup=markup,
            )
            return True
        except TelegramBadRequest as e:
            if not _rich_supported_error(e):
                logger.warning("send_rich_message не сработал: %s", e)
        except Exception as e:
            logger.warning("send_rich_message недоступен: %s", e)

    # 2) Откат: обычное сообщение (с фото, если задано)
    from utils.formatting import send_safe
    if fallback_text is None:
        from utils.store import rich_to_telegram_html
        fallback_text = rich_to_telegram_html(html)
    try:
        if photo_id:
            await send_safe(bot, chat_id, fallback_text, photo=photo_id, reply_markup=markup)
        else:
            await send_safe(bot, chat_id, fallback_text, reply_markup=markup)
        return True
    except Exception as e:
        logger.error("Не удалось отправить виджет даже как текст: %s", e)
        return False
