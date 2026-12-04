"""Live PostgreSQL 16 + Redis 7 Phase 2 Integration Suite.

Requires Docker Desktop (`docker compose up -d`) running both PostgreSQL 16 (127.0.0.1:5432) and Redis 7 (127.0.0.1:6379).
Skips explicitly with a clear diagnostic message when local containers are not running — zero mocking.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import socket
import subprocess
import sys
import uuid

import httpx
import pytest
from redis.asyncio import Redis

from jebrex_api.core.config import Settings
from jebrex_api.core.database import build_async_engine, build_session_factory
from jebrex_api.core.redis_limiter import Redis7RuntimeStore
from jebrex_api.main import create_app
from jebrex_api.modules.auth.repository import SqlAlchemyAuthRepository
from jebrex_api.modules.auth.service import InMemoryEmailOutbox


LIVE_TEST_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://jebrex_dev:jebrex_local_dev_only_pw@127.0.0.1:5432/jebrex_test",
)
LIVE_TEST_REDIS_URL = os.getenv(
    "REDIS_URL",
    "redis://:jebrex_local_redis_dev_pw@127.0.0.1:6379/1",
)


def _are_pg_and_redis_reachable() -> bool:
    for port in (5432, 6379):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.6):
                pass
        except OSError:
            return False
    return True


pytestmark = pytest.mark.skipif(
    not _are_pg_and_redis_reachable(),
    reason="Live PostgreSQL 16 (5432) and Redis 7 (6379) are not running. Start Docker Desktop and run 'docker compose up -d'.",
)


@pytest.fixture(scope="module")
def migrated_pg_db() -> str:
    api_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["APP_ENV"] = "test"
    env["DATABASE_URL"] = LIVE_TEST_DB_URL
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(api_dir),
        env=env,
        check=True,
    )
    return LIVE_TEST_DB_URL


async def test_live_pg16_and_redis7_full_auth_welcome_grant_and_lua_ratelimit(migrated_pg_db: str) -> None:
    settings = Settings(
        app_env="test",
        database_url=migrated_pg_db,
        redis_url=LIVE_TEST_REDIS_URL,
    )
    engine = build_async_engine(settings)
    sf = build_session_factory(engine)
    redis_client = Redis.from_url(LIVE_TEST_REDIS_URL, decode_responses=False)
    outbox = InMemoryEmailOutbox()

    try:
        await redis_client.flushdb()
        app = create_app(
            settings,
            auth_repo=SqlAlchemyAuthRepository(sf),
            runtime_store=Redis7RuntimeStore(redis_client),
            email_outbox=outbox,
        )
        email = f"live-phase2-{uuid.uuid4().hex[:10]}@jebrex.local"
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": "LivePg16Password2026!", "display_name": "مستخدم حي"},
            )
            assert reg.status_code == 202
            tok = outbox.latest_token_for(email)
            assert tok is not None

            # Race 5 concurrent verify-email requests against real Redis Lua + PostgreSQL 16 FOR UPDATE
            ver_res = await asyncio.gather(
                *(client.post("/api/v1/auth/verify-email", json={"token": tok}) for _ in range(5))
            )
            ok = [r.json() for r in ver_res if r.status_code == 200]
            assert len(ok) == 1
            assert ok[0]["welcome_grant_awarded"] is True
            assert ok[0]["welcome_grant_micro"] == 75_000_000

            login = await client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": "LivePg16Password2026!"},
            )
            assert login.status_code == 200
            csrf = login.json()["csrf_token"]

            me = await client.get("/api/v1/users/me")
            assert me.status_code == 200
            assert me.json()["wallet"]["available_micro"] == 75_000_000

            out = await client.post(
                "/api/v1/auth/logout",
                headers={
                    "Origin": "https://localhost:3000",
                    "X-CSRF-Token": csrf,
                    "Content-Type": "application/json",
                },
                content=b"{}",
            )
            assert out.status_code == 200
    finally:
        await redis_client.aclose()
        await engine.dispose()
