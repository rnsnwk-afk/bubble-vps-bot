"""VPS rental logic: catalogue, orders and payments, provisioning, power actions, expiry."""
from __future__ import annotations

import asyncio
import hmac
import logging
import time
from decimal import Decimal
from typing import Any

from aiogram.types import LabeledPrice

from bot import keyboards as kb
from bot import texts
from bot.config import LOCATIONS, PERIODS, Config
from bot.db import Database, VpsError, now
from bot.services.cloud import CloudError
from bot.services.cryptobot import CryptoBot, CryptoBotError
from bot.services.platega import Platega, PlategaError
from bot.services.tg import tg_call
from bot.services.vault import Vault

log = logging.getLogger(__name__)
MAX_SERVERS = 5                # live servers per user
MAX_CREATE_ATTEMPTS = 3
ACTION_COOLDOWN = 10           # seconds between power actions on one server
POWER_LABEL = {"on": "работает", "off": "выключен", "installing": "устанавливается", "reinstalling": "переустанавливается",
               "rebooting": "перезагружается", "hard_rebooting": "перезагружается", "turning_on": "включается",
               "turning_off": "выключается", "hard_turning_off": "выключается", "software_install": "устанавливается",
               "configuring": "настраивается", "blocked": "заблокирован", "no_paid": "не оплачен"}


