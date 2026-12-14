from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import EmailStr, Field, field_validator

from serverpilot.models.enums import RoleEnum
from serverpilot.schemas.common import ORMModel


class RegisterRequest(ORMModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)
    timezone: str = Field(default="UTC", max_length=64)

    @field_validator("password")
    @classmethod
    def _strength(cls, v: str) -> str:
        classes = sum(
            [
                any(c.islower() for c in v),
                any(c.isupper() for c in v),
                any(c.isdigit() for c in v),
                any(not c.isalnum() for c in v),
            ]
        )
        if classes < 3:
            raise ValueError(
                "password must contain at least 3 of: lowercase, uppercase, digits, symbols"
            )
        return v


class LoginRequest(ORMModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(ORMModel):
    refresh_token: str


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str | None
    role: RoleEnum
    is_active: bool
    timezone: str
    created_at: datetime
    last_login_at: datetime | None = None
    permissions: list[str] = []


class UserUpdate(ORMModel):
    full_name: str | None = None
    timezone: str | None = None
    password: str | None = Field(default=None, min_length=10, max_length=128)
    role: RoleEnum | None = None
    is_active: bool | None = None


class TokenPair(ORMModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut
