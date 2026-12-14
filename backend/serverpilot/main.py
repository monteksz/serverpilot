"""FastAPI application entry point."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from serverpilot import __version__
from serverpilot.api.router import api_router
from serverpilot.api.v1.ws import router as ws_router
from serverpilot.core.config import ConfigurationError, ensure_runtime_secrets, settings
from serverpilot.dashboard_proxy import DashboardProxy
from serverpilot.db.session import get_engine, reset_engine, session_scope
from serverpilot.scheduler import scheduler_loop
from serverpilot.services import execution as execution_service

# `settings` is constructed at import time; a bad value raises ConfigurationError with a
# redacted message, which is what the operator sees instead of a pydantic repr.
logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("serverpilot")


class RateLimiter:
    """Per-process sliding-window limiter with bounded memory.

    The previous version only pruned the bucket it touched, so a client that stopped
    sending requests stayed in `hits` forever - an unbounded growth path for any caller
    that can vary its source address. Now:

    * every bucket is pruned on access and re-inserted, so dict insertion order tracks
      last activity (a re-inserted key moves to the end);
    * `sweep()` walks that order and drops buckets that are empty after pruning, so
      expired clients are actually removed;
    * a sweep runs every `sweep_every` calls and immediately once the table exceeds
      `max_keys`, evicting the least recently active buckets.

    Still per-process and in-memory: correct for one API container, and deliberately
    documented (docs/DEPLOYMENT-SCALING.md) as needing a shared store before scaling out.
    """

    def __init__(
        self,
        limit_per_minute: int,
        *,
        window_seconds: float = 60.0,
        max_keys: int = 10_000,
        sweep_every: int = 512,
    ) -> None:
        self.limit = limit_per_minute
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self.sweep_every = sweep_every
        self.hits: dict[str, deque[float]] = {}
        self._calls = 0

    def __len__(self) -> int:
        return len(self.hits)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        # pop + re-insert keeps the dict ordered by last activity for eviction.
        window = self.hits.pop(key, None)
        if window is None:
            window = deque()
        else:
            while window and window[0] <= cutoff:
                window.popleft()
        allowed = len(window) < self.limit
        if allowed:
            window.append(now)
        self.hits[key] = window
        self._calls += 1

        if self._calls % self.sweep_every == 0:
            self.sweep(now)
        if len(self.hits) > self.max_keys:
            self.evict(len(self.hits) - self.max_keys)
        return allowed

    def sweep(self, now: float | None = None, *, limit: int | None = None) -> int:
        """Prune every bucket and drop the expired ones. Returns buckets removed.

        `limit` caps how many buckets are examined, which is what the eviction path uses
        to keep the table inside `max_keys` without walking it entirely.
        """
        moment = time.monotonic() if now is None else now
        cutoff = moment - self.window_seconds
        removed = 0
        for key in list(self.hits):
            if limit is not None and removed >= limit:
                break
            window = self.hits[key]
            while window and window[0] <= cutoff:
                window.popleft()
            if not window:
                del self.hits[key]
                removed += 1
        return removed

    def evict(self, count: int) -> int:
        """Drop the `count` least recently active buckets, active or not.

        A sweep cannot bound memory on its own: with a 60 s window every bucket is still
        "live" during a burst, so the table can exceed `max_keys`. Insertion order is
        last-activity order (each hit re-inserts the key), so dropping from the front
        evicts the coldest clients first.
        """
        if count <= 0:
            return 0
        removed = 0
        for key in list(self.hits):
            if removed >= count:
                break
            del self.hits[key]
            removed += 1
        return removed


limiter = RateLimiter(settings.rate_limit_per_minute)


@asynccontextmanager
async def lifespan(app: FastAPI):
    stop_event = asyncio.Event()
    scheduler_task: asyncio.Task | None = None
    # Refuse to serve traffic with a placeholder signing key in production.
    ensure_runtime_secrets(settings)
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        logger.info("database connection verified")
    except Exception as exc:  # pragma: no cover - startup guard
        logger.error("database is unreachable: %s", exc)
        raise
    # A job can be approved and left `queued` when the process that would dispatch it dies
    # (in-process dispatcher). `queued` now means "no executor ever received it", so
    # re-spawning is safe and cannot duplicate a mutation; in-flight jobs are reclaimed as
    # UNCERTAIN instead (services/execution.reclaim_stale_jobs).
    try:
        async with session_scope() as db:
            recovered = await execution_service.recover_unclaimed_jobs(db)
        for job_id in recovered:
            execution_service.spawn(job_id)
        if recovered:
            logger.warning("recovered %s unclaimed job(s) at startup", len(recovered))
    except Exception:  # pragma: no cover - startup must not fail on recovery alone
        logger.exception("startup job recovery failed; continuing")
    if settings.scheduler_enabled:
        scheduler_task = asyncio.create_task(scheduler_loop(stop_event))
        app.state.scheduler_task = scheduler_task
    yield
    stop_event.set()
    if scheduler_task is not None:
        try:
            await asyncio.wait_for(scheduler_task, timeout=5)
        except (asyncio.TimeoutError, asyncio.CancelledError):  # pragma: no cover
            scheduler_task.cancel()
    await reset_engine()


# Only published artifacts may be served from the downloads directory: a file an
# operator drops there by accident must never become publicly readable.
DOWNLOAD_NAME = re.compile(r"^serverpilot[-_][A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
DOWNLOAD_SUFFIXES = (".tar.gz", ".tgz", ".zip", ".whl", ".txt", ".sha256", ".md")


def build_cors_config(origins: list[str]) -> dict[str, object]:
    """CORS options for the given allow-list.

    A wildcard origin with credentials is both invalid per spec and unsafe (any site
    could ride a logged-in browser), so the wildcard forces credentials off and is
    reported at startup.
    """
    wildcard = "*" in origins
    if wildcard:
        logger.warning(
            "SERVERPILOT_CORS_ORIGINS contains '*': credentials are disabled and any "
            "origin may call the API. List explicit origins in production."
        )
    return {
        "allow_origins": origins,
        "allow_credentials": not wildcard,
        "allow_methods": ["*"],
        "allow_headers": ["*"],
    }


app = FastAPI(
    title="ServerPilot API",
    version=__version__,
    description="Multi-VPS monitoring and management platform",
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

app.add_middleware(CORSMiddleware, **build_cors_config(settings.cors_origins))


@app.middleware("http")
async def rate_limit_and_security_headers(request: Request, call_next):
    client = request.client.host if request.client else "unknown"
    if request.url.path.startswith(settings.api_prefix) and request.method != "OPTIONS":
        if not limiter.allow(client):
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "error": {
                        "code": "rate_limited",
                        "message": "too many requests; retry in a minute",
                    }
                },
            )
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail
    if isinstance(detail, dict) and "code" in detail:
        body = {"error": detail}
    else:
        body = {"error": {"code": "http_error", "message": str(detail)}}
    return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    details = [
        {
            "loc": [str(part) for part in error.get("loc", [])],
            "type": str(error.get("type")),
            "msg": str(error.get("msg")),
        }
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "validation_error",
                "message": "request validation failed",
                "detail": details,
            }
        },
    )


@app.get("/health", tags=["system"])
async def health() -> dict:
    """Liveness/readiness for humans, Docker and load balancers.

    The response is public, so it carries a stable status code and no driver text: the
    exception (which can contain host, port, user or DSN fragments) is logged server-side
    and only a machine-readable `code` is returned. The endpoint still answers 200 when
    the database is down - marking the container unhealthy here would make compose
    restart-loop the API and take the dashboard proxy with it. Use `status`/`database.ok`
    for readiness decisions.
    """
    db_ok = True
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - requires a broken database
        db_ok = False
        # Detail stays in the server log; never in the HTTP response.
        logger.error("health check: database unreachable: %s: %s", exc.__class__.__name__, exc)
    from serverpilot.worker.queue import broker_mode

    return {
        "status": "ok" if db_ok else "degraded",
        "version": __version__,
        "environment": settings.environment,
        "database": {"ok": db_ok, "code": None if db_ok else "database_unavailable"},
        # Dispatch mode matters operationally: in-process means the queue cannot lose
        # work, celery means a broker outage degrades to in-process fallback per job.
        "dispatch": {
            "mode": broker_mode(),
            "scheduler_in_process": settings.scheduler_enabled,
        },
    }


@app.get("/downloads/{filename}", tags=["system"])
async def download(filename: str):
    """Serve the agent bundle so a VPS can install without GitHub access.

    Only files directly inside SERVERPILOT_DOWNLOADS_DIR with an allowed suffix are
    served; the path is reduced to its basename to rule out traversal.
    """
    from pathlib import Path

    from fastapi import HTTPException
    from fastapi.responses import FileResponse

    safe = Path(filename).name
    if not DOWNLOAD_NAME.match(safe) or not safe.endswith(DOWNLOAD_SUFFIXES):
        raise HTTPException(
            status_code=404,
            detail={"code": "not_found", "message": "unknown artifact"},
        )
    path = Path(settings.downloads_dir).resolve() / safe
    if not path.is_file():
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "artifact not available"})
    if safe.endswith(".zip"):
        media = "application/zip"
    elif safe.endswith(".md"):
        # Rendered in the browser instead of downloading, which is what an operator wants
        # when the artifact is a report rather than a bundle.
        media = "text/markdown; charset=utf-8"
    elif safe.endswith((".txt", ".sha256")):
        media = "text/plain; charset=utf-8"
    else:
        media = "application/gzip"
    return FileResponse(path, media_type=media, filename=safe)


@app.get("/", tags=["system"])
async def root() -> dict:
    return {
        "name": "ServerPilot",
        "version": __version__,
        "docs": "/api/docs",
        "api": settings.api_prefix,
    }


app.include_router(api_router, prefix=settings.api_prefix)
app.include_router(ws_router)

if settings.dashboard_proxy_url:
    # Everything that is not the API surface is served by the dashboard, so a single
    # origin (and a single TLS certificate) covers both.
    app = DashboardProxy(
        app,
        upstream=settings.dashboard_proxy_url,
        # `/docs` and `/redoc` are NOT reserved: the OpenAPI UI lives under `/api/docs`, and
        # reserving the bare `/docs` path made the dashboard's own documentation centre
        # return 404 for anyone using the single-origin (proxied) deployment.
        reserved_prefixes=(
            settings.api_prefix, "/api", "/health", "/ws", "/downloads",
        ),
    )
    logger.info("dashboard proxied from %s on the API origin", settings.dashboard_proxy_url)
