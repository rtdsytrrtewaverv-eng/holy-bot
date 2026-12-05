# ==================== handlers/user.py ====================
"""
Пользовательские хендлеры: /start, deep-link, проверка подписки, выдача файла.
"""

import logging

from aiogram import Router, F, Bot
from aiogram.types import Message, CallbackQuery
from aiogram.filters import Command, CommandStart, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramBadRequest

from database import (
    add_or_update_user, get_file_by_slug, get_text, get_media,
    increment_file_downloads, increment_downloads,
    is_maintenance, is_subscribe_required, is_admin,
    get_library_files, is_library_enabled,
    get_button_style, get_file_items, search_files,
)
from callbacks import SubsCallback, DownloadCallback, LibraryCallback
from keyboards.user_kb import (
    subscribe_keyboard, file_delivery_keyboard, start_keyboard,
    library_keyboard,
)
from utils.subscription import check_subscription
from utils.ui import normalize_slug_arg, paginate, format_date
from utils.files import send_file
from utils.formatting import send_safe
from states import LibrarySearchStates
from config import DEFAULT_HOWTO_URL

logger = logging.getLogger(__name__)

user_router = Router(name="user")


async def send_start_photo(bot: Bot, chat_id: int, text: str, reply_markup=None):
    """Отправляет стартовое сообщение с фото, если задано. Плавно откатывается к тексту."""
    media = await get_media("start_photo")
    if media and media.get("file_id"):
        try:
            return await send_safe(bot, chat_id, text, photo=media["file_id"], reply_markup=reply_markup)
        except Exception:
            pass
    return await send_safe(bot, chat_id, text, reply_markup=reply_markup)


async def handle_file_deeplink(message: Message, bot: Bot, payload: str):
    """
    Общая логика выдачи файла по payload вида 'file_<slug>'.
    Используется и deep-link, и обычным /start при ручном разборе.
    """
    if await is_maintenance():
        tech_text = await get_text("tech_works")
        await send_start_photo(bot, message.chat.id, tech_text)
        return

    slug = normalize_slug_arg(payload[len("file_"):])
    user_id = message.from_user.id
    username = message.from_user.username
    first_name = message.from_user.full_name

    await add_or_update_user(user_id, username, first_name)

    file_data = await get_file_by_slug(slug)
    if not file_data:
        logger.warning("Файл не найден по slug=%r (deep-link от %s)", slug, user_id)
        not_found_text = await get_text("file_not_found")
        await send_start_photo(bot, message.chat.id, not_found_text)
        return

    if await is_subscribe_required():
        subscribed, not_subscribed_channels = await check_subscription(bot, user_id)
        if not subscribed:
            await send_subscribe_screen(bot, message.chat.id, slug, not_subscribed_channels)
            return

    await deliver_file(bot, message.chat.id, file_data, user_id)


@user_router.message(CommandStart(deep_link=True))
async def cmd_start_deep_link(message: Message, bot: Bot, command: CommandObject):
    """
    Deep-link обработчик: https://t.me/MyBot?start=file_<slug>
    Обрабатывает любой deep-link, но реагирует только на префикс file_.
    """
    args = command.args or ""
    logger.info("Deep-link от %s: args=%r", message.from_user.id, args)

    # Не наш deep-link — показываем обычный старт
    if not args.startswith("file_"):
        await cmd_start(message, bot)
        return

    await handle_file_deeplink(message, bot, args)


@user_router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot):
    """Обычный /start (без deep-link параметра)."""
    logger.info("Обычный /start от %s: text=%r", message.from_user.id, message.text)

    # Защита: если Telegram всё же передал payload (например без пробела),
    # пробуем обработать его как deep-link вручную
    raw = (message.text or "").strip()
    if " " in raw:
        payload = raw.split(" ", 1)[1].strip()
        if payload.startswith("file_"):
            logger.info("Ручной разбор deep-link из /start: %r", payload)
            await handle_file_deeplink(message, bot, payload)
            return

    if await is_maintenance():
        tech_text = await get_text("tech_works")
        await send_start_photo(bot, message.chat.id, tech_text)
        return

    user_id = message.from_user.id
    username = message.from_user.username
    first_name = message.from_user.full_name

    await add_or_update_user(user_id, username, first_name)

    await _send_start(bot, message.chat.id, user_id, username, first_name)


