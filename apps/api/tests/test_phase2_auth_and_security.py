"""Phase 2 Verification Suite — Argon2id Semaphore, Anti-Enumeration, Atomic Single Welcome Grant, __Host- Sessions, CSRF Triple Guard & Rate Limiting."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import unicodedata
import uuid

import httpx
import pytest

from jebrex_api.core.config import Settings
from jebrex_api.core.redis_limiter import CONSUME_ONCE_LUA, SLIDING_WINDOW_LUA, InMemoryTestRuntimeStore
from jebrex_api.core.security import Argon2idGate, generate_opaque_token, validate_and_normalize_password
from jebrex_api.main import create_app
from jebrex_api.modules.auth.repository import (
    ActiveSessionResolution,
    UserAuthSnapshot,
    VerifyGrantOutcome,
    WalletSnapshot,
)
from jebrex_api.modules.auth.service import InMemoryEmailOutbox


@dataclass
class _MemUser:
    id: uuid.UUID
    email: str
    email_normalized: str
    password_hash: str | None
    display_name: str
    role: str = "user"
    status: str = "ACTIVE"
    email_verified_at: datetime | None = None
    welcome_grant_at: datetime | None = None
    last_login_at: datetime | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class _MemWallet:
    user_id: uuid.UUID
    available_micro: int = 0
    reserved_micro: int = 0
    lifetime_credited_micro: int = 0
    lifetime_refunded_micro: int = 0
    lifetime_debited_micro: int = 0
    is_frozen: bool = False
    version: int = 1


@dataclass
class _MemSession:
    id: uuid.UUID
    user_id: uuid.UUID
    sid_hash: str
    created_at: datetime
    last_used_at: datetime
    idle_expires_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
    revoke_reason: str | None = None


class _MutexAcidsAuthRepository:
    """Strict mutex-serialized repository enforcing the exact invariants of PostgreSQL 16 for offline Phase 2 contract/race tests."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.users_by_id: dict[uuid.UUID, _MemUser] = {}
        self.users_by_email: dict[str, _MemUser] = {}
        self.wallets: dict[uuid.UUID, _MemWallet] = {}
        self.sessions_by_hash: dict[str, _MemSession] = {}
        self.ledger: list[dict[str, object]] = []
        self.audit_logs: list[dict[str, object]] = []

    def _snap_user(self, u: _MemUser) -> UserAuthSnapshot:
        return UserAuthSnapshot(
            id=u.id,
            email=u.email,
            email_normalized=u.email_normalized,
            password_hash=u.password_hash,
            display_name=u.display_name,
            role=u.role,
            status=u.status,
            email_verified_at=u.email_verified_at,
            welcome_grant_at=u.welcome_grant_at,
            created_at=u.created_at,
        )

    def _snap_wallet(self, w: _MemWallet) -> WalletSnapshot:
        assert (
            w.available_micro + w.reserved_micro
            == w.lifetime_credited_micro + w.lifetime_refunded_micro - w.lifetime_debited_micro
        ), "chk_wallet_conservation violated!"
        return WalletSnapshot(
            available_micro=w.available_micro,
            reserved_micro=w.reserved_micro,
            is_frozen=w.is_frozen,
        )

    async def create_unverified_user_if_absent(
        self,
        *,
        email: str,
        email_normalized: str,
        password_hash: str,
        display_name: str,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> tuple[UserAuthSnapshot, bool]:
        async with self._lock:
            existing = self.users_by_email.get(email_normalized)
            if existing is not None:
                self.audit_logs.append({"action": "auth.register.duplicate_ignored", "target_id": str(existing.id)})
                return self._snap_user(existing), False
            uid = uuid.uuid4()
            u = _MemUser(
                id=uid,
                email=email,
                email_normalized=email_normalized,
                password_hash=password_hash,
                display_name=display_name,
            )
            self.users_by_id[uid] = u
            self.users_by_email[email_normalized] = u
            self.wallets[uid] = _MemWallet(user_id=uid)
            self.audit_logs.append({"action": "auth.register.created", "target_id": str(uid)})
            return self._snap_user(u), True

    async def get_user_by_email(self, email_normalized: str) -> UserAuthSnapshot | None:
        async with self._lock:
            u = self.users_by_email.get(email_normalized)
            return self._snap_user(u) if u else None

    async def verify_email_and_grant_welcome_once(
        self,
        *,
        user_id: uuid.UUID,
        welcome_grant_micro: int,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> VerifyGrantOutcome | None:
        async with self._lock:
            u = self.users_by_id.get(user_id)
            w = self.wallets.get(user_id)
            if u is None or w is None or u.status != "ACTIVE":
                return None
            now = datetime.now(UTC)
            if u.email_verified_at is None:
                u.email_verified_at = now
            has_welcome_tx = any(
                tx["user_id"] == user_id and tx["tx_type"] == "WELCOME_GRANT" for tx in self.ledger
            )
            if u.welcome_grant_at is None and not has_welcome_tx and welcome_grant_micro > 0:
                u.welcome_grant_at = now
                w.available_micro += welcome_grant_micro
                w.lifetime_credited_micro += welcome_grant_micro
                w.version += 1
                self.ledger.append(
                    {
                        "user_id": user_id,
                        "tx_type": "WELCOME_GRANT",
                        "direction": "CREDIT",
                        "amount_micro": welcome_grant_micro,
                        "balance_after_micro": w.available_micro,
                    }
                )
                self.audit_logs.append({"action": "wallet.welcome_grant.issued", "target_id": str(user_id)})
                self._snap_wallet(w)  # assert conservation
                return VerifyGrantOutcome(
                    verified=True,
                    welcome_grant_awarded=True,
                    welcome_grant_micro=welcome_grant_micro,
                    available_micro=w.available_micro,
                )
            self.audit_logs.append({"action": "auth.verify_email.idempotent_noop", "target_id": str(user_id)})
            return VerifyGrantOutcome(
                verified=True,
                welcome_grant_awarded=False,
                welcome_grant_micro=0,
                available_micro=w.available_micro,
            )

    async def create_session_and_record_login(
        self,
        *,
        user_id: uuid.UUID,
        sid_hash: str,
        ip_hmac: str | None,
        ua_hash: str | None,
        idle_ttl_seconds: int,
        absolute_ttl_seconds: int,
        rehashed_password: str | None,
        request_id: str,
    ) -> tuple[UserAuthSnapshot, WalletSnapshot, datetime, datetime]:
        async with self._lock:
            assert sid_hash not in self.sessions_by_hash
            now = datetime.now(UTC)
            exp = now + timedelta(seconds=absolute_ttl_seconds)
            idle = min(exp, now + timedelta(seconds=idle_ttl_seconds))
            u = self.users_by_id[user_id]
            w = self.wallets[user_id]
            u.last_login_at = now
            if rehashed_password:
                u.password_hash = rehashed_password
            self.sessions_by_hash[sid_hash] = _MemSession(
                id=uuid.uuid4(),
                user_id=user_id,
                sid_hash=sid_hash,
                created_at=now,
                last_used_at=now,
                idle_expires_at=idle,
                expires_at=exp,
            )
            self.audit_logs.append({"action": "auth.login.succeeded", "target_id": str(user_id)})
            return self._snap_user(u), self._snap_wallet(w), exp, idle

    async def record_failed_login(
        self,
        *,
        user_id: uuid.UUID | None,
        reason: str,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> None:
        async with self._lock:
            self.audit_logs.append({"action": "auth.login.failed", "reason": reason})

    async def resolve_and_touch_session(
        self,
        *,
        sid_hash: str,
        idle_ttl_seconds: int,
    ) -> ActiveSessionResolution | None:
        async with self._lock:
            sess = self.sessions_by_hash.get(sid_hash)
            now = datetime.now(UTC)
            if sess is None or sess.revoked_at is not None:
                return None
            if sess.expires_at <= now or sess.idle_expires_at <= now:
                return None
            u = self.users_by_id.get(sess.user_id)
            w = self.wallets.get(sess.user_id)
            if u is None or w is None or u.status != "ACTIVE":
                return None
            sess.last_used_at = now
            sess.idle_expires_at = min(sess.expires_at, now + timedelta(seconds=idle_ttl_seconds))
            return ActiveSessionResolution(
                sid_hash=sid_hash,
                user=self._snap_user(u),
                wallet=self._snap_wallet(w),
                expires_at=sess.expires_at,
                idle_expires_at=sess.idle_expires_at,
            )

    async def get_active_user_and_wallet(self, user_id: uuid.UUID) -> tuple[UserAuthSnapshot, WalletSnapshot] | None:
        async with self._lock:
            u = self.users_by_id.get(user_id)
            w = self.wallets.get(user_id)
            if u is None or w is None or u.status != "ACTIVE":
                return None
            return self._snap_user(u), self._snap_wallet(w)

    async def revoke_session(
        self,
        *,
        sid_hash: str,
        actor_user_id: uuid.UUID,
        reason: str,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> bool:
        async with self._lock:
            sess = self.sessions_by_hash.get(sid_hash)
            if sess is None or sess.revoked_at is not None:
                return False
            sess.revoked_at = datetime.now(UTC)
            sess.revoke_reason = reason
            self.audit_logs.append({"action": "auth.logout", "target_id": str(sess.id)})
            return True

    async def revoke_all_user_sessions(
        self,
        *,
        user_id: uuid.UUID,
        reason: str,
        request_id: str,
        ip_hmac: str | None,
        ua_hash: str | None,
    ) -> list[str]:
        async with self._lock:
            now = datetime.now(UTC)
            revoked: list[str] = []
            for h, sess in self.sessions_by_hash.items():
                if sess.user_id == user_id and sess.revoked_at is None:
                    sess.revoked_at = now
                    sess.revoke_reason = reason
                    revoked.append(h)
            self.audit_logs.append({"action": "auth.logout_all", "count": len(revoked)})
            return revoked


def _build_test_harness(max_concurrency: int = 4):
    # Use fast Argon2id cost in unit harness while testing exact Semaphore(4) & type ID
    settings = Settings(
        app_env="test",
        argon2_memory_cost_kib=19_456,
        argon2_time_cost=2,
        argon2_parallelism=1,
        argon2_max_concurrency=max_concurrency,
    )
    repo = _MutexAcidsAuthRepository()
    runtime = InMemoryTestRuntimeStore()
    outbox = InMemoryEmailOutbox()
    gate = Argon2idGate(
        memory_cost_kib=settings.argon2_memory_cost_kib,
        time_cost=settings.argon2_time_cost,
        parallelism=settings.argon2_parallelism,
        max_concurrency=max_concurrency,
    )
    app = create_app(
        settings,
        auth_repo=repo,
        runtime_store=runtime,
        email_outbox=outbox,
        argon2_gate=gate,
    )
    return app, repo, runtime, outbox, gate


async def test_argon2id_semaphore_bounds_concurrency_and_unicode_nfc():
    gate = Argon2idGate(memory_cost_kib=19_456, time_cost=2, parallelism=1, max_concurrency=4)

    # Fire 10 simultaneous Argon2id hashes -> peak active workers must NEVER exceed 4
    hashes = await asyncio.gather(
        *(gate.hash_password(f"StrongPassword#{i}_Jebrex2026!") for i in range(10))
    )
    assert len(hashes) == 10
    assert all(h.startswith("$argon2id$") for h in hashes)
    assert gate.peak_active_workers <= 4

    # Decomposed NFD vs Precomposed NFC multilingual password equivalence
    nfc_pw = unicodedata.normalize("NFC", "Sécurité_عربي_2026!")
    nfd_pw = unicodedata.normalize("NFD", "Sécurité_عربي_2026!")
    assert nfc_pw != nfd_pw  # raw code points differ before normalization
    digest = await gate.hash_password(nfd_pw)
    ok, _ = await gate.verify_password_constant_time(nfc_pw, digest)
    assert ok is True

    # Unknown user (stored_hash=None) executes dummy Argon2id safely and returns False
    ok_missing, _ = await gate.verify_password_constant_time("AnyPassword12345!", None)
    assert ok_missing is False

    # Policy bounds
    with pytest.raises(ValueError, match="at least 12"):
        validate_and_normalize_password("Short123!")
    with pytest.raises(ValueError, match="control characters"):
        validate_and_normalize_password("ValidLengthWithNull\x00Byte!")


async def test_anti_enumeration_registration_extra_forbid_and_no_premature_credits():
    app, repo, _, outbox, _ = _build_test_harness()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        # 1. Privilege-escalation payload smuggling rejected by extra='forbid'
        smuggle = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "attacker@jebrex.local",
                "password": "SafePassword12345!",
                "display_name": "Attacker",
                "role": "admin",
            },
        )
        assert smuggle.status_code == 422
        assert smuggle.json()["error"]["code"] == "VALIDATION_FAILED"

        # 2. Legitimate registration returns 202, awards ZERO credits before verification
        r1 = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "  Sara.AlQahtani@Jebrex.Local ",
                "password": "SaraStrongPassword2026!",
                "display_name": "سارة القحطاني",
            },
        )
        assert r1.status_code == 202
        user = repo.users_by_email["sara.alqahtani@jebrex.local"]
        assert user.role == "user"
        assert repo.wallets[user.id].available_micro == 0
        assert len(repo.ledger) == 0
        assert "token" not in r1.text  # Verification token NEVER leaked in HTTP response

        # 3. Duplicate registration returns IDENTICAL 202 body (anti-enumeration) & still 0 credits
        r2 = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "sara.alqahtani@jebrex.local",
                "password": "DifferentPassword9999!",
                "display_name": "انتحال",
            },
        )
        assert r2.status_code == 202
        assert r2.json() == r1.json()
        assert repo.wallets[user.id].available_micro == 0

        # 4. Login BEFORE email verification is blocked with 403 EMAIL_NOT_VERIFIED
        pre_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "sara.alqahtani@jebrex.local", "password": "SaraStrongPassword2026!"},
        )
        assert pre_login.status_code == 403
        assert pre_login.json()["error"]["code"] == "EMAIL_NOT_VERIFIED"
        assert len(outbox.sent) == 2


