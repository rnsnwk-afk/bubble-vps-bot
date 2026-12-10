"""Platega merchant API client (SBP / QR payments).

Docs: https://docs.platega.com — POST /transaction/process creates a payment
and returns `redirect` (the payment form, its domain is not constant: always
take it from the response), GET /transaction/{id} returns its status
(PENDING | CONFIRMED | CANCELED | CHARGEBACKED). Auth: X-MerchantId + X-Secret.

Callbacks are only a hint: the handler re-reads the status with GET, so a
forged or replayed callback can't mark an order paid.
"""
from __future__ import annotations

import hmac
import logging
from dataclasses import dataclass
from typing import Any

import aiohttp

log = logging.getLogger(__name__)

SBP_QR = 2


@dataclass
class Payment:
    id: str
    url: str
    status: str


class PlategaError(Exception):
    pass


class Platega:
    def __init__(self, base: str, merchant_id: str, secret: str) -> None:
        self.base, self.merchant_id, self.secret = base, merchant_id, secret
        self._session: aiohttp.ClientSession | None = None

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=20),
                headers={"X-MerchantId": self.merchant_id, "X-Secret": self.secret},
            )
        return self._session

    async def _req(self, method: str, path: str, **kw: Any) -> dict:
        try:
            async with self._http().request(method, self.base + path, **kw) as r:
                data = await r.json(content_type=None)
                if r.status != 200:
                    # never log headers: they contain the secret
                    raise PlategaError(f"HTTP {r.status}: {(data or {}).get('message') if isinstance(data, dict) else data}")
                return data
        except aiohttp.ClientError as e:
            raise PlategaError(f"network: {e}") from e

    async def create_sbp(self, *, amount_rub: int, description: str, order_ref: str, user_id: int,
                         username: str | None, return_url: str) -> Payment:
        body = {
            "paymentMethod": SBP_QR,
            "paymentDetails": {"amount": amount_rub, "currency": "RUB"},
            "description": description[:200],
            "return": return_url,
            "failedUrl": return_url,
            "payload": order_ref,
            "orderId": order_ref,
            "metadata": {
                # Docs: for Telegram shops the buyer id is "<telegram id>@telegram.org"
                "user_email": f"{user_id}@telegram.org",
                "userId": str(user_id),
                "userName": f"@{username}" if username else str(user_id),
            },
        }
        data = await self._req("POST", "/transaction/process", json=body)
        if not data.get("transactionId") or not data.get("redirect"):
            raise PlategaError(f"unexpected response: {sorted(data)}")
        return Payment(data["transactionId"], data["redirect"], data.get("status", "PENDING"))

    async def status(self, transaction_id: str) -> dict:
        """{'status': ..., 'amount': float, 'currency': str, 'payload': str}"""
        data = await self._req("GET", f"/transaction/{transaction_id}")
        details = data.get("paymentDetails") or {}
        return {
            "status": data.get("status"),
            "amount": details.get("amount") if isinstance(details, dict) else None,
            "currency": details.get("currency") if isinstance(details, dict) else None,
            "payload": data.get("payload"),
        }

    def check_callback_auth(self, merchant_id: str | None, secret: str | None) -> bool:
        return bool(merchant_id and secret) and hmac.compare_digest(merchant_id, self.merchant_id) \
            and hmac.compare_digest(secret, self.secret)

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
