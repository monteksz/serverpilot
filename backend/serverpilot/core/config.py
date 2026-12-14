"""Application configuration, loaded from environment / .env only."""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any, Literal

from pydantic import Field, ValidationError, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# The development default. It is intentionally obvious so it can never be mistaken
# for a real secret, and it is rejected outright in production.
DEV_SECRET_KEY = "dev-only-insecure-secret-key-change-me-32b"

# Substrings that mark a value as a placeholder rather than a generated secret.
# Compared case-insensitively against the value; the value itself is never logged.
PLACEHOLDER_SECRET_MARKERS = (
    "change-me",
    "changeme",
    "change_me",
    "dev-only",
    "insecure",
    "placeholder",
    "example",
    "your-secret",
    "your_secret",
    "secret-key-here",
    "supersecret",
    "password",
    "todo",
    "xxxx",
)

MIN_SECRET_LENGTH = 32
MIN_SECRET_DISTINCT_CHARS = 12


def validate_production_secret(secret: str) -> str:
    """Validate a JWT signing key for production use.

    Raises ValueError with a message that never contains the supplied value, so an
    operator can paste the error into an issue without leaking the secret.
    """
    if len(secret) < MIN_SECRET_LENGTH:
        raise ValueError(
            f"SERVERPILOT_SECRET_KEY is too short for production: {len(secret)} characters, "
            f"at least {MIN_SECRET_LENGTH} are required. Generate one with: "
            'python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    lowered = secret.lower()
    if secret == DEV_SECRET_KEY or any(marker in lowered for marker in PLACEHOLDER_SECRET_MARKERS):
        raise ValueError(
            "SERVERPILOT_SECRET_KEY is still a default or placeholder value, which is refused in "
            "production. Generate a random one with: "
            'python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    if len(set(secret)) < MIN_SECRET_DISTINCT_CHARS:
        raise ValueError(
            "SERVERPILOT_SECRET_KEY is too repetitive (fewer than "
            f"{MIN_SECRET_DISTINCT_CHARS} distinct characters) to be treated as a strong secret. "
            "Generate a random one instead of reusing characters."
        )
    return secret


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="SERVERPILOT_",
        extra="ignore",
        # pydantic-settings would otherwise JSON-decode every list-typed field straight
        # from the environment and abort startup before any validator runs. We decode
        # ourselves in the validators so the documented comma-separated form works.
        enable_decoding=False,
    )

    # --- app ---
    app_name: str = "ServerPilot"
    environment: Literal["development", "test", "production"] = "development"
    debug: bool = False
    api_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # --- database ---
    database_url: str = "postgresql+asyncpg://serverpilot:serverpilot@localhost:5432/serverpilot"
    db_echo: bool = False
    db_pool_size: int = 10
    db_max_overflow: int = 5

    # --- redis / celery ---
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"
    scheduler_enabled: bool = True
    # False: dispatch management jobs in-process (single-container default).
    # True: publish them to Celery; a broker failure falls back to in-process dispatch
    # and is recorded on the job instead of failing the request.
    celery_dispatch_enabled: bool = False

    # --- security ---
    # 32-byte urlsafe base64 string. MUST be provided in production.
    secret_key: str = "dev-only-insecure-secret-key-change-me-32b"
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 30
    refresh_token_ttl_days: int = 14
    # Fernet key (urlsafe base64, 32 bytes) used to encrypt credentials at rest.
    encryption_key: str | None = None
    allow_registration: bool = True
    # Role for accounts created through /auth/register after the first one. Read-only by
    # default: an open registration endpoint must not hand out the ability to add servers
    # or trigger management jobs. An administrator promotes people explicitly.
    default_registration_role: Literal["viewer", "operator"] = "viewer"
    rate_limit_per_minute: int = 120

    # --- agent / transport ---
    agent_offline_after_seconds: int = 90
    agent_task_lease_seconds: int = 120
    agent_long_poll_seconds: int = 20
    default_operation_timeout_seconds: int = 60

    # --- ssh ---
    ssh_connect_timeout: int = 10
    ssh_max_concurrent_sessions: int = 5
    ssh_strict_host_key: bool = True

    # --- metrics retention ---
    metrics_retention_days: int = 30
    metrics_raw_retention_hours: int = 48
    process_snapshot_retention_hours: int = 24

    # --- alerts ---
    alert_default_cooldown_seconds: int = 900
    offline_check_interval_seconds: int = 30

    # --- ai ---
    # Optional: serve the dashboard through the API origin (single-port deployments).
    dashboard_proxy_url: str | None = None
    # Directory holding the agent bundle(s) served at /downloads/<file>.
    downloads_dir: str = "downloads"

    ai_default_timeout_seconds: int = 60
    ai_max_context_points: int = 120

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: Any) -> Any:
        """Accept the documented comma-separated form as well as a JSON list.

        `.env` files and docker-compose defaults naturally carry
        `http://localhost:3000,https://pilot.example.com`; pydantic-settings would try to
        JSON-decode that string and abort startup, so both spellings are supported.
        """
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return []
            if text.startswith("["):
                try:
                    decoded = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        "SERVERPILOT_CORS_ORIGINS looks like a JSON list but is not valid JSON; "
                        "use a comma-separated list of origins instead"
                    ) from exc
                if not isinstance(decoded, list):
                    raise ValueError("SERVERPILOT_CORS_ORIGINS must be a list of origins")
                return decoded
            return [part.strip() for part in text.split(",") if part.strip()]
        return value

    @field_validator("secret_key")
    @classmethod
    def _secret_not_placeholder_in_production(cls, v: str, info: ValidationInfo) -> str:
        secret = (v or "").strip()
        if not secret:
            raise ValueError(
                "SERVERPILOT_SECRET_KEY must not be empty. Set it in the environment or .env file."
            )
        environment = (info.data or {}).get("environment", "development")
        if environment == "production":
            return validate_production_secret(secret)
        # Development and tests stay frictionless: any non-empty value is accepted,
        # but we record that the shipped default is in use (value never logged).
        if secret == DEV_SECRET_KEY:
            logger.debug("SERVERPILOT_SECRET_KEY is the development default (allowed outside production)")
        return secret

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


