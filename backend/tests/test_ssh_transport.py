"""SSH fallback transport against a real in-process asyncssh server.

The server executes the probe scripts for real (same interpreter, so psutil is
available) while systemd/docker commands are answered from a small fake state map.
That gives genuine end-to-end coverage of the transport without needing a VPS.
"""

from __future__ import annotations

import asyncio
import json
import shlex
import subprocess
import sys

import asyncssh
import pytest

from serverpilot.transports.remote_scripts import (
    CONTAINERS_SCRIPT,
    METRICS_SCRIPT,
    PROCESSES_SCRIPT,
    SERVICES_SCRIPT,
)

PASSWORD = "test-only-password"


class FakeHost(asyncssh.SSHServer):
    def begin_auth(self, username: str) -> bool:  # noqa: ARG002
        return True

    def password_auth_supported(self) -> bool:
        return True

    def validate_password(self, username: str, password: str) -> bool:  # noqa: ARG002
        return password == PASSWORD

    def public_key_auth_supported(self) -> bool:
        return True

    def validate_public_key(self, username: str, key) -> bool:  # noqa: ARG002
        return True


class FakeHostState:
    def __init__(self) -> None:
        self.services = {"cron.service": "active"}
        self.containers = {"web": "running"}
        self.commands: list[str] = []

    def handle(self, command: str) -> tuple[int, str, str]:
        self.commands.append(command)
        command = command.removeprefix("sudo -n ").strip()
        if command.startswith("python3 -c "):
            script = shlex.split(command)[2]
            # systemd does not run inside this test environment, so answer the services
            # probe from the fake state instead of executing it locally.
            if "list-units" in script:
                units = [
                    {
                        "name": name,
                        "load_state": "loaded",
                        "active_state": state,
                        "sub_state": "running" if state == "active" else "dead",
                        "description": f"fake {name}",
                        "is_active": state == "active",
                    }
                    for name, state in self.services.items()
                ]
                return 0, json.dumps({"services": units, "available": True}), ""
            proc = subprocess.run(
                [sys.executable, "-c", script], capture_output=True, text=True, timeout=120
            )
            return proc.returncode, proc.stdout, proc.stderr
        if command.startswith("uname -sr"):
            return 0, "Linux 6.8.0-fake\n", ""
        if command.startswith("docker version"):
            return 0, "24.0.7\n", ""
        if command.startswith("docker ps"):
            # {{.ID}}\t{{.Names}}\t{{.Image}}\t{{.State}}\t{{.Status}}
            lines = [
                "sha256:{0}\t{0}\tnginx:alpine\t{1}\tUp 2 hours".format(name, state)
                for name, state in self.containers.items()
            ]
            return 0, "\n".join(lines) + "\n", ""
        if command.startswith("docker inspect"):
            name = command.split()[-1].strip("'")
            return 0, f"{self.containers.get(name, 'exited')}\n", ""
        if command.startswith("docker logs"):
            return 0, "log line 1\nlog line 2\n", ""
        if command.startswith("systemctl is-active "):
            unit = command.split()[-1]
            return 0, f"{self.services.get(unit, 'inactive')}\n", ""
        if command.startswith("systemctl show "):
            unit = shlex.split(command)[2]
            state = self.services.get(unit, "inactive")
            return 0, (
                f"ActiveState={state}\nSubState={'running' if state == 'active' else 'dead'}\n"
                f"LoadState=loaded\nDescription=fake {unit}\nUnitFileState=enabled\n"
            ), ""
        if command.startswith("systemctl "):
            action = command.split()[1]
            unit = command.split()[2]
            self.services[unit] = "inactive" if action == "stop" else "active"
            return 0, "", ""
        if command.startswith("docker inspect"):
            cid = command.split()[-1].strip("'")
            return 0, f"'{self.containers.get(cid, 'unknown')}'\n", ""
        if command.startswith("docker logs"):
            return 0, "log line 1\nlog line 2\n", ""
        if command.startswith("docker "):
            action = command.split()[1]
            cid = command.split()[-1]
            self.containers[cid] = "exited" if action == "stop" else "running"
            return 0, "", ""
        return 127, "", f"fake host cannot run: {command}"


