"""Crypto Pay API (@CryptoBot) client: fiat-priced invoices paid in crypto.

Base: https://pay.crypt.bot/api/ (testnet: https://testnet-pay.crypt.bot/api/),
auth header Crypto-Pay-API-Token, responses {"ok": true, "result": ...}.
"""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass

import aiohttp


class CryptoBotError(Exception):
    pass


@dataclass
class CryptoInvoice:
    id: int
    url: str
    status: str            # active | paid | expired
    amount: str
    fiat: str | None
    payload: str | None


class CryptoBot:
    def __init__(self, token: str, testnet: bool = False, assets: str = "USDT,TON") -> None:
        self.token = token
        self.base = ("https://testnet-pay.crypt.bot" if testnet else "https://pay.crypt.bot") + "/api"
        self.assets = assets
        self._session: aiohttp.ClientSession | None = None

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20),
                                                  headers={"Crypto-Pay-API-Token": self.token})
        return self._session

    async def _call(self, method: str, **params) -> dict | list:
        params = {k: v for k, v in params.items() if v is not None}
        try:
            async with self._http().post(f"{self.base}/{method}", json=params) as r:
                data = await r.json(content_type=None)
        except aiohttp.ClientError as e:
            raise CryptoBotError(f"network: {e}") from e
        if not isinstance(data, dict) or not data.get("ok"):
            err = data.get("error") if isinstance(data, dict) else data
            raise CryptoBotError(f"{method}: {err}")
        return data["result"]

    @staticmethod
    def _invoice(d: dict) -> CryptoInvoice:
        return CryptoInvoice(id=int(d["invoice_id"]), url=d.get("bot_invoice_url") or d.get("mini_app_invoice_url", ""),
                             status=d.get("status", ""), amount=str(d.get("amount", "")), fiat=d.get("fiat"),
                             payload=d.get("payload"))

    async def create_invoice(self, amount_rub: int, description: str, payload: str, expires_in: int) -> CryptoInvoice:
        res = await self._call("createInvoice", currency_type="fiat", fiat="RUB", amount=str(amount_rub),
                               accepted_assets=self.assets, description=description[:1024], payload=payload,
                               expires_in=expires_in, allow_comments=False, allow_anonymous=True)
        return self._invoice(res)

    async def get_invoice(self, invoice_id: int) -> CryptoInvoice | None:
        res = await self._call("getInvoices", invoice_ids=str(invoice_id))
        items = res.get("items", []) if isinstance(res, dict) else []
        return self._invoice(items[0]) if items else None

    def check_signature(self, body: bytes, signature: str | None) -> bool:
        """Webhook check: HMAC-SHA256(body, key = SHA256(token)) == crypto-pay-api-signature."""
        if not signature:
            return False
        key = hashlib.sha256(self.token.encode()).digest()
        return hmac.compare_digest(hmac.new(key, body, hashlib.sha256).hexdigest(), signature)

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
