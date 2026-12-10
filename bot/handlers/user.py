from __future__ import annotations

from pathlib import Path

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, FSInputFile, Message, PreCheckoutQuery

from bot import keyboards as kb
from bot import texts
from bot.config import Config
from bot.db import Database, VpsError
from bot.services.rent import Rent

router = Router(name="user")
router.message.filter(F.chat.type == "private")
BANNER = Path(__file__).resolve().parent.parent / "assets" / "welcome.png"
_banner: tuple[float, str] | None = None      # (file mtime, Telegram file_id)


@router.message(CommandStart())
async def start(message: Message, db: Database, cfg: Config) -> None:
    u = message.from_user
    await db.upsert_user(u.id, u.username, u.first_name)
    markup = kb.open_app(cfg.webapp_url, label="Открыть VPS")
    if not markup:
        await message.answer(texts.NO_WEBAPP)
        return
    text = texts.welcome(cfg, u.first_name or "друг")
    global _banner
    if BANNER.exists():
        mtime = BANNER.stat().st_mtime
        cached = _banner[1] if _banner and _banner[0] == mtime else None
        try:
            sent = await message.answer_photo(cached or FSInputFile(BANNER), caption=text, reply_markup=markup)
            _banner = (mtime, sent.photo[-1].file_id)
            return
        except TelegramBadRequest:
            _banner = None
    await message.answer(text, reply_markup=markup)


@router.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery, rent: Rent) -> None:
    err = await rent.stars_precheck(q.invoice_payload, q.from_user.id, q.currency, q.total_amount)
    await q.answer(ok=err is None, error_message=err)


@router.message(F.successful_payment)
async def paid(message: Message, rent: Rent) -> None:
    p = message.successful_payment
    await rent.stars_paid(p.invoice_payload, message.from_user.id, p.currency, p.total_amount,
                          p.telegram_payment_charge_id)


@router.message(Command("admin"))
async def admin(message: Message, db: Database, cfg: Config, rent: Rent) -> None:
    if message.from_user.id in cfg.admin_ids:
        await message.answer(texts.admin(await db.stats(), cfg, rent.cloud.name))


@router.callback_query(F.data.startswith("refund:"))
async def refund(cb: CallbackQuery, rent: Rent) -> None:
    try:
        msg = await rent.refund(cb.from_user.id, int(cb.data[7:]))
    except VpsError as e:
        await cb.answer(str(e), show_alert=True)
        return
    await cb.answer(msg)
    await cb.message.edit_reply_markup(reply_markup=None)


@router.message(Command("paysupport"))
async def paysupport(message: Message, cfg: Config) -> None:
    who = f"@{cfg.support_username}" if cfg.support_username else "администратору бота"
    await message.answer(f"По вопросам оплаты и возвратов напиши {who} и укажи номер заказа.")