@pytest.fixture(scope="function")
async def ssh_host():
    state = FakeHostState()
    host_key = asyncssh.generate_private_key("ssh-ed25519")

    async def on_process(process: asyncssh.SSHServerProcess) -> None:
        code, out, err = state.handle(process.command)
        process.stdout.write(out)
        process.stderr.write(err)
        process.exit(code)

    server: asyncssh.SSHServer = await asyncssh.listen(
        host="127.0.0.1",
        port=0,
        server_host_keys=[host_key],
        server_factory=FakeHost,
        process_factory=on_process,
        encoding="utf-8",
    )
    try:
        yield {"port": server.get_port(), "state": state, "host_key": host_key}
    finally:
        server.close()
        await server.wait_closed()


async def _configure_ssh(client, admin, server_id: str, port: int, *, pin: dict | None = None):
    payload = {"username": "serverpilot", "port": port, "password": PASSWORD, "use_sudo": True}
    if pin:
        payload.update(pin)
    return await client.put(f"{API}/servers/{server_id}/ssh", json=payload, headers=admin)


from tests.conftest import API  # noqa: E402  (import after fixtures for clarity)


async def test_host_key_capture_and_pin(client, admin, ssh_host):
    created = await client.post(
        f"{API}/servers", json={"name": "ssh-box", "hostname": "127.0.0.1"}, headers=admin
    )
    server_id = created.json()["id"]
    configured = await _configure_ssh(client, admin, server_id, ssh_host["port"])
    assert configured.status_code == 200, configured.text

    captured = await client.post(f"{API}/servers/{server_id}/host-key", headers=admin)
    assert captured.status_code == 200, captured.text
    body = captured.json()
    assert body["host_fingerprint"].startswith("SHA256:")
    assert body["host_key_type"]
    assert body["host_key_b64"]

    pinned = await _configure_ssh(
        client,
        admin,
        server_id,
        ssh_host["port"],
        pin={"host_key_b64": body["host_key_b64"], "host_key_type": body["host_key_type"]},
    )
    assert pinned.json()["host_fingerprint"] == body["host_fingerprint"]
    health = await client.get(f"{API}/servers/{server_id}/health", headers=admin)
    assert health.json()["active_transport"] == "ssh"


async def test_ssh_metrics_collection_over_transport(client, admin, ssh_host):
    from sqlalchemy import select

    from serverpilot.db.session import session_scope
    from serverpilot.models import Server, ServerCredential
    from serverpilot.transports.ssh import SSHTransport

    created = await client.post(
        f"{API}/servers", json={"name": "ssh-metrics", "hostname": "127.0.0.1"}, headers=admin
    )
    server_id = created.json()["id"]
    await _configure_ssh(client, admin, server_id, ssh_host["port"])
    captured = await client.post(f"{API}/servers/{server_id}/host-key", headers=admin)
    pin = captured.json()
    await _configure_ssh(
        client, admin, server_id, ssh_host["port"],
        pin={"host_key_b64": pin["host_key_b64"], "host_key_type": pin["host_key_type"]},
    )
    async with session_scope() as db:
        server = await db.get(Server, __import__("uuid").UUID(server_id))
        cred = (
            await db.execute(select(ServerCredential).where(ServerCredential.server_id == server.id))
        ).scalar_one()
        transport = SSHTransport(server, cred)
    result = await transport.execute("get_system_metrics", {}, timeout=60)
    assert result.ok, result.error
    assert result.data["cpu_percent"] is not None
    assert isinstance(result.data["filesystems"], list)
    assert result.data["architecture"]


