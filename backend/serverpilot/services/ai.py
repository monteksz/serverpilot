"""AI infrastructure assistant: provider adapters, evidence gathering, diagnosis.

Safety rules baked in here:
* the AI only ever receives aggregated monitoring facts (never credentials, never
  SSH keys, never arbitrary shell access);
* every answer is stored with the evidence it was given, so claims can be checked;
* the AI cannot execute anything - it can only propose operations, which then enter
  the same approval pipeline as a human request.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from serverpilot.core.config import settings
from serverpilot.core.crypto import secret_box
from serverpilot.core.security import utcnow
from serverpilot.models import (
    AIConversation,
    AIDiagnosis,
    AIMessage,
    AIProvider,
    DockerContainer,
    ProcessSnapshot,
    Server,
    ServerMetrics,
    ServiceSnapshot,
)
from serverpilot.models.enums import AIProviderKind, MessageRole
from serverpilot.operations import CATALOG
from serverpilot.services.metrics import history, latest_metrics

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are ServerPilot's infrastructure assistant.
You analyse Linux server telemetry supplied by the platform. Rules:
1. Only use the facts in the provided context. If something is missing, say so.
2. Separate FACTS (measured), HYPOTHESES (possible explanations) and RECOMMENDATIONS.
3. Every recommendation must cite the measurement that justifies it.
4. You cannot execute commands. If a management action would help, propose it and state
   that a human must approve it.
5. Be concise and concrete. No filler.
"""

DIAGNOSIS_INSTRUCTIONS = """Return a single JSON object with this exact shape and nothing else:
{
  "summary": "2-4 sentence plain-language diagnosis",
  "findings": [{"title": "...", "severity": "info|warning|critical", "evidence": "metric + value", "detail": "..."}],
  "recommendations": [{"title": "...", "rationale": "...", "evidence": "...", "proposed_operation": "restart_service|start_container|null", "proposed_params": {"name": "..."}}]
}
Only propose an operation from this allow-list: {operations}. Otherwise use null.
"""


class AIError(Exception):
    pass


@dataclass
class ChatResult:
    content: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: int | None = None
    usage_estimated: bool = False


@dataclass
class ServerContext:
    server: dict[str, Any]
    latest: dict[str, Any] | None
    window: dict[str, Any]
    processes: list[dict[str, Any]] = field(default_factory=list)
    inactive_services: list[dict[str, Any]] = field(default_factory=list)
    containers: list[dict[str, Any]] = field(default_factory=list)

    def as_payload(self) -> dict[str, Any]:
        return {
            "server": self.server,
            "latest_sample": self.latest,
            "last_24h": self.window,
            "top_processes": self.processes,
            "inactive_services": self.inactive_services,
            "containers": self.containers,
        }


def _api_key(provider: AIProvider) -> str | None:
    if not provider.api_key_encrypted:
        return None
    try:
        return secret_box.decrypt(provider.api_key_encrypted)
    except Exception:
        return None


def endpoint_for(provider: AIProvider) -> str:
    base = provider.base_url.rstrip("/")
    if provider.kind is AIProviderKind.OLLAMA:
        return f"{base}/api/chat"
    return f"{base}/chat/completions"


