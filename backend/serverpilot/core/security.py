"""Password hashing, JWT issue/verify, and agent credential hashing."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from serverpilot.core.config import settings

_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _hasher.verify(hashed, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(hashed: str) -> bool:
    try:
        return _hasher.check_needs_rehash(hashed)
    except InvalidHashError:
        return True


def utcnow() -> datetime:
    return datetime.now(UTC)


def create_access_token(user_id: str, role: str, extra: dict[str, Any] | None = None) -> str:
    now = utcnow()
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.access_token_ttl_minutes)).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def create_refresh_token(user_id: str) -> tuple[str, str, datetime]:
    now = utcnow()
    expires_at = now + timedelta(days=settings.refresh_token_ttl_days)
    jti = str(uuid.uuid4())
    payload = {
        "sub": str(user_id),
        "type": "refresh",
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": jti,
    }
    token = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
    return token, jti, expires_at


class TokenError(Exception):
    pass


def decode_token(token: str, expected_type: str) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("token expired") from exc
    except jwt.PyJWTError as exc:
        raise TokenError("invalid token") from exc
    if payload.get("type") != expected_type:
        raise TokenError("wrong token type")
    return payload


def new_agent_credentials() -> tuple[str, str]:
    """Return (agent_secret, secret_hash). The plaintext is shown once at enrollment."""
    secret = secrets.token_urlsafe(32)
    return secret, hash_agent_secret(secret)


def hash_agent_secret(secret: str) -> str:
    """Cheap deterministic hash: agent secrets are 256-bit random, so SHA-256 suffices
    and keeps the long-poll hot path fast (no argon2 per heartbeat)."""
    digest = hashlib.sha256(secret.encode()).digest()
    return hmac.new(settings.secret_key.encode(), digest, hashlib.sha256).hexdigest()


def verify_agent_secret(secret: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_agent_secret(secret), expected_hash)