async def _send_start(bot: Bot, chat_id: int, user_id: int, username: str = None, first_name: str = None):
    """Отправляет стартовый экран с актуальными настройками."""
    start_text_tpl = await get_text("start_text")
    start_text = start_text_tpl.replace(
        "{username}", f"@{username}" if username else (first_name or "")
    )
    admin_flag = await is_admin(user_id)
    lib_enabled = await is_library_enabled()
    lib_btn_text = (await get_text("library_button_text")).strip() or "Библиотека"
    main_style = await get_button_style("button_style_main")

    await send_start_photo(
        bot, chat_id, start_text,
        reply_markup=start_keyboard(
            is_admin=admin_flag,
            library_button_text=lib_btn_text,
            library_enabled=lib_enabled,
            main_style=main_style
        )
    )


async def send_subscribe_screen(bot: Bot, chat_id: int, slug: str, channels: list = None,
                                from_library: bool = False):
    """Отправляет экран подписки с фото (если задано) и кнопками подписки."""
    sub_text = await get_text("subscribe_text")
    kb = subscribe_keyboard(slug, channels, from_library=from_library)
    media = await get_media("subscribe_photo")
    if media and media.get("file_id"):
        try:
            await send_safe(bot, chat_id, sub_text, photo=media["file_id"], reply_markup=kb)
            return
        except Exception:
            pass
    await send_safe(bot, chat_id, sub_text, reply_markup=kb)


async def deliver_file(bot: Bot, chat_id: int, file_data: dict, user_id: int):
    """
    Выдаёт файл: сначала отправляет картинку-обложку (если задана) и сам файл,
    затем отдельным сообщением — описание с кнопками. Если описания нет —
    показываем только название без лишних смайлов.
    """
    howto_url = file_data.get("howto_url") or DEFAULT_HOWTO_URL
    howto_text = await get_text("howto_button_text") or "Как установить?"

    title = (file_data.get("title") or "").strip()
    description = (file_data.get("description") or "").strip()

    # 0) Обложка-картинка (если задана)
    if file_data.get("image_file_id"):
        try:
            await bot.send_photo(
                chat_id=chat_id,
                photo=file_data["image_file_id"],
                parse_mode="HTML"
            )
        except Exception as e:
            logger.error("Не удалось отправить обложку файла: %s", e)

    # 1) Отправляем основной файл (если задан) и все вложения.
    #    Основной файл идёт первым, затем — дополнительные вложения.
    items = await get_file_items(file_data["id"])
    file_sent = False
    sent_count = 0
    total_count = 0

    if file_data.get("file_id"):
        total_count += 1
        try:
            await send_file(bot, chat_id, file_data["file_type"], file_data["file_id"])
            file_sent = True
            sent_count += 1
        except Exception as e:
            logger.error(
                "Не удалось отправить основной файл slug=%r type=%r: %s",
                file_data.get("slug"), file_data.get("file_type"), e
            )

    for it in items:
        total_count += 1
        try:
            await send_file(bot, chat_id, it["item_type"], it["item_file_id"])
            file_sent = True
            sent_count += 1
        except Exception as e:
            logger.error(
                "Вложение id=%s (%s) не отправлено для slug=%r: %s",
                it.get("id"), it.get("item_type"), file_data.get("slug"), e
            )

    if file_sent:
        try:
            await increment_file_downloads(file_data["slug"])
            await increment_downloads(user_id)
        except Exception as e:
            logger.error("Не удалось обновить счётчики скачиваний: %s", e)

    if total_count > 1 and sent_count < total_count:
        try:
            await send_safe(
                bot, chat_id,
                f"⚠️ Отправлено {sent_count} из {total_count} файлов. "
                "Часть файлов недоступна — обновите их в админке."
            )
        except Exception:
            pass

    # 2) Текст выдачи: показываем только то, что заполнено (без лишних смайлов).
    #    Если ни названия, ни описания нет — отправляем только файл с кнопками.
    if title and description:
        conf_text_tpl = await get_text("subscription_confirmed")
        conf_text = conf_text_tpl.replace("{title}", title).replace("{description}", description)
    elif title:
        conf_text = f"<b>{title}</b>"
    elif description:
        conf_text = description
    else:
        conf_text = None

    # Дата обновления приложения (если есть)
    updated = format_date(file_data.get("updated_at"))
    if updated:
        line = f"📅 Обновлено: {updated}"
        conf_text = f"{conf_text}\n\n<i>{line}</i>" if conf_text else f"<i>{line}</i>"

    # 3) Отправляем текст с кнопками (или только кнопки, если текста нет)
    howto_style = await get_button_style("button_style_howto")
    back_style = await get_button_style("button_style_back")
    delivery_kb = file_delivery_keyboard(
        file_data["slug"], howto_url, howto_text,
        howto_style=howto_style, back_style=back_style
    )
    if conf_text:
        try:
            await send_safe(bot, chat_id, conf_text, reply_markup=delivery_kb)
        except Exception as e:
            logger.error("Не удалось отправить описание файла: %s", e)
    elif file_sent:
        # Текста нет — короткое служебное сообщение с кнопками.
        try:
            await send_safe(bot, chat_id, f"{title or file_data['slug']}", reply_markup=delivery_kb)
        except Exception as e:
            logger.error("Не удалось отправить кнопки: %s", e)

    # 4) Если файл не ушёл — честно сообщаем об ошибке
    if not file_sent:
        await send_safe(
            bot, chat_id,
            "<b>Файл не удалось отправить.</b>\n\n"
            "Администратору: обновите файл в админке "
            "(Файлы → файл → Заменить файл), "
            "так как file_id мог устареть."
        )


