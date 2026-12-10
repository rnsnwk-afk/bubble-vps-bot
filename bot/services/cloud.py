"""Cloud providers behind one small interface.

TimewebCloud follows the public API v1 (https://timeweb.cloud/api-docs, OpenAPI bundle):
  GET  /api/v1/os/servers                       → {servers_os: [{id, family, name, version}]}
  POST /api/v1/servers {name, preset_id, os_id}  → {server: vds}
  GET  /api/v1/servers/{id}                      → {server: vds}; vds.status, vds.root_pass,
                                                   vds.networks[type=public].ips[type=ipv4].ip
  POST /api/v1/servers/{id}/start|shutdown|reboot|reset-password
  DELETE /api/v1/servers/{id}                    (the API token needs the "can delete" flag)
OS reinstall has no documented endpoint, so it is offered in demo mode only.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import string
import time
from dataclasses import dataclass
from typing import Any

import aiohttp

log = logging.getLogger(__name__)
ACTIONS = ("start", "shutdown", "reboot", "reset-password")


@dataclass
class CloudServer:
    id: str
    status: str                  # provider status: installing, on, off, rebooting, ...
    ip: str | None = None
    root_pass: str | None = None


class CloudError(Exception):
    def __init__(self, msg: str, retryable: bool = False) -> None:
        super().__init__(msg)
        self.retryable = retryable


def _password(n: int = 16) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(n))


class DemoCloud:
    """No real servers: statuses move on their own so the whole lifecycle can be shown."""
    name = "demo"
    can_reinstall = True
    INSTALL_SEC = 25
    OS = [{"id": 1, "family": "linux", "name": "ubuntu", "version": "24.04"},
          {"id": 2, "family": "linux", "name": "ubuntu", "version": "22.04"},
          {"id": 3, "family": "linux", "name": "debian", "version": "12"},
          {"id": 4, "family": "linux", "name": "almalinux", "version": "9"},
          {"id": 5, "family": "linux", "name": "fedora", "version": "41"}]

    def __init__(self) -> None:
        self._s: dict[str, dict] = {}
        self._seq = int(time.time()) % 100000

    def _state(self, sid: str) -> dict:
        if sid not in self._s:               # survived a restart: treat as a running server
            n = int(sid) if sid.isdigit() else 7
            self._s[sid] = {"status": "on", "until": 0, "next": "on", "ip": f"185.{n % 250}.{(n * 7) % 250}.{(n * 13) % 250}",
                            "pass": _password()}
        st = self._s[sid]
        if st["until"] and time.time() >= st["until"]:
            st["status"], st["until"] = st["next"], 0
        return st

    async def os_list(self) -> list[dict]:
        return self.OS

    async def create(self, name: str, preset_id: int, os_id: int, location: str) -> CloudServer:
        self._seq += 1
        sid = str(self._seq)
        n = self._seq
        self._s[sid] = {"status": "installing", "until": time.time() + self.INSTALL_SEC, "next": "on",
                        "ip": f"185.{n % 250}.{(n * 7) % 250}.{(n * 13) % 250}", "pass": _password()}
        return CloudServer(sid, "installing", None, self._s[sid]["pass"])

    async def get(self, sid: str) -> CloudServer:
        st = self._state(sid)
        if st["status"] == "removed":
            raise CloudError("server not found")
        ip = None if st["status"] == "installing" else st["ip"]
        return CloudServer(sid, st["status"], ip, st["pass"])

    async def action(self, sid: str, action: str) -> None:
        st = self._state(sid)
        if action == "start":
            st.update(status="turning_on", until=time.time() + 4, next="on")
        elif action == "shutdown":
            st.update(status="turning_off", until=time.time() + 4, next="off")
        elif action == "reboot":
            st.update(status="rebooting", until=time.time() + 6, next="on")
        elif action == "reset-password":
            st["pass"] = _password()
        else:
            raise CloudError(f"unknown action {action}")

    async def reinstall(self, sid: str, os_id: int) -> None:
        st = self._state(sid)
        st.update(status="reinstalling", until=time.time() + self.INSTALL_SEC, next="on", **{"pass": _password()})

    async def delete(self, sid: str) -> None:
        self._state(sid)["status"] = "removed"

    async def close(self) -> None:
        pass


class TimewebCloud:
    name = "timeweb"
    can_reinstall = False
    BASE = "https://api.timeweb.cloud"

    def __init__(self, token: str) -> None:
        if not token:
            raise CloudError("TIMEWEB_TOKEN не задан")
        self.token = token
        self._session: aiohttp.ClientSession | None = None
        self._os: list[dict] | None = None

    def _http(self) -> aiohttp.ClientSession:
        if not self._session or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=30),
                headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        return self._session

    async def _req(self, method: str, path: str, **kw: Any) -> dict:
        for attempt in range(3):
            try:
                async with self._http().request(method, self.BASE + path, **kw) as r:
                    data = await r.json(content_type=None) if r.status != 204 else {}
                    if r.status == 429 or r.status >= 500:
                        if attempt < 2:
                            await asyncio.sleep(1.5 * (attempt + 1))
                            continue
                        raise CloudError(f"HTTP {r.status}", retryable=True)
                    if r.status >= 400:
                        msg = (data or {}).get("message") if isinstance(data, dict) else data
                        raise CloudError(f"HTTP {r.status}: {msg}")
                    return data or {}
            except aiohttp.ClientError as e:
                if attempt == 2:
                    raise CloudError(f"network: {e}", retryable=True) from e
                await asyncio.sleep(1.5 * (attempt + 1))
        raise CloudError("unreachable", retryable=True)

    @staticmethod
    def _parse(vds: dict) -> CloudServer:
        ip = None
        for net in vds.get("networks") or []:
            if net.get("type") != "public":
                continue
            ips = [x for x in (net.get("ips") or []) if x.get("type") == "ipv4"]
            ips.sort(key=lambda x: not x.get("is_main"))
            if ips:
                ip = ips[0]["ip"]
                break
        return CloudServer(str(vds["id"]), vds.get("status", "unknown"), ip, vds.get("root_pass"))

    async def os_list(self) -> list[dict]:
        if self._os is None:
            data = await self._req("GET", "/api/v1/os/servers")
            self._os = [o for o in data.get("servers_os", []) if o.get("family") != "windows"]
        return self._os

    async def create(self, name: str, preset_id: int, os_id: int, location: str) -> CloudServer:
        data = await self._req("POST", "/api/v1/servers", json={"name": name[:255], "preset_id": preset_id,
                                                                "os_id": os_id, "is_ddos_guard": False})
        return self._parse(data["server"])

    async def get(self, sid: str) -> CloudServer:
        return self._parse((await self._req("GET", f"/api/v1/servers/{int(sid)}"))["server"])

    async def action(self, sid: str, action: str) -> None:
        if action not in ACTIONS:
            raise CloudError(f"unknown action {action}")
        await self._req("POST", f"/api/v1/servers/{int(sid)}/{action}")

    async def reinstall(self, sid: str, os_id: int) -> None:
        raise CloudError("Переустановка ОС через API Timeweb не поддерживается: сделай её в панели провайдера")

    async def delete(self, sid: str) -> None:
        await self._req("DELETE", f"/api/v1/servers/{int(sid)}")

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()


def build_cloud(cfg) -> DemoCloud | TimewebCloud:
    return TimewebCloud(cfg.timeweb_token) if cfg.provider == "timeweb" else DemoCloud()