def ensure_runtime_secrets(cfg: Settings) -> None:
    """Fail fast at startup when production secrets are missing or unsafe.

    Called from the application lifespan so a misconfigured deployment cannot start
    and serve traffic with a guessable signing key. Never logs the secret value.
    """
    if cfg.is_production:
        # Raises ValidationError/ValueError on an unsafe value; Settings already
        # validated it, this is the belt-and-braces check at process start.
        validate_production_secret(cfg.secret_key)
        if not cfg.encryption_key:
            raise RuntimeError(
                "SERVERPILOT_ENCRYPTION_KEY is required in production: SSH keys, bot tokens and "
                "AI keys are encrypted with it."
            )
        logger.info(
            "production secrets validated (secret_key %d chars, encryption key present)",
            len(cfg.secret_key),
        )
    elif cfg.secret_key == DEV_SECRET_KEY:
        logger.warning(
            "using the development SECRET_KEY; set SERVERPILOT_SECRET_KEY before exposing this "
            "instance to anyone"
        )


class ConfigurationError(RuntimeError):
    """Raised when the configuration is unusable.

    The message is built only from pydantic's `msg` fields, never from the offending
    input, because a ValidationError repr includes `input_value=...` and would leak the
    SECRET_KEY into startup logs.
    """


def _sanitize_validation_error(exc: ValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors():
        location = ".".join(str(piece) for piece in error.get("loc", ())) or "settings"
        parts.append(f"{location}: {error.get('msg')}")
    return "; ".join(parts)


@lru_cache
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        # `from None` drops the chained traceback, which would otherwise carry the
        # original error text (including the rejected value) into the logs.
        raise ConfigurationError(
            "invalid ServerPilot configuration: " + _sanitize_validation_error(exc)
        ) from None


settings = get_settings()
