"""Vault unlock: the phone proves a biometric check, the brain issues a one-use token.

Flow
1. Phone:  POST /vault/challenge          -> {"challenge": nonce}
2. Phone reads the vault secret from biometric-protected secure storage (fingerprint/PIN prompt),
   then sends HMAC-SHA256(secret, challenge):
           POST /vault/unlock {challenge, proof} -> {"token": ..., "expires_in": 60}
3. Phone:  POST /vault/query {token, query} -> vault items. The token works once.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from .memory.db import Database

CHALLENGE_TTL = 60
TOKEN_TTL = 60


class VaultAuthError(RuntimeError):
    pass


class VaultAuth:
    def __init__(self, db: Database, device_secret: str):
        self.db = db
        self.secret = device_secret.encode()

    @property
    def configured(self) -> bool:
        return bool(self.secret)

    def _clean(self) -> None:
        self.db.execute("DELETE FROM vault_nonces WHERE expires < ?", (time.time() - 3600,))

    def challenge(self) -> str:
        self._clean()
        nonce = secrets.token_urlsafe(24)
        self.db.execute("INSERT INTO vault_nonces(nonce, kind, expires) VALUES (?,?,?)",
                        (nonce, "challenge", time.time() + CHALLENGE_TTL))
        return nonce

    @staticmethod
    def proof_for(secret: str, challenge: str) -> str:
        return hmac.new(secret.encode(), challenge.encode(), hashlib.sha256).hexdigest()

    def _consume(self, nonce: str, kind: str) -> None:
        row = self.db.one("SELECT * FROM vault_nonces WHERE nonce=? AND kind=?", (nonce, kind))
        if not row or row["used"] or row["expires"] < time.time():
            raise VaultAuthError(f"{kind} is invalid, used or expired")
        self.db.execute("UPDATE vault_nonces SET used=1 WHERE nonce=?", (nonce,))

    def unlock(self, challenge: str, proof: str) -> str:
        if not self.configured:
            raise VaultAuthError("vault unlock isn't set up (ASH_VAULT_DEVICE_SECRET)")
        self._consume(challenge, "challenge")
        expected = hmac.new(self.secret, challenge.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, proof):
            raise VaultAuthError("proof did not match")
        token = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO vault_nonces(nonce, kind, expires) VALUES (?,?,?)",
                        (token, "token", time.time() + TOKEN_TTL))
        return token

    def redeem(self, token: str) -> None:
        self._consume(token, "token")
