"""Role based access control."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


class Permission(StrEnum):
    SERVER_READ = "server:read"
    SERVER_WRITE = "server:write"
    SERVER_DELETE = "server:delete"
    METRICS_READ = "metrics:read"
    MANAGEMENT_READ = "management:read"
    MANAGEMENT_EXECUTE = "management:execute"
    MANAGEMENT_APPROVE = "management:approve"
    ALERT_READ = "alert:read"
    ALERT_WRITE = "alert:write"
    AI_USE = "ai:use"
    AI_CONFIGURE = "ai:configure"
    SETTINGS_WRITE = "settings:write"
    AUDIT_READ = "audit:read"
    USER_MANAGE = "user:manage"


ROLE_PERMISSIONS: dict[Role, set[Permission]] = {
    Role.ADMIN: set(Permission),
    Role.OPERATOR: {
        Permission.SERVER_READ,
        Permission.SERVER_WRITE,
        Permission.METRICS_READ,
        Permission.MANAGEMENT_READ,
        Permission.MANAGEMENT_EXECUTE,
        Permission.ALERT_READ,
        Permission.ALERT_WRITE,
        Permission.AI_USE,
        Permission.AUDIT_READ,
    },
    Role.VIEWER: {
        Permission.SERVER_READ,
        Permission.METRICS_READ,
        Permission.MANAGEMENT_READ,
        Permission.ALERT_READ,
        Permission.AI_USE,
    },
}


def permissions_for(role: str) -> set[Permission]:
    try:
        return ROLE_PERMISSIONS[Role(role)]
    except ValueError:
        return set()


def has_permission(role: str, permission: Permission) -> bool:
    return permission in permissions_for(role)


class PermissionDenied(Exception):
    pass
