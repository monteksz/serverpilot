"""Registration, login, refresh, logout, self-service account management."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from serverpilot.api.deps import CurrentUser, DbSession
from serverpilot.core.config import settings
from serverpilot.core.rbac import permissions_for
from serverpilot.core.security import (
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    utcnow,
    verify_password,
)
from serverpilot.models import RefreshToken, User
from serverpilot.models.enums import RoleEnum
from serverpilot.schemas.auth import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserOut,
    UserUpdate,
)
from serverpilot.services.audit import record_audit
from serverpilot.services.registration import claim_registration_role

router = APIRouter(prefix="/auth", tags=["auth"])


def user_payload(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        timezone=user.timezone,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
        permissions=sorted(p.value for p in permissions_for(user.role.value)),
    )


async def _issue_tokens(db, user: User, request: Request | None) -> TokenPair:
    access = create_access_token(str(user.id), user.role.value)
    refresh, jti, expires_at = create_refresh_token(str(user.id))
    db.add(
        RefreshToken(
            user_id=user.id,
            jti=jti,
            expires_at=expires_at,
            created_at=utcnow(),
            user_agent=(request.headers.get("user-agent", "")[:255] if request else None),
            ip_address=(request.client.host if request and request.client else None),
        )
    )
    await db.commit()
    return TokenPair(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.access_token_ttl_minutes * 60,
        user=user_payload(user),
    )


@router.post("/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, db: DbSession, request: Request) -> TokenPair:
    if not settings.allow_registration:
        raise HTTPException(
            status_code=403,
            detail={"code": "registration_disabled", "message": "self-registration is disabled"},
        )
    existing = (
        await db.execute(select(User).where(func.lower(User.email) == payload.email.lower()))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "email_taken", "message": "an account with this email already exists"},
        )
    # The role decision is made under a database advisory lock and backed by a partial
    # unique index, so two concurrent registrations cannot both become administrator.
    registration = await claim_registration_role(db)
    user = User(
        email=payload.email.lower(),
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
        role=registration.role,
        is_bootstrap_admin=registration.is_bootstrap_admin,
        timezone=payload.timezone,
        is_active=True,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        # The only constraint a registration insert can hit here is the bootstrap-admin
        # partial unique index: another request claimed the administrator slot first.
        raise HTTPException(
            status_code=409,
            detail={
                "code": "registration_conflict",
                "message": "the first administrator was just claimed by another request; "
                "retry to register as an operator",
            },
        ) from exc
    await record_audit(
        db,
        action="auth.register",
        user=user,
        resource_type="user",
        resource_id=user.id,
        detail={
            "role": registration.role.value,
            "bootstrap_admin": registration.is_bootstrap_admin,
            "reason": registration.reason,
        },
        request=request,
    )
    return await _issue_tokens(db, user, request)


@router.post("/login", response_model=TokenPair)
async def login(payload: LoginRequest, db: DbSession, request: Request) -> TokenPair:
    user = (
        await db.execute(select(User).where(func.lower(User.email) == payload.email.lower()))
    ).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.hashed_password):
        # Same response for unknown user and wrong password.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_credentials", "message": "invalid email or password"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=403,
            detail={"code": "account_disabled", "message": "this account is disabled"},
        )
    user.last_login_at = utcnow()
    await record_audit(
        db, action="auth.login", user=user, resource_type="user", resource_id=user.id, request=request
    )
    return await _issue_tokens(db, user, request)


@router.post("/refresh", response_model=TokenPair)
async def refresh(payload: RefreshRequest, db: DbSession, request: Request) -> TokenPair:
    try:
        claims = decode_token(payload.refresh_token, "refresh")
    except TokenError as exc:
        raise HTTPException(
            status_code=401, detail={"code": "invalid_token", "message": str(exc)}
        ) from exc
    stored = (
        await db.execute(select(RefreshToken).where(RefreshToken.jti == claims["jti"]))
    ).scalar_one_or_none()
    if stored is None or stored.revoked_at is not None:
        raise HTTPException(
            status_code=401,
            detail={"code": "invalid_token", "message": "refresh token is revoked"},
        )
    if stored.expires_at.replace(tzinfo=None) < utcnow().replace(tzinfo=None):
        raise HTTPException(
            status_code=401, detail={"code": "invalid_token", "message": "refresh token expired"}
        )
    user = await db.get(User, stored.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=401, detail={"code": "invalid_token", "message": "user is not active"}
        )
    # Rotation: the presented refresh token is retired immediately.
    stored.revoked_at = utcnow()
    return await _issue_tokens(db, user, request)


@router.post("/logout", status_code=204, response_model=None)
async def logout(payload: RefreshRequest, db: DbSession, user: CurrentUser) -> None:
    try:
        claims = decode_token(payload.refresh_token, "refresh")
    except TokenError:
        return None
    stored = (
        await db.execute(select(RefreshToken).where(RefreshToken.jti == claims["jti"]))
    ).scalar_one_or_none()
    if stored is not None and stored.user_id == user.id:
        stored.revoked_at = utcnow()
    await db.commit()
    return None


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return user_payload(user)


@router.patch("/me", response_model=UserOut)
async def update_me(payload: UserUpdate, db: DbSession, user: CurrentUser, request: Request) -> UserOut:
    changed: dict[str, str] = {}
    if payload.full_name is not None:
        user.full_name = payload.full_name
        changed["full_name"] = "updated"
    if payload.timezone is not None:
        user.timezone = payload.timezone
        changed["timezone"] = payload.timezone
    if payload.password:
        user.hashed_password = hash_password(payload.password)
        changed["password"] = "rotated"
        # Password rotation invalidates every existing refresh token.
        rows = (
            await db.execute(
                select(RefreshToken).where(
                    RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
                )
            )
        ).scalars().all()
        for row in rows:
            row.revoked_at = utcnow()
    if payload.role is not None or payload.is_active is not None:
        raise HTTPException(
            status_code=403,
            detail={"code": "forbidden", "message": "role/active changes require /users endpoints"},
        )
    await record_audit(
        db,
        action="auth.update_profile",
        user=user,
        resource_type="user",
        resource_id=user.id,
        detail=changed,
        request=request,
    )
    await db.commit()
    return user_payload(user)
