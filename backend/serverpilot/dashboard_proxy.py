"""Optional single-origin dashboard proxy.

Serving the Next.js dashboard through the API origin is convenient in production
(one TLS certificate, no CORS, one open port) and is what the reference deployment
does when no reverse proxy is available. It is opt-in: set
`SERVERPILOT_DASHBOARD_PROXY_URL` to the dashboard's internal URL, e.g.
`http://dashboard:3000`.

Only requests that are not part of the API surface are proxied, and the proxy never
touches authentication - it forwards headers verbatim, so the dashboard's own
rewrite to /api/v1 keeps working exactly as it does when it is served directly.
"""

from __future__ import annotations

import logging

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse

logger = logging.getLogger(__name__)

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}


class DashboardProxy:
    """ASGI middleware that forwards non-API requests to the dashboard upstream."""

    def __init__(self, app, upstream: str, reserved_prefixes: tuple[str, ...]) -> None:
        self.app = app
        self.upstream = upstream.rstrip("/")
        self.reserved = reserved_prefixes
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0), follow_redirects=False)

    def _is_api(self, path: str, scope_type: str) -> bool:
        if scope_type != "http":
            return True
        return any(path == prefix or path.startswith(prefix.rstrip("/") + "/") or path.startswith(prefix)
                   for prefix in self.reserved)

    async def __call__(self, scope, receive, send) -> None:
        if not self._is_api(scope.get("path", "/"), scope.get("type", "")):
            await self._proxy(scope, receive, send)
            return
        await self.app(scope, receive, send)

    async def _proxy(self, scope, receive, send) -> None:
        request = Request(scope, receive)
        url = httpx.URL(self.upstream + scope["path"] + ("?" + scope["query_string"].decode() if scope.get("query_string") else ""))
        body = await request.body()
        headers = {
            key.decode(): value.decode()
            for key, value in scope.get("headers", [])
            if key.decode().lower() not in HOP_BY_HOP
            and key.decode().lower() not in {"host", "accept-encoding"}
        }
        try:
            upstream = await self._client.request(
                request.method, url, content=body or None, headers=headers
            )
        except httpx.HTTPError as exc:
            logger.warning("dashboard proxy failed for %s: %s", scope["path"], exc)
            payload = b'{"error":{"code":"dashboard_unavailable","message":"dashboard upstream is unreachable"}}'
            await Response(payload, status_code=502, media_type="application/json")(scope, receive, send)
            return

        async def stream():
            yield upstream.content

        response = StreamingResponse(
            stream(),
            status_code=upstream.status_code,
            media_type=upstream.headers.get("content-type"),
        )
        for key, value in upstream.headers.items():
            # httpx already decoded the body, so the original encoding/length headers
            # would make the browser try to decompress plain bytes.
            if key.lower() in HOP_BY_HOP or key.lower() in {"content-length", "content-encoding"}:
                continue
            response.headers[key] = value
        await response(scope, receive, send)
