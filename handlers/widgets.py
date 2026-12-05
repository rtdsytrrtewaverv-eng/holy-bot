# ==================== handlers/widgets.py ====================
"""
HTML-виджеты (rich messages) — админ-раздел.
Позволяет создавать красиво оформленные сообщения (заголовки, списки, фото,
кнопки) и отправлять их пользователям. Если сервер не поддерживает
sendRichMessage — бот отправит обычное HTML-сообщение.
"""

import logging

from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.filters import Command, StateFilter
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import (
    is_admin, add_widget, get_widgets, get_widget, update_widget, delete_widget,
)
from callbacks import WidgetCallback
from states import WidgetStates
from keyboards.common_kb import back_and_menu
from utils import formatting as fmt
from utils.rich import send_widget

logger = logging.getLogger(__name__)

widgets_router = Router(name="widgets")


def _widgets_menu_kb(widgets: list):
    builder = InlineKeyboardBuilder()
    for w in widgets:
        label = (w.get("title") or f"Виджет #{w['id']}")[:35]
        mark = "✅" if w.get("is_active") else "⛔️"
        builder.button(
            text=f"{mark} {label}",
            callback_data=WidgetCallback(action="edit", widget_id=w["id"])
        )
    builder.button(text="➕ Создать виджет", callback_data=WidgetCallback(action="add"))
    builder.attach(back_and_menu("admin"))
    builder.adjust(1)
    return builder


async def widgets_menu_handler(callback: CallbackQuery):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    widgets = await get_widgets()
    text = (
        "<b>📰 HTML-виджеты</b>\n\n"
        "Красивые сообщения с заголовками, списками, фото и кнопками.\n"
        "Отправляются как встроенные HTML-виджеты Telegram "
        "(если не поддерживаются — как обычное сообщение).\n\n"
        f"Всего виджетов: <b>{len(widgets)}</b>"
    )
    try:
        await callback.message.edit_text(
            text, reply_markup=_widgets_menu_kb(widgets).as_markup(), parse_mode="HTML"
        )
    except Exception:
        pass
    await callback.answer()


@widgets_router.callback_query(WidgetCallback.filter(F.action == "menu"))
async def cq_widgets_menu(callback: CallbackQuery):
    await widgets_menu_handler(callback)


async def _widget_edit_view(callback: CallbackQuery, widget_id: int):
    w = await get_widget(widget_id)
    if not w:
        await callback.answer("❌ Виджет не найден", show_alert=True)
        return
    status = "✅ Включён" if w.get("is_active") else "⛔️ Выключен"
    preview = (w.get("html") or "")[:300]
    text = (
        f"<b>📰 {fmt.escape(w.get('title') or 'Виджет')}</b>\n\n"
        f"Статус: {status}\n"
        f"Фото: {'✅ Есть' if w.get('photo_id') else '— Нет'}\n"
        f"Кнопка: {fmt.escape(w.get('button_text') or '—')} → {fmt.escape(w.get('button_url') or '—')}\n\n"
        f"<b>HTML:</b>\n<code>{fmt.escape(preview)}</code>"
    )
    builder = InlineKeyboardBuilder()
    builder.button(text="👁 Предпросмотр", callback_data=WidgetCallback(action="preview", widget_id=widget_id))
    builder.button(text="📨 Отправить себе", callback_data=WidgetCallback(action="send", widget_id=widget_id))
    builder.button(text="✏️ Изменить HTML", callback_data=WidgetCallback(action="edit_html", widget_id=widget_id))
    builder.button(text="🖼 Фото", callback_data=WidgetCallback(action="edit_photo", widget_id=widget_id))
    builder.button(text="🔗 Кнопка", callback_data=WidgetCallback(action="edit_button", widget_id=widget_id))
    builder.button(text="🔛 Вкл/Выкл", callback_data=WidgetCallback(action="toggle", widget_id=widget_id))
    builder.button(text="🗑 Удалить", callback_data=WidgetCallback(action="delete", widget_id=widget_id))
    builder.button(text="⬅️ Назад", callback_data=WidgetCallback(action="menu"))
    builder.adjust(1)
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()


@widgets_router.callback_query(WidgetCallback.filter(F.action == "edit"))
async def cq_widget_edit(callback: CallbackQuery, callback_data: WidgetCallback):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await _widget_edit_view(callback, callback_data.widget_id)


