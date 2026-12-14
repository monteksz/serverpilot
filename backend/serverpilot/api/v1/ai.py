"""AI provider management, diagnosis and chat.

The assistant never executes anything: proposals land in /management/jobs and wait
for a human decision.
"""

from __future__ import annotations

import uuid

from fastapi import Depends, APIRouter, HTTPException, Query, Request, status
from sqlalchemy import desc, select

from serverpilot.api.deps import CurrentUser, DbSession, require_permission
from serverpilot.core.crypto import secret_box
from serverpilot.models import User
from serverpilot.core.rbac import Permission
from serverpilot.core.security import utcnow
from serverpilot.models import AIConversation, AIDiagnosis, AIMessage, AIProvider, Server
from serverpilot.models.enums import ApprovalDecision
from serverpilot.schemas.ai import (
    ChatMessageIn,
    ChatMessageOut,
    ChatResponse,
    ConversationOut,
    DiagnosisOut,
    DiagnosisRequest,
    ProviderCreate,
    ProviderOut,
    ProviderUpdate,
)
from serverpilot.services import ai as ai_service
from serverpilot.services.audit import record_audit

router = APIRouter(prefix="/ai", tags=["ai"])


def provider_out(provider: AIProvider) -> ProviderOut:
    return ProviderOut(
        id=provider.id,
        name=provider.name,
        kind=provider.kind,
        base_url=provider.base_url,
        model=provider.model,
        has_api_key=bool(provider.api_key_encrypted),
        timeout_seconds=provider.timeout_seconds,
        max_retries=provider.max_retries,
        is_default=provider.is_default,
        enabled=provider.enabled,
        last_health_at=provider.last_health_at,
        last_health_ok=provider.last_health_ok,
        last_health_error=provider.last_health_error,
        total_requests=provider.total_requests,
        total_prompt_tokens=provider.total_prompt_tokens,
        total_completion_tokens=provider.total_completion_tokens,
    )


@router.get("/providers", response_model=list[ProviderOut])
async def list_providers(
    db: DbSession, _: User = Depends(require_permission(Permission.AI_USE))
) -> list[ProviderOut]:
    rows = (await db.execute(select(AIProvider).order_by(AIProvider.name))).scalars().all()
    return [provider_out(row) for row in rows]


@router.post("/providers", response_model=ProviderOut, status_code=status.HTTP_201_CREATED)
async def create_provider(
    payload: ProviderCreate,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.AI_CONFIGURE)),
) -> ProviderOut:
    existing = (
        await db.execute(select(AIProvider).where(AIProvider.name == payload.name))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=409, detail={"code": "duplicate_name", "message": "provider name already used"}
        )
    if payload.is_default:
        for row in (await db.execute(select(AIProvider))).scalars().all():
            row.is_default = False
    provider = AIProvider(
        name=payload.name,
        kind=payload.kind,
        base_url=payload.base_url,
        model=payload.model,
        api_key_encrypted=secret_box.encrypt(payload.api_key) if payload.api_key else None,
        timeout_seconds=payload.timeout_seconds,
        max_retries=payload.max_retries,
        is_default=payload.is_default,
        enabled=payload.enabled,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    db.add(provider)
    await db.flush()
    await record_audit(
        db,
        action="ai.provider.create",
        user=user,
        resource_type="ai_provider",
        resource_id=provider.id,
        detail={"name": provider.name, "kind": provider.kind.value, "model": provider.model},
        request=request,
    )
    await db.commit()
    return provider_out(provider)


@router.patch("/providers/{provider_id}", response_model=ProviderOut)
async def update_provider(
    provider_id: uuid.UUID,
    payload: ProviderUpdate,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.AI_CONFIGURE)),
) -> ProviderOut:
    provider = await db.get(AIProvider, provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "provider not found"})
    if payload.api_key is not None:
        provider.api_key_encrypted = secret_box.encrypt(payload.api_key) if payload.api_key else None
    for field in ("base_url", "model", "timeout_seconds", "max_retries", "enabled"):
        value = getattr(payload, field)
        if value is not None:
            setattr(provider, field, value)
    if payload.is_default:
        for row in (await db.execute(select(AIProvider))).scalars().all():
            row.is_default = row.id == provider.id
    await record_audit(
        db,
        action="ai.provider.update",
        user=user,
        resource_type="ai_provider",
        resource_id=provider.id,
        detail={"fields": sorted(payload.model_dump(exclude_none=True).keys())},
        request=request,
    )
    await db.commit()
    return provider_out(provider)


