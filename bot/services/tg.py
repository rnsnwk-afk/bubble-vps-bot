"""Telegram API wrappers that never fail silently: flood waits are retried,
'message is not modified' is ignored, everything else is logged and
reported to the caller as None."""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable, TypeVar

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter

log = logging.getLogger(__name__)
T = TypeVar("T")


async def tg_call(factory: Callable[[], Awaitable[T]], what: str, retries: int = 3) -> T | None:
    for attempt in range(retries):
        try:
            return await factory()
        except TelegramRetryAfter as e:
            log.warning("Flood control on %s, sleeping %ss", what, e.retry_after)
            await asyncio.sleep(e.retry_after + 0.5)
        except TelegramBadRequest as e:
            if "message is not modified" in str(e):
                return None
            log.error("Bad request on %s: %s", what, e)
            return None
        except TelegramForbiddenError as e:
            log.warning("Forbidden on %s: %s", what, e)
            return None
        except Exception:
            log.exception("Unexpected error on %s (attempt %d)", what, attempt + 1)
            await asyncio.sleep(1)
    log.error("Giving up on %s after %d attempts", what, retries)
    return None
