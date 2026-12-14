"""Symmetric encryption for secrets at rest (SSH keys, bot tokens, API keys).

Secrets are encrypted with Fernet (AES-128-CBC + HMAC-SHA256). The key lives in the
process environment, never in the database. Ciphertext carries a version prefix so
keys can be rotated in a future migration.
"""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

from serverpilot.core.config import settings

_PREFIX = "v1:"


class SecretBox:
    def __init__(self, key: str | None = None) -> None:
        raw = key or settings.encryption_key
        if raw:
            key_bytes = raw.encode()
        else:
            if settings.is_production:
                raise RuntimeError(
                    "SERVERPILOT_ENCRYPTION_KEY is required in production; refusing to start "
                    "with a derived development key."
                )
            # Deterministic dev/test key derived from secret_key so restarts can decrypt.
            key_bytes = base64.urlsafe_b64encode(
                hashlib.sha256(f"{settings.secret_key}:encryption".encode()).digest()
            )
        self._fernet = Fernet(key_bytes)

    @staticmethod
    def generate_key() -> str:
        return Fernet.generate_key().decode()

    def encrypt(self, plaintext: str | None) -> str | None:
        if plaintext is None:
            return None
        return _PREFIX + self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str | None) -> str | None:
        if ciphertext is None:
            return None
        if not ciphertext.startswith(_PREFIX):
            raise InvalidToken("unsupported ciphertext version")
        return self._fernet.decrypt(ciphertext[len(_PREFIX) :].encode()).decode()

    def fingerprint(self, plaintext: str) -> str:
        """Stable, non-reversible fingerprint used to detect duplicate secrets."""
        return hashlib.sha256(plaintext.encode()).hexdigest()


secret_box = SecretBox()


def mask(secret: str | None, keep: int = 4) -> str:
    """Return a masked representation safe for logs and API responses."""
    if not secret:
        return ""
    if len(secret) <= keep:
        return "*" * len(secret)
    return "*" * (len(secret) - keep) + secret[-keep:]


def random_token(nbytes: int = 32) -> str:
    return base64.urlsafe_b64encode(os.urandom(nbytes)).decode().rstrip("=")
