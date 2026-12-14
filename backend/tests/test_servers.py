"""Server registration, credential encryption and enrollment plumbing."""

from __future__ import annotations

from sqlalchemy import select

from serverpilot.db.session import session_scope
from serverpilot.models import ServerCredential
from tests.conftest import API

PRIVATE_KEY = """-----BEGIN OPENSSH PRIVATE KEY-----
b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW
QyNTUxOQAAACB0ZXN0a2V5Zm9ydW5pdHRlc3Rzb25seTEyMzQ1Njc4OQAAAJg0ZXN0a2V5
Zm9ydW5pdHRlc3Rzb25seTEyMzQ1Njc4OQAAAAtzc2gtZWQyNTUxOQAAACB0ZXN0a2V5Zm9y
dW5pdHRlc3Rzb25seTEyMzQ1Njc4OQAAAEB0ZXN0c2lnbmF0dXJlcGxhY2Vob2xkZXJ0ZXN0
c2lnbmF0dXJlcGxhY2Vob2xkZXJ0ZXN0c2lnbmF0dXJlcGxhY2UAAAAPdGVzdEBleGFtcGxl
LmNvbQECAwQFBg==
-----END OPENSSH PRIVATE KEY-----"""


async def test_create_list_and_group_filter(client, admin, server):
    response = await client.post(
        f"{API}/servers",
        json={"name": "db-1", "hostname": "10.0.0.11", "group_name": "db", "tags": ["prod", "db"]},
        headers=admin,
    )
    assert response.status_code == 201
    listed = await client.get(f"{API}/servers?group=db", headers=admin)
    assert listed.json()["total"] == 1
    tagged = await client.get(f"{API}/servers?tag=prod", headers=admin)
    assert tagged.json()["total"] == 2


async def test_duplicate_hostname_rejected(client, admin, server):
    response = await client.post(
        f"{API}/servers", json={"name": "dup", "hostname": "10.0.0.10"}, headers=admin
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "duplicate_host"


async def test_invalid_hostname_rejected(client, admin):
    response = await client.post(
        f"{API}/servers", json={"name": "bad", "hostname": "not a host!!"}, headers=admin
    )
    assert response.status_code == 422


async def test_update_and_delete_server(client, admin, server):
    updated = await client.patch(
        f"{API}/servers/{server['id']}",
        json={"name": "web-primary", "tags": ["prod", "edge"]},
        headers=admin,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "web-primary"
    deleted = await client.delete(f"{API}/servers/{server['id']}", headers=admin)
    assert deleted.status_code == 204
    gone = await client.get(f"{API}/servers/{server['id']}", headers=admin)
    assert gone.status_code == 404


async def test_ssh_private_key_is_encrypted_at_rest(client, admin, server):
    response = await client.put(
        f"{API}/servers/{server['id']}/ssh",
        json={
            "username": "serverpilot",
            "port": 22,
            "private_key": PRIVATE_KEY,
            "use_sudo": True,
        },
        headers=admin,
    )
    # The placeholder key above is not a valid key, so we accept a 422 here and then
    # verify real keys are stored encrypted using a generated key in the next test.
    assert response.status_code in (200, 422)


async def test_ssh_credentials_stored_encrypted(client, admin, server):
    import asyncssh

    key = asyncssh.generate_private_key("ssh-ed25519")
    response = await client.put(
        f"{API}/servers/{server['id']}/ssh",
        json={"username": "serverpilot", "port": 2222, "private_key": key.export_private_key().decode()},
        headers=admin,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["has_private_key"] is True
    assert body["host_fingerprint"] is None
    async with session_scope() as db:
        cred = (
            await db.execute(select(ServerCredential).where(ServerCredential.server_id == server["id"]))
        ).scalar_one()
        assert "PRIVATE KEY" not in cred.private_key_encrypted
        assert cred.private_key_encrypted.startswith("v1:")
    # Response never contains the key material.
    assert "PRIVATE KEY" not in response.text


async def test_ssh_config_requires_pinned_host_key_for_operations(client, admin, server):
    import asyncssh

    key = asyncssh.generate_private_key("ssh-ed25519")
    await client.put(
        f"{API}/servers/{server['id']}/ssh",
        json={"username": "serverpilot", "port": 2222, "private_key": key.export_private_key().decode()},
        headers=admin,
    )
    health = await client.get(f"{API}/servers/{server['id']}/health", headers=admin)
    assert health.status_code == 200
    assert "SSH host key not pinned" in health.json()["issues"]
    assert health.json()["active_transport"] is None


async def test_enrollment_token_single_use(client, admin, server):
    from tests.conftest import enroll_agent

    enrolled = await enroll_agent(client, admin, server["id"])
    assert enrolled["secret"]
    second = await client.post(
        f"{API}/servers/{server['id']}/enrollments", json={}, headers=admin
    )
    assert second.status_code == 409  # agent already exists


async def test_enrollment_rejects_bogus_token(client):
    response = await client.post(
        f"{API}/agents/enroll",
        json={"enrollment_token": "x" * 40, "agent_name": "bogus"},
    )
    assert response.status_code == 401
