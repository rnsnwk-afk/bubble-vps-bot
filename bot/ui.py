"""Visual layer: premium (custom) emoji, styled inline buttons and a safe
fallback to plain emoji.

* `e("🏆")` -> `<tg-emoji emoji-id="…">🏆</tg-emoji>` (HTML parse mode), or the
  plain symbol if there is no premium id for it / premium emoji are off.
* `btn(text, "✅", style="success")` -> an inline button with a premium icon
  (`icon_custom_emoji_id`) and a colored style; without premium the symbol is
  prepended to the text instead.
* `PremiumFallbackMiddleware` — if Telegram ever rejects custom emoji (e.g. the
  bot loses the right to use them), the request is retried once with plain
  emoji and premium is switched off for the rest of the process, so users
  never see an error instead of a message.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any

from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

# Animated premium emoji, picked by matching alt symbol via
# messages.searchCustomEmoji. Override per symbol with PREMIUM_EMOJI_JSON.
PREMIUM: dict[str, str] = {
    "🏆": "5226431245918942763",
    "⚔️": "5454014806950429357",
    "🥇": "5280735858926822987",
    "🥈": "5283195573812340110",
    "🥉": "5453902265922376865",
    "🎁": "5203996991054432397",
    "📣": "5424818078833715060",
    "✅": "5246814447741183039",
    "❌": "5429452773747860261",
    "🔥": "5431776939465516694",
    "⏳": "5451732530048802485",
    "📊": "5431577498364158238",
    "👥": "5372926953978341366",
    "🎉": "5436040291507247633",
    "🔗": "5271604874419647061",
    "⭐": "5469641199348363998",
    "👑": "5467406098367521267",
    "💎": "5235702276424737428",
    "⚡": "5190687346965621183",
    "🚫": "5418159410646099061",
    "🔒": "5231302159739395058",
    "✋": "5472354553527541051",
    "🗳": "5359741159566484212",
    "👇": "5470177992950946662",
    "🎯": "5350460637182993292",
    "💥": "5276032951342088188",
    "📝": "5334882760735598374",
    "⏱": "5373236586760651455",
    "✏️": "5334673106202010226",
    "ℹ️": "5334544901428229844",
    "🏁": "5411278851563070280",
    "➕": "5226945370684140473",
    "⚠️": "5447644880824181073",
    "👤": "5373012449597335010",
    "🔔": "5242628160297641831",
    "➡️": "5416117059207572332",
    "🔄": "5375338737028841420",
    "▶️": "5264919878082509254",
    "🤝": "5463090760041634232",
    "💫": "5469741319330996757",
    "🚀": "5372917041193828849",
    "📅": "5413879192267805083",
    "🛒": "5431499171045581032",
    "🛍": "5229064374403998351",
    "📦": "5463172695132745432",
    "💰": "5375296873982604963",
    "🔑": "5330115548900501467",
    "⚙️": "5341715473882955310",
    "🗂": "5431736674147114227",
    "📈": "5244837092042750681",
    "🎟": "5377599075237502153",
    "➖": "5397941251532139203",
    "🗑": "5231010832107708935",
    "💸": "5290017777174722330",
    "🧪": "5411512278740640309",
    "🆘": "5238025132177369293",
    "🛡": "5251203410396458957",
    "🎮": "5467583879948803288",
    "🎨": "5431456208487716895",
    "📚": "5373098009640836781",
    "✨": "5472164874886846699",
    "🙌": "5469645992531862101",
    "💬": "5465300082628763143",
    "📭": "5352896944496728039",
    "🕒": "5440621591387980068",
    "🔍": "5231012545799666522",
    "✂️": "5237808360882977239",
    "💈": "5400271640657418526",
    "🗓": "5413879192267805083",
    "📞": "5222234264006828556",
    "📍": "5391032818111363540",
    "🙅": "5413472879771658264",
    "👶": "5454407470040491470",
    "🔁": "5226702984204797593",
    "☕": "5370796895012659946",
    "🤖": "5355051922862653659",
    "👋": "5217489093943893711",
    "🔇": "5462990730253319917",
    "🔨": "5206207662261282852",
    "🙈": "5438180228897709126",
    "🛑": "5413610645142642221",
    "💤": "5429156240615810384",
    "🔓": "5465443379917629504",
}

_custom = os.getenv("PREMIUM_EMOJI_JSON", "").strip()
if _custom:
    import json

    PREMIUM.update(json.loads(_custom))

_SYMBOL_BY_ID = {v: k for k, v in PREMIUM.items()}
_enabled = os.getenv("USE_PREMIUM_EMOJI", "1") == "1"

TG_EMOJI_RE = re.compile(r'<tg-emoji emoji-id="(\d+)">(.*?)</tg-emoji>', re.DOTALL)
ERROR_MARKERS = ("custom_emoji", "custom emoji", "emoji_invalid", "emoji is invalid", "document_invalid")

# Button colors (Bot API `style`)
SUCCESS, PRIMARY, DANGER = "success", "primary", "danger"


def premium_enabled() -> bool:
    return _enabled


def e(symbol: str) -> str:
    """Premium emoji tag for HTML, or the plain symbol."""
    eid = PREMIUM.get(symbol)
    if _enabled and eid:
        return f'<tg-emoji emoji-id="{eid}">{symbol}</tg-emoji>'
    return symbol


def btn(text: str, icon: str | None = None, *, style: str | None = None, **kw: Any) -> InlineKeyboardButton:
    """Inline button with an optional premium icon and color."""
    eid = PREMIUM.get(icon) if icon else None
    if icon and not (_enabled and eid):
        return InlineKeyboardButton(text=f"{icon} {text}", style=style, **kw)
    return InlineKeyboardButton(text=text, icon_custom_emoji_id=eid, style=style, **kw)


def markup(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


# ---- plain-emoji fallback ----------------------------------------------------
def strip_premium(text: str) -> str:
    return TG_EMOJI_RE.sub(r"\2", text)


def _plain_markup(kb: Any) -> Any:
    if not isinstance(kb, InlineKeyboardMarkup):
        return kb
    rows = []
    for row in kb.inline_keyboard:
        new_row = []
        for b in row:
            if b.icon_custom_emoji_id:
                sym = _SYMBOL_BY_ID.get(b.icon_custom_emoji_id, "")
                b = b.model_copy(update={"icon_custom_emoji_id": None, "text": f"{sym} {b.text}".strip()})
            new_row.append(b)
        rows.append(new_row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _make_plain(method: Any) -> Any:
    update: dict[str, Any] = {}
    for field in ("text", "caption"):
        value = getattr(method, field, None)
        if isinstance(value, str) and "<tg-emoji" in value:
            update[field] = strip_premium(value)
    kb = getattr(method, "reply_markup", None)
    if kb is not None:
        update["reply_markup"] = _plain_markup(kb)
    return method.model_copy(update=update) if update else None


class PremiumFallbackMiddleware(BaseRequestMiddleware):
    async def __call__(self, make_request, bot, method):
        global _enabled
        try:
            return await make_request(bot, method)
        except TelegramBadRequest as err:
            if not any(m in str(err).lower() for m in ERROR_MARKERS):
                raise
            plain = _make_plain(method)
            if plain is None:
                raise
            if _enabled:
                _enabled = False
                log.warning("Telegram rejected premium emoji (%s); switching to plain emoji", err)
            return await make_request(bot, plain)


# ---- small formatting helpers -----------------------------------------------
def bar(part: int, total: int, width: int = 10) -> str:
    """▰▰▰▰▰▱▱▱▱▱ progress bar."""
    filled = round(width * part / total) if total else 0
    return "▰" * filled + "▱" * (width - filled)


def pct(part: int, total: int) -> int:
    return round(100 * part / total) if total else 0


def plural(n: int, one: str, few: str, many: str) -> str:
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        word = one
    elif 2 <= n10 <= 4 and not 12 <= n100 <= 14:
        word = few
    else:
        word = many
    return f"{n} {word}"


LINE = "┈┈┈┈┈┈┈┈┈┈┈┈┈┈"
