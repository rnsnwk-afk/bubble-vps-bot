"""SQLite storage for VPS rentals.

* paying an order and creating/extending the server record happen in ONE transaction, exactly once;
* creating a server at the provider is "claimed" first (pending → creating), so a crash can never make
  the bot create the same paid server twice — a stuck claim goes to manual review instead;
* expiry/deletion only ever touches servers from this table (never anything listed at the provider).
"""
from __future__ import annotations

import asyncio
import secrets
import time

import aiosqlite

MONTH = 30 * 86400

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id     INTEGER PRIMARY KEY,
    username    TEXT,
    first_name  TEXT,
    created_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS servers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    name          TEXT NOT NULL,
    plan_id       TEXT NOT NULL,
    location      TEXT NOT NULL,
    os_id         INTEGER NOT NULL,
    os_name       TEXT NOT NULL,
    provider_id   TEXT,
    status        TEXT NOT NULL DEFAULT 'pending',
        -- pending → creating → installing → active ⇄ suspended → deleted;  failed | review
    power         TEXT,
    ip            TEXT,
    root_pass     TEXT,                       -- AES-GCM sealed
    attempts      INTEGER NOT NULL DEFAULT 0,
    expires_at    INTEGER NOT NULL,
    suspended_at  INTEGER NOT NULL DEFAULT 0,
    notified      TEXT NOT NULL DEFAULT '',
    created_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS servers_user ON servers(user_id, status);