async def test_ssh_processes_services_and_docker(client, admin, ssh_host):
    import uuid

    from sqlalchemy import select

    from serverpilot.db.session import session_scope
    from serverpilot.models import Server, ServerCredential
    from serverpilot.transports.ssh import SSHTransport

    created = await client.post(
        f"{API}/servers", json={"name": "ssh-read", "hostname": "127.0.0.1"}, headers=admin
    )
    server_id = created.json()["id"]
    await _configure_ssh(client, admin, server_id, ssh_host["port"])
    pin = (await client.post(f"{API}/servers/{server_id}/host-key", headers=admin)).json()
    await _configure_ssh(
        client, admin, server_id, ssh_host["port"],
        pin={"host_key_b64": pin["host_key_b64"], "host_key_type": pin["host_key_type"]},
    )
    async with session_scope() as db:
        server = await db.get(Server, uuid.UUID(server_id))
        cred = (
            await db.execute(select(ServerCredential).where(ServerCredential.server_id == server.id))
        ).scalar_one()
        transport = SSHTransport(server, cred)

    procs = await transport.execute("get_processes", {"limit": 5}, timeout=60)
    assert procs.ok, procs.error
    assert procs.data["processes"]
    services = await transport.execute("get_services", {}, timeout=60)
    assert "cron.service" in {s["name"] for s in services.data["services"]}
    containers = await transport.execute("get_docker_containers", {}, timeout=60)
    assert containers.ok
    logs = await transport.execute("get_container_logs", {"id": "web", "tail": 10}, timeout=60)
    assert "log line 1" in logs.data["logs"]


async def test_ssh_rejects_wrong_pinned_host_key(client, admin, ssh_host):
    import uuid

    from sqlalchemy import select

    from serverpilot.db.session import session_scope
    from serverpilot.models import Server, ServerCredential
    from serverpilot.transports.ssh import SSHTransport

    other_key = asyncssh.generate_private_key("ssh-ed25519")
    created = await client.post(
        f"{API}/servers", json={"name": "ssh-wrong", "hostname": "127.0.0.1"}, headers=admin
    )
    server_id = created.json()["id"]
    await _configure_ssh(
        client, admin, server_id, ssh_host["port"],
        pin={
            "host_key_b64": other_key.export_public_key().decode().split()[1],
            "host_key_type": "ssh-ed25519",
        },
    )
    async with session_scope() as db:
        server = await db.get(Server, uuid.UUID(server_id))
        cred = (
            await db.execute(select(ServerCredential).where(ServerCredential.server_id == server.id))
        ).scalar_one()
        transport = SSHTransport(server, cred)
    result = await transport.execute("get_system_metrics", {}, timeout=30)
    assert result.ok is False
    assert "host key" in (result.error or "").lower()


async def test_ssh_unpinned_key_blocks_execution(client, admin, ssh_host):
    import uuid

    from sqlalchemy import select

    from serverpilot.db.session import session_scope
    from serverpilot.models import Server, ServerCredential
    from serverpilot.transports.ssh import SSHTransport

    created = await client.post(
        f"{API}/servers", json={"name": "ssh-unpinned", "hostname": "127.0.0.1"}, headers=admin
    )
    server_id = created.json()["id"]
    await _configure_ssh(client, admin, server_id, ssh_host["port"])
    async with session_scope() as db:
        server = await db.get(Server, uuid.UUID(server_id))
        cred = (
            await db.execute(select(ServerCredential).where(ServerCredential.server_id == server.id))
        ).scalar_one()
        transport = SSHTransport(server, cred)
    result = await transport.execute("get_system_metrics", {}, timeout=10)
    assert result.ok is False
    assert "not pinned" in (result.error or "")


