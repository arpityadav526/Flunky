import asyncio
import os
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.core.rate_limit import DatabaseRateLimiter
from backend.models import RateLimit


@pytest.fixture(
    params=[
        "sqlite",
        pytest.param(
            "postgresql",
            marks=pytest.mark.skipif(
                not os.environ.get("FLUNKY_TEST_POSTGRES_URL"),
                reason="Temporary Postgres test URL not provided",
            ),
        ),
    ]
)
async def limiters(request, tmp_path):
    url = (
        os.environ["FLUNKY_TEST_POSTGRES_URL"]
        if request.param == "postgresql"
        else f"sqlite+aiosqlite:///{tmp_path / 'limits.db'}"
    )
    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.begin() as connection:
        await connection.run_sync(lambda conn: RateLimit.__table__.create(conn, checkfirst=True))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield DatabaseRateLimiter(factory), DatabaseRateLimiter(factory), factory, uuid4().hex
    finally:
        await engine.dispose()


async def test_shared_counts_and_concurrent_requests(limiters):
    first, second, _, key = limiters

    async def attempt(index):
        try:
            await (first if index % 2 else second).check(key, 5, 60)
            return 200
        except HTTPException as error:
            assert error.status_code == 429
            assert int(error.headers["Retry-After"]) >= 1
            return 429

    results = await asyncio.gather(*(attempt(i) for i in range(20)))
    assert results.count(200) == 5
    assert results.count(429) == 15


async def test_shared_login_lockout_reset_and_restart(limiters):
    first, second, factory, key = limiters
    for _ in range(5):
        await first.failure(key)
    with pytest.raises(HTTPException) as error:
        await second.check(key)
    assert error.value.status_code == 429
    await second.success(key)
    restarted = DatabaseRateLimiter(factory)
    await restarted.check(key)
    async with factory() as db:
        row = await db.get(RateLimit, first._key(key))
        assert row.failures == 0
        assert row.hits == 1
        assert key not in row.key


async def test_window_expiry_and_cleanup(limiters):
    first, _, factory, key = limiters
    await first.check(key, 1, 60)
    async with factory() as db, db.begin():
        row = await db.get(RateLimit, first._key(key))
        row.window_start = 0
    await first.check(key, 1, 60)
    async with factory() as db, db.begin():
        row = await db.get(RateLimit, first._key(key))
        row.expires_at = 0
    await first.failure(key)
    async with factory() as db, db.begin():
        row = await db.get(RateLimit, first._key(key))
        assert row.hits == 0 and row.failures == 1
        row.expires_at = 0
    await first.cleanup()
    async with factory() as db:
        assert await db.get(RateLimit, first._key(key)) is None


async def test_missing_limiter_table_fails_closed(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'missing.db'}")
    try:
        limiter = DatabaseRateLimiter(async_sessionmaker(engine))
        for action in (limiter.check, limiter.failure, limiter.success):
            with pytest.raises(HTTPException) as error:
                await action("private-account")
            assert error.value.status_code == 503
            assert "private-account" not in error.value.detail
    finally:
        await engine.dispose()


async def test_failed_auth_transaction_does_not_erase_limits(limiters):
    first, second, factory, key = limiters
    async with factory() as auth_session:
        await auth_session.execute(select(1))
        for _ in range(5):
            await first.failure(key)
        await auth_session.rollback()
    with pytest.raises(HTTPException) as error:
        await second.check(key)
    assert error.value.status_code == 429


async def test_auth_api_uses_shared_limits(client, limiters, monkeypatch):
    from backend.core import rate_limit

    first, second, _, key = limiters
    username = "user_" + key[:20]
    response = client.post(
        "/v1/register",
        json={
            "username": username,
            "email": username + "@example.com",
            "password": "correctpass123",
        },
    )
    assert response.status_code == 201
    monkeypatch.setattr(rate_limit, "limiter", first)
    for _ in range(5):
        assert (
            client.post(
                "/v1/login", data={"username": username, "password": "wrongpass"}
            ).status_code
            == 401
        )
    monkeypatch.setattr(rate_limit, "limiter", second)
    assert (
        client.post(
            "/v1/login", data={"username": username, "password": "correctpass123"}
        ).status_code
        == 429
    )
    await rate_limit.success("account:" + username)
    assert (
        client.post(
            "/v1/login", data={"username": username, "password": "correctpass123"}
        ).status_code
        == 200
    )
