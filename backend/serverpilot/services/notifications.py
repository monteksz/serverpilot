"""Notification channels. Telegram is the only channel shipped enabled by default.

Credentials live encrypted in app_settings and are never returned by the API; the
masked variant is what the browser sees.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from serverpilot.core.crypto import mask, secret_box
from serverpilot.core.security import utcnow
from serverpilot.models import AppSetting

logger = logging.getLogger(__name__)

TELEGRAM_KEY = "telegram"
TELEGRAM_API = "https://api.telegram.org"


async def get_setting(db: AsyncSession, key: str) -> AppSetting | None:
    return (
        await db.execute(select(AppSetting).where(AppSetting.key == key))
    ).scalar_one_or_none()


async def upsert_setting(
    db: AsyncSession, key: str, value: dict[str, Any], description: str | None = None
) -> AppSetting:
    row = await get_setting(db, key)
    if row is None:
        row = AppSetting(key=key, value=value, description=description)
        db.add(row)
    else:
        row.value = value
        if description:
            row.description = description
    await db.flush()
    return row


async def get_telegram_config(db: AsyncSession) -> dict[str, Any]:
    row = await get_setting(db, TELEGRAM_KEY)
    value = dict(row.value or {}) if row else {}
    return value


async def telegram_public_config(db: AsyncSession) -> dict[str, Any]:
    """Browser-safe view: token never leaves the server."""
    cfg = await get_telegram_config(db)
    token = None
    try:
        token = secret_box.decrypt(cfg.get("bot_token_encrypted"))
    except Exception:  # pragma: no cover - corrupted ciphertext
        token = None
    return {
        "enabled": bool(cfg.get("enabled")),
        "chat_id": cfg.get("chat_id"),
        "has_token": bool(token),
        "token_masked": mask(token, 4) if token else None,
        "notify_recovery": bool(cfg.get("notify_recovery", True)),
        "last_test_at": cfg.get("last_test_at"),
        "last_test_ok": cfg.get("last_test_ok"),
        "last_error": cfg.get("last_error"),
    }


async def save_telegram_config(
    db: AsyncSession,
    *,
    enabled: bool | None = None,
    chat_id: str | None = None,
    bot_token: str | None = None,
    notify_recovery: bool | None = None,
) -> None:
    cfg = await get_telegram_config(db)
    if enabled is not None:
        cfg["enabled"] = enabled
    if chat_id is not None:
        cfg["chat_id"] = chat_id
    if bot_token:  # empty string means "keep existing token"
        cfg["bot_token_encrypted"] = secret_box.encrypt(bot_token)
    if notify_recovery is not None:
        cfg["notify_recovery"] = notify_recovery
    await upsert_setting(db, TELEGRAM_KEY, cfg, "Telegram notification configuration")


async def send_telegram(db: AsyncSession, text: str) -> tuple[bool, str | None]:
    cfg = await get_telegram_config(db)
    if not cfg.get("enabled"):
        return False, "telegram notifications are disabled"
    chat_id = cfg.get("chat_id")
    token = None
    try:
        token = secret_box.decrypt(cfg.get("bot_token_encrypted"))
    except Exception:
        token = None
    if not token or not chat_id:
        return False, "telegram bot token or chat id is missing"
    url = f"{TELEGRAM_API}/bot{token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                url,
                json={"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                      "disable_web_page_preview": True},
            )
    except httpx.HTTPError as exc:
        error = f"telegram request failed: {exc.__class__.__name__}"
        cfg["last_error"] = error
        await upsert_setting(db, TELEGRAM_KEY, cfg)
        return False, error
    ok = response.status_code == 200 and response.json().get("ok", False)
    error = None
    if not ok:
        try:
            error = str(response.json().get("description"))[:300]
        except Exception:
            error = f"telegram returned HTTP {response.status_code}"
    cfg["last_test_at"] = utcnow().isoformat()
    cfg["last_test_ok"] = ok
    cfg["last_error"] = error
    await upsert_setting(db, TELEGRAM_KEY, cfg)
    return ok, error


async def test_telegram(db: AsyncSession, *, override_token: str | None = None,
                        override_chat_id: str | None = None) -> tuple[bool, str]:
    if override_token or override_chat_id:
        cfg = await get_telegram_config(db)
        if override_token:
            cfg["bot_token_encrypted"] = secret_box.encrypt(override_token)
        if override_chat_id:
            cfg["chat_id"] = override_chat_id
        cfg["enabled"] = True
        await upsert_setting(db, TELEGRAM_KEY, cfg)
    ok, error = await send_telegram(
        db, "<b>ServerPilot</b>\nTelegram notifications are correctly configured."
    )
    return ok, ("test message delivered" if ok else (error or "delivery failed"))
