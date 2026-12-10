"""Render the Mini App screens to PNG in headless Chromium. No Telegram, no real cloud.

    python -m tests.preview OUT_DIR
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile

os.environ.setdefault("BOT_TOKEN", "123456:PREVIEW")
os.environ.setdefault("SECRET_KEY", "preview")
os.environ["DEMO_PAYMENTS"] = "1"

from aiohttp import web  # noqa: E402

from bot.config import load_config  # noqa: E402
from bot.db import Database, now  # noqa: E402
from bot.services.cloud import DemoCloud  # noqa: E402
from bot.services.rent import Rent  # noqa: E402
from bot.webapp import build_app  # noqa: E402
from tests.test_vps import sign  # noqa: E402

PORT = 8097
UID = 777
STUB = """
window.Telegram = { WebApp: {
  initData: %s, platform: 'ios', ready(){}, expand(){}, setHeaderColor(){}, setBackgroundColor(){}, close(){},
  disableVerticalSwipes(){}, openLink(u){ window.__opened = u }, openTelegramLink(u){ window.__opened = u },
  openInvoice(u, cb){ window.__invoice = u; cb('cancelled') },
  BackButton: { onClick(){}, show(){}, hide(){} },
  HapticFeedback: { impactOccurred(){}, notificationOccurred(){} } } };
"""


class NoBot:
    async def get_me(self):
        class M:
            username = "bubble_vps_bot"
        return M()

    async def send_message(self, *a, **k):
        return None

    async def create_invoice_link(self, **k):
        return "https://t.me/$demo"


async def seed(db: Database, rent: Rent) -> dict:
    await db.upsert_user(UID, "zari", "Зари")
    ids = {}
    for name, plan, loc, os_id, months in (("web-prod", "s3", "ru-1", 1, 12), ("vpn-node", "s1", "pl-1", 3, 1),
                                           ("staging", "s2", "kz-1", 2, 3)):
        o = await rent.create_order(UID, {"plan": plan, "location": loc, "os": os_id, "months": months, "method": "sbp"})
        await rent.demo_pay(UID, o["id"])
        sid = (await rent.order_status(UID, o["id"]))["server_id"]
        await db.set_server(sid, name=name)
        ids[name] = sid
    await rent.tick()
    await rent.tick()
    await db.set_server(ids["staging"], expires_at=now() - 3600)     # expired → suspended
    await rent.tick()
    return ids


async def main(out: str) -> None:
    from playwright.async_api import async_playwright
    cfg = load_config()
    db = Database(os.path.join(tempfile.mkdtemp(), "p.db"))
    await db.connect()
    cloud = DemoCloud()
    cloud.INSTALL_SEC = 0
    rent = Rent(NoBot(), db, cfg, cloud)
    ids = await seed(db, rent)
    runner = web.AppRunner(build_app(db, rent, cfg.bot_token, 86400))
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", PORT).start()
    os.makedirs(out, exist_ok=True)
    body = STUB % json.dumps(sign(cfg.bot_token, {"id": UID, "first_name": "Зари"}))
    errors: list[str] = []
    try:
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            pg.on("pageerror", lambda e: errors.append(str(e)))
            await pg.route("https://telegram.org/js/telegram-web-app.js",
                           (lambda bb: (lambda r: r.fulfill(body=bb, content_type="text/javascript")))(body))
            await pg.goto(f"http://127.0.0.1:{PORT}/app/")
            await pg.wait_for_selector(".srv")
            await pg.wait_for_timeout(900)
            await pg.screenshot(path=f"{out}/1_servers.png")
            await pg.click(f"[data-server='{ids['web-prod']}']")
            await pg.wait_for_selector("#showPass")
            await pg.click("#showPass")
            await pg.wait_for_timeout(900)
            await pg.screenshot(path=f"{out}/2_server.png")
            await pg.evaluate("document.getElementById('scroller').scrollTo(0, 9999)")
            await pg.wait_for_timeout(400)
            await pg.screenshot(path=f"{out}/3_server_bottom.png")
            await pg.click("#toList")
            await pg.wait_for_selector(".srv")
            await pg.click(f"[data-server='{ids['staging']}']")
            await pg.wait_for_selector(".alert")
            await pg.wait_for_timeout(700)
            await pg.screenshot(path=f"{out}/4_suspended.png")
            await pg.click("[data-tab=order]")
            await pg.wait_for_selector(".pick")
            await pg.wait_for_timeout(700)
            await pg.screenshot(path=f"{out}/5_order.png")
            await pg.evaluate("document.getElementById('scroller').scrollTo(0, 9999)")
            await pg.wait_for_timeout(300)
            await pg.click("[data-months='12']")
            await pg.wait_for_timeout(400)
            await pg.click("[data-os='3']")
            await pg.wait_for_timeout(300)
            await pg.screenshot(path=f"{out}/6_order_bottom.png")
            await pg.click("#checkout")
            await pg.wait_for_timeout(700)
            await pg.screenshot(path=f"{out}/7_pay.png")
            await pg.click("[data-method=sbp]")                       # demo payment → new server screen
            await pg.wait_for_selector(".badge--busy")
            await pg.wait_for_timeout(900)
            await pg.screenshot(path=f"{out}/8_creating.png")
            await pg.click("[data-tab=profile]")
            await pg.wait_for_timeout(900)
            await pg.screenshot(path=f"{out}/9_profile.png")
            await b.close()
    finally:
        await runner.cleanup()
        await db.close()
    print("JS errors:", errors or "none")
    print("screens saved to", out)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "preview"))
