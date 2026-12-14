from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import Field

from serverpilot.models.enums import AIProviderKind, MessageRole
from serverpilot.schemas.common import ORMModel


class ProviderCreate(ORMModel):
    name: str = Field(min_length=1, max_length=64)
    kind: AIProviderKind
    base_url: str = Field(min_length=8, max_length=255)
    model: str = Field(min_length=1, max_length=128)
    api_key: str | None = Field(default=None, max_length=500)
    timeout_seconds: int = Field(default=60, ge=5, le=600)
    max_retries: int = Field(default=1, ge=0, le=5)
    is_default: bool = False
    enabled: bool = True


class ProviderUpdate(ORMModel):
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    timeout_seconds: int | None = Field(default=None, ge=5, le=600)
    max_retries: int | None = Field(default=None, ge=0, le=5)
    is_default: bool | None = None
    enabled: bool | None = None


class ProviderOut(ORMModel):
    id: uuid.UUID
    name: str
    kind: AIProviderKind
    base_url: str
    model: str
    has_api_key: bool
    timeout_seconds: int
    max_retries: int
    is_default: bool
    enabled: bool
    last_health_at: datetime | None
    last_health_ok: bool | None
    last_health_error: str | None
    total_requests: int
    total_prompt_tokens: int
    total_completion_tokens: int


class ChatMessageIn(ORMModel):
    conversation_id: uuid.UUID | None = None
    server_id: uuid.UUID | None = None
    provider_id: uuid.UUID | None = None
    message: str = Field(min_length=1, max_length=8000)


class ChatMessageOut(ORMModel):
    id: uuid.UUID
    role: MessageRole
    content: str
    model: str | None
    latency_ms: int | None
    prompt_tokens: int | None
    completion_tokens: int | None
    error: str | None
    created_at: datetime


class ChatResponse(ORMModel):
    conversation_id: uuid.UUID
    message: ChatMessageOut
    provider: str
    server_id: uuid.UUID | None


class DiagnosisRequest(ORMModel):
    server_id: uuid.UUID
    provider_id: uuid.UUID | None = None


class DiagnosisOut(ORMModel):
    id: uuid.UUID
    server_id: uuid.UUID
    provider_id: uuid.UUID | None
    summary: str
    findings: list[dict[str, Any]]
    recommendations: list[dict[str, Any]]
    evidence: dict[str, Any]
    model: str | None
    latency_ms: int | None
    created_at: datetime


class ConversationOut(ORMModel):
    id: uuid.UUID
    title: str
    server_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
