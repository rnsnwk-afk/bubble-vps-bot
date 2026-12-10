"""Offline tests for VPS rental. Nothing here talks to Telegram or a real cloud.

    python -m unittest -v tests.test_vps
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import time
import unittest
from dataclasses import replace
from types import SimpleNamespace
from urllib.parse import urlencode

os.environ.setdefault("BOT_TOKEN", "123456:TEST")
os.environ.setdefault("SECRET_KEY", "test-secret")

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from bot.config import load_config  # noqa: E402
from bot.db import MONTH, Database, VpsError, now  # noqa: E402
from bot.services.cloud import CloudError, DemoCloud, TimewebCloud  # noqa: E402
from bot.services.rent import Rent  # noqa: E402
from bot.webapp import build_app, check_init_data  # noqa: E402

TOKEN = "123456:TEST"
U1, U2, ADMIN = 101, 202, 999


def sign(token: str, user: dict) -> str:
    data = {"auth_date": str(int(time.time())), "query_id": "AAE", "user": json.dumps(user, separators=(",", ":"))}
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)


class FakeBot:
    def __init__(self):
        self.sent: list = []
        self.refunds: list = []

    async def get_me(self):
        return SimpleNamespace(username="vps_bot")

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text))

    async def create_invoice_link(self, **kw):
        self.invoice = kw
        return "https://t.me/$inv"

    async def refund_star_payment(self, **kw):
        self.refunds.append(kw)
        return True

    def to(self, uid):
        return [t for c, t in self.sent if c == uid]


class FlakyCloud(DemoCloud):
    """Fails creation a given number of times."""
    def __init__(self, fails: int, retryable: bool):
        super().__init__()
        self.fails, self.retryable, self.created = fails, retryable, 0

    async def create(self, *a):
        if self.fails:
            self.fails -= 1
            raise CloudError("provider down", retryable=self.retryable)
        self.created += 1
        return await super().create(*a)


class Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Database(os.path.join(tempfile.mkdtemp(), "v.db"))
        await self.db.connect()
        self.cfg = replace(load_config(), admin_ids=frozenset({ADMIN}), demo_payments=True, webapp_url="https://x")
        self.bot = FakeBot()
        self.cloud = DemoCloud()
        self.cloud.INSTALL_SEC = 0
        self.rent = Rent(self.bot, self.db, self.cfg, self.cloud)
        for u in (U1, U2):
            await self.db.upsert_user(u, f"u{u}", f"U{u}")

    async def asyncTearDown(self):
        await self.db.close()

    async def buy(self, user=U1, months=1, plan="s2", loc="ru-1", os_id=1):
        o = await self.rent.create_order(user, {"plan": plan, "location": loc, "os": os_id, "months": months,
                                                "method": "sbp"})
        await self.rent.demo_pay(user, o["id"])
        return (await self.rent.order_status(user, o["id"]))["server_id"]


class OrderTest(Base):
    async def test_prices_with_discount(self):
        plan = self.cfg.plan("s3")
        self.assertEqual(self.cfg.price(plan, 1, "sbp"), 799)
        self.assertEqual(self.cfg.price(plan, 12, "sbp"), round(799 * 12 * 0.85))
        self.assertEqual(self.cfg.price(plan, 3, "stars"), round(529 * 3 * 0.95))

    async def test_validation(self):
        bad = [{"plan": "nope", "location": "ru-1", "os": 1, "months": 1, "method": "sbp"},
               {"plan": "s4", "location": "kz-1", "os": 1, "months": 1, "method": "sbp"},     # s4 isn't in KZ
               {"plan": "s1", "location": "ru-1", "os": 999, "months": 1, "method": "sbp"},
               {"plan": "s1", "location": "ru-1", "os": 1, "months": 2, "method": "sbp"},
               {"plan": "s1", "location": "ru-1", "os": 1, "months": 1, "method": "paypal"}]
        for body in bad:
            with self.assertRaises(VpsError, msg=body):
                await self.rent.create_order(U1, body)

    async def test_paid_once_and_server_created_once(self):
        o = await self.rent.create_order(U1, {"plan": "s1", "location": "ru-1", "os": 1, "months": 1, "method": "sbp"})
        self.assertTrue(await self.rent.apply(o["id"], "x"))
        self.assertFalse(await self.rent.apply(o["id"], "x"))
        self.assertEqual(len(await self.db.my_servers(U1)), 1)

    async def test_stars_checks(self):
        o = await self.rent.create_order(U1, {"plan": "s1", "location": "ru-1", "os": 1, "months": 3, "method": "stars"})
        payload = self.bot.invoice["payload"]
        amount = self.cfg.price(self.cfg.plan("s1"), 3, "stars")
        self.assertEqual(o["amount"], amount)
        self.assertIsNone(await self.rent.stars_precheck(payload, U1, "XTR", amount))
        self.assertIsNotNone(await self.rent.stars_precheck(payload, U2, "XTR", amount))
        self.assertIsNotNone(await self.rent.stars_precheck(payload, U1, "XTR", 1))
        self.assertTrue(await self.rent.stars_paid(payload, U1, "XTR", amount, "ch"))
        with self.assertRaises(VpsError):
            await self.rent.demo_pay(U1, o["id"])

    async def test_server_limit(self):
        for _ in range(5):
            await self.buy()
        with self.assertRaises(VpsError):
            await self.rent.create_order(U1, {"plan": "s1", "location": "ru-1", "os": 1, "months": 1, "method": "sbp"})


class LifecycleTest(Base):
    async def test_provision_to_ready_with_encrypted_password(self):
        sid = await self.buy()
        await self.rent.tick()                     # pending → creating → installing
        await self.rent.tick()                     # installing → active
        srv = await self.db.server(sid)
        self.assertEqual((srv["status"], srv["power"]), ("active", "on"))
        self.assertTrue(srv["ip"])
        pw = await self.rent.password(U1, sid)
        self.assertEqual(len(pw), 16)
        self.assertNotIn(pw, srv["root_pass"])     # stored sealed
        self.assertTrue(any("Сервер готов" in t and srv["ip"] in t and pw not in t for t in self.bot.to(U1)))
        with self.assertRaises(VpsError):
            await self.rent.password(U2, sid)

    async def test_retryable_failure_retries_then_creates_once(self):
        self.rent.cloud = FlakyCloud(fails=1, retryable=True)
        self.rent.cloud.INSTALL_SEC = 0
        sid = await self.buy()
        await self.rent.tick()
        self.assertEqual((await self.db.server(sid))["status"], "pending")
        await self.rent.tick()
        await self.rent.tick()
        self.assertEqual((await self.db.server(sid))["status"], "active")
        self.assertEqual(self.rent.cloud.created, 1)

    async def test_hard_failure_alerts_admin_with_refund_button_for_stars(self):
        self.rent.cloud = FlakyCloud(fails=5, retryable=False)
        o = await self.rent.create_order(U1, {"plan": "s1", "location": "ru-1", "os": 1, "months": 1, "method": "stars"})
        await self.rent.stars_paid(self.bot.invoice["payload"], U1, "XTR", o["amount"], "charge-1")
        await self.rent.tick()
        srv = (await self.db.my_servers(U1))[0]
        self.assertEqual(srv["status"], "failed")
        self.assertTrue(any("не создан" in t for t in self.bot.to(ADMIN)))
        self.assertTrue(any("Не получилось создать" in t for t in self.bot.to(U1)))
        with self.assertRaises(VpsError):
            await self.rent.refund(U1, o["id"])                      # only admins
        await self.rent.refund(ADMIN, o["id"])
        self.assertEqual(self.bot.refunds[0]["telegram_payment_charge_id"], "charge-1")
        with self.assertRaises(VpsError):
            await self.rent.refund(ADMIN, o["id"])                   # once

    async def test_crash_during_create_goes_to_review_not_double_create(self):
        sid = await self.buy()
        await self.db.claim_create(sid)                              # claimed, then "crash" before provider id
        await self.rent.recover()
        self.assertEqual((await self.db.server(sid))["status"], "review")
        self.assertTrue(any("на проверку" in t for t in self.bot.to(ADMIN)))
        await self.rent.tick()
        self.assertEqual((await self.db.server(sid))["status"], "review")

    async def test_expiry_suspend_renew_resume(self):
        sid = await self.buy()
        await self.rent.tick(); await self.rent.tick()
        await self.db.set_server(sid, expires_at=now() - 1)
        await self.rent.tick()
        srv = await self.db.server(sid)
        self.assertEqual(srv["status"], "suspended")
        self.assertTrue(any("выключен" in t for t in self.bot.to(U1)))
        o = await self.rent.create_order(U1, {"server_id": sid, "months": 1, "method": "sbp"})
        await self.rent.demo_pay(U1, o["id"])
        self.assertAlmostEqual((await self.db.server(sid))["expires_at"], now() + MONTH, delta=5)
        await self.rent.tick()
        self.assertEqual((await self.db.server(sid))["status"], "active")

    async def test_delete_only_after_grace_and_only_own_rows(self):
        sid = await self.buy()
        await self.rent.tick(); await self.rent.tick()
        await self.db.set_server(sid, expires_at=now() - 1)
        await self.rent.tick()
        await self.rent.tick()
        self.assertEqual((await self.db.server(sid))["status"], "suspended")       # still within grace
        await self.db.set_server(sid, suspended_at=now() - 4 * 86400)
        await self.rent.tick()
        self.assertEqual((await self.db.server(sid))["status"], "deleted")
        self.assertIsNone((await self.db.server(sid))["root_pass"])
        self.assertTrue(any("удалён" in t for t in self.bot.to(U1)))

    async def test_renew_extends_from_current_expiry(self):
        sid = await self.buy(months=3)
        exp = (await self.db.server(sid))["expires_at"]
        o = await self.rent.create_order(U1, {"server_id": sid, "months": 1, "method": "crypto"})
        await self.rent.demo_pay(U1, o["id"])
        self.assertEqual((await self.db.server(sid))["expires_at"], exp + MONTH)

    async def test_actions_and_ownership(self):
        sid = await self.buy()
        await self.rent.tick(); await self.rent.tick()
        with self.assertRaises(VpsError):
            await self.rent.act(U2, sid, "reboot")
        s = await self.rent.act(U1, sid, "shutdown")
        self.assertEqual(s["power"], "turning_off")
        with self.assertRaises(VpsError):
            await self.rent.act(U1, sid, "start")                     # cooldown
        self.rent._last_action.clear()
        pw1 = await self.rent.password(U1, sid)
        await self.rent.act(U1, sid, "reset-password")
        self.assertNotEqual(await self.rent.password(U1, sid), pw1)
        self.rent._last_action.clear()
        s = await self.rent.act(U1, sid, "reinstall", os_id=3)
        self.assertEqual(s["os"], "Debian 12")

    async def test_reminders_once(self):
        sid = await self.buy()
        await self.rent.tick(); await self.rent.tick()
        await self.db.set_server(sid, expires_at=now() + 2 * 86400)
        await self.rent.tick(); await self.rent.tick()
        self.assertEqual(sum("через 3 дня" in t for t in self.bot.to(U1)), 1)


class TimewebTest(unittest.IsolatedAsyncioTestCase):
    """The Timeweb adapter against a fake server implementing the documented endpoints."""

    async def asyncSetUp(self):
        self.calls: list = []

        async def create(r):
            self.calls.append(("create", r.headers.get("Authorization"), await r.json()))
            return web.json_response({"server": {"id": 77, "status": "installing", "root_pass": "S3cret!",
                                                 "networks": []}}, status=201)

        async def get(r):
            return web.json_response({"server": {"id": int(r.match_info["id"]), "status": "on", "root_pass": "S3cret!",
                                                 "networks": [{"type": "local", "ips": [{"type": "ipv4", "ip": "10.0.0.2"}]},
                                                              {"type": "public", "ips": [
                                                                  {"type": "ipv6", "ip": "2a03::1", "is_main": True},
                                                                  {"type": "ipv4", "ip": "92.1.2.3", "is_main": True}]}]}})

        async def act(r):
            self.calls.append(("action", r.match_info["action"]))
            return web.Response(status=204)

        async def os_list(r):
            return web.json_response({"servers_os": [{"id": 79, "family": "linux", "name": "ubuntu", "version": "24.04"},
                                                     {"id": 90, "family": "windows", "name": "windows", "version": "2022"}]})

        async def busy(r):
            return web.json_response({"message": "Too many"}, status=429)

        app = web.Application()
        app.router.add_post("/api/v1/servers", create)
        app.router.add_get("/api/v1/servers/{id}", get)
        app.router.add_post("/api/v1/servers/{id}/{action}", act)
        app.router.add_get("/api/v1/os/servers", os_list)
        app.router.add_delete("/api/v1/servers/{id}", busy)
        self.server = TestServer(app)
        await self.server.start_server()
        self.tw = TimewebCloud("tok")
        self.tw.BASE = str(self.server.make_url("")).rstrip("/")

    async def asyncTearDown(self):
        await self.tw.close()
        await self.server.close()

    async def test_endpoints(self):
        cs = await self.tw.create("bubble-1", 4795, 79, "ru-1")
        self.assertEqual((cs.id, cs.status, cs.root_pass), ("77", "installing", "S3cret!"))
        _, auth, body = self.calls[0]
        self.assertEqual(auth, "Bearer tok")
        self.assertEqual((body["preset_id"], body["os_id"]), (4795, 79))
        got = await self.tw.get("77")
        self.assertEqual((got.status, got.ip), ("on", "92.1.2.3"))           # public IPv4, not local, not v6
        await self.tw.action("77", "reboot")
        self.assertEqual(self.calls[-1], ("action", "reboot"))
        self.assertEqual([o["id"] for o in await self.tw.os_list()], [79])     # windows filtered out
        with self.assertRaises(CloudError) as cm:
            await self.tw.delete("77")
        self.assertTrue(cm.exception.retryable)                                # 429 → retryable
        with self.assertRaises(CloudError):
            await self.tw.reinstall("77", 79)


class ApiTest(Base):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = TestClient(TestServer(build_app(self.db, self.rent, TOKEN, 3600)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        await super().asyncTearDown()

    def h(self, uid):
        return {"X-Init-Data": sign(TOKEN, {"id": uid, "first_name": "T"})}

    async def test_auth(self):
        self.assertEqual((await self.client.get("/api/me")).status, 401)
        self.assertIsNone(check_init_data(sign("1:X", {"id": 1}), TOKEN, 3600))

    async def test_flow_and_isolation(self):
        cat = await (await self.client.get("/api/catalog", headers=self.h(U1))).json()
        self.assertEqual([p["id"] for p in cat["plans"]], ["s1", "s2", "s3", "s4"])
        o = await (await self.client.post("/api/order", json={"plan": "s3", "location": "pl-1", "os": 2, "months": 6,
                                                               "method": "sbp"}, headers=self.h(U1))).json()
        self.assertEqual(o["amount"], round(799 * 6 * 0.9))
        self.assertEqual((await self.client.get(f"/api/order/{o['id']}", headers=self.h(U2))).status, 400)
        self.assertEqual((await self.client.post(f"/api/order/{o['id']}/demo", headers=self.h(U2))).status, 400)
        st = await (await self.client.post(f"/api/order/{o['id']}/demo", headers=self.h(U1))).json()
        sid = st["server_id"]
        await self.rent.tick(); await self.rent.tick()
        srv = await (await self.client.get(f"/api/server/{sid}", headers=self.h(U1))).json()
        self.assertEqual((srv["status"], srv["os"], srv["location"]["code"]), ("active", "Ubuntu 22.04", "PL"))
        for path in (f"/api/server/{sid}", ):
            self.assertEqual((await self.client.get(path, headers=self.h(U2))).status, 400)
        for path in ("password", "action", "rename"):
            r = await self.client.post(f"/api/server/{sid}/{path}", json={"action": "reboot", "name": "x"}, headers=self.h(U2))
            self.assertEqual(r.status, 400, path)
        pw = await (await self.client.post(f"/api/server/{sid}/password", headers=self.h(U1))).json()
        self.assertEqual(len(pw["password"]), 16)
        me = await (await self.client.get("/api/me", headers=self.h(U1))).json()
        self.assertNotIn(pw["password"], json.dumps(me))                       # never in lists
        self.assertEqual((await (await self.client.get("/api/me", headers=self.h(U2))).json())["servers"], [])

    async def test_static(self):
        r = await self.client.get("/app/")
        self.assertIn("telegram-web-app.js", await r.text())
        self.assertEqual((await self.client.get("/app/static/../../bot/config.py")).status, 404)


if __name__ == "__main__":
    unittest.main()