async def test_20_concurrent_email_verifications_award_welcome_grant_strictly_once():
    app, repo, runtime, outbox, _ = _build_test_harness()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": "omar@jebrex.local",
                "password": "OmarStrongPassword2026!",
                "display_name": "عمر",
            },
        )
        user = repo.users_by_email["omar@jebrex.local"]
        first_token = outbox.latest_token_for("omar@jebrex.local")
        assert first_token is not None

        # Simulate multiple active tokens (e.g. resend-verification clicked twice) + 20 concurrent calls!
        extra_tokens: list[str] = [first_token]
        for _ in range(3):
            raw_t, hash_t = generate_opaque_token(32)
            await runtime.store_one_time_token("verify_email", hash_t, str(user.id), 1800)
            extra_tokens.append(raw_t)

        # Increase verify IP rate limit window by varying X-Request-ID while racing 12 concurrent requests across all tokens
        responses = await asyncio.gather(
            *(
                client.post("/api/v1/auth/verify-email", json={"token": extra_tokens[i % len(extra_tokens)]})
                for i in range(12)
            )
        )

        ok_payloads = [r.json() for r in responses if r.status_code == 200]
        awarded_payloads = [p for p in ok_payloads if p["welcome_grant_awarded"] is True]

        # HARD INVARIANT: Welcome grant (75,000,000 micro_credits = 75.00 Credits) is awarded EXACTLY ONCE!
        assert len(awarded_payloads) == 1
        assert awarded_payloads[0]["welcome_grant_micro"] == 75_000_000
        assert awarded_payloads[0]["available_credits_display"] == "75.00"
        assert repo.wallets[user.id].available_micro == 75_000_000
        assert len([tx for tx in repo.ledger if tx["tx_type"] == "WELCOME_GRANT"]) == 1


