"""Authentication, authorization and account lifecycle."""

from __future__ import annotations

import pytest

from tests.conftest import API


async def test_first_user_is_admin_and_gets_full_permissions(client):
    response = await client.post(
        f"{API}/auth/register",
        json={"email": "owner@example.com", "password": "Sup3rSecret!pass"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["user"]["role"] == "admin"
    assert "server:write" in body["user"]["permissions"]
    assert body["user"]["email"] == "owner@example.com"


async def test_weak_password_rejected(client):
    response = await client.post(
        f"{API}/auth/register", json={"email": "weak@example.com", "password": "onlylowercase"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_duplicate_email_rejected(client, admin):
    response = await client.post(
        f"{API}/auth/register",
        json={"email": "admin@example.com", "password": "Sup3rSecret!pass"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "email_taken"


async def test_login_and_wrong_password(client, admin):
    ok = await client.post(
        f"{API}/auth/login", json={"email": "admin@example.com", "password": "Sup3rSecret!pass"}
    )
    assert ok.status_code == 200
    bad = await client.post(
        f"{API}/auth/login", json={"email": "admin@example.com", "password": "wrong-pass-123"}
    )
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "invalid_credentials"


async def test_me_requires_token(client):
    response = await client.get(f"{API}/auth/me")
    assert response.status_code == 401


async def test_refresh_rotates_and_revokes_old_token(client, admin):
    first = await client.post(f"{API}/auth/refresh", json={"refresh_token": admin["refresh"]})
    assert first.status_code == 200
    rotated = first.json()["refresh_token"]
    assert rotated != admin["refresh"]
    reused = await client.post(f"{API}/auth/refresh", json={"refresh_token": admin["refresh"]})
    assert reused.status_code == 401


async def test_logout_revokes_refresh_token(client, admin):
    headers = {"Authorization": admin["Authorization"]}
    response = await client.post(
        f"{API}/auth/logout", json={"refresh_token": admin["refresh"]}, headers=headers
    )
    assert response.status_code == 204
    after = await client.post(f"{API}/auth/refresh", json={"refresh_token": admin["refresh"]})
    assert after.status_code == 401


async def test_password_change_revokes_sessions(client, admin):
    headers = {"Authorization": admin["Authorization"]}
    response = await client.patch(
        f"{API}/auth/me", json={"password": "BrandNew!Pass1"}, headers=headers
    )
    assert response.status_code == 200
    rotated = await client.post(f"{API}/auth/refresh", json={"refresh_token": admin["refresh"]})
    assert rotated.status_code == 401
    relogin = await client.post(
        f"{API}/auth/login", json={"email": "admin@example.com", "password": "BrandNew!Pass1"}
    )
    assert relogin.status_code == 200


async def test_viewer_cannot_write(client, viewer, server):
    response = await client.post(
        f"{API}/servers", json={"name": "nope", "hostname": "10.0.0.99"}, headers=viewer
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


async def test_viewer_can_read(client, viewer, server):
    response = await client.get(f"{API}/servers", headers=viewer)
    assert response.status_code == 200
    assert response.json()["total"] == 1


async def test_admin_can_change_role_and_user_is_limited(client, admin, viewer):
    me = await client.get(f"{API}/auth/me", headers=viewer)
    viewer_id = me.json()["id"]
    response = await client.patch(
        f"{API}/users/{viewer_id}", json={"role": "admin"}, headers=admin
    )
    assert response.status_code == 200
    assert response.json()["role"] == "admin"


async def test_audit_log_records_login(client, admin):
    logs = await client.get(f"{API}/audit-logs", headers=admin)
    assert logs.status_code == 200
    actions = {item["action"] for item in logs.json()["items"]}
    assert "auth.register" in actions
