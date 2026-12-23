"""Redis connectivity helper for health checks, caching, and event pub/sub."""

from __future__ import annotations

import redis

from backend.app.core.config import get_settings


def get_redis_client() -> redis.Redis:
    """Create a short-timeout Redis client from centralized Settings."""
    settings = get_settings()
    return redis.Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
    )


def check_redis_connectivity() -> tuple[bool, str]:
    """Ping Redis without raising if unavailable."""
    try:
        client = get_redis_client()
        if client.ping():
            return True, "Redis PING succeeded."
        return False, "Redis did not respond PONG."
    except Exception as exc:
        return False, f"Redis unavailable: {type(exc).__name__}: {exc}"


def publish_redis_event(channel: str, message: str) -> tuple[bool, str | None]:
    """Publish a JSON payload to Redis channel if Redis is reachable."""
    try:
        client = get_redis_client()
        client.publish(channel, message)
        return True, None
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
