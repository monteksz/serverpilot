"""SSH fallback transport.

Security posture:
* the host key must be pinned (fingerprint captured and confirmed by an operator)
  before any command runs - we never disable host key verification silently;
* only catalogued operations are executed; nothing from user input is ever spliced
  into a shell string except names validated by the operation schemas;
* private keys live encrypted in the database and are decrypted only in memory.
"""

from __future__ import annotations

import json
import shlex
import uuid
from typing import Any

import asyncssh

from serverpilot.core.config import settings
from serverpilot.core.crypto import secret_box
from serverpilot.models import Server, ServerCredential
from serverpilot.models.enums import TransportKind
from serverpilot.transports import remote_scripts
from serverpilot.transports.base import (
    ConnectionTestResult,
    OperationResult,
    Stopwatch,
    TransportError,
)

SSH_CAPABILITIES = {
    "get_system_metrics",
    "get_system_info",
    "get_processes",
    "get_services",
    "get_service_status",
    "get_docker_containers",
    "get_container_logs",
    "start_service",
    "stop_service",
    "restart_service",
    "start_container",
    "stop_container",
    "restart_container",
}


class HostKeyMismatch(TransportError):
    pass


class HostKeyNotPinned(TransportError):
    pass


class CapturingSSHClient(asyncssh.SSHClient):
    """Captures the server host key for an explicit, operator-confirmed pinning step."""

    def __init__(self) -> None:
        self.received_key: Any = None

    def validate_host_public_key(self, host: str, addr: str, port: int, key: Any) -> bool:
        self.received_key = key
        return True


def host_port(credential: ServerCredential, hostname: str) -> tuple[str, int]:
    host = hostname
    port = credential.port or 22
    if hostname.count(":") == 1 and hostname.rsplit(":", 1)[1].isdigit():
        host, raw_port = hostname.rsplit(":", 1)
        port = int(raw_port)
    return host, port


def fingerprint_of(key: Any) -> str:
    try:
        return key.get_fingerprint("sha256")
    except Exception:  # pragma: no cover
        return key.get_fingerprint()


