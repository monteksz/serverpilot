"""Rate limiter must bound memory, not just count requests.

The review found idle client buckets were never removed: `hits` grew by one entry per
distinct source address forever. These tests pin the memory property, not the shape of
the implementation.
"""

from __future__ import annotations

import time

from serverpilot.main import RateLimiter


def test_limit_is_enforced_per_key():
    limiter = RateLimiter(3)
    assert [limiter.allow("a") for _ in range(3)] == [True, True, True]
    assert limiter.allow("a") is False
    assert limiter.allow("b") is True   # separate bucket
    assert len(limiter) == 2


def test_window_expiry_releases_the_client():
    limiter = RateLimiter(1, window_seconds=0.05)
    assert limiter.allow("a") is True
    assert limiter.allow("a") is False
    time.sleep(0.08)
    assert limiter.allow("a") is True


def test_expired_entries_are_actually_removed_by_sweep():
    limiter = RateLimiter(2, window_seconds=0.05)
    for i in range(50):
        limiter.allow(f"client-{i}")
    assert len(limiter) == 50
    time.sleep(0.08)
    removed = limiter.sweep()
    assert removed == 50
    assert len(limiter) == 0


def test_sweep_runs_periodically_without_being_asked():
    """A client that stops calling must not stay in the table because nobody touched it."""
    limiter = RateLimiter(5, window_seconds=0.02, sweep_every=10)
    limiter.allow("idle")
    time.sleep(0.05)
    for i in range(10):
        limiter.allow(f"busy-{i}")
    assert "idle" not in limiter.hits


def test_many_unique_clients_do_not_grow_memory_without_bound():
    limiter = RateLimiter(10, window_seconds=3600, max_keys=200)
    for i in range(5000):
        limiter.allow(f"10.0.{i // 256}.{i % 256}")
    assert len(limiter) <= 200


def test_eviction_keeps_the_most_recently_active_clients():
    limiter = RateLimiter(10, window_seconds=3600, max_keys=3)
    limiter.allow("old")
    for name in ("mid-1", "mid-2", "new"):
        limiter.allow(name)
    assert "old" not in limiter.hits      # least recently active is evicted first
    assert {"mid-1", "mid-2", "new"} <= set(limiter.hits)


def test_sweep_is_cheap_when_the_table_is_large():
    """The sweep must not be O(n) on every request: 20k calls with a 512 cadence."""
    limiter = RateLimiter(1000, window_seconds=3600, max_keys=1_000_000)
    start = time.perf_counter()
    for i in range(20_000):
        limiter.allow(f"c{i % 5000}")
    elapsed = time.perf_counter() - start
    assert elapsed < 5.0, f"sweeping made the limiter too slow: {elapsed:.2f}s"
    assert len(limiter) <= 5000