class Rent:
    def __init__(self, bot: Any, db: Database, cfg: Config, cloud, platega: Platega | None = None,
                 crypto: CryptoBot | None = None) -> None:
        self.bot, self.db, self.cfg, self.cloud = bot, db, cfg, cloud
        self.platega, self.crypto = platega, crypto
        self.vault = Vault(cfg.secret_key)
        self._locks: dict[int, asyncio.Lock] = {}
        self._last_action: dict[int, float] = {}
        self._me: str | None = None

    async def username(self) -> str:
        if not self._me:
            self._me = (await self.bot.get_me()).username
        return self._me

    def methods(self) -> list[str]:
        out = ["stars"]
        if self.platega or self.cfg.demo_payments:
            out.append("sbp")
        if self.crypto or self.cfg.demo_payments:
            out.append("crypto")
        return out

    # ---- catalogue -----------------------------------------------------------------------
    async def catalogue(self) -> dict:
        os_list = [{"id": o["id"], "name": texts.os_title(o)} for o in await self.cloud.os_list()]
        plans = [{k: p[k] for k in ("id", "title", "cpu", "ram_gb", "disk_gb", "rub", "stars")}
                 | {"badge": p.get("badge"), "locations": [loc for loc in p["presets"] if loc in LOCATIONS]}
                 for p in self.cfg.plans]
        return {"plans": plans, "os": os_list, "periods": [{"months": m, "discount": d} for m, d in PERIODS.items()],
                "locations": [{"id": k, **v} for k, v in LOCATIONS.items()], "methods": self.methods(),
                "demo": self.cfg.demo_payments, "provider": self.cloud.name, "can_reinstall": self.cloud.can_reinstall}

    async def _os_name(self, os_id: int) -> str:
        for o in await self.cloud.os_list():
            if o["id"] == os_id:
                return texts.os_title(o)
        raise VpsError("Такой ОС нет в списке")

    # ---- orders --------------------------------------------------------------------------
    async def create_order(self, user_id: int, data: dict) -> dict:
        async with self._locks.setdefault(user_id, asyncio.Lock()):
            method = str(data.get("method", ""))
            months = int(data.get("months", 0))
            if method not in self.methods():
                raise VpsError("Этот способ оплаты недоступен")
            if months not in PERIODS:
                raise VpsError("Нет такого срока")
            if data.get("server_id"):                                  # renewal
                srv = await self.db.my_server(user_id, int(data["server_id"]))
                if not srv or srv["status"] not in ("pending", "creating", "installing", "active", "suspended"):
                    raise VpsError("Этот сервер нельзя продлить")
                plan = self.cfg.plan(srv["plan_id"])
                amount = self.cfg.price(plan, months, method)
                o = await self.db.create_order(user_id, "renew", plan["id"], months, method, amount, server_id=srv["id"])
                title = f"Продление {srv['name']} · {texts.months(months)}"
            else:
                plan = self.cfg.plan(str(data.get("plan", "")))
                location = str(data.get("location", ""))
                if not plan or location not in plan["presets"] or location not in LOCATIONS:
                    raise VpsError("Нет такого тарифа в этой локации")
                if await self.db.count_live(user_id) >= MAX_SERVERS:
                    raise VpsError(f"Не больше {MAX_SERVERS} серверов на аккаунт")
                os_id = int(data.get("os", 0))
                os_name = await self._os_name(os_id)
                amount = self.cfg.price(plan, months, method)
                o = await self.db.create_order(user_id, "new", plan["id"], months, method, amount,
                                               location=location, os_id=os_id, os_name=os_name)
                title = f"VPS {plan['title']} · {texts.months(months)}"
            return await self._invoice(o, title)

    async def _invoice(self, o: dict, title: str) -> dict:
        ref = f"o:{o['id']}:{o['token']}"
        out = {"id": o["id"], "method": o["method"], "amount": o["amount"], "url": None, "demo": False}
        try:
            if o["method"] == "stars":
                out["url"] = await self.bot.create_invoice_link(
                    title=f"{self.cfg.brand} · {title}"[:32], description=title[:255], payload=ref, currency="XTR",
                    prices=[LabeledPrice(label=title[:32], amount=o["amount"])])
            elif self.cfg.demo_payments and not (self.platega if o["method"] == "sbp" else self.crypto):
                out["demo"] = True
            elif o["method"] == "sbp":
                pay = await self.platega.create_sbp(amount_rub=o["amount"], description=title, order_ref=ref,
                                                    user_id=o["user_id"], username=None,
                                                    return_url=f"https://t.me/{await self.username()}")
                await self.db.set_payment(o["id"], pay.id, pay.url)
                out["url"] = pay.url
            else:
                inv = await self.crypto.create_invoice(o["amount"], title, ref, self.cfg.order_ttl_min * 60)
                await self.db.set_payment(o["id"], str(inv.id), inv.url)
                out["url"] = inv.url
        except (PlategaError, CryptoBotError) as e:
            log.error("invoice for order %s: %s", o["id"], e)
            raise VpsError("Платёжный сервис не ответил. Попробуй другой способ или позже") from e
        return out

    async def _order_from_payload(self, payload: str):
        try:
            _, oid, token = payload.split(":")
            o = await self.db.get_order(int(oid))
        except (ValueError, TypeError):
            return None
        return o if o and hmac.compare_digest(o["token"], token) else None

    async def stars_precheck(self, payload: str, user_id: int, currency: str, total: int) -> str | None:
        o = await self._order_from_payload(payload)
        if not o or o["user_id"] != user_id or o["method"] != "stars":
            return "Счёт не найден. Оформи заказ заново."
        if o["applied"]:
            return "Этот счёт уже оплачен."
        if currency != "XTR" or total != o["amount"]:
            return "Сумма не совпадает. Оформи заказ заново."
        return None

    async def stars_paid(self, payload: str, user_id: int, currency: str, total: int, charge_id: str) -> bool:
        o = await self._order_from_payload(payload)
        if not o or o["user_id"] != user_id or currency != "XTR" or total != o["amount"]:
            await self._alert(texts.unmatched(user_id, total, charge_id))
            return False
        return await self.apply(o["id"], charge_id)

    async def demo_pay(self, user_id: int, oid: int) -> None:
        o = await self.db.get_order(oid)
        if not self.cfg.demo_payments or not o or o["user_id"] != user_id or o["method"] == "stars":
            raise VpsError("Демо-оплата недоступна")
        await self.apply(oid, f"demo-{oid}")

    async def order_status(self, user_id: int, oid: int) -> dict:
        o = await self.db.get_order(oid)
        if not o or o["user_id"] != user_id:
            raise VpsError("Заказ не найден")
        if not o["applied"] and o["status"] == "pending" and o["method"] in ("sbp", "crypto"):
            await self.check_payment(o)
            o = await self.db.get_order(oid)
        return {"status": "paid" if o["applied"] else o["status"], "server_id": o["server_id"]}

    async def check_payment(self, o) -> bool:
        ref = f"o:{o['id']}:{o['token']}"
        try:
            if o["method"] == "sbp" and self.platega and o["external_id"]:
                st = await self.platega.status(o["external_id"])
                ok = st["status"] == "CONFIRMED" and st.get("amount") is not None \
                    and abs(float(st["amount"]) - o["amount"]) < 0.01
            elif o["method"] == "crypto" and self.crypto and o["external_id"]:
                inv = await self.crypto.get_invoice(int(o["external_id"]))
                ok = bool(inv and inv.status == "paid" and inv.payload == ref and Decimal(inv.amount) == o["amount"])
            else:
                return False
        except (PlategaError, CryptoBotError) as e:
            log.warning("status of order %s: %s", o["id"], e)
            return False
        return ok and await self.apply(o["id"], f"{o['method']}:{o['external_id']}")

    async def apply(self, oid: int, charge_id: str) -> bool:
        sid = await self.db.pay_and_apply(oid, charge_id)
        if sid is None:
            return False
        o = await self.db.get_order(oid)
        srv = await self.db.server(sid)
        user = await self.db.get_user(o["user_id"])
        if o["kind"] == "new":
            await tg_call(lambda: self.bot.send_message(o["user_id"], texts.paid_new(o, srv)), "paid notice")
        else:
            await tg_call(lambda: self.bot.send_message(o["user_id"], texts.renewed(o, srv),
                                                        reply_markup=kb.open_app(self.cfg.webapp_url, srv["id"])),
                          "renew notice")
        await self._alert(texts.admin_sale(o, user))
        return True

    async def _alert(self, text: str, markup=None) -> None:
        for aid in self.cfg.admin_ids:
            await tg_call(lambda aid=aid: self.bot.send_message(aid, text, reply_markup=markup), "admin alert")

    async def refund(self, admin_id: int, oid: int) -> str:
        """Admin: give Stars back for a server that couldn't be created."""
        if admin_id not in self.cfg.admin_ids:
            raise VpsError("Только для админа")
        o = await self.db.get_order(oid)
        if not o or o["method"] != "stars" or not o["charge_id"] or o["refunded"]:
            raise VpsError("Этот заказ нельзя вернуть автоматически")
        if not await self.db.mark_refunded(oid):
            raise VpsError("Уже возвращено")
        await self.bot.refund_star_payment(user_id=o["user_id"], telegram_payment_charge_id=o["charge_id"])
        await tg_call(lambda: self.bot.send_message(o["user_id"], texts.refunded(o)), "refund notice")
        return "Звёзды возвращены"

    # ---- provisioning ----------------------------------------------------------------------
    async def provision(self, srv) -> None:
        """pending → creating (claimed) → installing. Never creates the same server twice."""
        if not await self.db.claim_create(srv["id"]):
            return
        plan = self.cfg.plan(srv["plan_id"])
        try:
            cs = await self.cloud.create(f"bubble-{srv['user_id']}-{srv['id']}", plan["presets"][srv["location"]],
                                         srv["os_id"], srv["location"])
        except CloudError as e:
            if e.retryable and srv["attempts"] + 1 < MAX_CREATE_ATTEMPTS:
                await self.db.move_status(srv["id"], "creating", "pending")    # the provider said no: safe to retry
                log.warning("create server %s: %s (will retry)", srv["id"], e)
                return
            await self.db.move_status(srv["id"], "creating", "failed")
            await self._failed(srv, str(e))
            return
        await self.db.move_status(srv["id"], "creating", "installing", provider_id=cs.id, power=cs.status,
                                  root_pass=self.vault.seal(cs.root_pass, str(srv["id"])))

    async def _failed(self, srv, reason: str) -> None:
        o = await self.db.order_for_server(srv["id"])
        await tg_call(lambda: self.bot.send_message(srv["user_id"], texts.create_failed(srv)), "fail notice")
        markup = kb.refund(o["id"]) if o and o["method"] == "stars" else None
        await self._alert(texts.admin_failed(srv, reason, o), markup)

    async def follow_install(self, srv) -> None:
        try:
            cs = await self.cloud.get(srv["provider_id"])
        except CloudError as e:
            log.warning("get server %s: %s", srv["id"], e)
            return
        sealed = self.vault.seal(cs.root_pass, str(srv["id"])) if cs.root_pass else srv["root_pass"]
        if cs.status == "on" and cs.ip:
            if await self.db.move_status(srv["id"], "installing", "active", power="on", ip=cs.ip, root_pass=sealed):
                await tg_call(lambda: self.bot.send_message(
                    srv["user_id"], texts.ready(srv, cs.ip),
                    reply_markup=kb.open_app(self.cfg.webapp_url, srv["id"])), "ready notice")
        else:
            await self.db.set_server(srv["id"], power=cs.status, root_pass=sealed)

    async def recover(self) -> None:
        """After a crash: a claim without provider id means 'unknown whether it was created' → manual review."""
        for srv in await self.db.by_status("creating", limit=100):
            if srv["provider_id"]:
                await self.db.move_status(srv["id"], "creating", "installing")
            elif await self.db.move_status(srv["id"], "creating", "review"):
                await self._alert(texts.admin_review(srv))

    # ---- user actions -------------------------------------------------------------------------
    async def _owned(self, user_id: int, sid: int, *statuses: str):
        srv = await self.db.my_server(user_id, sid)
        if not srv:
            raise VpsError("Сервер не найден")
        if statuses and srv["status"] not in statuses:
            raise VpsError("Сейчас это действие недоступно")
        return srv

    async def live(self, user_id: int, sid: int) -> dict:
        """Fresh power state from the provider (for the open server screen)."""
        srv = await self._owned(user_id, sid)
        if srv["provider_id"] and srv["status"] in ("active", "installing", "suspended"):
            try:
                cs = await self.cloud.get(srv["provider_id"])
                await self.db.set_server(sid, power=cs.status, **({"ip": cs.ip} if cs.ip else {}))
            except CloudError as e:
                log.warning("live %s: %s", sid, e)
        return self.server_json(await self.db.server(sid))

    def server_json(self, srv) -> dict:
        plan = self.cfg.plan(srv["plan_id"]) or {}
        return {"id": srv["id"], "name": srv["name"], "status": srv["status"], "power": srv["power"],
                "power_label": POWER_LABEL.get(srv["power"] or "", srv["power"] or ""), "ip": srv["ip"],
                "plan": {k: plan.get(k) for k in ("id", "title", "cpu", "ram_gb", "disk_gb", "rub", "stars")},
                "location": {"id": srv["location"], **LOCATIONS.get(srv["location"], {"name": srv["location"], "code": ""})},
                "os": srv["os_name"], "expires_at": srv["expires_at"], "created_at": srv["created_at"],
                "suspended_at": srv["suspended_at"],
                "delete_at": srv["suspended_at"] + self.cfg.grace_days * 86400 if srv["status"] == "suspended" else 0,
                "has_password": bool(srv["root_pass"])}

    async def password(self, user_id: int, sid: int) -> str:
        srv = await self._owned(user_id, sid, "active", "suspended", "installing")
        if not srv["root_pass"] and srv["provider_id"]:
            cs = await self.cloud.get(srv["provider_id"])
            if cs.root_pass:
                await self.db.set_server(sid, root_pass=self.vault.seal(cs.root_pass, str(sid)))
                return cs.root_pass
        pw = self.vault.open(srv["root_pass"], str(sid))
        if not pw:
            raise VpsError("Пароль пока не готов")
        return pw

    async def act(self, user_id: int, sid: int, action: str, os_id: int | None = None) -> dict:
        srv = await self._owned(user_id, sid, "active")
        t = time.monotonic()
        if t - self._last_action.get(sid, 0) < ACTION_COOLDOWN:
            raise VpsError("Подожди несколько секунд между действиями")
        self._last_action[sid] = t
        try:
            if action == "reinstall":
                if not self.cloud.can_reinstall:
                    raise VpsError("Переустановка у этого провайдера делается в его панели")
                os_name = await self._os_name(int(os_id or 0))
                await self.cloud.reinstall(srv["provider_id"], int(os_id))
                await self.db.set_server(sid, os_id=int(os_id), os_name=os_name, root_pass=None)
            elif action in ("start", "shutdown", "reboot", "reset-password"):
                await self.cloud.action(srv["provider_id"], action)
                if action == "reset-password":
                    await self.db.set_server(sid, root_pass=None)        # re-read from the provider on demand
            else:
                raise VpsError("Неизвестное действие")
        except CloudError as e:
            raise VpsError(f"Провайдер ответил ошибкой: {e}") from e
        return await self.live(user_id, sid)

    async def rename(self, user_id: int, sid: int, name: str) -> dict:
        await self._owned(user_id, sid)
        name = " ".join(str(name).split())[:32]
        if not name:
            raise VpsError("Название не может быть пустым")
        await self.db.set_server(sid, name=name)
        return self.server_json(await self.db.server(sid))

    # ---- lifecycle jobs ----------------------------------------------------------------------
    async def reminders(self) -> None:
        for srv in await self.db.expiring():
            left = srv["expires_at"] - now()
            tag = "1" if left <= 86400 else "3"
            if await self.db.add_notified(srv["id"], tag):
                await tg_call(lambda srv=srv, tag=tag: self.bot.send_message(
                    srv["user_id"], texts.expiring(srv, tag, self.cfg.grace_days),
                    reply_markup=kb.open_app(self.cfg.webapp_url, srv["id"], "Продлить")), "reminder")

    async def suspend_expired(self) -> None:
        for srv in await self.db.due_suspend():
            if not await self.db.move_status(srv["id"], "active", "suspended", suspended_at=now()):
                continue
            try:
                await self.cloud.action(srv["provider_id"], "shutdown")
            except CloudError as e:
                log.warning("shutdown %s: %s", srv["id"], e)
            await tg_call(lambda srv=srv: self.bot.send_message(
                srv["user_id"], texts.suspended(srv, self.cfg.grace_days),
                reply_markup=kb.open_app(self.cfg.webapp_url, srv["id"], "Продлить")), "suspend notice")

    async def resume_renewed(self) -> None:
        for srv in await self.db.by_status("suspended", limit=50):
            if srv["expires_at"] <= now():
                continue
            try:
                await self.cloud.action(srv["provider_id"], "start")
            except CloudError as e:
                log.warning("start %s: %s", srv["id"], e)
                continue
            await self.db.move_status(srv["id"], "suspended", "active", suspended_at=0, power="turning_on")

    async def delete_abandoned(self) -> None:
        """Only servers from our own table, suspended longer than the grace period and still unpaid."""
        for srv in await self.db.due_delete(self.cfg.grace_days):
            try:
                if srv["provider_id"]:
                    await self.cloud.delete(srv["provider_id"])
            except CloudError as e:
                log.warning("delete %s: %s", srv["id"], e)
                continue
            if await self.db.move_status(srv["id"], "suspended", "deleted", power="removed", root_pass=None):
                await tg_call(lambda srv=srv: self.bot.send_message(srv["user_id"], texts.deleted(srv)), "deleted notice")

    async def tick(self) -> None:
        await self.db.expire_orders(self.cfg.order_ttl_min)
        for o in await self.db.to_check():
            await self.check_payment(o)
        for srv in await self.db.by_status("pending"):
            await self.provision(srv)
        for srv in await self.db.by_status("installing"):
            await self.follow_install(srv)
        await self.resume_renewed()
        await self.reminders()
        await self.suspend_expired()
        await self.delete_abandoned()

    async def run_jobs(self) -> None:
        await self.recover()
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("jobs tick failed")
            await asyncio.sleep(10)
