"""Request limits shared through the existing application database in PostgreSQL deployments."""

import hashlib
import math
import secrets
import time
from collections import deque
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.core.config import settings
from backend.database import SessionLocal
from backend.models import RateLimit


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


class DatabaseRateLimiter:
    """Independent committed transactions keep failed login attempts durable.

    PostgreSQL row locks serialize updates to a hashed key across workers.
    SQLite uses a write transaction for development/integration tests.
    """

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self.factory = factory

    @staticmethod
    def _key(key: str) -> str:
        return hashlib.sha256(key.encode()).hexdigest()

    @staticmethod
    async def _now(db: AsyncSession) -> float:
        sql = (
            "SELECT EXTRACT(EPOCH FROM clock_timestamp())"
            if db.get_bind().dialect.name == "postgresql"
            else "SELECT (julianday('now') - 2440587.5) * 86400.0"
        )
        return float(await db.scalar(text(sql)))

    async def cleanup(self) -> None:
        async with self.factory() as db, db.begin():
            now = await self._now(db)
            expired = (
                select(RateLimit.key)
                .where(RateLimit.expires_at <= now)
                .order_by(RateLimit.key)
                .limit(100)
                .with_for_update(skip_locked=True)
            )
            await db.execute(
                delete(RateLimit).where(RateLimit.key.in_(expired), RateLimit.expires_at <= now)
            )

    async def _apply(
        self,
        key: str,
        action: Literal["check", "failure", "success"],
        limit: int = 10,
        window: float = 60,
    ) -> None:
        retry = 0
        try:
            # Incremental cleanup bounds each cleanup operation and skips busy keys.
            if secrets.randbelow(100) == 0:
                await self.cleanup()
            async with self.factory() as db, db.begin():
                dialect = db.get_bind().dialect.name
                if dialect == "sqlite":
                    await db.execute(text("BEGIN IMMEDIATE"))
                insert = pg_insert if dialect == "postgresql" else sqlite_insert
                hashed = self._key(key)
                await db.execute(
                    insert(RateLimit)
                    .values(key=hashed)
                    .on_conflict_do_nothing(index_elements=["key"])
                )
                row = (
                    await db.scalars(
                        select(RateLimit).where(RateLimit.key == hashed).with_for_update()
                    )
                ).one()
                now = await self._now(db)
                if row.expires_at <= now:
                    row.hits = row.failures = 0
                    row.window_start = row.blocked_until = 0
                if action == "check":
                    if row.blocked_until > now:
                        retry = max(1, math.ceil(row.blocked_until - now))
                    else:
                        if now - row.window_start >= window:
                            row.window_start, row.hits = now, 0
                        if row.hits >= limit:
                            retry = max(1, math.ceil(row.window_start + window - now))
                        else:
                            row.hits += 1
                elif action == "failure":
                    row.failures += 1
                    if row.failures >= 5:
                        row.blocked_until = now + min(900, 2 ** min(row.failures, 10))
                else:
                    row.failures, row.blocked_until = 0, 0
                if not retry:
                    row.expires_at = now + max(1800, window)
        except SQLAlchemyError:
            raise HTTPException(503, "Request protection unavailable. Try again later.") from None
        if retry:
            raise HTTPException(
                429, "Too many attempts. Wait before retrying.", headers={"Retry-After": str(retry)}
            )

    async def check(self, key: str, limit: int = 10, window: float = 60) -> None:
        await self._apply(key, "check", limit, window)

    async def failure(self, key: str) -> None:
        await self._apply(key, "failure")

    async def success(self, key: str) -> None:
        await self._apply(key, "success")


limiter: MemoryRateLimiter | DatabaseRateLimiter = (
    DatabaseRateLimiter(SessionLocal)
    if settings.database_url.startswith("postgresql")
    else MemoryRateLimiter()
)


async def check(key: str, limit: int = 10, window: float = 60) -> None:
    if isinstance(limiter, DatabaseRateLimiter):
        await limiter.check(key, limit, window)
    else:
        limiter.check(key, limit, window)


async def failure(key: str) -> None:
    if isinstance(limiter, DatabaseRateLimiter):
        await limiter.failure(key)
    else:
        limiter.failure(key)


async def success(key: str) -> None:
    if isinstance(limiter, DatabaseRateLimiter):
        await limiter.success(key)
    else:
        limiter.success(key)