class SSHTransport:
    kind = TransportKind.SSH

    def __init__(self, server: Server, credential: ServerCredential) -> None:
        self.server = server
        self.credential = credential
        self.server_id = server.id

    # ---------------------------------------------------------------- connection
    def known_hosts_line(self, host: str, port: int) -> str:
        if not self.credential.host_key_b64 or not self.credential.host_key_type:
            raise HostKeyNotPinned(
                "host key is not pinned for this server; capture and confirm the fingerprint "
                "before enabling SSH operations"
            )
        base = f"{self.credential.host_key_type} {self.credential.host_key_b64}"
        entries = [f"{host} {base}"]
        if port != 22:
            entries.append(f"[{host}]:{port} {base}")
        return "\n".join(entries) + "\n"

    def _client_keys(self) -> list[Any] | None:
        if not self.credential.private_key_encrypted:
            return None
        pem = secret_box.decrypt(self.credential.private_key_encrypted)
        if not pem:
            return None
        passphrase = secret_box.decrypt(self.credential.passphrase_encrypted)
        try:
            return [asyncssh.import_private_key(pem, passphrase=passphrase)]
        except (asyncssh.KeyImportError, ValueError) as exc:
            raise TransportError(f"stored private key could not be loaded: {exc}") from exc

    def _auth_kwargs(self) -> dict[str, Any]:
        keys = self._client_keys()
        if keys:
            return {"client_keys": keys, "preferred_auth": "publickey"}
        password = secret_box.decrypt(self.credential.password_encrypted)
        if not password:
            raise TransportError("no SSH private key or password configured")
        return {"password": password, "preferred_auth": "password"}

    async def _connect(self) -> Any:
        if not settings.ssh_strict_host_key:  # pragma: no cover
            raise TransportError("host key verification is disabled by configuration; refusing")
        host, port = host_port(self.credential, self.server.hostname)
        kwargs: dict[str, Any] = {
            "host": host,
            "port": port,
            "username": self.credential.username,
            "known_hosts": asyncssh.import_known_hosts(self.known_hosts_line(host, port)),
            "connect_timeout": settings.ssh_connect_timeout,
            "login_timeout": settings.ssh_connect_timeout,
        }
        kwargs.update(self._auth_kwargs())
        try:
            return await asyncssh.connect(**kwargs)
        except asyncssh.HostKeyNotVerifiable as exc:
            raise HostKeyMismatch(
                "server host key does not match the pinned fingerprint "
                f"({exc}). If the host was rebuilt, capture and confirm the new key again."
            ) from exc
        except (asyncssh.Error, OSError) as exc:
            raise TransportError(f"SSH connection failed: {exc}") from exc

    async def capture_host_key(self) -> dict[str, Any]:
        """Connect with capture ON (record but do not trust yet) to fetch the host key."""
        host, port = host_port(self.credential, self.server.hostname)
        client = CapturingSSHClient()
        # An *empty* known_hosts keeps host-key verification enabled, which makes
        # asyncssh call validate_host_public_key() and hand us the key. Passing
        # known_hosts=None would instead disable verification silently.
        kwargs: dict[str, Any] = {
            "host": host,
            "port": port,
            "username": self.credential.username,
            "known_hosts": asyncssh.import_known_hosts(""),
            "client_factory": lambda: client,
            "connect_timeout": settings.ssh_connect_timeout,
            "login_timeout": settings.ssh_connect_timeout,
        }
        kwargs.update(self._auth_kwargs())
        try:
            conn = await asyncssh.connect(**kwargs)
        except (asyncssh.Error, OSError) as exc:
            raise TransportError(f"SSH connection failed: {exc}") from exc
        try:
            key = client.received_key
        finally:
            conn.close()
            await conn.wait_closed()
        if key is None:
            raise TransportError("server did not present a host key")
        return {
            "host_key_type": key.get_algorithm(),
            "host_key_b64": key.export_public_key().decode().split()[1],
            "host_fingerprint": fingerprint_of(key),
            "host": host,
            "port": port,
        }

    # ---------------------------------------------------------------- execution
    async def _run(
        self, command: str, *, timeout: int, use_sudo: bool = False
    ) -> tuple[int, str, str]:
        conn = await self._connect()
        try:
            effective = f"{self.credential.sudo_command} {command}" if use_sudo else command
            result = await conn.run(effective, check=False, timeout=timeout)
            stdout = result.stdout or ""
            stderr = result.stderr or ""
            if isinstance(stdout, bytes):  # pragma: no cover
                stdout = stdout.decode(errors="replace")
            if isinstance(stderr, bytes):  # pragma: no cover
                stderr = stderr.decode(errors="replace")
            return result.exit_status or 0, stdout, stderr
        except asyncssh.TimeoutError as exc:
            raise TransportError(f"remote command timed out after {timeout}s") from exc
        except (asyncssh.Error, OSError) as exc:
            raise TransportError(f"remote command failed: {exc}") from exc
        finally:
            conn.close()
            await conn.wait_closed()

    async def _run_json(
        self, script: str, *, timeout: int, use_sudo: bool = False
    ) -> dict[str, Any]:
        command = "python3 -c " + shlex.quote(script)
        code, stdout, stderr = await self._run(command, timeout=timeout, use_sudo=use_sudo)
        if code != 0:
            raise TransportError(
                f"remote probe failed (exit {code}): {(stderr or stdout).strip()[:400]}"
            )
        try:
            payload = json.loads(stdout.strip() or "{}")
        except json.JSONDecodeError as exc:
            raise TransportError(f"remote probe returned invalid JSON: {exc}") from exc
        if payload.get("error"):
            error = str(payload["error"])
            if error.startswith("psutil"):
                error = (
                    "psutil is not installed on the remote host; install it "
                    "(Debian/Ubuntu: apt install python3-psutil, Alpine: apk add py3-psutil, "
                    "RHEL: dnf install python3-psutil) or use the agent transport"
                )
            raise TransportError(f"remote probe error: {error}")
        return payload

    async def _docker_ps(self, *, timeout: int, use_sudo: bool) -> dict[str, Any]:
        version_cmd = "docker version --format '{{.Server.Version}}'"
        code, out, err = await self._run(version_cmd, timeout=timeout, use_sudo=use_sudo)
        if code != 0 or not out.strip():
            hint = (
                " (ran through the configured sudo command)"
                if use_sudo
                else "; set use_sudo if docker requires root on this host"
            )
            raise TransportError(
                f"docker is not available to the SSH user: {(err or out).strip()[:200]}{hint}"
            )
        fmt = "{{.ID}}\t{{.Names}}\t{{.Image}}\t{{.State}}\t{{.Status}}"
        code, out, err = await self._run(
            f"docker ps -a --no-trunc --format '{fmt}'", timeout=timeout, use_sudo=use_sudo
        )
        if code != 0:
            raise TransportError(f"docker ps failed: {(err or out).strip()[:200]}")
        containers: list[dict[str, Any]] = []
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) < 5:
                continue
            containers.append(
                {
                    "container_id": parts[0][:64],
                    "name": parts[1],
                    "image": parts[2],
                    "state": parts[3],
                    "status_text": parts[4][:128],
                }
            )
        return {"available": True, "containers": containers, "server_version": out.strip()[:32]}

    async def capabilities(self) -> set[str]:
        return set(SSH_CAPABILITIES)

    async def execute(
        self,
        operation: str,
        params: dict[str, Any],
        *,
        timeout: int,
        job_id: uuid.UUID | None = None,
    ) -> OperationResult:
        with Stopwatch() as sw:
            try:
                data = await self._dispatch(operation, params, timeout)
            except (HostKeyNotPinned, HostKeyMismatch) as exc:
                return OperationResult.failure(self.kind, str(exc), duration_ms=sw.elapsed_ms)
            except TransportError as exc:
                certain = "timed out" not in str(exc)
                return OperationResult.failure(
                    self.kind, str(exc), certain=certain, duration_ms=sw.elapsed_ms
                )
            return OperationResult(
                ok=True, transport=self.kind, data=data, duration_ms=sw.elapsed_ms
            )

    async def _dispatch(self, operation: str, params: dict[str, Any], timeout: int) -> dict[str, Any]:
        sudo = self.credential.use_sudo
        if operation == "get_system_metrics":
            payload = await self._run_json(remote_scripts.METRICS_SCRIPT, timeout=timeout)
            payload.pop("partial", None)
            return payload
        if operation == "get_system_info":
            return await self._run_json(remote_scripts.SYSTEM_INFO_SCRIPT, timeout=timeout)
        if operation == "get_processes":
            payload = await self._run_json(remote_scripts.PROCESSES_SCRIPT, timeout=timeout)
            limit = int(params.get("limit", 25))
            return {
                "processes": payload.get("processes", [])[:limit],
                "count": payload.get("count"),
            }
        if operation == "get_services":
            payload = await self._run_json(remote_scripts.SERVICES_SCRIPT, timeout=timeout)
            if not payload.get("available"):
                raise TransportError("systemd is not available on this host")
            return payload
        if operation == "get_service_status":
            unit = shlex.quote(params["name"])
            code, stdout, stderr = await self._run(
                remote_scripts.SERVICE_STATUS.format(unit=unit), timeout=timeout
            )
            if code != 0:
                raise TransportError(f"systemctl show failed: {stderr.strip()[:300]}")
            props: dict[str, str] = {}
            for line in stdout.splitlines():
                if "=" in line:
                    key, value = line.split("=", 1)
                    props[key] = value
            return {
                "name": params["name"],
                "load_state": props.get("LoadState"),
                "active_state": props.get("ActiveState"),
                "sub_state": props.get("SubState"),
                "description": props.get("Description"),
                "unit_file_state": props.get("UnitFileState"),
                "is_active": props.get("ActiveState") == "active",
            }
        if operation == "get_docker_containers":
            # The docker CLI is invoked through the credential's sudo command rather than
            # wrapping the whole probe in sudo: a hardened sudoers rule typically allows only
            # `docker`, so `sudo -n python3 ...` is denied and container listing would look
            # broken on exactly the setup we recommend.
            return await self._docker_ps(timeout=timeout, use_sudo=sudo)
        if operation == "get_container_logs":
            cid = shlex.quote(params["id"])
            tail = int(params.get("tail", 200))
            cmd = remote_scripts.CONTAINER_LOGS.format(cid=cid, tail=tail)
            code, stdout, stderr = await self._run(cmd, timeout=timeout, use_sudo=sudo)
            return {
                "id": params["id"],
                "tail": tail,
                "logs": stdout[-200_000:],
                "stderr": stderr[-4000:],
            }
        if operation in {"start_service", "stop_service", "restart_service"}:
            action = operation.split("_", 1)[0]
            unit = shlex.quote(params["name"])
            code, stdout, stderr = await self._run(
                f"systemctl {action} {unit}", timeout=timeout, use_sudo=sudo
            )
            if code != 0:
                raise TransportError(
                    f"systemctl {action} {params['name']} failed: {stderr.strip()[:300]}"
                )
            return {"name": params["name"], "action": action, "stdout": stdout.strip()[:2000]}
        if operation in {"start_container", "stop_container", "restart_container"}:
            action = operation.split("_", 1)[0]
            cid = shlex.quote(params["id"])
            code, stdout, stderr = await self._run(
                f"docker {action} {cid}", timeout=timeout, use_sudo=sudo
            )
            if code != 0:
                raise TransportError(
                    f"docker {action} {params['id']} failed: {stderr.strip()[:300]}"
                )
            return {"id": params["id"], "action": action, "stdout": stdout.strip()[:2000]}
        raise TransportError(f"operation '{operation}' is not supported over SSH")

    async def verify(self, operation: str, params: dict[str, Any]) -> tuple[bool | None, str | None]:
        """Read back remote state to confirm a mutating operation actually applied."""
        try:
            # Verification probes need the same privilege as the mutation: with a restricted
            # sudoers rule (only `docker`), an unprivileged `docker inspect` returns nothing
            # and a correct restart would be reported as unverified.
            sudo = self.credential.use_sudo
            if operation in {"start_service", "stop_service", "restart_service"}:
                unit = shlex.quote(params["name"])
                _, stdout, _ = await self._run(
                    remote_scripts.SERVICE_IS_ACTIVE.format(unit=unit), timeout=20, use_sudo=sudo
                )
                state = stdout.strip()
                expected = "inactive" if operation == "stop_service" else "active"
                return state == expected, f"systemctl is-active reported '{state}'"
            if operation in {"start_container", "stop_container", "restart_container"}:
                cid = shlex.quote(params["id"])
                _, stdout, _ = await self._run(
                    remote_scripts.CONTAINER_STATE.format(cid=cid), timeout=20, use_sudo=sudo
                )
                state = stdout.strip().strip("'")
                if operation == "stop_container":
                    return state == "exited", f"docker inspect reported state '{state}'"
                return state in {"running", "restarting"}, f"docker inspect reported state '{state}'"
        except TransportError as exc:
            return None, f"verification unavailable: {exc}"
        return None, None

    async def test_connection(self) -> ConnectionTestResult:
        with Stopwatch() as sw:
            try:
                conn = await self._connect()
            except TransportError as exc:
                return ConnectionTestResult(
                    ok=False, transport="ssh", message=str(exc), latency_ms=sw.elapsed_ms
                )
            try:
                result = await conn.run("uname -sr", check=False, timeout=10)
                stdout = (result.stdout or "").strip()
                # Report what the remote side is missing *before* the first job fails: the
                # SSH fallback needs python3 + psutil, and docker operations need the CLI.
                probe = await conn.run(
                    "python3 - <<'PY'\n"
                    "import json, shutil, subprocess\n"
                    "out = {'python3': bool(shutil.which('python3')), 'psutil': False, 'docker': bool(shutil.which('docker')), 'systemctl': bool(shutil.which('systemctl'))}\n"
                    "try:\n"
                    "    import psutil; out['psutil'] = True\n"
                    "except Exception:\n"
                    "    pass\n"
                    "print(json.dumps(out))\n"
                    "PY",
                    check=False,
                    timeout=15,
                )
                details: dict[str, object] = {"username": self.credential.username}
                missing: list[str] = []
                try:
                    import json as _json

                    facts = _json.loads((probe.stdout or "").strip() or "{}")
                except Exception:  # pragma: no cover - remote python3 missing
                    facts = {}
                if facts:
                    details.update(facts)
                    if not facts.get("python3"):
                        missing.append("python3")
                    elif not facts.get("psutil"):
                        missing.append("psutil (metrics/process inspection)")
                    if self.credential.use_sudo and not facts.get("docker"):
                        missing.append("docker CLI (container operations)")
                ok = result.exit_status == 0
                message = f"connected as {self.credential.username}: {stdout[:120]}"
                if missing:
                    message += " — missing on host: " + ", ".join(missing)
                return ConnectionTestResult(
                    ok=ok,
                    transport="ssh",
                    message=message,
                    latency_ms=sw.elapsed_ms,
                    details=details,
                )
            finally:
                conn.close()
                await conn.wait_closed()
