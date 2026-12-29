"""Root pytest fixtures for test isolation across backend, integration, and devops suites."""

from __future__ import annotations

import pytest
from redis.exceptions import RedisError

from backend.app.core.rate_limit import reset_in_memory_rate_limits
from backend.app.jobs.redis_client import get_redis_client


@pytest.fixture(autouse=True)
def _reset_rate_limit_state() -> None:
    """Isolate testclient rate-limit counters between test cases."""
    reset_in_memory_rate_limits()
    try:
        client = get_redis_client()
        for pattern in ("auth:register:testclient*", "auth:password_reset:testclient*"):
            keys = list(client.scan_iter(match=pattern))
            if keys:
                client.delete(*keys)
    except (RedisError, AttributeError):
        pass