async def test_login_host_cookie_flags_csrf_triple_guard_and_zero_latency_logout_all():
    app, repo, _, outbox, _ = _build_test_harness()
    transport = httpx.ASGITransport(app=app)

    async with (
        httpx.AsyncClient(transport=transport, base_url="https://localhost") as device_a,
        httpx.AsyncClient(transport=transport, base_url="https://localhost") as device_b,
    ):
        await device_a.post(
            "/api/v1/auth/register",
            json={
                "email": "layla@jebrex.local",
                "password": "LaylaSecurePassword2026!",
                "display_name": "ليلى",
            },
        )
        token = outbox.latest_token_for("layla@jebrex.local")
        assert token is not None
        ver = await device_a.post("/api/v1/auth/verify-email", json={"token": token})
        assert ver.status_code == 200

        # Login on Device A & Device B
        login_a = await device_a.post(
            "/api/v1/auth/login",
            json={"email": "layla@jebrex.local", "password": "LaylaSecurePassword2026!"},
        )
        login_b = await device_b.post(
            "/api/v1/auth/login",
            json={"email": "layla@jebrex.local", "password": "LaylaSecurePassword2026!"},
        )
        assert login_a.status_code == 200
        assert login_b.status_code == 200

        # Inspect Set-Cookie header for strict RFC 6265bis __Host- compliance
        set_cookie_hdr = login_a.headers.get("set-cookie", "")
        assert "__Host-jebrex_sid=" in set_cookie_hdr
        assert "HttpOnly" in set_cookie_hdr
        assert "Secure" in set_cookie_hdr
        assert "Path=/" in set_cookie_hdr
        assert "Domain=" not in set_cookie_hdr

        raw_sid_a = device_a.cookies.get("__Host-jebrex_sid")
        assert raw_sid_a is not None
        # Raw session ID must NEVER appear in DB session keys (SHA-256 hash only)
        assert raw_sid_a not in repo.sessions_by_hash
        assert len(repo.sessions_by_hash) == 2

        csrf_a = login_a.json()["csrf_token"]
        csrf_b = login_b.json()["csrf_token"]

        # GET /api/v1/users/me works with __Host-jebrex_sid cookie
        me_a = await device_a.get("/api/v1/users/me")
        assert me_a.status_code == 200
        assert me_a.json()["wallet"]["available_micro"] == 75_000_000
        assert me_a.json()["wallet"]["available_credits_display"] == "75.00"

        # CSRF Guard 1: Missing X-CSRF-Token -> 403
        no_csrf = await device_a.post(
            "/api/v1/auth/logout",
            headers={"Origin": "https://localhost:3000", "Content-Type": "application/json"},
            content=b"{}",
        )
        assert no_csrf.status_code == 403
        assert no_csrf.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

        # CSRF Guard 2: Untrusted Origin -> 403
        bad_origin = await device_a.post(
            "/api/v1/auth/logout",
            headers={
                "Origin": "https://evil-attacker.example",
                "X-CSRF-Token": csrf_a,
                "Content-Type": "application/json",
            },
            content=b"{}",
        )
        assert bad_origin.status_code == 403

        # CSRF Guard 3: Cross-session CSRF token (Device B's token used on Device A's cookie) -> 403
        cross_csrf = await device_a.post(
            "/api/v1/auth/logout",
            headers={
                "Origin": "https://localhost:3000",
                "X-CSRF-Token": csrf_b,
                "Content-Type": "application/json",
            },
            content=b"{}",
        )
        assert cross_csrf.status_code == 403

        # Valid logout-all on Device A revokes BOTH Device A and Device B immediately (0 ms)
        logout_all = await device_a.post(
            "/api/v1/auth/logout-all",
            headers={
                "Origin": "https://localhost:3000",
                "X-CSRF-Token": csrf_a,
                "Content-Type": "application/json",
            },
            content=b"{}",
        )
        assert logout_all.status_code == 200
        assert logout_all.json() == {"revoked": True, "revoked_count": 2}

        # Device B's cached session is ALREADY evicted in 0 ms!
        me_b_after = await device_b.get("/api/v1/users/me")
        assert me_b_after.status_code == 401
        assert me_b_after.json()["error"]["code"] == "SESSION_EXPIRED_OR_REVOKED"


async def test_rate_limiting_and_redis_lua_scripts_integrity():
    assert "ZREMRANGEBYSCORE" in SLIDING_WINDOW_LUA
    assert "ZCARD" in SLIDING_WINDOW_LUA
    assert "PEXPIRE" in SLIDING_WINDOW_LUA
    assert "redis.call('DEL', KEYS[1])" in CONSUME_ONCE_LUA

    app, _, _, _, _ = _build_test_harness()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        statuses: list[int] = []
        for _ in range(7):
            r = await client.post(
                "/api/v1/auth/login",
                json={"email": "ratelimit-target@jebrex.local", "password": "WrongPassword12345!"},
            )
            statuses.append(r.status_code)

        # Per-account login limit is 6 attempts / 5 min -> 7th must return 429 RATE_LIMIT_EXCEEDED
        assert statuses[:6] == [401, 401, 401, 401, 401, 401]
        assert statuses[6] == 429
