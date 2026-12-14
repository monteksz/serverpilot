"""Agent runtime: enrollment, heartbeat, telemetry and task execution.

Everything is bounded: no unbounded queues, small payloads, and the task loop stops
with the process. Failure of the API never crashes the agent - it backs off and
retries, so monitoring resumes on its own.
"""

from __future__ import annotations

import asyncio
import logging
import platform
import signal
import socket
import time

from serverpilot_agent import __version__
from serverpilot_agent.client import AgentAPIError, AgentClient, Backoff
from serverpilot_agent.collectors import collect_metrics, collect_snapshots, get
from serverpilot_agent.config import AgentConfig, AgentState
from serverpilot_agent.operations import CAPABILITIES, OperationError, execute
from serverpilot_agent.state import load_state, save_state

logger = logging.getLogger("serverpilot_agent")


class AgentRunner:
    def __init__(self, config: AgentConfig, token: str | None = None) -> None:
        self.config = config
        self.token = token or config.enrollment_token
        self.state: AgentState = load_state(config.state_path)
        self.client = AgentClient(
            config.api_url,
            timeout=config.request_timeout,
            verify=config.ca_bundle or config.verify_tls,
            agent_id=self.state.agent_id,
            agent_secret=self.state.agent_secret,
        )
        self.backoff = Backoff()
        self._stop = asyncio.Event()
        self._tick = 0

    # ------------------------------------------------------------------ lifecycle
    async def enroll(self, token: str | None = None) -> AgentState:
        token = token or self.config.enrollment_token
        if not token:
            raise SystemExit(
                "no enrollment token: set SERVERPILOT_ENROLLMENT_TOKEN or run "
                "`serverpilot-agent enroll --token <token>`"
            )
        payload = {
            "enrollment_token": token,
            "agent_name": self.config.agent_name,
            "version": __version__,
            "platform": f"{platform.system().lower()}-{platform.machine()}",
            "hostname": socket.gethostname(),
            "collectors": list(self.config.enabled_collectors),
            "capabilities": list(CAPABILITIES),
        }
        response = await self.client.enroll(payload)
        state = AgentState(
            agent_id=response["agent_id"],
            agent_secret=response["agent_secret"],
            server_id=response["server_id"],
            enrolled_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            collectors=tuple(response.get("enabled_collectors") or self.config.enabled_collectors),
        )
        save_state(self.config.state_path, state)
        self.state = state
        self.client.agent_id = state.agent_id
        self.client.agent_secret = state.agent_secret
        logger.info("agent enrolled as %s (server %s)", state.agent_id, state.server_id)
        return state

    def request_stop(self, *_: object) -> None:
        logger.info("shutdown requested")
        self._stop.set()

    async def run(self) -> None:
        if not self.state.enrolled:
            await self.enroll(self.token)
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self.request_stop)
            except NotImplementedError:  # pragma: no cover - non-POSIX
                pass
        tasks = [
            asyncio.create_task(self._heartbeat_loop(), name="heartbeat"),
            asyncio.create_task(self._telemetry_loop(), name="telemetry"),
            asyncio.create_task(self._task_loop(), name="tasks"),
        ]
        await self._stop.wait()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.client.close()
        logger.info("agent stopped")

    def stop(self) -> None:
        self._stop.set()

    # -------------------------------------------------------------------- loops
    async def _heartbeat_loop(self) -> None:
        while not self._stop.is_set():
            try:
                payload = {"agent_version": __version__}
                try:
                    info = get("system").collect()
                    payload["uptime_seconds"] = info.get("uptime_seconds")
                except Exception:
                    pass
                try:
                    cpu = get("cpu").collect()
                    payload["load1"] = cpu.get("load1")
                except Exception:
                    pass
                await self.client.call_with_retry(
                    lambda: self.client.heartbeat(payload), self.backoff
                )
            except AgentAPIError as exc:
                logger.warning("heartbeat rejected: %s", exc)
                if exc.status in (401, 403):
                    logger.error(
                        "agent credentials rejected; re-enroll this host to continue"
                    )
                    self._stop.set()
                    return
            except Exception as exc:  # pragma: no cover - defensive
                logger.exception("heartbeat loop error: %s", exc)
            await self._sleep(self.config.heartbeat_interval)

    async def _telemetry_loop(self) -> None:
        while not self._stop.is_set():
            self._tick += 1
            try:
                payload: dict[str, object] = {
                    "metrics": collect_metrics(self.config.enabled_collectors),
                }
                if self._tick % max(self.config.snapshot_every, 1) == 0:
                    payload.update(
                        collect_snapshots(
                            self.config.enabled_collectors, self.config.process_limit
                        )
                    )
                await self.client.call_with_retry(
                    lambda: self.client.telemetry(payload), self.backoff
                )
            except Exception as exc:
                logger.warning("telemetry submission failed: %s", exc)
            await self._sleep(self.config.collection_interval)

    async def _task_loop(self) -> None:
        while not self._stop.is_set():
            try:
                task = await self.client.next_task()
                if not task:
                    continue
                await self._handle_task(task)
            except AgentAPIError as exc:
                logger.warning("task poll failed: %s", exc)
                await self._sleep(self.backoff.next_delay())
            except Exception as exc:  # pragma: no cover
                logger.exception("task loop error: %s", exc)
                await self._sleep(5)

    async def _handle_task(self, task: dict[str, object]) -> None:
        job_id = str(task["job_id"])
        operation = str(task["operation"])
        params = task.get("params") or {}
        started = time.perf_counter()
        logger.info("executing %s (job %s)", operation, job_id)
        try:
            result = await asyncio.to_thread(
                execute, operation, params, self.config.enabled_collectors
            )
            payload = {
                "status": "succeeded",
                "result": result,
                "duration_ms": int((time.perf_counter() - started) * 1000),
            }
        except (OperationError, Exception) as exc:
            payload = {
                "status": "failed",
                "error": str(exc)[:1000],
                "duration_ms": int((time.perf_counter() - started) * 1000),
            }
            logger.warning("operation %s failed: %s", operation, exc)
        try:
            await self.client.submit_result(job_id, payload)
        except AgentAPIError as exc:
            logger.error("could not submit result for job %s: %s", job_id, exc)

    async def _sleep(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            return
