"""Careful live e2e from ONE real account: /start, then the Mini App API with Telegram-issued initData.
Low volume, pauses, demo provider + demo payment (no real servers, no money).

    API_ID=... API_HASH=... ADMIN_SESSION=... BOT_USERNAME=... python -m tests.e2e_telethon
"""
from __future__ import annotations

import asyncio
import json
import os
import urllib.parse
import urllib.request as u

from telethon import TelegramClient
from telethon.tl import functions, types

BOT = os.environ["BOT_USERNAME"]
results: list[bool] = []


def check(name, cond, extra=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name, extra)


def api(base, path, init, body=None):
    req = u.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                    method="GET" if body is None else "POST",
                    headers={"X-Init-Data": init, "Content-Type": "application/json", "User-Agent": "e2e"})
    return json.load(u.urlopen(req, timeout=25))


async def wait_msg(c, bot, after, want, timeout=60):
    for _ in range(int(timeout * 2)):
        for m in await c.get_messages(bot, limit=6):
            if m.id > after and not m.out and want(m.raw_text or ""):
                return m
        await asyncio.sleep(0.5)
    return None


async def main():
    c = TelegramClient(os.environ["ADMIN_SESSION"], int(os.environ["API_ID"]), os.environ["API_HASH"])
    await c.start()
    bot = await c.get_entity(BOT)
    s = await c.send_message(bot, "/start")
    m = await wait_msg(c, bot, s.id, lambda t: "VPS" in t, 20)
    ce = sum(isinstance(x, types.MessageEntityCustomEmoji) for x in (m.entities or [])) if m else 0
    check("/start: баннер и приветствие", m and m.photo)
    check("премиум-эмодзи доходят", ce > 0, f"{ce} шт.")
    await asyncio.sleep(3)

    menu = (await c(functions.users.GetFullUserRequest(bot))).full_user.bot_info.menu_button
    wv = await c(functions.messages.RequestWebViewRequest(peer=bot, bot=bot, platform="ios", url=menu.url, from_bot_menu=True))
    init = urllib.parse.parse_qs(urllib.parse.urlparse(wv.url).fragment)["tgWebAppData"][0]
    base = wv.url.split("/app/")[0]
    cat = api(base, "/api/catalog", init)
    check("каталог: 4 тарифа, ОС, 3 локации", len(cat["plans"]) == 4 and cat["os"] and len(cat["locations"]) == 3)

    last = (await c.get_messages(bot, limit=1))[0].id
    o = api(base, "/api/order", init, {"plan": "s3", "location": "ru-1", "os": 1, "months": 3, "method": "sbp"})
    st = api(base, f"/api/order/{o['id']}/demo", init, {})
    sid = st["server_id"]
    check("заказ Pro на 3 мес оплачен (демо)", st["status"] == "paid" and sid, f"{o['amount']} ₽")
    paid = await wait_msg(c, bot, last, lambda t: "Оплата прошла" in t, 30)
    check("в чате «Оплата прошла, создаю сервер»", paid)
    ready = await wait_msg(c, bot, last, lambda t: "Сервер готов" in t, 90)
    srv = api(base, f"/api/server/{sid}", init)
    check("«Сервер готов» с IP, без пароля", ready and srv["ip"] in ready.raw_text, srv["ip"])
    pw = api(base, f"/api/server/{sid}/password", init, {})["password"]
    check("пароль выдаётся только в Mini App", len(pw) == 16 and pw not in (ready.raw_text if ready else ""))
    await asyncio.sleep(3)

    s2 = api(base, f"/api/server/{sid}/action", init, {"action": "reboot"})
    check("перезагрузка", s2["power"] == "rebooting", s2["power_label"])
    await asyncio.sleep(8)
    check("сервер снова работает", api(base, f"/api/server/{sid}", init)["power"] == "on")

    last = (await c.get_messages(bot, limit=1))[0].id
    o2 = api(base, "/api/order", init, {"server_id": sid, "months": 1, "method": "crypto"})
    api(base, f"/api/order/{o2['id']}/demo", init, {})
    ren = await wait_msg(c, bot, last, lambda t: "продлён" in t, 30)
    check("продление: в чате «Сервер продлён»", ren, (ren.raw_text.split("\n")[1] if ren else ""))
    await c.disconnect()
    print(f"\n{sum(results)}/{len(results)} passed")


asyncio.run(main())
