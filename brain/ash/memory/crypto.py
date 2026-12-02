"""Encryption at rest and keyed hashing for lookups on encrypted fields."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken


class CryptoError(RuntimeError):
    pass


class Crypto:
    def __init__(self, master_key: str):
        if not master_key:
            raise CryptoError("ASH_MASTER_KEY is not set. Run `ash keygen` and put it in .env.")
        try:
            self._fernet = Fernet(master_key.encode())
        except (ValueError, TypeError) as exc:
            raise CryptoError("ASH_MASTER_KEY is not a valid Fernet key.") from exc
        raw = base64.urlsafe_b64decode(master_key.encode())
        # Separate sub-keys so the lookup hash never reuses the encryption key directly.
        self._index_key = hashlib.sha256(b"ash-index:" + raw).digest()

    @staticmethod
    def generate_key() -> str:
        return Fernet.generate_key().decode()

    def encrypt(self, text: str) -> bytes:
        return self._fernet.encrypt(text.encode())

    def decrypt(self, token: bytes | None) -> str:
        if token is None:
            return ""
        try:
            return self._fernet.decrypt(token).decode()
        except InvalidToken as exc:
            raise CryptoError("Could not decrypt: wrong ASH_MASTER_KEY?") from exc

    def encrypt_json(self, data: Any) -> bytes:
        return self.encrypt(json.dumps(data, ensure_ascii=False))

    def decrypt_json(self, token: bytes | None) -> Any:
        return json.loads(self.decrypt(token)) if token else {}

    def index(self, value: str) -> str:
        """Deterministic keyed hash, for exact-match lookups (e.g. a person's name)."""
        norm = " ".join(value.lower().split())
        return hmac.new(self._index_key, norm.encode(), hashlib.sha256).hexdigest()
