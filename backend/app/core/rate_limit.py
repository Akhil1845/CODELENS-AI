"""Redis-backed rate limiter with thread-safe in-memory fallback."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass

from fastapi import HTTPException, status
from redis.exceptions import RedisError

from backend.app.core.config import get_settings
from backend.app.jobs.redis_client import get_redis_client

_memory_lock = threading.Lock()
_memory_windows: dict[str, tuple[int, float]] = {}
_memory_concurrency: dict[str, dict[str, float]] = {}

_ACQUIRE_LEASE_LUA = """
local key = KEYS[1]
local lease_id = ARGV[1]
local now_ms = tonumber(ARGV[2])
local expires_at_ms = tonumber(ARGV[3])
local limit = tonumber(ARGV[4])
local ttl_seconds = tonumber(ARGV[5])

redis.call('ZREMRANGEBYSCORE', key, '-inf', now_ms)
local count = redis.call('ZCARD', key)
if count >= limit then
    return 0
end
redis.call('ZADD', key, expires_at_ms, lease_id)
redis.call('EXPIRE', key, ttl_seconds)
return 1
"""

_RELEASE_LEASE_LUA = """
local key = KEYS[1]
local lease_id = ARGV[1]
local removed = redis.call('ZREM', key, lease_id)
if redis.call('ZCARD', key) == 0 then
    redis.call('DEL', key)
end
return removed
"""


@dataclass(frozen=True)
class ConcurrencyLease:
    """Represents an acquired, request-specific concurrency lease."""

    key: str
    lease_id: str
    use_redis: bool


def reset_in_memory_rate_limits() -> None:
    """Clear in-memory rate-limit and concurrency counters (intended for unit tests)."""
    with _memory_lock:
        _memory_windows.clear()
        _memory_concurrency.clear()


def check_rate_limit(key: str, *, limit: int, window_seconds: int) -> None:
    """Enforce a fixed-window rate limit, raising HTTP 429 when exceeded."""
    if limit <= 0:
        return

    try:
        client = get_redis_client()
        count = int(client.incr(key))
        if count == 1:
            client.expire(key, window_seconds)
        if count > limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again later.",
                headers={"Retry-After": str(window_seconds)},
            )
        return
    except (RedisError, AttributeError) as exc:
        if get_settings().app_env.lower() in {"production", "prod"}:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Rate-limiting service is temporarily unavailable.",
            ) from exc

    now = time.monotonic()
    with _memory_lock:
        count, expires_at = _memory_windows.get(key, (0, now + window_seconds))
        if now >= expires_at:
            count = 0
            expires_at = now + window_seconds
        count += 1
        _memory_windows[key] = (count, expires_at)
        if count > limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again later.",
                headers={"Retry-After": str(window_seconds)},
            )


def acquire_concurrency_slot(key: str, *, limit: int, ttl_seconds: int = 600) -> ConcurrencyLease:
    """Acquire an atomic, request-specific concurrency lease (Redis-backed with in-memory fallback)."""
    if limit <= 0:
        raise ValueError("Concurrency limit must be a positive integer.")
    if ttl_seconds <= 0:
        raise ValueError("Concurrency lease TTL must be a positive integer.")

    lease_id = uuid.uuid4().hex
    now_ms = int(time.time() * 1000)
    expires_at_ms = now_ms + (ttl_seconds * 1000)

    try:
        client = get_redis_client()
        acquired = int(
            client.eval(
                _ACQUIRE_LEASE_LUA,
                1,
                key,
                lease_id,
                now_ms,
                expires_at_ms,
                limit,
                ttl_seconds,
            )
        )
        if not acquired:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many concurrent operations in progress. Please try again later.",
            )
        return ConcurrencyLease(key=key, lease_id=lease_id, use_redis=True)
    except (RedisError, AttributeError) as exc:
        if get_settings().app_env.lower() in {"production", "prod"}:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Concurrency-limiting service is temporarily unavailable.",
            ) from exc

    now = time.monotonic()
    with _memory_lock:
        leases = _memory_concurrency.setdefault(key, {})
        expired = [lid for lid, exp in leases.items() if exp <= now]
        for lid in expired:
            del leases[lid]
        if len(leases) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many concurrent operations in progress. Please try again later.",
            )
        leases[lease_id] = now + ttl_seconds
    return ConcurrencyLease(key=key, lease_id=lease_id, use_redis=False)


def release_concurrency_slot(lease: ConcurrencyLease) -> None:
    """Release a previously acquired request-specific concurrency lease."""
    if lease.use_redis:
        try:
            client = get_redis_client()
            client.eval(_RELEASE_LEASE_LUA, 1, lease.key, lease.lease_id)
        except (RedisError, AttributeError):
            pass
        return

    with _memory_lock:
        leases = _memory_concurrency.get(lease.key)
        if not leases:
            return
        leases.pop(lease.lease_id, None)
        if not leases:
            _memory_concurrency.pop(lease.key, None)