CREATE TABLE IF NOT EXISTS orders (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    kind         TEXT NOT NULL,              -- new | renew
    server_id    INTEGER,
    plan_id      TEXT NOT NULL,
    location     TEXT,
    os_id        INTEGER,
    os_name      TEXT,
    months       INTEGER NOT NULL,
    method       TEXT NOT NULL,
    amount       INTEGER NOT NULL,
    token        TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending',
    external_id  TEXT,
    pay_url      TEXT,
    charge_id    TEXT,
    applied      INTEGER NOT NULL DEFAULT 0,
    refunded     INTEGER NOT NULL DEFAULT 0,
    created_at   INTEGER NOT NULL,
    paid_at      INTEGER
);
"""
LIVE = ("pending", "creating", "installing", "active", "suspended", "review", "failed")


def now() -> int:
    return int(time.time())


class VpsError(Exception):
    """User-facing error."""


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        self.conn: aiosqlite.Connection | None = None
        self.lock = asyncio.Lock()

    async def connect(self) -> None:
        self.conn = await aiosqlite.connect(self.path, isolation_level=None)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.execute("PRAGMA journal_mode=WAL")
        await self.conn.executescript(SCHEMA)

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()
            self.conn = None

    async def _exec(self, sql: str, args: tuple = ()):
        async with self.lock:
            return await self.conn.execute(sql, args)

    async def _all(self, sql: str, args: tuple = ()):
        async with self.lock:
            return list(await (await self.conn.execute(sql, args)).fetchall())

    async def _one(self, sql: str, args: tuple = ()):
        async with self.lock:
            return await (await self.conn.execute(sql, args)).fetchone()

    async def _tx(self, fn):
        async with self.lock:
            await self.conn.execute("BEGIN IMMEDIATE")
            try:
                res = await fn(self.conn)
            except BaseException:
                await self.conn.execute("ROLLBACK")
                raise
            await self.conn.execute("COMMIT")
            return res

    # ---- users ----------------------------------------------------------------------------
    async def upsert_user(self, user_id: int, username: str | None, first_name: str | None) -> None:
        await self._exec("INSERT INTO users (user_id, username, first_name, created_at) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT(user_id) DO UPDATE SET username = excluded.username, first_name = excluded.first_name",
                         (user_id, username, first_name, now()))

    async def get_user(self, user_id: int):
        return await self._one("SELECT * FROM users WHERE user_id = ?", (user_id,))

    # ---- servers ----------------------------------------------------------------------------
    async def server(self, sid: int):
        return await self._one("SELECT * FROM servers WHERE id = ?", (sid,))

    async def my_server(self, user_id: int, sid: int):
        return await self._one("SELECT * FROM servers WHERE id = ? AND user_id = ? AND status != 'deleted'",
                               (sid, user_id))

    async def my_servers(self, user_id: int):
        return await self._all("SELECT * FROM servers WHERE user_id = ? AND status != 'deleted' ORDER BY id DESC",
                               (user_id,))

    async def count_live(self, user_id: int) -> int:
        row = await self._one(f"SELECT COUNT(*) AS n FROM servers WHERE user_id = ? AND status IN ({','.join('?' * len(LIVE))})",
                              (user_id, *LIVE))
        return row["n"]

    async def by_status(self, *statuses: str, limit: int = 20):
        return await self._all(f"SELECT * FROM servers WHERE status IN ({','.join('?' * len(statuses))}) "
                               "ORDER BY id LIMIT ?", (*statuses, limit))

    async def claim_create(self, sid: int) -> bool:
        cur = await self._exec("UPDATE servers SET status = 'creating', attempts = attempts + 1 "
                               "WHERE id = ? AND status = 'pending'", (sid,))
        return bool(cur.rowcount)

    async def set_server(self, sid: int, **fields) -> None:
        allowed = {"provider_id", "status", "power", "ip", "root_pass", "suspended_at", "notified", "os_id",
                   "os_name", "name", "expires_at"}
        assert set(fields) <= allowed
        sets = ", ".join(f"{k} = ?" for k in fields)
        await self._exec(f"UPDATE servers SET {sets} WHERE id = ?", (*fields.values(), sid))

    async def move_status(self, sid: int, old: str, new: str, **fields) -> bool:
        """Conditional transition: only if the server is still in `old`."""
        sets = ", ".join(["status = ?"] + [f"{k} = ?" for k in fields])
        cur = await self._exec(f"UPDATE servers SET {sets} WHERE id = ? AND status = ?",
                               (new, *fields.values(), sid, old))
        return bool(cur.rowcount)

    async def due_suspend(self):
        return await self._all("SELECT * FROM servers WHERE status = 'active' AND expires_at <= ?", (now(),))

    async def due_delete(self, grace_days: int):
        return await self._all("SELECT * FROM servers WHERE status = 'suspended' AND suspended_at > 0 "
                               "AND suspended_at <= ? AND expires_at <= ?", (now() - grace_days * 86400, now()))

    async def expiring(self):
        return await self._all("SELECT * FROM servers WHERE status = 'active' AND expires_at > ? AND expires_at < ?",
                               (now(), now() + 3 * 86400))

    async def add_notified(self, sid: int, tag: str) -> bool:
        cur = await self._exec("UPDATE servers SET notified = notified || ? WHERE id = ? AND instr(notified, ?) = 0",
                               (f",{tag}", sid, f",{tag}"))
        return bool(cur.rowcount)

    # ---- orders -------------------------------------------------------------------------------
    async def create_order(self, user_id: int, kind: str, plan_id: str, months: int, method: str, amount: int,
                           server_id: int | None = None, location: str | None = None, os_id: int | None = None,
                           os_name: str | None = None) -> dict:
        cur = await self._exec(
            "INSERT INTO orders (user_id, kind, server_id, plan_id, location, os_id, os_name, months, method, amount,"
            " token, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (user_id, kind, server_id, plan_id, location, os_id, os_name, months, method, amount,
             secrets.token_hex(8), now()))
        return dict(await self.get_order(cur.lastrowid))

    async def get_order(self, oid: int):
        return await self._one("SELECT * FROM orders WHERE id = ?", (oid,))

    async def set_payment(self, oid: int, external_id: str, url: str) -> None:
        await self._exec("UPDATE orders SET external_id = ?, pay_url = ? WHERE id = ?", (external_id, url, oid))

    async def pay_and_apply(self, oid: int, charge_id: str) -> int | None:
        """Paid → new server record (or extension) in one transaction, exactly once. Returns server id."""
        async def fn(c):
            o = await (await c.execute("SELECT * FROM orders WHERE id = ?", (oid,))).fetchone()
            if not o:
                return None
            cur = await c.execute("UPDATE orders SET status = 'paid', applied = 1, charge_id = ?, paid_at = ? "
                                  "WHERE id = ? AND applied = 0 AND status IN ('pending', 'expired')", (charge_id, now(), oid))
            if not cur.rowcount:
                return None
            span = o["months"] * MONTH
            if o["kind"] == "new":
                cur = await c.execute(
                    "INSERT INTO servers (user_id, name, plan_id, location, os_id, os_name, expires_at, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (o["user_id"], f"vps-{oid}", o["plan_id"], o["location"], o["os_id"], o["os_name"],
                     now() + span, now()))
                sid = cur.lastrowid
                await c.execute("UPDATE orders SET server_id = ? WHERE id = ?", (sid, oid))
                return sid
            sid = o["server_id"]
            await c.execute("UPDATE servers SET expires_at = MAX(expires_at, ?) + ?, notified = '' WHERE id = ?",
                            (now(), span, sid))
            return sid
        return await self._tx(fn)

    async def to_check(self):
        return await self._all("SELECT * FROM orders WHERE status = 'pending' AND method IN ('sbp', 'crypto') "
                               "AND external_id IS NOT NULL")

    async def expire_orders(self, ttl_min: int) -> None:
        await self._exec("UPDATE orders SET status = 'expired' WHERE status = 'pending' AND created_at < ?",
                         (now() - ttl_min * 60,))

    async def mark_refunded(self, oid: int) -> bool:
        cur = await self._exec("UPDATE orders SET refunded = 1, status = 'refunded' WHERE id = ? AND refunded = 0 "
                               "AND status = 'paid'", (oid,))
        return bool(cur.rowcount)

    async def order_for_server(self, sid: int):
        return await self._one("SELECT * FROM orders WHERE server_id = ? AND kind = 'new' AND status = 'paid'", (sid,))

    async def payments(self, user_id: int):
        return await self._all("SELECT id, kind, plan_id, months, method, amount, paid_at, server_id FROM orders "
                               "WHERE user_id = ? AND status IN ('paid', 'refunded') ORDER BY paid_at DESC LIMIT 20",
                               (user_id,))

    async def stats(self) -> dict:
        row = await self._one(
            "SELECT (SELECT COUNT(*) FROM users) AS users,"
            " (SELECT COUNT(*) FROM servers WHERE status = 'active') AS active,"
            " (SELECT COUNT(*) FROM servers WHERE status = 'suspended') AS suspended,"
            " (SELECT COUNT(*) FROM servers WHERE status IN ('review', 'failed')) AS problems,"
            " (SELECT COALESCE(SUM(amount), 0) FROM orders WHERE status = 'paid' AND method = 'stars' AND paid_at > ?) AS stars,"
            " (SELECT COALESCE(SUM(amount), 0) FROM orders WHERE status = 'paid' AND method != 'stars' AND paid_at > ?) AS rub",
            (now() - 30 * 86400, now() - 30 * 86400))
        return dict(row)
