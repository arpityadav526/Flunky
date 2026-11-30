"""Replace RateLimiter with a shared Redis adapter for multi-instance deployments."""

import hashlib
import time
from collections import deque
from typing import Any, Protocol

from fastapi import HTTPException
from redis import Redis
from redis.exceptions import RedisError

from backend.core.config import settings


class RateLimiter(Protocol):
    def check(self, key: str, limit: int, window: float) -> None: ...
    def failure(self, key: str) -> None: ...
    def success(self, key: str) -> None: ...


class MemoryRateLimiter:
    def __init__(self) -> None:
        self.hits: dict[str, deque[float]] = {}
        self.failures: dict[str, tuple[int, float]] = {}

    def check(self, key: str, limit: int = 10, window: float = 60) -> None:
        now = time.monotonic()
        failures, until = self.failures.get(key, (0, 0))
        if until > now:
            raise HTTPException(
                429,
                "Too many attempts. Wait before retrying.",
                headers={"Retry-After": str(max(1, int(until - now)))},
            )
        # Bound memory for clients which repeatedly vary their identity.
        if key not in self.hits and len(self.hits) >= 10000:
            self.hits = {k: v for k, v in self.hits.items() if v and v[-1] > now - 900}
            if len(self.hits) >= 10000:
                self.hits.pop(next(iter(self.hits)))
        queue = self.hits.setdefault(key, deque())
        while queue and queue[0] <= now - window:
            queue.popleft()
        if len(queue) >= limit:
            raise HTTPException(
                429,
                "Too many attempts. Wait before retrying.",
                headers={"Retry-After": str(int(window))},
            )
        queue.append(now)

    def failure(self, key: str) -> None:
        count, until = self.failures.get(key, (0, 0))
        if until < time.monotonic() - 900:
            count = 0
        count += 1
        if len(self.failures) >= 10000 and key not in self.failures:
            self.failures.pop(next(iter(self.failures)))
        self.failures[key] = (
            count,
            time.monotonic() + (min(900, 2 ** min(count, 10)) if count >= 5 else 0),
        )

    def success(self, key: str) -> None:
        self.failures.pop(key, None)


class RedisRateLimiter:
    """Atomic, shared limits; key expiry bounds storage and outages fail closed."""

    def __init__(self, client: Any) -> None:
        self.client = client

    def _key(self, key: str) -> str:
        return "flunky:limit:{" + hashlib.sha256(key.encode()).hexdigest() + "}"

    def _eval(self, script: str, key: str, *args: Any) -> Any:
        try:
            return self.client.eval(script, 1, self._key(key), *args)
        except RedisError:
            raise HTTPException(503, "Request protection unavailable. Try again later.") from None

    def check(self, key: str, limit: int = 10, window: float = 60) -> None:
        retry = self._eval(
            """
            local t = redis.call('TIME')
            local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
            local until_at = tonumber(redis.call('HGET', KEYS[1], 'until') or '0')
            if until_at > now then return math.ceil(until_at - now) end
            local start = tonumber(redis.call('HGET', KEYS[1], 'start') or '0')
            local count = tonumber(redis.call('HGET', KEYS[1], 'hits') or '0')
            if now - start >= tonumber(ARGV[2]) then start = now; count = 0 end
            if count >= tonumber(ARGV[1]) then
                return math.max(1, math.ceil(start + tonumber(ARGV[2]) - now))
            end
            redis.call('HSET', KEYS[1], 'start', start, 'hits', count + 1)
            redis.call('EXPIRE', KEYS[1], math.max(1800, math.ceil(tonumber(ARGV[2]))))
            return 0
        """,
            key,
            limit,
            window,
        )
        if retry:
            raise HTTPException(
                429, "Too many attempts. Wait before retrying.", headers={"Retry-After": str(retry)}
            )

    def failure(self, key: str) -> None:
        self._eval(
            """
            local count = redis.call('HINCRBY', KEYS[1], 'failures', 1)
            if count >= 5 then
                local t = redis.call('TIME')
                local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
                redis.call('HSET', KEYS[1], 'until', now + math.min(900, 2 ^ math.min(count, 10)))
            end
            redis.call('EXPIRE', KEYS[1], 1800)
            return 0
        """,
            key,
        )

    def success(self, key: str) -> None:
        self._eval("return redis.call('HDEL', KEYS[1], 'failures', 'until')", key)


limiter: RateLimiter = (
    RedisRateLimiter(
        Redis.from_url(
            settings.redis_url.get_secret_value(), socket_timeout=3, socket_connect_timeout=3
        )
    )
    if settings.redis_url
    else MemoryRateLimiter()
)