@user_router.callback_query(SubsCallback.filter(F.action == "check"))
async def cq_subscribe_check(callback: CallbackQuery, callback_data: SubsCallback, bot: Bot):
    """Проверка подписки после нажатия «✅ Я подписался»."""
    user_id = callback.from_user.id
    slug = callback_data.slug

    file_data = await get_file_by_slug(slug)
    if not file_data:
        await callback.answer("❌ Файл не найден", show_alert=True)
        try:
            await callback.message.delete()
        except Exception:
            pass
        not_found_text = await get_text("file_not_found")
        await bot.send_message(user_id, not_found_text, parse_mode="HTML")
        return

    subscribed, _ = await check_subscription(bot, user_id)
    if subscribed:
        # Тихая проверка: ничего лишнего не показываем, сразу выдаём файл.
        await callback.answer()
        try:
            await callback.message.delete()
        except Exception:
            pass
        await deliver_file(bot, user_id, file_data, user_id)
    else:
        await callback.answer("❌ Вы ещё не подписаны!", show_alert=True)


@user_router.callback_query(SubsCallback.filter(F.action == "help"))
async def cq_help(callback: CallbackQuery):
    """Кнопка «ℹ️ Помощь»."""
    help_text = await get_text("help_text")
    await callback.message.answer(help_text, parse_mode="HTML")
    await callback.answer()


@user_router.callback_query(SubsCallback.filter(F.action == "main_menu"))
async def cq_main_menu(callback: CallbackQuery, bot: Bot):
    """Кнопка «Главное меню» — возврат на стартовый экран."""
    user_id = callback.from_user.id
    username = callback.from_user.username
    first_name = callback.from_user.first_name
    try:
        await callback.message.delete()
    except Exception:
        pass
    # Удаляем рекламный виджет библиотеки, если он висит
    prev = _ad_widget_msgs.pop(user_id, None)
    if prev:
        try:
            await bot.delete_message(user_id, prev)
        except Exception:
            pass
    await _send_start(bot, user_id, user_id, username, first_name)
    await callback.answer()


