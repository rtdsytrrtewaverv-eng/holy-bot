# ==================== utils/store.py ====================
"""
Сборка красивой «витрины» библиотеки в виде HTML-виджета (rich message)
в стиле магазина приложений, плюс конвертер в обычный Telegram-HTML
для отката, если сервер не поддерживает rich-сообщения.
"""

import html as _html
import re

from utils.ui import format_date


def _esc(text) -> str:
    return _html.escape(str(text or ""), quote=False)


def _short(text, limit=120) -> str:
    text = (text or "").strip().replace("\n", " ")
    if len(text) > limit:
        text = text[:limit - 1] + "…"
    return text


def build_store_html(files: list, title: str, subtitle: str = "",
                     bot_username: str = "") -> str:
    """
    Строит HTML-витрину магазина приложений.
    Использует заголовки/разделители rich-сообщений для красивого вида.
    """
    parts = [f"<h1>{_esc(title)}</h1>"]
    if subtitle:
        parts.append(f"<p>{_esc(subtitle)}</p>")
    parts.append(f"<p>📦 Приложений: <b>{len(files)}</b></p>")
    parts.append("<hr/>")

    for i, f in enumerate(files, 1):
        name = f.get("title") or f.get("slug") or "Приложение"
        desc = _short(f.get("description"), 140)
        meta = []
        upd = format_date(f.get("updated_at"))
        if upd:
            meta.append(f"🔄 {upd}")
        if f.get("downloads"):
            meta.append(f"📥 {f['downloads']}")
        items = ""

        parts.append(f"<h2>{i}. {_esc(name)}</h2>")
        if desc:
            parts.append(f"<p>{_esc(desc)}</p>")
        meta_line = "  ·  ".join(meta)
        if meta_line:
            parts.append(f"<p><i>{_esc(meta_line)}</i></p>")
        if bot_username and f.get("slug"):
            link = f"https://t.me/{bot_username}?start=file_{f['slug']}"
            parts.append(f"<p><a href=\"{link}\">⬇️ Открыть</a></p>")
        parts.append("<hr/>")

    return "\n".join(parts)


# ── Конвертер rich-HTML → Telegram-HTML (для отката) ───────────────────────

_HEAD_RE = re.compile(r"<h[1-6]>(.*?)</h[1-6]>", re.DOTALL | re.IGNORECASE)
_LI_RE = re.compile(r"<li>(.*?)</li>", re.DOTALL | re.IGNORECASE)
_UL_RE = re.compile(r"</?(?:ul|ol)>", re.IGNORECASE)
_P_RE = re.compile(r"<p>(.*?)</p>", re.DOTALL | re.IGNORECASE)
_HR_RE = re.compile(r"<hr\s*/?>", re.IGNORECASE)


def rich_to_telegram_html(html: str) -> str:
    """Преобразует rich-HTML в разметку, понятную обычному sendMessage."""
    if not html:
        return ""
    s = html
    s = _HEAD_RE.sub(lambda m: f"\n<b>{m.group(1).strip()}</b>\n", s)
    s = _LI_RE.sub(lambda m: f"• {m.group(1).strip()}\n", s)
    s = _UL_RE.sub("", s)
    s = _P_RE.sub(lambda m: f"{m.group(1).strip()}\n", s)
    s = _HR_RE.sub("\n━━━━━━━━━━━━\n", s)
    # лишние пустые строки
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s
