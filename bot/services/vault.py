"""Root passwords are stored encrypted (AES-256-GCM, key from SECRET_KEY)."""
from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class Vault:
    def __init__(self, key: bytes) -> None:
        self._aes = AESGCM(key)

    def seal(self, text: str | None, aad: str = "") -> str | None:
        if not text:
            return None
        nonce = os.urandom(12)
        return base64.b64encode(nonce + self._aes.encrypt(nonce, text.encode(), aad.encode())).decode()

    def open(self, blob: str | None, aad: str = "") -> str | None:
        if not blob:
            return None
        raw = base64.b64decode(blob)
        return self._aes.decrypt(raw[:12], raw[12:], aad.encode()).decode()
