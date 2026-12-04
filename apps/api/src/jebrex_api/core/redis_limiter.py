"""JEBREX AI Phase 2 — Redis 7 Atomic Lua Rate Limiting, Session Cache & One-Time Token Store.

Provides:
1. SLIDING_WINDOW_LUA: Exact sub-millisecond atomic ZSET sliding-window rate limiter in Redis 7
2. CONSUME_ONCE_LUA: Atomic single-consumption GET+DEL for 30-min email verification tokens
3. Clean RuntimeCoordinator protocol with Redis7Coordinator (production/dev) and InMemoryCoordinator (unit tests)
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import time
from typing import Any, Protocol
import uuid

from redis.asyncio import Redis


# Atomic Redis 7 Lua script: Sliding-window ZSET rate limiter
# KEYS[1] = rate limit key
# ARGV[1] = now_ms, ARGV[2] = window_ms, ARGV[3] = limit, ARGV[4] = member_id
SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
local min_score = now_ms - window_ms

redis.call('ZREMRANGEBYSCORE', key, '-inf', min_score)
local current = redis.call('ZCARD', key)

if current >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_ms = window_ms
    if oldest ~= nil and #oldest >= 2 then
        retry_ms = math.max(1, (tonumber(oldest[2]) + window_ms) - now_ms)
    end
    return {0, 0, retry_ms}
end

redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms)
return {1, limit - (current + 1), 0}
"""

# Atomic Redis 7 Lua script: One-time token consumption (email verification, nonce burn)
CONSUME_ONCE_LUA = """
local val = redis.call('GET', KEYS[1])
if val ~= false and val ~= nil then
    redis.call('DEL', KEYS[1])
    return val
end
return false
"""


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    allowed: bool
    remaining: int
    retry_after_ms: int


class AuthRuntimeStore(Protocol):
    async def check_rate_limit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision: ...

    async def store_one_time_token(self, namespace: str, token_hash: str, payload: str, ttl_seconds: int) -> None: ...

    async def consume_one_time_token(self, namespace: str, token_hash: str) -> str | None: ...

    async def cache_session(self, sid_hash: str, session_data: dict[str, Any], ttl_seconds: int) -> None: ...

    async def get_cached_session(self, sid_hash: str) -> dict[str, Any] | None: ...

    async def evict_session(self, sid_hash: str) -> None: ...

    async def evict_sessions(self, sid_hashes: list[str]) -> None: ...


class Redis7RuntimeStore:
    """Production & Docker Desktop runtime store backed by Redis 7 + atomic Lua scripts."""

    def __init__(self, redis_client: Redis) -> None:
        self._redis = redis_client
        self._sliding_window_script = self._redis.register_script(SLIDING_WINDOW_LUA)
        self._consume_once_script = self._redis.register_script(CONSUME_ONCE_LUA)

    async def check_rate_limit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision:
        now_ms = int(time.time() * 1000)
        window_ms = int(window_seconds * 1000)
        member = f"{now_ms}:{uuid.uuid4().hex[:12]}"
        res = await self._sliding_window_script(
            keys=[f"jebrex:rl:{key}"],
            args=[now_ms, window_ms, limit, member],
        )
        return RateLimitDecision(
            allowed=bool(int(res[0])),
            remaining=int(res[1]),
            retry_after_ms=int(res[2]),
        )

    async def store_one_time_token(self, namespace: str, token_hash: str, payload: str, ttl_seconds: int) -> None:
        await self._redis.set(f"jebrex:ott:{namespace}:{token_hash}", payload, ex=ttl_seconds)

    async def consume_one_time_token(self, namespace: str, token_hash: str) -> str | None:
        raw = await self._consume_once_script(keys=[f"jebrex:ott:{namespace}:{token_hash}"])
        if raw is None or raw is False:
            return None
        return raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)

    async def cache_session(self, sid_hash: str, session_data: dict[str, Any], ttl_seconds: int) -> None:
        await self._redis.set(
            f"jebrex:sess:{sid_hash}",
            json.dumps(session_data, separators=(",", ":")),
            ex=ttl_seconds,
        )

    async def get_cached_session(self, sid_hash: str) -> dict[str, Any] | None:
        raw = await self._redis.get(f"jebrex:sess:{sid_hash}")
        if not raw:
            return None
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
        return json.loads(text)

    async def evict_session(self, sid_hash: str) -> None:
        await self._redis.delete(f"jebrex:sess:{sid_hash}")

    async def evict_sessions(self, sid_hashes: list[str]) -> None:
        if sid_hashes:
            await self._redis.delete(*(f"jebrex:sess:{h}" for h in sid_hashes))


class InMemoryTestRuntimeStore:
    """Strictly for APP_ENV=test unit/concurrency tests when local Docker Redis 7 is not running."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._windows: dict[str, list[int]] = {}
        self._tokens: dict[str, tuple[str, float]] = {}
        self._sessions: dict[str, tuple[str, float]] = {}

    async def check_rate_limit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision:
        async with self._lock:
            now_ms = int(time.time() * 1000)
            window_ms = int(window_seconds * 1000)
            cutoff = now_ms - window_ms
            bucket = [t for t in self._windows.get(key, []) if t > cutoff]
            if len(bucket) >= limit:
                self._windows[key] = bucket
                retry_ms = max(1, (bucket[0] + window_ms) - now_ms)
                return RateLimitDecision(allowed=False, remaining=0, retry_after_ms=retry_ms)
            bucket.append(now_ms)
            self._windows[key] = bucket
            return RateLimitDecision(allowed=True, remaining=limit - len(bucket), retry_after_ms=0)

    async def store_one_time_token(self, namespace: str, token_hash: str, payload: str, ttl_seconds: int) -> None:
        async with self._lock:
            self._tokens[f"{namespace}:{token_hash}"] = (payload, time.monotonic() + ttl_seconds)

    async def consume_one_time_token(self, namespace: str, token_hash: str) -> str | None:
        async with self._lock:
            entry = self._tokens.pop(f"{namespace}:{token_hash}", None)
            if entry is None:
                return None
            payload, exp = entry
            if time.monotonic() > exp:
                return None
            return payload

    async def cache_session(self, sid_hash: str, session_data: dict[str, Any], ttl_seconds: int) -> None:
        async with self._lock:
            self._sessions[sid_hash] = (json.dumps(session_data), time.monotonic() + ttl_seconds)

    async def get_cached_session(self, sid_hash: str) -> dict[str, Any] | None:
        async with self._lock:
            entry = self._sessions.get(sid_hash)
            if entry is None:
                return None
            raw, exp = entry
            if time.monotonic() > exp:
                self._sessions.pop(sid_hash, None)
                return None
            return json.loads(raw)

    async def evict_session(self, sid_hash: str) -> None:
        async with self._lock:
            self._sessions.pop(sid_hash, None)

    async def evict_sessions(self, sid_hashes: list[str]) -> None:
        async with self._lock:
            for h in sid_hashes:
                self._sessions.pop(h, None)