@widgets_router.callback_query(WidgetCallback.filter(F.action == "add"))
async def cq_widget_add(callback: CallbackQuery, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await state.set_state(WidgetStates.title)
    await callback.message.edit_text(
        "<b>➕ Новый HTML-виджет</b>\n\n"
        "Введите название виджета (для админки).\n"
        "Используйте /cancel для отмены.",
        parse_mode="HTML"
    )
    await callback.answer()


@widgets_router.message(WidgetStates.title)
async def widget_title(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        return
    await state.update_data(title=(message.text or "").strip())
    await state.set_state(WidgetStates.html)
    await message.answer(
        "<b>📝 Введите содержимое виджета (HTML)</b>\n\n"
        "Поддерживаются заголовки, списки, цитаты, фото и т.д.\n\n"
        "<b>Пример:</b>\n"
        "<code>&lt;h1&gt;Заголовок&lt;/h1&gt;\n"
        "&lt;p&gt;Текст с &lt;b&gt;жирным&lt;/b&gt; и &lt;i&gt;курсивом&lt;/i&gt;.&lt;/p&gt;\n"
        "&lt;ul&gt;&lt;li&gt;Пункт 1&lt;/li&gt;&lt;li&gt;Пункт 2&lt;/li&gt;&lt;/ul&gt;\n"
        "&lt;blockquote&gt;Цитата&lt;/blockquote&gt;</code>\n\n"
        "Отправьте HTML-код. Используйте /cancel для отмены.",
        parse_mode="HTML"
    )


@widgets_router.message(WidgetStates.html)
async def widget_html(message: Message, state: FSMContext, bot: Bot):
    if not await is_admin(message.from_user.id):
        return
    html = (message.text or "").strip()
    data = await state.get_data()
    if data.get("edit_id"):
        # редактирование существующего виджета
        await update_widget(data["edit_id"], html=html)
        await state.clear()
        await message.answer("✅ HTML обновлён.")
        w = await get_widget(data["edit_id"])
        await _send_widget_to(bot, message.chat.id, w)
        return
    await state.update_data(html=html)
    await state.set_state(WidgetStates.photo)
    await message.answer(
        "<b>🖼 Отправьте фото для виджета (опционально)</b>\n\n"
        "Или отправьте <code>-</code> чтобы пропустить.",
        parse_mode="HTML"
    )


@widgets_router.message(WidgetStates.photo, F.photo)
async def widget_photo(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        return
    data = await state.get_data()
    if data.get("edit_photo_id"):
        await update_widget(data["edit_photo_id"], photo_id=message.photo[-1].file_id)
        await state.clear()
        await message.answer("✅ Фото обновлено.")
        return
    await state.update_data(photo_id=message.photo[-1].file_id)
    await state.set_state(WidgetStates.button_text)
    await message.answer(
        "<b>🔗 Текст кнопки (опционально)</b>\n\n"
        "Или <code>-</code> чтобы без кнопки.",
        parse_mode="HTML"
    )


@widgets_router.message(WidgetStates.photo)
async def widget_photo_skip(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        return
    data = await state.get_data()
    if data.get("edit_photo_id"):
        await update_widget(data["edit_photo_id"], photo_id="")
        await state.clear()
        await message.answer("🗑 Фото удалено.")
        return
    await state.update_data(photo_id="")
    await state.set_state(WidgetStates.button_text)
    await message.answer(
        "<b>🔗 Текст кнопки (опционально)</b>\n\n"
        "Или <code>-</code> чтобы без кнопки.",
        parse_mode="HTML"
    )


@widgets_router.message(WidgetStates.button_text)
async def widget_button_text(message: Message, state: FSMContext):
    if not await is_admin(message.from_user.id):
        return
    value = (message.text or "").strip()
    await state.update_data(button_text="" if value == "-" else value)
    await state.set_state(WidgetStates.button_url)
    await message.answer(
        "<b>🌐 Ссылка кнопки</b>\n\n"
        "Или <code>-</code> чтобы без кнопки.",
        parse_mode="HTML"
    )


@widgets_router.message(WidgetStates.button_url)
async def widget_button_url(message: Message, state: FSMContext, bot: Bot):
    if not await is_admin(message.from_user.id):
        return
    value = (message.text or "").strip()
    data = await state.get_data()
    btn_text = data.get("button_text", "")
    btn_url = "" if value == "-" else value

    # Режим редактирования существующего виджета
    if data.get("edit_button_id"):
        await update_widget(data["edit_button_id"], button_text=btn_text, button_url=btn_url)
        await state.clear()
        await message.answer("✅ Кнопка обновлена.")
        w = await get_widget(data["edit_button_id"])
        await _send_widget_to(bot, message.chat.id, w)
        return

    wid = await add_widget(
        title=data.get("title", ""),
        html=data.get("html", ""),
        photo_id=data.get("photo_id", ""),
        button_text=btn_text,
        button_url=btn_url,
    )
    await state.clear()
    await message.answer(
        f"✅ Виджет создан (ID: <code>{wid}</code>).",
        parse_mode="HTML"
    )
    # предпросмотр сразу
    w = await get_widget(wid)
    await _send_widget_to(bot, message.chat.id, w)


@widgets_router.callback_query(WidgetCallback.filter(F.action == "edit_html"))
async def cq_widget_edit_html(callback: CallbackQuery, callback_data: WidgetCallback, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await state.set_state(WidgetStates.html)
    await state.update_data(edit_id=callback_data.widget_id, title="", photo_id="", button_text="", button_url="")
    await callback.message.edit_text(
        "<b>✏️ Изменить HTML</b>\n\n"
        "Отправьте новый HTML-код виджета.\n"
        "Используйте /cancel для отмены.",
        parse_mode="HTML"
    )
    await callback.answer()


@widgets_router.callback_query(WidgetCallback.filter(F.action == "edit_photo"))
async def cq_widget_edit_photo(callback: CallbackQuery, callback_data: WidgetCallback, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await state.set_state(WidgetStates.photo)
    await state.update_data(edit_photo_id=callback_data.widget_id)
    await callback.message.edit_text(
        "<b>🖼 Фото виджета</b>\n\n"
        "Отправьте фото или <code>-</code> чтобы удалить.\n"
        "Используйте /cancel для отмены.",
        parse_mode="HTML"
    )
    await callback.answer()


@widgets_router.callback_query(WidgetCallback.filter(F.action == "edit_button"))
async def cq_widget_edit_button(callback: CallbackQuery, callback_data: WidgetCallback, state: FSMContext):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await state.set_state(WidgetStates.button_text)
    await state.update_data(edit_button_id=callback_data.widget_id)
    await callback.message.edit_text(
        "<b>🔗 Текст кнопки</b>\n\n"
        "Отправьте текст, затем ссылку. Или <code>-</code> чтобы убрать кнопку.\n"
        "Используйте /cancel для отмены.",
        parse_mode="HTML"
    )
    await callback.answer()


@widgets_router.callback_query(WidgetCallback.filter(F.action == "toggle"))
async def cq_widget_toggle(callback: CallbackQuery, callback_data: WidgetCallback):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    w = await get_widget(callback_data.widget_id)
    if w:
        await update_widget(callback_data.widget_id, is_active=0 if w.get("is_active") else 1)
    await callback.answer("✅ Обновлено")
    await _widget_edit_view(callback, callback_data.widget_id)


@widgets_router.callback_query(WidgetCallback.filter(F.action == "delete"))
async def cq_widget_delete(callback: CallbackQuery, callback_data: WidgetCallback):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    await delete_widget(callback_data.widget_id)
    await callback.answer("🗑 Удалено", show_alert=True)
    await widgets_menu_handler(callback)


@widgets_router.callback_query(WidgetCallback.filter(F.action.in_({"preview", "send"})))
async def cq_widget_send(callback: CallbackQuery, callback_data: WidgetCallback, bot: Bot):
    if not await is_admin(callback.from_user.id):
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    w = await get_widget(callback_data.widget_id)
    if not w:
        await callback.answer("❌ Виджет не найден", show_alert=True)
        return
    await callback.answer("📨 Отправляю…")
    await _send_widget_to(bot, callback.from_user.id, w)


async def _send_widget_to(bot: Bot, chat_id: int, w: dict):
    if not w:
        return
    ok = await send_widget(
        bot, chat_id,
        html=w.get("html") or "",
        photo_id=w.get("photo_id") or "",
        button_text=w.get("button_text") or "",
        button_url=w.get("button_url") or "",
    )
    if not ok:
        await bot.send_message(chat_id, "❌ Не удалось отправить виджет.")


@widgets_router.message(Command("cancel"), StateFilter(WidgetStates))
async def widgets_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("🚫 Отменено.")
