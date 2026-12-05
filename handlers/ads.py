# ==================== handlers/ads.py ====================
"""
Реклама в библиотеке: текст, фото, кнопка. Управление из настроек.
"""

import logging

from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.filters import Command, StateFilter
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import (
    is_admin, get_setting, set_setting, get_media, set_media,
)
from callbacks import AdCallback
from states import AdStates
from keyboards.common_kb import back_and_menu
from utils import formatting as fmt
from utils.rich import send_widget

logger = logging.getLogger(__name__)

ads_router = Router(name="ads")


def _ads_menu_kb():
    builder = InlineKeyboardBuilder()
    builder.button(text="🧩 Виджет-реклама (rich)", callback_data=AdCallback(action="widget_menu"))
    builder.button(text="✏️ Текст рекламы", callback_data=AdCallback(action="edit_text"))
    builder.button(text="🖼 Фото рекламы", callback_data=AdCallback(action="edit_photo"))
    builder.button(text="🔗 Кнопка: текст", callback_data=AdCallback(action="edit_button"))
    builder.button(text="🌐 Кнопка: ссылка", callback_data=AdCallback(action="edit_url"))
    builder.button(text="⬆️⬇️ Позиция (верх/низ)", callback_data=AdCallback(action="position"))
    builder.button(text="👁 Предпросмотр", callback_data=AdCallback(action="preview"))
    builder.button(text="🔛 Вкл/Выкл", callback_data=AdCallback(action="toggle"))
    builder.attach(back_and_menu("settings"))
    builder.adjust(1)
    return builder


async def ads_menu_handler(callback: CallbackQuery):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    enabled = await get_setting("ad_enabled") == "1"
    text = await get_setting("ad_text")
    btn = await get_setting("ad_button_text")
    url = await get_setting("ad_button_url")
    pos = await get_setting("ad_position")
    media = await get_media("ad_photo")
    has_photo = bool(media and media.get("file_id"))

    from database import get_widget
    try:
        wid = int(await get_setting("ad_widget_id") or 0)
    except (TypeError, ValueError):
        wid = 0
    widget_name = "—"
    if wid:
        w = await get_widget(wid)
        widget_name = (w.get("title") if w else None) or f"ID {wid}"

    status = "✅ Включена" if enabled else "❌ Выключена"
    preview = (text[:100] + "…") if len(text) > 100 else (text or "—")

    body = (
        f"<b>📰 Реклама в библиотеке</b>\n\n"
        f"Статус: {status}\n"
        f"Позиция: {'⬆️ Сверху' if pos == 'top' else '⬇️ Снизу'}\n"
        f"🧩 Виджет-реклама: <b>{fmt.escape(widget_name)}</b>\n"
        f"Фото: {'✅ Есть' if has_photo else '— Нет'}\n"
        f"Кнопка: {fmt.escape(btn) if btn else '—'} → {fmt.escape(url) if url else '—'}\n\n"
        f"<b>Текст:</b>\n<i>{fmt.escape(preview)}</i>\n\n"
        f"<i>Если выбран виджет — показывается он, иначе обычная реклама ниже.</i>"
    )

    try:
        await callback.message.edit_text(
            body, reply_markup=_ads_menu_kb().as_markup(), parse_mode="HTML"
        )
    except Exception:
        pass
    await callback.answer()


@ads_router.callback_query(AdCallback.filter(F.action == "widget_menu"))
async def cq_ads_widget_menu(callback: CallbackQuery):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    from database import get_widgets
    widgets = await get_widgets()
    try:
        cur = int(await get_setting("ad_widget_id") or 0)
    except (TypeError, ValueError):
        cur = 0

    builder = InlineKeyboardBuilder()
    mark_off = "✅ " if cur == 0 else ""
    builder.button(text=f"{mark_off}🚫 Без виджета (обычная реклама)", callback_data=AdCallback(action="set_widget", value="0"))
    for w in widgets:
        mark = "✅ " if cur == w["id"] else ""
        label = (w.get("title") or f"Виджет #{w['id']}")[:35]
        builder.button(
            text=f"{mark}🧩 {label}",
            callback_data=AdCallback(action="set_widget", value=str(w["id"]))
        )
    builder.button(text="⬅️ Назад", callback_data=AdCallback(action="menu"))
    builder.adjust(1)
    await callback.message.edit_text(
        "<b>🧩 Виджет-реклама</b>\n\n"
        "Выберите виджет, который будет показываться как реклама в библиотеке.\n"
        "Виджеты создаются в разделе <b>👑 Админка → 📰 Виджеты</b>.",
        reply_markup=builder.as_markup(),
        parse_mode="HTML"
    )
    await callback.answer()


@ads_router.callback_query(AdCallback.filter(F.action == "set_widget"))
async def cq_ads_set_widget(callback: CallbackQuery, callback_data: AdCallback):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await set_setting("ad_widget_id", callback_data.value or "0")
    await callback.answer("✅ Виджет-реклама выбран", show_alert=True)
    await ads_menu_handler(callback)


@ads_router.callback_query(AdCallback.filter(F.action == "menu"))
async def cq_ads_menu(callback: CallbackQuery):
    await ads_menu_handler(callback)


@ads_router.callback_query(AdCallback.filter(F.action == "toggle"))
async def cq_ads_toggle(callback: CallbackQuery):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    cur = await get_setting("ad_enabled")
    new_val = "0" if cur == "1" else "1"
    await set_setting("ad_enabled", new_val)
    await callback.answer(f"Реклама {'включена' if new_val == '1' else 'выключена'}")
    await ads_menu_handler(callback)


