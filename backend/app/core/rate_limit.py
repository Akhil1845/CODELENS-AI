"""Redis-backed rate limiter with thread-safe in-memory fallback."""

from __future__ import annotations

import threading
import time

from fastapi import HTTPException, status
from redis.exceptions import RedisError

from backend.app.core.config import get_settings
from backend.app.jobs.redis_client import get_redis_client

_memory_lock = threading.Lock()
_memory_windows: dict[str, tuple[int, float]] = {}
_memory_concurrency: dict[str, int] = {}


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


def acquire_concurrency_slot(key: str, *, limit: int, ttl_seconds: int = 600) -> bool:
    """Acquire a shared Redis-backed concurrency slot, falling back to in-memory outside prod.

    Returns True when backed by Redis, False when backed by the in-memory fallback.
    """
    if limit <= 0:
        return False

    try:
        client = get_redis_client()
        count = int(client.incr(key))
        client.expire(key, ttl_seconds)
        if count > limit:
            client.decr(key)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many concurrent operations in progress. Please try again later.",
            )
        return True
    except (RedisError, AttributeError) as exc:
        if get_settings().app_env.lower() in {"production", "prod"}:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Concurrency-limiting service is temporarily unavailable.",
            ) from exc

    with _memory_lock:
        current = _memory_concurrency.get(key, 0)
        if current >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many concurrent operations in progress. Please try again later.",
            )
        _memory_concurrency[key] = current + 1
    return False


def release_concurrency_slot(key: str, *, use_redis: bool) -> None:
    """Release a previously acquired concurrency slot."""
    if use_redis:
        try:
            client = get_redis_client()
            remaining = int(client.decr(key))
            if remaining <= 0:
                client.delete(key)
            return
        except (RedisError, AttributeError):
            pass

    with _memory_lock:
        current = _memory_concurrency.get(key, 0)
        if current <= 1:
            _memory_concurrency.pop(key, None)
        else:
            _memory_concurrency[key] = current - 1