@router.delete("/providers/{provider_id}", status_code=204, response_model=None)
async def delete_provider(
    provider_id: uuid.UUID,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.AI_CONFIGURE)),
) -> None:
    provider = await db.get(AIProvider, provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "provider not found"})
    await record_audit(
        db,
        action="ai.provider.delete",
        user=user,
        resource_type="ai_provider",
        resource_id=provider.id,
        detail={"name": provider.name},
        request=request,
    )
    await db.delete(provider)
    await db.commit()
    return None


@router.post("/providers/{provider_id}/test", response_model=dict)
async def test_provider(
    provider_id: uuid.UUID,
    db: DbSession,
    _: User = Depends(require_permission(Permission.AI_CONFIGURE)),
) -> dict:
    provider = await db.get(AIProvider, provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "provider not found"})
    ok, message = await ai_service.health_check(db, provider)
    await db.commit()
    return {"ok": ok, "message": message, "provider": provider.name, "model": provider.model}


async def _resolve_provider(db, provider_id: uuid.UUID | None) -> AIProvider:
    provider = await db.get(AIProvider, provider_id) if provider_id else await ai_service.default_provider(db)
    if provider is None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "no_provider",
                "message": "no AI provider is configured; add one in Settings → AI providers",
            },
        )
    if not provider.enabled:
        raise HTTPException(
            status_code=409, detail={"code": "provider_disabled", "message": "provider is disabled"}
        )
    return provider


@router.post("/chat", response_model=ChatResponse)
async def chat(
    payload: ChatMessageIn,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.AI_USE)),
) -> ChatResponse:
    provider = await _resolve_provider(db, payload.provider_id)
    server: Server | None = None
    if payload.server_id is not None:
        server = await db.get(Server, payload.server_id)
        if server is None:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "server not found"})
    conversation: AIConversation | None = None
    history: list[AIMessage] = []
    if payload.conversation_id is not None:
        conversation = await db.get(AIConversation, payload.conversation_id)
        if conversation is None or conversation.user_id != user.id:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "conversation not found"}
            )
        history = (
            await db.execute(
                select(AIMessage)
                .where(AIMessage.conversation_id == conversation.id)
                .order_by(AIMessage.created_at.asc())
            )
        ).scalars().all()
    if conversation is None:
        conversation = AIConversation(
            user_id=user.id,
            server_id=payload.server_id,
            title=payload.message[:80],
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        db.add(conversation)
        await db.flush()
    try:
        message = await ai_service.chat(
            db,
            conversation=conversation,
            provider=provider,
            user_message=payload.message,
            server=server,
            history_messages=history,
        )
    except ai_service.AIError as exc:
        await db.commit()
        raise HTTPException(
            status_code=502,
            detail={"code": "ai_provider_error", "message": str(exc)[:500]},
        ) from exc
    await record_audit(
        db,
        action="ai.chat",
        user=user,
        resource_type="ai_conversation",
        resource_id=conversation.id,
        detail={"provider": provider.name, "server_id": str(payload.server_id) if payload.server_id else None},
        request=request,
    )
    conversation.updated_at = utcnow()
    await db.commit()
    return ChatResponse(
        conversation_id=conversation.id,
        message=ChatMessageOut.model_validate(message),
        provider=provider.name,
        server_id=payload.server_id,
    )


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(
    db: DbSession,
    user: User = Depends(require_permission(Permission.AI_USE)),
    limit: int = Query(default=30, ge=1, le=100),
) -> list[ConversationOut]:
    rows = (
        await db.execute(
            select(AIConversation)
            .where(AIConversation.user_id == user.id)
            .order_by(desc(AIConversation.updated_at))
            .limit(limit)
        )
    ).scalars().all()
    return [ConversationOut.model_validate(row) for row in rows]


@router.get("/conversations/{conversation_id}", response_model=dict)
async def get_conversation(
    conversation_id: uuid.UUID,
    db: DbSession,
    user: User = Depends(require_permission(Permission.AI_USE)),
) -> dict:
    conversation = await db.get(AIConversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(
            status_code=404, detail={"code": "not_found", "message": "conversation not found"}
        )
    messages = (
        await db.execute(
            select(AIMessage)
            .where(AIMessage.conversation_id == conversation.id)
            .order_by(AIMessage.created_at.asc())
        )
    ).scalars().all()
    return {
        "conversation": ConversationOut.model_validate(conversation).model_dump(mode="json"),
        "messages": [ChatMessageOut.model_validate(m).model_dump(mode="json") for m in messages],
    }


@router.post("/diagnosis", response_model=DiagnosisOut)
async def run_diagnosis(
    payload: DiagnosisRequest,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.AI_USE)),
) -> DiagnosisOut:
    server = await db.get(Server, payload.server_id)
    if server is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "server not found"})
    provider = await _resolve_provider(db, payload.provider_id)
    try:
        diagnosis = await ai_service.diagnose(db, server=server, provider=provider, user_id=user.id)
    except ai_service.AIError as exc:
        raise HTTPException(
            status_code=502,
            detail={"code": "ai_provider_error", "message": str(exc)[:500]},
        ) from exc
    await record_audit(
        db,
        action="ai.diagnosis",
        user=user,
        resource_type="server",
        resource_id=server.id,
        detail={"provider": provider.name, "diagnosis_id": str(diagnosis.id)},
        request=request,
    )
    await db.commit()
    return DiagnosisOut.model_validate(diagnosis)


