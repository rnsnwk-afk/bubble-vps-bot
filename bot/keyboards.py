from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup as Kb
from aiogram.types import WebAppInfo

from bot.ui import DANGER, SUCCESS, btn, markup


def open_app(url: str, server_id: int | None = None, label: str = "Открыть панель") -> Kb | None:
    if not url:
        return None
    path = f"?open=s{server_id}" if server_id else ""
    return markup([btn(label, "🚀", style=SUCCESS, web_app=WebAppInfo(url=f"{url}/app/{path}"))])


def refund(oid: int) -> Kb:
    return markup([btn("Вернуть звёзды", "💸", style=DANGER, callback_data=f"refund:{oid}")])