@user_router.callback_query(DownloadCallback.filter())
async def cq_download_file(callback: CallbackQuery, callback_data: DownloadCallback, bot: Bot):
    """Кнопка «📥 Скачать файл» — отправляет файл."""
    slug = callback_data.slug
    user_id = callback.from_user.id
    file_data = await get_file_by_slug(slug)

    if not file_data:
        await callback.answer("❌ Файл не найден", show_alert=True)
        return

    await callback.answer("📥 Отправляю...")

    items = await get_file_items(file_data["id"])
    ok = 0
    total = 0
    if file_data.get("file_id"):
        total += 1
        try:
            await send_file(bot, user_id, file_data["file_type"], file_data["file_id"])
            ok += 1
        except Exception as e:
            logger.error("Основной файл не отправлен: %s", e)
    for it in items:
        total += 1
        try:
            await send_file(bot, user_id, it["item_type"], it["item_file_id"])
            ok += 1
        except Exception as e:
            logger.error("Вложение id=%s не отправлено: %s", it.get("id"), e)
    if total == 0:
        await callback.answer("❌ У записи нет файлов", show_alert=True)
        return
    if ok == 0:
        await callback.answer("❌ Ошибка отправки", show_alert=True)
        return
    if ok < total:
        await bot.send_message(user_id, f"⚠️ Отправлено {ok} из {total} файлов.")

    await increment_file_downloads(slug)
    await increment_downloads(user_id)


# ═══════════════════════════════════════════════════════════
# Команда /support
# ═══════════════════════════════════════════════════════════

@user_router.message(Command("support"))
async def cmd_support(message: Message):
    support_tpl = await get_text("support_text")
    support_username = await get_text("support_username")
    text = support_tpl.format(username=support_username)
    await message.answer(text, parse_mode="HTML")


# ═══════════════════════════════════════════════════════════
# Команда /help
# ═══════════════════════════════════════════════════════════

@user_router.message(Command("help"))
async def cmd_help(message: Message):
    help_text = await get_text("help_text")
    await message.answer(help_text, parse_mode="HTML")


# ═══════════════════════════════════════════════════════════
# Библиотека приложений (доступ только для подписчиков)
# ═══════════════════════════════════════════════════════════

async def _check_subscription_or_deny(bot: Bot, chat_id: int, user_id: int) -> bool:
    """Проверяет подписку. Если не подписан — показывает экран подписки и возвращает False."""
    if not await is_subscribe_required():
        return True
    subscribed, not_subscribed_channels = await check_subscription(bot, user_id)
    if not subscribed:
        await send_subscribe_screen(bot, chat_id, "", not_subscribed_channels, from_library=True)
        return False
    return True


@user_router.callback_query(LibraryCallback.filter(F.action == "open"))
async def cq_library_open(callback: CallbackQuery, bot: Bot):
    """Кнопка «Библиотека» — открывает библиотеку приложений."""
    user_id = callback.from_user.id
    await add_or_update_user(
        user_id, callback.from_user.username, callback.from_user.full_name
    )
    await callback.answer()

    if not await is_library_enabled():
        return

    if await is_maintenance():
        tech_text = await get_text("tech_works")
        await send_safe(bot, user_id, tech_text)
        return

    if not await _check_subscription_or_deny(bot, user_id, user_id):
        return

    await _show_library(bot, user_id, page=0, send_ad_widget=True)


async def _get_ad_button():
    """Возвращает (text, url) рекламной кнопки или None."""
    from database import get_setting
    if await get_setting("ad_enabled") != "1":
        return None
    btn = (await get_setting("ad_button_text")).strip()
    url = (await get_setting("ad_button_url")).strip()
    if btn and url:
        return (btn, url)
    return None


async def _ad_inline_text():
    """
    Возвращает inline-текст рекламы (без фото/виджета) или ''.
    Если выбран виджет-реклама — inline-текст не используется.
    """
    from database import get_setting
    if await get_setting("ad_enabled") != "1":
        return ""
    try:
        wid = int(await get_setting("ad_widget_id") or 0)
    except (TypeError, ValueError):
        wid = 0
    if wid:
        return ""
    return (await get_setting("ad_text")).strip()


