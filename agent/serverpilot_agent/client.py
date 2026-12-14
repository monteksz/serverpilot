"""HTTP client for the ServerPilot central API.

Responsibilities: enrollment, heartbeat, telemetry, task pull and result submission -
with request timeouts, exponential backoff with jitter, and structured errors.
"""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass
from typing import Any

import httpx

from serverpilot_agent import __version__

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class AgentAPIError(Exception):
    def __init__(self, status: int | None, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.status = status
        self.code = code
        self.message = message

    @property
    def retryable(self) -> bool:
        return self.status is None or self.status in RETRYABLE_STATUS


@dataclass
class Backoff:
    base: float = 1.0
    maximum: float = 60.0
    attempt: int = 0

    def next_delay(self) -> float:
        self.attempt += 1
        delay = min(self.base * (2 ** (self.attempt - 1)), self.maximum)
        return delay * (0.5 + random.random() / 2)

    def reset(self) -> None:
        self.attempt = 0


class AgentClient:
    def __init__(
        self,
        api_url: str,
        *,
        timeout: float = 15.0,
        verify: bool | str = True,
        agent_id: str | None = None,
        agent_secret: str | None = None,
    ) -> None:
        self.api_url = api_url.rstrip("/")
        self.agent_id = agent_id
        self.agent_secret = agent_secret
        verify_option: Any = True if verify is True else verify
        self._client = httpx.AsyncClient(
            base_url=self.api_url,
            timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
            verify=verify_option,
            headers={"User-Agent": f"serverpilot-agent/{__version__}"},
        )

    async def close(self) -> None:
        await self._client.aclose()

    def _auth_headers(self) -> dict[str, str]:
        if not self.agent_id or not self.agent_secret:
            raise AgentAPIError(None, "not_enrolled", "agent has no credentials")
        return {"X-Agent-Id": self.agent_id, "X-Agent-Secret": self.agent_secret}

    @staticmethod
    def _parse_error(response: httpx.Response) -> AgentAPIError:
        code = "http_error"
        message = response.text[:300]
        try:
            payload = response.json()
            error = payload.get("error") or {}
            code = error.get("code", code)
            message = error.get("message", message)
        except Exception:
            pass
        return AgentAPIError(response.status_code, code, message)

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = await self._client.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise AgentAPIError(None, "timeout", f"request timed out: {path}") from exc
        except httpx.HTTPError as exc:
            raise AgentAPIError(None, "transport_error", str(exc)) from exc
        if response.status_code >= 400:
            raise self._parse_error(response)
        return response

    async def enroll(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = await self._request("POST", "/api/v1/agents/enroll", json=payload)
        return response.json()

    async def heartbeat(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = await self._request(
            "POST", "/api/v1/agents/heartbeat", json=payload, headers=self._auth_headers()
        )
        return response.json()

    async def telemetry(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = await self._request(
            "POST", "/api/v1/agents/telemetry", json=payload, headers=self._auth_headers()
        )
        return response.json()

    async def next_task(self, long_poll_timeout: float = 25.0) -> dict[str, Any] | None:
        response = await self._request(
            "GET",
            "/api/v1/agents/tasks/next",
            headers=self._auth_headers(),
            timeout=httpx.Timeout(long_poll_timeout, connect=5.0),
        )
        return response.json() or None

    async def submit_result(self, job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        response = await self._request(
            "POST",
            f"/api/v1/agents/tasks/{job_id}/result",
            json=payload,
            headers=self._auth_headers(),
        )
        return response.json()

    async def call_with_retry(self, coro_factory, backoff: Backoff, *, attempts: int = 5):
        last_error: AgentAPIError | None = None
        for _ in range(attempts):
            try:
                result = await coro_factory()
                backoff.reset()
                return result
            except AgentAPIError as exc:
                last_error = exc
                if not exc.retryable:
                    raise
                delay = backoff.next_delay()
                logger.warning("agent API call failed (%s); retrying in %.1fs", exc, delay)
                await asyncio.sleep(delay)
        assert last_error is not None
        raise last_error
