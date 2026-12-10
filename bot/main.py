from __future__ import annotations

import asyncio
import contextlib
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, MenuButtonWebApp, WebAppInfo
from aiohttp import web

from bot.config import load_config
from bot.db import Database
from bot.handlers import user
from bot.services.cloud import build_cloud
from bot.services.cryptobot import CryptoBot
from bot.services.platega import Platega
from bot.services.rent import Rent
from bot.ui import PremiumFallbackMiddleware
from bot.webapp import build_app


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    db = Database(cfg.db_path)
    cloud = build_cloud(cfg)
    bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    bot.session.middleware(PremiumFallbackMiddleware())
    platega = Platega(cfg.platega_base, cfg.platega_merchant_id, cfg.platega_secret) \
        if cfg.platega_merchant_id and cfg.platega_secret else None
    crypto = CryptoBot(cfg.cryptobot_token, cfg.cryptobot_testnet) if cfg.cryptobot_token else None
    runner: web.AppRunner | None = None
    jobs: asyncio.Task | None = None
    try:
        await db.connect()
        rent = Rent(bot, db, cfg, cloud, platega, crypto)
        runner = web.AppRunner(build_app(db, rent, cfg.bot_token, cfg.init_data_ttl))
        await runner.setup()
        await web.TCPSite(runner, cfg.webapp_host, cfg.webapp_port).start()
        logging.info("Mini App on http://%s:%s/app/ · public: %s", cfg.webapp_host, cfg.webapp_port,
                     cfg.webapp_url or "— (set WEBAPP_URL)")
        dp = Dispatcher()
        dp["db"], dp["cfg"], dp["rent"] = db, cfg, rent
        dp.include_router(user.router)
        await bot.set_my_commands([BotCommand(command="start", description="Арендовать сервер")])
        if cfg.webapp_url:
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(
                text="VPS", web_app=WebAppInfo(url=f"{cfg.webapp_url}/app/")))
        if cfg.demo_payments:
            logging.warning("DEMO_PAYMENTS=1: demo payment is ON. Never use this in production!")
        jobs = asyncio.create_task(rent.run_jobs())
        logging.info("Bot @%s started (provider: %s)", await rent.username(), cloud.name)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        if jobs:
            jobs.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await jobs
        if runner:
            await runner.cleanup()
        for c in (platega, crypto, cloud):
            if c:
                await c.close()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
