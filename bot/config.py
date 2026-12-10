from __future__ import annotations

import hashlib
import json
import logging
import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

# Our resale catalogue. `presets` maps a provider location to the provider's preset id
# (Timeweb: GET /api/v1/presets/servers). Prices are ours, per month.
DEFAULT_PLANS = [
    {"id": "s1", "title": "Start", "cpu": 1, "ram_gb": 1, "disk_gb": 15, "rub": 249, "stars": 169,
     "presets": {"ru-1": 0, "pl-1": 0, "kz-1": 0}},
    {"id": "s2", "title": "Basic", "cpu": 1, "ram_gb": 2, "disk_gb": 30, "rub": 399, "stars": 269,
     "presets": {"ru-1": 0, "pl-1": 0, "kz-1": 0}},
    {"id": "s3", "title": "Pro", "cpu": 2, "ram_gb": 4, "disk_gb": 50, "rub": 799, "stars": 529, "badge": "Хит",
     "presets": {"ru-1": 0, "pl-1": 0, "kz-1": 0}},
    {"id": "s4", "title": "Max", "cpu": 4, "ram_gb": 8, "disk_gb": 80, "rub": 1490, "stars": 990,
     "presets": {"ru-1": 0, "pl-1": 0}},
]
LOCATIONS = {"ru-1": {"name": "Россия", "code": "RU"}, "pl-1": {"name": "Польша", "code": "PL"},
             "kz-1": {"name": "Казахстан", "code": "KZ"}}
PERIODS = {1: 0, 3: 5, 6: 10, 12: 15}          # months → discount %


@dataclass(frozen=True)
class Config:
    bot_token: str
    db_path: str
    admin_ids: frozenset[int]
    brand: str
    support_username: str | None
    secret_key: bytes
    plans: list[dict] = field(default_factory=list)
    provider: str = "demo"                     # demo | timeweb
    timeweb_token: str = ""
    grace_days: int = 3                        # expired servers are powered off, deleted after this
    # web app
    webapp_url: str = ""
    webapp_host: str = "127.0.0.1"
    webapp_port: int = 8090
    init_data_ttl: int = 86400
    # payments
    platega_merchant_id: str | None = None
    platega_secret: str | None = None
    platega_base: str = "https://api.payplatform.cc"
    cryptobot_token: str | None = None
    cryptobot_testnet: bool = False
    demo_payments: bool = False
    order_ttl_min: int = 30

    def plan(self, pid: str) -> dict | None:
        return next((p for p in self.plans if p["id"] == pid), None)

    def price(self, plan: dict, months: int, method: str) -> int:
        """Total for the period with the period discount, in ⭐ or ₽."""
        base = plan["stars"] if method == "stars" else plan["rub"]
        return round(base * months * (100 - PERIODS[months]) / 100)


def load_config() -> Config:
    load_dotenv()
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN не задан (см. .env.example)")
    secret = os.getenv("SECRET_KEY", "").strip()
    if not secret:
        logging.getLogger(__name__).warning("SECRET_KEY is not set: deriving it from BOT_TOKEN (demo only). "
                                            "Set SECRET_KEY in .env before real use, or stored root passwords "
                                            "become unreadable if the bot token changes.")
        secret = "derived:" + token
    plans_raw = os.getenv("PLANS_JSON", "").strip()
    return Config(
        bot_token=token,
        db_path=os.getenv("DB_PATH", "vps.db"),
        admin_ids=frozenset(int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x),
        brand=os.getenv("BRAND", "Bubble VPS"),
        support_username=(os.getenv("SUPPORT_USERNAME") or "").lstrip("@") or None,
        secret_key=hashlib.sha256(secret.encode()).digest(),
        plans=json.loads(plans_raw) if plans_raw else DEFAULT_PLANS,
        provider=os.getenv("PROVIDER", "demo").lower(),
        timeweb_token=os.getenv("TIMEWEB_TOKEN", ""),
        grace_days=int(os.getenv("GRACE_DAYS", "3")),
        webapp_url=os.getenv("WEBAPP_URL", "").rstrip("/"),
        webapp_host=os.getenv("WEBAPP_HOST", "127.0.0.1"),
        webapp_port=int(os.getenv("WEBAPP_PORT", "8090")),
        init_data_ttl=int(os.getenv("INIT_DATA_TTL", "86400")),
        platega_merchant_id=os.getenv("PLATEGA_MERCHANT_ID") or None,
        platega_secret=os.getenv("PLATEGA_SECRET") or None,
        platega_base=os.getenv("PLATEGA_BASE", "https://api.payplatform.cc").rstrip("/"),
        cryptobot_token=os.getenv("CRYPTOBOT_TOKEN") or None,
        cryptobot_testnet=os.getenv("CRYPTOBOT_TESTNET", "0") == "1",
        demo_payments=os.getenv("DEMO_PAYMENTS", "0") == "1",
        order_ttl_min=int(os.getenv("ORDER_TTL_MIN", "30")),
    )