async def test_ssh_refuses_unregistered_operation(client, admin, ssh_host):
    import uuid

    from sqlalchemy import select

    from serverpilot.db.session import session_scope
    from serverpilot.models import Server, ServerCredential
    from serverpilot.transports.ssh import SSHTransport

    created = await client.post(
        f"{API}/servers", json={"name": "ssh-catalog", "hostname": "127.0.0.1"}, headers=admin
    )
    server_id = created.json()["id"]
    await _configure_ssh(client, admin, server_id, ssh_host["port"])
    pin = (await client.post(f"{API}/servers/{server_id}/host-key", headers=admin)).json()
    await _configure_ssh(
        client, admin, server_id, ssh_host["port"],
        pin={"host_key_b64": pin["host_key_b64"], "host_key_type": pin["host_key_type"]},
    )
    async with session_scope() as db:
        server = await db.get(Server, uuid.UUID(server_id))
        cred = (
            await db.execute(select(ServerCredential).where(ServerCredential.server_id == server.id))
        ).scalar_one()
        transport = SSHTransport(server, cred)
    result = await transport.execute("run_shell_command", {"cmd": "id"}, timeout=10)
    assert result.ok is False
    assert "not supported over SSH" in (result.error or "")


async def test_service_restart_end_to_end_over_ssh(client, admin, ssh_host):
    """Full unified-layer path: approval -> SSH transport -> verification."""
    created = await client.post(
        f"{API}/servers", json={"name": "ssh-manage", "hostname": "127.0.0.1"}, headers=admin
    )
    server_id = created.json()["id"]
    await _configure_ssh(client, admin, server_id, ssh_host["port"])
    pin = (await client.post(f"{API}/servers/{server_id}/host-key", headers=admin)).json()
    await _configure_ssh(
        client, admin, server_id, ssh_host["port"],
        pin={"host_key_b64": pin["host_key_b64"], "host_key_type": pin["host_key_type"]},
    )
    ssh_host["state"].services["cron.service"] = "inactive"

    job = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server_id, "operation": "restart_service",
              "params": {"name": "cron.service"}},
        headers=admin,
    )
    assert job.status_code == 201, job.text
    job_id = job.json()["id"]
    await client.post(
        f"{API}/management/jobs/{job_id}/approve", json={"decision": "approved"}, headers=admin
    )
    from tests.conftest import wait_for_job

    finished = await wait_for_job(client, admin, job_id, timeout=60)
    assert finished["status"] == "succeeded", finished
    assert finished["transport"] == "ssh"
    assert finished["verified"] is True
    assert ssh_host["state"].services["cron.service"] == "active"


async def test_verification_probes_run_through_sudo(client, admin, ssh_host):
    """Regression: a restart was reported unverified on a restricted-sudo host.

    The mutation ran as `sudo -n docker restart`, but the read-back ran unprivileged, so
    `docker inspect` returned nothing and a correct restart looked unverified.
    """
    from sqlalchemy import select

    from serverpilot.db.session import session_scope
    from serverpilot.models import Server, ServerCredential
    from serverpilot.transports.ssh import SSHTransport

    created = await client.post(
        f"{API}/servers", json={"name": "sudo-probe", "hostname": "127.0.0.1"}, headers=admin
    )
    server_id = created.json()["id"]
    await _configure_ssh(client, admin, server_id, ssh_host["port"])
    captured = (await client.post(f"{API}/servers/{server_id}/host-key", headers=admin)).json()
    await _configure_ssh(
        client, admin, server_id, ssh_host["port"],
        pin={"host_key_b64": captured["host_key_b64"], "host_key_type": captured["host_key_type"]},
    )

    async with session_scope() as db:
        server = (await db.execute(select(Server).where(Server.id == server_id))).scalar_one()
        credential = (await db.execute(
            select(ServerCredential).where(ServerCredential.server_id == server.id)
        )).scalar_one()
        credential.use_sudo = True
        await db.flush()
        transport = SSHTransport(server, credential)

    ssh_host["state"].commands.clear()
    ok, note = await transport.verify("restart_container", {"id": "web"})
    assert ok is True, note
    assert any(
        command.startswith("sudo -n ") and "docker inspect" in command
        for command in ssh_host["state"].commands
    ), ssh_host["state"].commands