@router.get("/diagnoses", response_model=list[DiagnosisOut])
async def list_diagnoses(
    db: DbSession,
    server_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_permission(Permission.AI_USE)),
) -> list[DiagnosisOut]:
    stmt = select(AIDiagnosis)
    if server_id:
        stmt = stmt.where(AIDiagnosis.server_id == server_id)
    rows = (
        await db.execute(stmt.order_by(desc(AIDiagnosis.created_at)).limit(limit))
    ).scalars().all()
    return [DiagnosisOut.model_validate(row) for row in rows]


@router.post("/diagnoses/{diagnosis_id}/propose", response_model=dict)
async def propose_action(
    diagnosis_id: uuid.UUID,
    db: DbSession,
    request: Request,
    recommendation_index: int = Query(default=0, ge=0, le=20),
    user: User = Depends(require_permission(Permission.AI_USE)),
) -> dict:
    """Turn an AI recommendation into a management job. It still needs human approval."""
    diagnosis = await db.get(AIDiagnosis, diagnosis_id)
    if diagnosis is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "diagnosis not found"})
    recommendations = diagnosis.recommendations or []
    if recommendation_index >= len(recommendations):
        raise HTTPException(
            status_code=404, detail={"code": "not_found", "message": "recommendation index out of range"}
        )
    recommendation = recommendations[recommendation_index]
    operation = recommendation.get("proposed_operation")
    params = recommendation.get("proposed_params") or {}
    if not operation:
        raise HTTPException(
            status_code=422,
            detail={"code": "no_operation", "message": "this recommendation proposes no operation"},
        )
    server = await db.get(Server, diagnosis.server_id)
    if server is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "server not found"})
    from serverpilot.services import execution as execution_service

    try:
        job = await execution_service.create_job(
            db,
            server=server,
            operation=operation,
            params=params,
            user=user,
            ai_initiated=True,
        )
    except execution_service.DuplicateJob as dup:
        return {"job_id": str(dup.job.id), "status": dup.job.status.value, "duplicate": True}
    except Exception as exc:
        raise HTTPException(
            status_code=422, detail={"code": "invalid_proposal", "message": str(exc)}
        ) from exc
    await record_audit(
        db,
        action="ai.proposal.create",
        user=user,
        resource_type="execution_job",
        resource_id=job.id,
        detail={"operation": operation, "params": params, "diagnosis_id": str(diagnosis.id)},
        request=request,
    )
    await db.commit()
    return {
        "job_id": str(job.id),
        "status": job.status.value,
        "requires_approval": True,
        "note": "AI proposals always require human approval before execution",
    }
