# Scaling and multi-replica deployment

Single-container deployment is what `docker-compose.yml` ships. This document records what
breaks when you add a second API container and which designs were chosen for the pieces
that are per-process today.

## Rate limiting

`RateLimiter` in `backend/serverpilot/main.py` is an **in-memory sliding window per process**.
It bounds its own memory (periodic sweep plus least-recently-active eviction at `max_keys`),
but two API containers mean two independent counters: a client gets `N` requests per
container, not per deployment.

Design for a shared limiter (not implemented — no code path needs it yet, and adding a
network round-trip to every request for a single-container deployment is a net loss):

```python
# same interface as RateLimiter.allow(); Redis keeps the window so every replica agrees
class RedisRateLimiter:
    def __init__(self, url: str, limit: int, window_seconds: int = 60) -> None:
        self.redis = redis.asyncio.from_url(url)   # redis-py is already a dependency (Celery)
        self.limit = limit
        self.window = window_seconds

    async def allow(self, key: str) -> bool:
        # Fixed-window counter: cheapest correct option; a sliding window needs a sorted
        # set per client and costs ~3 commands instead of 2.
        bucket = f"rl:{key}:{int(time.time()) // self.window}"
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.incr(bucket)
            pipe.expire(bucket, self.window + 1)
            used, _ = await pipe.execute()
        return used <= self.limit
```

Notes that matter in production:

* **Never reuse the Celery broker database.** The broker runs with `noeviction`; a limiter
  writing under pressure would fail writes instead of evicting, which is fine — but an
  eviction policy on that instance would silently drop queued tasks. Use a separate logical
  DB or a separate instance.
* Redis unavailable must **fail open** (allow the request) or fail closed by policy; pick
  deliberately. Failing closed turns a Redis blip into a full outage; failing open removes
  the protection exactly when an attacker can create load.
* The middleware calls `allow()` synchronously today. A Redis limiter makes it `await`, so
  the interface would become async — a single call site, contained in `main.py`.

## Scheduler / beat

`SERVERPILOT_SCHEDULER_ENABLED=true` starts the in-process scheduler *inside the API*. Run
exactly **one** scheduler in a deployment:

* single container: leave it `true` on the API;
* Celery deployment: set it `false` on every API replica and run the `scheduler` service
  (Celery beat) once. Two beats duplicate alert evaluation and recovery passes. Both paths
  are idempotent, but duplicated alerts are user-visible noise.

## Job dispatch

`SERVERPILOT_CELERY_DISPATCH_ENABLED=true` makes the API publish jobs to the broker. The
fallback to in-process dispatch is per request, not a queue: if the broker is down and the
API restarts right after the fallback, the job can be left `queued`. Startup recovery
(`execution.recover_unclaimed_jobs`) re-queues such jobs because `queued` means no executor
ever received them. `dispatched`/`running` jobs are **never** retried: they become
`uncertain` and require `POST /management/jobs/{id}/verify`.

## Database

PostgreSQL is the only supported database: advisory locks (first-admin claim), JSON columns
and window functions are used directly. Connection pool defaults are per-process; with N
replicas the total is `N * (pool_size + max_overflow)` against `max_connections`.