@ads_router.callback_query(AdCallback.filter(F.action == "position"))
async def cq_ads_position(callback: CallbackQuery):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    cur = await get_setting("ad_position")
    new_val = "bottom" if cur == "top" else "top"
    await set_setting("ad_position", new_val)
    await callback.answer(f"Позиция: {'сверху' if new_val == 'top' else 'снизу'}")
    await ads_menu_handler(callback)


@ads_router.callback_query(AdCallback.filter(F.action == "preview"))
async def cq_ads_preview(callback: CallbackQuery, bot: Bot):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await callback.answer("👁 Отправляю предпросмотр…")

    # Если выбран виджет-реклама — показываем его
    try:
        wid = int(await get_setting("ad_widget_id") or 0)
    except (TypeError, ValueError):
        wid = 0
    if wid:
        from database import get_widget
        from utils.rich import send_widget
        w = await get_widget(wid)
        if w:
            await send_widget(
                bot, callback.from_user.id,
                html=w.get("html") or "",
                photo_id=w.get("photo_id") or "",
                button_text=w.get("button_text") or "",
                button_url=w.get("button_url") or "",
            )
            return

    text = await get_setting("ad_text")
    btn = await get_setting("ad_button_text")
    url = await get_setting("ad_button_url")
    media = await get_media("ad_photo")
    photo = media.get("file_id") if media else ""

    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = None
    if btn and url:
        markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=btn, url=url)]])
    try:
        if photo:
            await bot.send_photo(callback.from_user.id, photo, caption=text or " ",
                                 reply_markup=markup, parse_mode="HTML")
        else:
            await bot.send_message(callback.from_user.id, text or "—",
                                   reply_markup=markup, parse_mode="HTML")
    except Exception as e:
        await bot.send_message(callback.from_user.id, f"❌ Ошибка предпросмотра: {e}")


@ads_router.callback_query(AdCallback.filter(F.action == "edit_text"))
async def cq_ads_edit_text(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await state.set_state(AdStates.text)
    await callback.message.edit_text(
        "<b>✏️ Текст рекламы</b>\n\n"
        f"{fmt.hint()}\n\n"
        "Отправьте текст. Или <code>-</code> чтобы очистить.\n"
        "Используйте /cancel для отмены.",
        reply_markup=back_and_menu("settings").as_markup(),
        parse_mode="HTML"
    )
    await callback.answer()


@ads_router.message(AdStates.text)
async def ads_text(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        return
    value = (message.text or message.caption or "").strip()
    if value == "-":
        value = ""
    await set_setting("ad_text", value)
    await state.clear()
    await message.answer("✅ Текст рекламы обновлён.")


@ads_router.callback_query(AdCallback.filter(F.action == "edit_button"))
async def cq_ads_edit_button(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await state.set_state(AdStates.button_text)
    await callback.message.edit_text(
        "<b>🔗 Текст кнопки рекламы</b>\n\n"
        "Например: <code>Перейти на канал</code>\n"
        "Или <code>-</code> чтобы убрать кнопку.\n"
        "Используйте /cancel для отмены.",
        reply_markup=back_and_menu("settings").as_markup(),
        parse_mode="HTML"
    )
    await callback.answer()


@ads_router.message(AdStates.button_text)
async def ads_button_text(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        return
    value = (message.text or "").strip()
    if value == "-":
        value = ""
    await set_setting("ad_button_text", value)
    await state.clear()
    await message.answer("✅ Текст кнопки обновлён.")


@ads_router.callback_query(AdCallback.filter(F.action == "edit_url"))
async def cq_ads_edit_url(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await state.set_state(AdStates.button_url)
    await callback.message.edit_text(
        "<b>🌐 Ссылка кнопки рекламы</b>\n\n"
        "Например: <code>https://t.me/holy_IPA</code>\n"
        "Или <code>-</code> чтобы убрать.\n"
        "Используйте /cancel для отмены.",
        reply_markup=back_and_menu("settings").as_markup(),
        parse_mode="HTML"
    )
    await callback.answer()


@ads_router.message(AdStates.button_url)
async def ads_button_url(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        return
    value = (message.text or "").strip()
    if value == "-":
        value = ""
    await set_setting("ad_button_url", value)
    await state.clear()
    await message.answer("✅ Ссылка кнопки обновлена.")


@ads_router.callback_query(AdCallback.filter(F.action == "edit_photo"))
async def cq_ads_edit_photo(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await state.set_state(AdStates.photo)
    await callback.message.edit_text(
        "<b>🖼 Фото рекламы</b>\n\n"
        "Отправьте фото. Или <code>-</code> чтобы удалить фото.\n"
        "Используйте /cancel для отмены.",
        reply_markup=back_and_menu("settings").as_markup(),
        parse_mode="HTML"
    )
    await callback.answer()


@ads_router.message(AdStates.photo, F.photo)
async def ads_photo(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        return
    await set_media("ad_photo", message.photo[-1].file_id, "photo")
    await state.clear()
    await message.answer("✅ Фото рекламы обновлено.")


@ads_router.message(AdStates.photo)
async def ads_photo_skip(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        return
    if message.text and message.text.strip() == "-":
        await set_media("ad_photo", "", "photo")
        await state.clear()
        await message.answer("🗑 Фото рекламы удалено.")
    else:
        await message.answer("❌ Отправьте фото или <code>-</code>, либо /cancel.", parse_mode="HTML")


@ads_router.message(Command("cancel"), StateFilter(AdStates))
async def ads_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("🚫 Отменено.")