async def call_provider(
    provider: AIProvider,
    messages: list[dict[str, str]],
    *,
    timeout: int | None = None,
    json_mode: bool = False,
) -> ChatResult:
    timeout_s = timeout or provider.timeout_seconds or settings.ai_default_timeout_seconds
    url = endpoint_for(provider)
    headers = {"Content-Type": "application/json"}
    api_key = _api_key(provider)
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if provider.kind is AIProviderKind.OLLAMA:
        payload: dict[str, Any] = {
            "model": provider.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0.2},
        }
        if json_mode:
            payload["format"] = "json"
    else:
        payload = {
            "model": provider.model,
            "messages": messages,
            "temperature": 0.2,
            "stream": False,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
    started = time.perf_counter()
    last_error: str | None = None
    for attempt in range(max(provider.max_retries, 0) + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                response = await client.post(url, json=payload, headers=headers)
            if response.status_code >= 400:
                body = response.text[:300]
                raise AIError(f"provider returned HTTP {response.status_code}: {body}")
            data = response.json()
            latency = int((time.perf_counter() - started) * 1000)
            if provider.kind is AIProviderKind.OLLAMA:
                content = (data.get("message") or {}).get("content") or ""
                prompt_tokens = data.get("prompt_eval_count")
                completion_tokens = data.get("eval_count")
            else:
                choices = data.get("choices") or []
                content = choices[0]["message"]["content"] if choices else ""
                usage = data.get("usage") or {}
                prompt_tokens = usage.get("prompt_tokens")
                completion_tokens = usage.get("completion_tokens")
            if not content:
                raise AIError("provider returned an empty response")
            return ChatResult(
                content=content,
                model=provider.model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_ms=latency,
            )
        except (httpx.HTTPError, AIError, KeyError, ValueError) as exc:
            last_error = str(exc)
            logger.warning("AI provider %s attempt %s failed: %s", provider.name, attempt, exc)
            if attempt >= max(provider.max_retries, 0):
                break
            await asyncio.sleep(0)
    raise AIError(last_error or "provider call failed")


async def health_check(db: AsyncSession, provider: AIProvider) -> tuple[bool, str]:
    try:
        result = await call_provider(
            provider,
            [{"role": "user", "content": "Reply with the single word: ok"}],
            timeout=min(provider.timeout_seconds or 30, 30),
        )
        ok, message = True, f"model responded: {result.content.strip()[:60]}"
    except AIError as exc:
        ok, message = False, str(exc)[:300]
    provider.last_health_at = utcnow()
    provider.last_health_ok = ok
    provider.last_health_error = None if ok else message
    await db.flush()
    return ok, message


async def record_usage(db: AsyncSession, provider: AIProvider, result: ChatResult) -> None:
    provider.total_requests = (provider.total_requests or 0) + 1
    provider.total_prompt_tokens = (provider.total_prompt_tokens or 0) + (result.prompt_tokens or 0)
    provider.total_completion_tokens = (provider.total_completion_tokens or 0) + (
        result.completion_tokens or 0
    )
    await db.flush()


async def gather_context(db: AsyncSession, server: Server) -> ServerContext:
    latest = await latest_metrics(db, server.id)
    now = utcnow()
    _, summary = await history(
        db,
        server_id=server.id,
        start=now - timedelta(hours=24),
        end=now,
        interval="5m",
        limit=288,
    )
    processes = (
        await db.execute(
            select(ProcessSnapshot)
            .where(ProcessSnapshot.server_id == server.id)
            .order_by(desc(ProcessSnapshot.ts), desc(ProcessSnapshot.cpu_percent))
            .limit(60)
        )
    ).scalars().all()
    seen_names: set[str] = set()
    top_processes: list[dict[str, Any]] = []
    for proc in processes:
        if proc.name in seen_names:
            continue
        seen_names.add(proc.name)
        top_processes.append(
            {
                "pid": proc.pid,
                "name": proc.name,
                "cpu_percent": proc.cpu_percent,
                "memory_percent": proc.memory_percent,
                "status": proc.status,
            }
        )
        if len(top_processes) >= 10:
            break
    services = (
        await db.execute(
            select(ServiceSnapshot)
            .where(ServiceSnapshot.server_id == server.id)
            .order_by(desc(ServiceSnapshot.ts))
            .limit(400)
        )
    ).scalars().all()
    inactive: list[dict[str, Any]] = []
    seen_services: set[str] = set()
    for svc in services:
        if svc.name in seen_services:
            continue
        seen_services.add(svc.name)
        if svc.load_state == "loaded" and not svc.is_active:
            inactive.append(
                {
                    "name": svc.name,
                    "active_state": svc.active_state,
                    "sub_state": svc.sub_state,
                }
            )
    containers = (
        await db.execute(
            select(DockerContainer).where(DockerContainer.server_id == server.id).limit(50)
        )
    ).scalars().all()
    return ServerContext(
        server={
            "name": server.name,
            "hostname": server.hostname,
            "status": server.status.value,
            "os": server.os_name,
            "kernel": server.kernel_version,
            "architecture": server.architecture,
            "tags": server.tags,
            "group": server.group_name,
        },
        latest=(
            {
                "ts": latest.ts.isoformat(),
                "cpu_percent": latest.cpu_percent,
                "cpu_count": latest.cpu_count,
                "load1": latest.load1,
                "load5": latest.load5,
                "load15": latest.load15,
                "memory_total": latest.memory_total,
                "memory_used": latest.memory_used,
                "memory_percent": latest.memory_percent,
                "swap_percent": latest.swap_percent,
                "disk_percent": latest.disk_percent,
                "filesystems": (latest.filesystems or [])[:6],
                "net_rx_rate": latest.net_rx_rate,
                "net_tx_rate": latest.net_tx_rate,
                "uptime_seconds": latest.uptime_seconds,
            }
            if latest
            else None
        ),
        window=summary,
        processes=top_processes,
        inactive_services=inactive[:10],
        containers=[
            {
                "name": c.name,
                "image": c.image,
                "state": c.state,
                "status": c.status_text,
                "restart_count": c.restart_count,
            }
            for c in containers[:15]
        ],
    )


def _extract_json(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n", "", text)
        text = re.sub(r"\n```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                return None
    return None


async def diagnose(
    db: AsyncSession,
    *,
    server: Server,
    provider: AIProvider,
    user_id: uuid.UUID | None,
) -> AIDiagnosis:
    context = await gather_context(db, server)
    operation_names = ", ".join(sorted(CATALOG))
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                "Diagnose this server using only these monitoring facts.\n\n"
                + json.dumps(context.as_payload(), default=str)
                + "\n\n"
                + DIAGNOSIS_INSTRUCTIONS.replace("{operations}", operation_names)
            ),
        },
    ]
    result = await call_provider(provider, messages, json_mode=True)
    await record_usage(db, provider, result)
    parsed = _extract_json(result.content)
    if parsed is None:
        summary = result.content.strip()[:4000]
        findings: list[dict[str, Any]] = []
        recommendations: list[dict[str, Any]] = []
    else:
        summary = str(parsed.get("summary") or "")[:4000]
        findings = [f for f in parsed.get("findings", []) if isinstance(f, dict)][:20]
        recommendations = [
            r
            for r in parsed.get("recommendations", [])
            if isinstance(r, dict) and (r.get("proposed_operation") in (None, "", *CATALOG))
        ][:10]
    diagnosis = AIDiagnosis(
        server_id=server.id,
        provider_id=provider.id,
        requested_by=user_id,
        scope="server",
        summary=summary or "No summary produced.",
        findings=findings,
        recommendations=recommendations,
        evidence=context.as_payload(),
        model=provider.model,
        latency_ms=result.latency_ms,
        created_at=utcnow(),
    )
    db.add(diagnosis)
    await db.flush()
    return diagnosis


async def chat(
    db: AsyncSession,
    *,
    conversation: AIConversation,
    provider: AIProvider,
    user_message: str,
    server: Server | None,
    history_messages: list[AIMessage] | None = None,
) -> AIMessage:
    context_payload: dict[str, Any] | None = None
    if server is not None:
        context = await gather_context(db, server)
        context_payload = context.as_payload()
    messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    if context_payload is not None:
        messages.append(
            {
                "role": "system",
                "content": "Current monitoring facts (JSON):\n"
                + json.dumps(context_payload, default=str),
            }
        )
    for previous in (history_messages or [])[-12:]:
        messages.append({"role": previous.role.value, "content": previous.content})
    messages.append({"role": "user", "content": user_message})

    user_row = AIMessage(
        conversation_id=conversation.id,
        role=MessageRole.USER,
        content=user_message,
        provider_id=provider.id,
        model=provider.model,
        created_at=utcnow(),
    )
    db.add(user_row)
    await db.flush()

    try:
        result = await call_provider(provider, messages)
    except AIError as exc:
        failure = AIMessage(
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT,
            content="",
            provider_id=provider.id,
            model=provider.model,
            error=str(exc)[:1000],
            created_at=utcnow(),
        )
        db.add(failure)
        await db.flush()
        raise
    await record_usage(db, provider, result)
    assistant_row = AIMessage(
        conversation_id=conversation.id,
        role=MessageRole.ASSISTANT,
        content=result.content,
        provider_id=provider.id,
        model=result.model,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        latency_ms=result.latency_ms,
        created_at=utcnow(),
    )
    db.add(assistant_row)
    await db.flush()
    return assistant_row


async def default_provider(db: AsyncSession) -> AIProvider | None:
    provider = (
        await db.execute(
            select(AIProvider).where(AIProvider.is_default.is_(True), AIProvider.enabled.is_(True))
        )
    ).scalar_one_or_none()
    if provider is not None:
        return provider
    return (
        await db.execute(select(AIProvider).where(AIProvider.enabled.is_(True)).limit(1))
    ).scalar_one_or_none()