# Запоминаем id последнего рекламного виджета у пользователя,
# чтобы не копить одинаковые сообщения при повторном открытии библиотеки.
_ad_widget_msgs: dict = {}


async def _send_ad_widget_once(bot: Bot, chat_id: int):
    """Отправляет рекламный виджет при открытии библиотеки (предыдущий удаляет)."""
    from database import get_setting, get_widget

    # Сначала удаляем прошлый рекламный виджет этого пользователя
    prev = _ad_widget_msgs.pop(chat_id, None)
    if prev:
        try:
            await bot.delete_message(chat_id, prev)
        except Exception:
            pass

    if await get_setting("ad_enabled") != "1":
        return
    try:
        wid = int(await get_setting("ad_widget_id") or 0)
    except (TypeError, ValueError):
        wid = 0
    if not wid:
        return
    w = await get_widget(wid)
    if not (w and w.get("is_active")):
        return
    from utils.rich import send_widget
    try:
        msg = await send_widget(
            bot, chat_id,
            html=w.get("html") or "",
            photo_id=w.get("photo_id") or "",
            button_text=w.get("button_text") or "",
            button_url=w.get("button_url") or "",
        )
        if msg is not None and getattr(msg, "message_id", None):
            _ad_widget_msgs[chat_id] = msg.message_id
    except Exception as e:
        logger.error("Не удалось отправить рекламный виджет: %s", e)


def _compose_library_text(title: str, base_text: str, is_search: bool,
                          query: str, count: int, ad_text: str, ad_pos: str) -> str:
    """Собирает текст библиотеки, встраивая рекламу сверху или снизу."""
    if is_search:
        header = (
            f"<b>🔎 Поиск: {query or '—'}</b>\n\n"
            + (f"Найдено: <b>{count}</b>" if count else "<i>Ничего не найдено.</i>")
        )
    else:
        header = base_text + f"\n\n📦 Всего приложений: <b>{count}</b>"

    if ad_text:
        ad_block = f"<blockquote>📰 {ad_text}</blockquote>"
        if ad_pos == "top":
            return f"{ad_block}\n\n{header}"
        return f"{header}\n\n{ad_block}"
    return header


async def _show_library(bot: Bot, chat_id: int, page: int, query: str = None,
                        edit_message=None, send_ad_widget: bool = False):
    """
    Показывает библиотеку одним сообщением.
    - edit_message: если задано — редактируем это сообщение (без нового/рекламы-виджета).
    - send_ad_widget: отправить рекламный виджет один раз (при открытии).
    Реклама-текст встраивается в то же сообщение; кнопка — в клавиатуру.
    """
    from database import get_setting
    is_search = query is not None
    view = await get_setting("library_view")
    use_store = (view == "store") and not is_search and edit_message is None

    if is_search:
        files = await search_files(query, library_only=True)
    else:
        files = await get_library_files()

    # Витрина — всё в одном сообщении без пагинации
    if use_store:
        total_pages = 1
        paged = files
    else:
        paged, total_pages = paginate(files, page, per_page=8)

    title = (await get_text("library_title")).strip() or "Библиотека приложений"
    text_tpl = await get_text("library_text")
    if not text_tpl.strip():
        text_tpl = "<b>{title}</b>\n\nВыберите приложение из списка ниже."
    base_text = text_tpl.replace("{title}", title)

    ad_text = await _ad_inline_text()
    ad_pos = await get_setting("ad_position")
    ad_button = await _get_ad_button()
    style = await get_button_style("button_style_library")
    search_enabled = (await get_setting("library_search_enabled")) != "0"

    kb = await library_keyboard(
        paged, page, total_pages, style=style,
        search_enabled=search_enabled and not is_search,
        is_search=is_search,
        ad_button=ad_button,
    )

    # Витрина: рекламный виджет один раз + красивое rich-сообщение
    if use_store:
        if send_ad_widget:
            await _send_ad_widget_once(bot, chat_id)
        me = await bot.get_me()
        from utils.store import build_store_html, rich_to_telegram_html
        subtitle = base_text.replace(title, "").strip()
        store_html = build_store_html(files, title, subtitle, me.username)
        fallback = rich_to_telegram_html(store_html)
        if ad_text:
            fallback = f"{ad_text}\n\n{fallback}" if ad_pos == "top" else f"{fallback}\n\n{ad_text}"
        from utils.rich import send_widget
        await send_widget(bot, chat_id, store_html, fallback_text=fallback, reply_markup=kb)
        return

    text = _compose_library_text(title, base_text, is_search, query or "",
                                 len(files), ad_text, ad_pos)

    if edit_message is not None:
        try:
            await edit_message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except TelegramBadRequest as e:
            if "message is not modified" not in str(e):
                raise
        return

    if send_ad_widget:
        await _send_ad_widget_once(bot, chat_id)

    await send_safe(bot, chat_id, text, reply_markup=kb)


