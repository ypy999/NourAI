"""JEBREX AI Phase 2 — Defense-in-Depth Auth & Session Cryptography.

Implements:
1. Unicode NFC password normalization & policy validation (12..128 chars, zero control chars)
2. Email normalization (NFKC + lowercase + anti-header-injection validation)
3. Argon2id password hashing guarded by asyncio.Semaphore(4) + constant-time dummy verification
4. Opaque 256-bit session tokens (__Host-jebrex_sid) stored strictly as SHA-256 hashes
5. Session-bound CSRF HMAC tokens + Triple CSRF verification (Origin + Content-Type + HMAC)
6. Privacy-preserving IP HMAC and User-Agent SHA-256 digests
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
import secrets
import time
import unicodedata

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError


_EMAIL_RE = re.compile(r"^[^@\s\r\n<>]+@[^@\s\r\n<>]+\.[^@\s\r\n<>]{2,}$")


def normalize_email(raw_email: str) -> str:
    """Normalize email with NFKC + strip + lowercase and reject malformed/header-injected inputs."""
    if not isinstance(raw_email, str):
        raise ValueError("Invalid email address")
    cleaned = unicodedata.normalize("NFKC", raw_email).strip().lower()
    if len(cleaned) < 5 or len(cleaned) > 320 or not _EMAIL_RE.match(cleaned):
        raise ValueError("Invalid email address format")
    return cleaned


def validate_and_normalize_password(raw_password: str) -> str:
    """Normalize password to Unicode NFC and enforce 12..128 char policy without control characters."""
    if not isinstance(raw_password, str):
        raise ValueError("Password must be a string")
    normalized = unicodedata.normalize("NFC", raw_password)
    if len(normalized) < 12:
        raise ValueError("Password must be at least 12 characters long")
    if len(normalized) > 128:
        raise ValueError("Password must not exceed 128 characters")
    for ch in normalized:
        if unicodedata.category(ch) == "Cc":
            raise ValueError("Password must not contain control characters")
    return normalized


def generate_opaque_token(num_bytes: int = 32) -> tuple[str, str]:
    """Generate a URL-safe 256-bit opaque token and its hex SHA-256 digest."""
    raw = secrets.token_urlsafe(num_bytes)
    return raw, hash_opaque_token(raw)


def hash_opaque_token(raw_token: str) -> str:
    """Return lowercase 64-char SHA-256 hex digest of an opaque session or verification token."""
    return hashlib.sha256(raw_token.encode("ascii", errors="strict")).hexdigest()


def compute_ip_hmac(client_ip: str | None, secret: str) -> str | None:
    if not client_ip:
        return None
    return hmac.new(secret.encode("utf-8"), client_ip.strip().encode("utf-8"), hashlib.sha256).hexdigest()


def compute_ua_hash(user_agent: str | None) -> str | None:
    if not user_agent:
        return None
    return hashlib.sha256(user_agent.strip()[:512].encode("utf-8")).hexdigest()


class Argon2idGate:
    """Bounded-concurrency Argon2id password hasher with constant-time anti-enumeration verification."""

    def __init__(
        self,
        *,
        memory_cost_kib: int = 65_536,
        time_cost: int = 3,
        parallelism: int = 2,
        max_concurrency: int = 4,
    ) -> None:
        self._ph = PasswordHasher(
            time_cost=time_cost,
            memory_cost=memory_cost_kib,
            parallelism=parallelism,
            hash_len=32,
            salt_len=16,
            type=Type.ID,
        )
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._max_concurrency = max_concurrency
        self._active_workers = 0
        self.peak_active_workers = 0
        # Precompute a real Argon2id hash with identical cost parameters to equalize timing on unknown emails
        self._dummy_hash: str = self._ph.hash("jebrex_constant_time_dummy_secret_password_2026!")

    @property
    def max_concurrency(self) -> int:
        return self._max_concurrency

    async def hash_password(self, raw_password: str) -> str:
        nfc = validate_and_normalize_password(raw_password)
        async with self._semaphore:
            self._active_workers += 1
            if self._active_workers > self.peak_active_workers:
                self.peak_active_workers = self._active_workers
            try:
                return await asyncio.to_thread(self._ph.hash, nfc)
            finally:
                self._active_workers -= 1

    async def verify_password_constant_time(
        self,
        raw_password: str,
        stored_hash: str | None,
    ) -> tuple[bool, str | None]:
        """Verify password in bounded worker pool; always executes Argon2id even when stored_hash is None."""
        nfc = unicodedata.normalize("NFC", raw_password or "")[:256]
        target_hash = stored_hash if stored_hash else self._dummy_hash

        def _verify_sync() -> tuple[bool, str | None]:
            try:
                self._ph.verify(target_hash, nfc)
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                return False, None
            if stored_hash is None:
                return False, None
            if self._ph.check_needs_rehash(stored_hash):
                return True, self._ph.hash(nfc)
            return True, None

        async with self._semaphore:
            self._active_workers += 1
            if self._active_workers > self.peak_active_workers:
                self.peak_active_workers = self._active_workers
            try:
                return await asyncio.to_thread(_verify_sync)
            finally:
                self._active_workers -= 1


class CSRFProtector:
    """Session-bound HMAC CSRF token issuer and Triple-Defense verifier."""

    def __init__(self, *, secret: str, allowed_origins: tuple[str, ...], max_age_seconds: int = 604_800) -> None:
        self._secret = secret.encode("utf-8")
        self._allowed_origins = set(allowed_origins)
        self._max_age_seconds = max_age_seconds

    def issue_token(self, sid_hash: str, *, now_ts: int | None = None) -> str:
        ts = int(time.time()) if now_ts is None else int(now_ts)
        nonce = secrets.token_hex(16)
        sig = self._sign(sid_hash=sid_hash, timestamp=ts, nonce=nonce)
        return f"{ts}.{nonce}.{sig}"

    def verify_request(
        self,
        *,
        sid_hash: str,
        csrf_token: str | None,
        origin: str | None,
        content_type: str | None,
        require_json_content_type: bool = True,
        now_ts: int | None = None,
    ) -> bool:
        # Defense 1: Strict Origin check whenever Origin header is sent by browser
        if origin:
            if origin.strip() not in self._allowed_origins:
                return False

        # Defense 2: Disallow HTML form Content-Types on JSON APIs
        if require_json_content_type:
            ct = (content_type or "").split(";", 1)[0].strip().lower()
            if ct != "application/json":
                return False

        # Defense 3: Constant-time HMAC verification bound to caller's active sid_hash
        if not csrf_token:
            return False
        parts = csrf_token.strip().split(".")
        if len(parts) != 3:
            return False
        ts_str, nonce, provided_sig = parts
        if not ts_str.isdigit() or len(nonce) < 16 or len(provided_sig) != 64:
            return False
        ts = int(ts_str)
        current = int(time.time()) if now_ts is None else int(now_ts)
        if current - ts > self._max_age_seconds or ts - current > 60:
            return False
        expected_sig = self._sign(sid_hash=sid_hash, timestamp=ts, nonce=nonce)
        return hmac.compare_digest(provided_sig, expected_sig)

    def _sign(self, *, sid_hash: str, timestamp: int, nonce: str) -> str:
        msg = f"{sid_hash}:{timestamp}:{nonce}".encode("ascii")
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()
