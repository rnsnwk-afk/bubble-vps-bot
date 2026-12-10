"""HTTP side of Bubble VPS: Mini App static files and its JSON API.

Every /api call carries Telegram's signed initData (header X-Init-Data); the user id comes only from it
and every server/order lookup is scoped to that user.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web

from bot.db import Database, VpsError
from bot.services.rent import Rent

STATIC = Path(__file__).resolve().parent.parent / "webapp"
UID = web.RequestKey("uid", int)
WRITES_PER_MIN = 40


def check_init_data(init_data: str, bot_token: str, max_age: int) -> dict | None:
    """Returns the Telegram user dict if initData is authentic and fresh."""
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    received = pairs.pop("hash", None)
    if not received:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        return None
    try:
        if time.time() - int(pairs.get("auth_date", "0")) > max_age:
            return None
        user = json.loads(pairs.get("user", "{}"))
    except ValueError:
        return None
    return user if isinstance(user, dict) and isinstance(user.get("id"), int) else None


def build_app(db: Database, rent: Rent, bot_token: str, max_age: int) -> web.Application:
    writes: dict[int, deque] = defaultdict(deque)

    @web.middleware
    async def auth(request: web.Request, handler):
        if not request.path.startswith("/api/"):
            return await handler(request)
        user = check_init_data(request.headers.get("X-Init-Data", ""), bot_token, max_age)
        if not user:
            return web.json_response({"error": "unauthorized"}, status=401)
        request[UID] = user["id"]
        await db.upsert_user(user["id"], user.get("username"), user.get("first_name"))
        if request.method == "POST":
            q = writes[user["id"]]
            t = time.monotonic()
            while q and t - q[0] > 60:
                q.popleft()
            if len(q) >= WRITES_PER_MIN:
                return web.json_response({"error": "Слишком много действий, подожди минуту"}, status=429)
            q.append(t)
        try:
            return await handler(request)
        except VpsError as e:
            return web.json_response({"error": str(e)}, status=400)
        except (ValueError, KeyError, TypeError):
            return web.json_response({"error": "Неверный запрос"}, status=400)

    @web.middleware
    async def security_headers(request: web.Request, handler):
        resp = await handler(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    async def body(request: web.Request) -> dict:
        try:
            data = await request.json()
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def sid(request: web.Request) -> int:
        return int(request.match_info["id"])

    async def me(request: web.Request) -> web.Response:
        uid = request[UID]
        user = await db.get_user(uid)
        return web.json_response({
            "brand": rent.cfg.brand, "support": rent.cfg.support_username,
            "user": {"id": uid, "name": user["first_name"] or "Профиль"},
            "servers": [rent.server_json(s) for s in await db.my_servers(uid)],
            "payments": [dict(p) for p in await db.payments(uid)], "grace_days": rent.cfg.grace_days,
        })

    async def catalog(request: web.Request) -> web.Response:
        return web.json_response(await rent.catalogue())

    async def order(request: web.Request) -> web.Response:
        return web.json_response(await rent.create_order(request[UID], await body(request)))

    async def order_status(request: web.Request) -> web.Response:
        return web.json_response(await rent.order_status(request[UID], sid(request)))

    async def demo_pay(request: web.Request) -> web.Response:
        await rent.demo_pay(request[UID], sid(request))
        return web.json_response(await rent.order_status(request[UID], sid(request)))

    async def server(request: web.Request) -> web.Response:
        return web.json_response(await rent.live(request[UID], sid(request)))

    async def action(request: web.Request) -> web.Response:
        data = await body(request)
        return web.json_response(await rent.act(request[UID], sid(request), str(data.get("action", "")),
                                                data.get("os")))

    async def password(request: web.Request) -> web.Response:
        return web.json_response({"password": await rent.password(request[UID], sid(request))})

    async def rename(request: web.Request) -> web.Response:
        return web.json_response(await rent.rename(request[UID], sid(request), (await body(request)).get("name", "")))

    async def index(request: web.Request) -> web.FileResponse:
        resp = web.FileResponse(STATIC / "index.html")
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    async def root(request: web.Request) -> web.Response:
        raise web.HTTPFound("/app/")

    app = web.Application(middlewares=[security_headers, auth], client_max_size=16 * 1024)
    r = app.router
    r.add_get("/api/me", me)
    r.add_get("/api/catalog", catalog)
    r.add_post("/api/order", order)
    r.add_get(r"/api/order/{id:\d+}", order_status)
    r.add_post(r"/api/order/{id:\d+}/demo", demo_pay)
    r.add_get(r"/api/server/{id:\d+}", server)
    r.add_post(r"/api/server/{id:\d+}/action", action)
    r.add_post(r"/api/server/{id:\d+}/password", password)
    r.add_post(r"/api/server/{id:\d+}/rename", rename)
    r.add_get("/app/", index)
    r.add_get("/", root)
    r.add_static("/app/static/", STATIC / "static", show_index=False)
    return app