@user_router.callback_query(LibraryCallback.filter(F.action == "page"))
async def cq_library_page(callback: CallbackQuery, callback_data: LibraryCallback, bot: Bot):
    """Переключение страницы — редактируем то же сообщение (без новых сообщений и рекламы)."""
    if await is_maintenance():
        await callback.answer()
        return
    await callback.answer()
    await _show_library(bot, callback.from_user.id, page=callback_data.page,
                        edit_message=callback.message)


@user_router.callback_query(LibraryCallback.filter(F.action == "search"))
async def cq_library_search(callback: CallbackQuery, state: FSMContext):
    """Запуск поиска по библиотеке."""
    await callback.answer()
    await state.set_state(LibrarySearchStates.query)
    await callback.message.edit_text(
        "<b>🔎 Поиск приложений</b>\n\n"
        "Введите название приложения.\n"
        "Поиск идёт по названию, описанию и ссылке (slug).\n\n"
        "Используйте /cancel для отмены.",
        parse_mode="HTML"
    )


@user_router.message(Command("cancel"), StateFilter(LibrarySearchStates))
async def cmd_cancel_library_search(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("🚫 Поиск отменён.")


@user_router.message(LibrarySearchStates.query)
async def library_search_query(message: Message, state: FSMContext, bot: Bot):
    """Обрабатывает поисковый запрос."""
    query = (message.text or "").strip()
    await state.clear()
    if not query:
        await message.answer("❌ Пустой запрос. Попробуйте снова.")
        return
    if not await _check_subscription_or_deny(bot, message.chat.id, message.from_user.id):
        return
    await _show_library(bot, message.chat.id, page=0, query=query)


@user_router.callback_query(LibraryCallback.filter(F.action == "show"))
async def cq_library_show(callback: CallbackQuery, callback_data: LibraryCallback, bot: Bot):
    """Показ конкретного приложения из библиотеки."""
    user_id = callback.from_user.id
    await callback.answer()

    if not await _check_subscription_or_deny(bot, user_id, user_id):
        try:
            await callback.message.delete()
        except Exception:
            pass
        return

    from database import get_file_by_id
    file_data = await get_file_by_id(callback_data.file_id)
    if not file_data:
        await callback.answer("Файл не найден", show_alert=True)
        return

    await deliver_file(bot, user_id, file_data, user_id)


@user_router.callback_query(LibraryCallback.filter(F.action == "noop"))
async def cq_library_noop(callback: CallbackQuery):
    await callback.answer()


@user_router.callback_query(LibraryCallback.filter(F.action == "check"))
async def cq_library_check(callback: CallbackQuery, bot: Bot):
    """«Я подписался» из библиотеки — повторная проверка подписки и вход в библиотеку."""
    user_id = callback.from_user.id
    subscribed, _ = await check_subscription(bot, user_id)
    if not subscribed:
        await callback.answer("Вы ещё не подписаны!", show_alert=True)
        return
    # Тихая проверка: без всплывающего «Подписка подтверждена».
    await callback.answer()
    try:
        await callback.message.delete()
    except Exception:
        pass
    await _show_library(bot, user_id, page=0)