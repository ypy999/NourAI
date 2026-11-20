"""PHASE 19 & 20 — Hardened Secure AI Gateway (Firebase Auth, Persistent SQLite Quotas, Cost Governance & Redaction)."""
from __future__ import annotations

import base64
from contextlib import closing
from dataclasses import dataclass, field
import datetime
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any, Callable, Protocol
import urllib.error
import urllib.request

from nourai.orchestrator import (
    contains_sensitive_secret,
    redact_secrets,
    sanitize_untrusted_text,
)


# ============================================================================
# C1 — FIREBASE AUTHENTICATION VERIFIER INTERFACE & IMPLEMENTATIONS
# ============================================================================


class AuthVerificationError(ValueError):
    """Raised when a Firebase ID Token fails verification."""


class AuthVerifierProtocol(Protocol):
    def verify_id_token(self, token: str) -> dict[str, Any]:
        """Verify token signature, exp, aud, iss and return verified claims with 'uid' and 'sub'."""
        ...


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(seg: str) -> bytes:
    pad = "=" * ((4 - (len(seg) % 4)) % 4)
    return base64.urlsafe_b64decode((seg + pad).encode("ascii"))


class FirebaseIDTokenVerifier:
    """
    Production Firebase ID Token Verifier for project 'ypyai-95ca7'.
    - Validates 3-segment JWT format, Audience (aud), Issuer (iss), Expiration (exp), Issued-At (iat), and non-empty Subject (sub/uid).
    - Uses google-auth / firebase_admin if installed in the environment, or an explicit HS256/RS256 key verifier if configured.
    - Never accepts unsigned, malformed, expired, wrong-audience, or wrong-issuer tokens.
    """

    def __init__(
        self,
        *,
        project_id: str | None = None,
        hs256_secret: str | None = None,
        clock_skew_seconds: int = 30,
    ) -> None:
        self.project_id = (project_id or os.environ.get("FIREBASE_PROJECT_ID") or "ypyai-95ca7").strip()
        self.expected_issuer = f"https://securetoken.google.com/{self.project_id}"
        self.clock_skew_seconds = int(clock_skew_seconds)
        self._hs256_secret = (hs256_secret or os.environ.get("FIREBASE_TEST_HS256_SECRET") or "").encode("utf-8")

    def verify_id_token(self, token: str) -> dict[str, Any]:
        raw = (token or "").strip()
        if raw.lower().startswith("bearer "):
            raw = raw[7:].strip()
        if not raw or raw == "local-browser-session":
            raise AuthVerificationError("missing_or_anonymous_placeholder_token")

        parts = raw.split(".")
        if len(parts) != 3:
            raise AuthVerificationError("invalid_jwt_structure")

        header_b64, payload_b64, sig_b64 = parts
        if not header_b64 or not payload_b64 or not sig_b64:
            raise AuthVerificationError("empty_jwt_segment")

        try:
            header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
            claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        except Exception as exc:
            raise AuthVerificationError("malformed_jwt_json") from exc

        alg = str(header.get("alg", "")).upper()
        if alg in ("NONE", ""):
            raise AuthVerificationError("unsupported_jwt_alg")

        # Cryptographic signature verification
        if alg == "HS256":
            if not self._hs256_secret:
                raise AuthVerificationError("hs256_verifier_secret_not_configured")
            signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
            expected_sig = _b64url_encode(hmac.new(self._hs256_secret, signing_input, hashlib.sha256).digest())
            if not hmac.compare_digest(sig_b64, expected_sig):
                raise AuthVerificationError("invalid_jwt_signature")
        elif alg == "RS256":
            try:
                from google.auth.transport import requests as google_requests  # type: ignore
                from google.oauth2 import id_token as google_id_token  # type: ignore

                verified = google_id_token.verify_firebase_token(
                    raw,
                    google_requests.Request(),
                    audience=self.project_id,
                )
                if not verified:
                    raise AuthVerificationError("google_auth_rejected_token")
                claims = dict(verified)
            except ImportError as exc:
                raise AuthVerificationError("google_auth_library_not_installed_for_rs256") from exc
            except Exception as exc:
                raise AuthVerificationError("rs256_signature_verification_failed") from exc
        else:
            raise AuthVerificationError("unsupported_jwt_algorithm")

        now = int(time.time())
        exp = claims.get("exp")
        iat = claims.get("iat")
        aud = claims.get("aud")
        iss = claims.get("iss")
        sub = str(claims.get("sub") or claims.get("user_id") or "").strip()

        if not isinstance(exp, (int, float)) or int(exp) <= now - self.clock_skew_seconds:
            raise AuthVerificationError("token_expired")
        if not isinstance(iat, (int, float)) or int(iat) <= 0 or int(iat) > now + self.clock_skew_seconds + 60:
            raise AuthVerificationError("invalid_token_iat")
        if aud != self.project_id:
            raise AuthVerificationError("invalid_token_audience")
        if iss != self.expected_issuer:
            raise AuthVerificationError("invalid_token_issuer")
        if not sub or len(sub) > 128:
            raise AuthVerificationError("invalid_token_subject_uid")

        return {
            **claims,
            "uid": sub,
            "sub": sub,
            "role": str(claims.get("role", "user")),
            "auth_provider": "firebase",
        }


class MockFirebaseTokenVerifier(FirebaseIDTokenVerifier):
    """
    Replaceable Mock Verifier FOR AUTOMATED TESTS ONLY.
    Signs and verifies RFC-7519 3-part Firebase ID tokens using an isolated test secret,
    enforcing signature, aud, iss, exp, iat, and sub/uid validation identically to production.
    """

    def __init__(
        self,
        *,
        project_id: str = "ypyai-95ca7",
        test_secret: str = "phase20-unit-test-only-firebase-secret-key",
    ) -> None:
        super().__init__(project_id=project_id, hs256_secret=test_secret)
        self._test_secret = test_secret.encode("utf-8")

    def issue_test_id_token(
        self,
        uid: str,
        *,
        exp_offset_seconds: int = 3600,
        aud: str | None = None,
        iss: str | None = None,
        role: str = "user",
        extra_claims: dict[str, Any] | None = None,
    ) -> str:
        now = int(time.time())
        header = {"alg": "HS256", "typ": "JWT", "kid": "mock-firebase-kid-1"}
        payload: dict[str, Any] = {
            "iss": iss if iss is not None else self.expected_issuer,
            "aud": aud if aud is not None else self.project_id,
            "auth_time": now,
            "user_id": uid,
            "sub": uid,
            "iat": now,
            "exp": now + int(exp_offset_seconds),
            "firebase": {"identities": {}, "sign_in_provider": "anonymous"},
            "role": role,
        }
        if extra_claims:
            payload.update(extra_claims)
        h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        sig = _b64url_encode(hmac.new(self._test_secret, f"{h_b64}.{p_b64}".encode("ascii"), hashlib.sha256).digest())
        return f"{h_b64}.{p_b64}.{sig}"


# ============================================================================
# C2 — PERSISTENT SQLITE QUOTA MANAGER (ATOMIC, THREAD-SAFE, FAIL-CLOSED)
# ============================================================================


class PersistentQuotaManager:
    """
    Persistent SQLite-backed quota and rate-limit engine:
    - Table `quota_usage(uid, day, count, tokens, updated_at)` + `quota_events(id, uid, ts, tokens, is_paid, cost_usd)`.
    - Atomic `BEGIN IMMEDIATE` transactions + threading.Lock for zero race conditions under concurrent load.
    - Enforces per-UID minute, hour, and daily limits + server-wide GLOBAL_DAILY_CAP.
    - Enforces paid provider daily request cap (PAID_DAILY_REQUEST_CAP) and daily cost cap (PAID_DAILY_COST_USD_CAP).
    - Cleans up records older than 30 days automatically.
    - Fail-closed: if SQLite storage fails or is unavailable, denies requests (never fails open).
    """

    def __init__(
        self,
        db_path: str | Path | None = None,
        *,
        max_per_minute: int = 20,
        max_per_hour: int = 60,
        max_daily_quota: int = 200,
        global_daily_cap: int = 2000,
        paid_daily_request_cap: int = 50,
        paid_daily_cost_usd_cap: float = 1.00,
    ) -> None:
        self.max_per_minute = max(1, int(max_per_minute))
        self.max_per_hour = max(1, int(max_per_hour))
        self.max_daily_quota = max(1, int(max_daily_quota))
        self.global_daily_cap = max(1, int(global_daily_cap))
        self.paid_daily_request_cap = max(1, int(paid_daily_request_cap))
        self.paid_daily_cost_usd_cap = max(0.0, float(paid_daily_cost_usd_cap))
        self._lock = threading.Lock()
        repo_root = Path(__file__).resolve().parents[1]
        resolved_path = Path(db_path) if db_path else (repo_root / "data" / "production" / "gateway_quotas.sqlite3")
        self.db_path = resolved_path
        self._storage_broken = False
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        if self._storage_broken:
            raise sqlite3.OperationalError("quota storage marked unavailable")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            with closing(self._connect()) as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS quota_usage (
                        uid TEXT NOT NULL,
                        day TEXT NOT NULL,
                        count INTEGER NOT NULL DEFAULT 0,
                        tokens INTEGER NOT NULL DEFAULT 0,
                        updated_at REAL NOT NULL,
                        PRIMARY KEY (uid, day)
                    );
                    CREATE INDEX IF NOT EXISTS idx_quota_usage_day ON quota_usage(day);

                    CREATE TABLE IF NOT EXISTS quota_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        uid TEXT NOT NULL,
                        day TEXT NOT NULL,
                        ts REAL NOT NULL,
                        tokens INTEGER NOT NULL DEFAULT 0,
                        is_paid INTEGER NOT NULL DEFAULT 0,
                        cost_usd REAL NOT NULL DEFAULT 0.0
                    );
                    CREATE INDEX IF NOT EXISTS idx_quota_events_uid_ts ON quota_events(uid, ts);
                    CREATE INDEX IF NOT EXISTS idx_quota_events_day_paid ON quota_events(day, is_paid);
                    """
                )

    @staticmethod
    def _utc_day(now_ts: float | None = None) -> str:
        dt = datetime.datetime.fromtimestamp(now_ts or time.time(), tz=datetime.timezone.utc)
        return dt.strftime("%Y-%m-%d")

    def check_and_consume(
        self,
        user_id: str,
        *,
        require_paid_budget: bool = False,
        now_ts: float | None = None,
    ) -> tuple[bool, str | None, int, int]:
        """
        Atomically check and consume 1 request unit for `user_id`.
        Returns (allowed, error_code, remaining_quota, retry_after_seconds).
        Fail-closed on any database/storage error.
        """
        uid = str(user_id or "").strip()
        if not uid or uid == "anonymous":
            return False, "UNAUTHENTICATED_UID", 0, 60

        now = float(now_ts if now_ts is not None else time.time())
        day_str = self._utc_day(now)
        cutoff_30d = now - (30.0 * 86400.0)
        cutoff_day_dt = (datetime.datetime.fromtimestamp(now, tz=datetime.timezone.utc) - datetime.timedelta(days=30)).strftime("%Y-%m-%d")

        with self._lock:
            try:
                with closing(self._connect()) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        # 1. Periodic 30-day retention cleanup
                        conn.execute("DELETE FROM quota_events WHERE ts < ?", (cutoff_30d,))
                        conn.execute("DELETE FROM quota_usage WHERE day < ?", (cutoff_day_dt,))

                        # 2. Check server-wide GLOBAL_DAILY_CAP
                        row_global = conn.execute(
                            "SELECT COALESCE(SUM(count), 0) FROM quota_usage WHERE day = ?",
                            (day_str,),
                        ).fetchone()
                        global_today = int(row_global[0]) if row_global else 0
                        if global_today >= self.global_daily_cap:
                            conn.execute("ROLLBACK")
                            return False, "GLOBAL_DAILY_CAP_EXCEEDED", 0, 3600

                        # 3. Check Paid Daily Request Cap & Cost Cap if paid provider requested
                        if require_paid_budget:
                            row_paid = conn.execute(
                                "SELECT COUNT(*), COALESCE(SUM(cost_usd), 0.0) FROM quota_events WHERE day = ? AND is_paid = 1",
                                (day_str,),
                            ).fetchone()
                            paid_reqs = int(row_paid[0]) if row_paid else 0
                            paid_cost = float(row_paid[1]) if row_paid else 0.0
                            if paid_reqs >= self.paid_daily_request_cap:
                                conn.execute("ROLLBACK")
                                return False, "PAID_DAILY_REQUEST_CAP_EXCEEDED", 0, 3600
                            if paid_cost >= self.paid_daily_cost_usd_cap:
                                conn.execute("ROLLBACK")
                                return False, "PAID_DAILY_COST_CAP_EXCEEDED", 0, 3600

                        # 4. Check per-UID daily limit
                        row_user_day = conn.execute(
                            "SELECT count FROM quota_usage WHERE uid = ? AND day = ?",
                            (uid, day_str),
                        ).fetchone()
                        user_day_count = int(row_user_day[0]) if row_user_day else 0
                        if user_day_count >= self.max_daily_quota:
                            conn.execute("ROLLBACK")
                            return False, "USER_QUOTA_EXCEEDED", 0, 3600

                        # 5. Check per-UID hourly limit
                        row_hour = conn.execute(
                            "SELECT COUNT(*), MIN(ts) FROM quota_events WHERE uid = ? AND ts > ?",
                            (uid, now - 3600.0),
                        ).fetchone()
                        hour_count = int(row_hour[0]) if row_hour else 0
                        if hour_count >= self.max_per_hour:
                            oldest_h = float(row_hour[1]) if (row_hour and row_hour[1]) else now
                            retry_h = max(1, int(round(3600.0 - (now - oldest_h))))
                            conn.execute("ROLLBACK")
                            return False, "HOURLY_RATE_LIMIT_EXCEEDED", 0, retry_h

                        # 6. Check per-UID minute limit
                        row_min = conn.execute(
                            "SELECT COUNT(*), MIN(ts) FROM quota_events WHERE uid = ? AND ts > ?",
                            (uid, now - 60.0),
                        ).fetchone()
                        min_count = int(row_min[0]) if row_min else 0
                        if min_count >= self.max_per_minute:
                            oldest_m = float(row_min[1]) if (row_min and row_min[1]) else now
                            retry_m = max(1, int(round(60.0 - (now - oldest_m))))
                            conn.execute("ROLLBACK")
                            return False, "RATE_LIMIT_EXCEEDED", 0, retry_m

                        # 7. Atomically record consumption
                        conn.execute(
                            """
                            INSERT INTO quota_usage(uid, day, count, tokens, updated_at)
                            VALUES(?, ?, 1, 0, ?)
                            ON CONFLICT(uid, day) DO UPDATE SET
                                count = count + 1,
                                updated_at = excluded.updated_at
                            """,
                            (uid, day_str, now),
                        )
                        conn.execute(
                            """
                            INSERT INTO quota_events(uid, day, ts, tokens, is_paid, cost_usd)
                            VALUES(?, ?, ?, 0, ?, 0.0)
                            """,
                            (uid, day_str, now, 1 if require_paid_budget else 0),
                        )
                        conn.execute("COMMIT")
                        remaining = min(
                            self.max_per_minute - (min_count + 1),
                            self.max_per_hour - (hour_count + 1),
                            self.max_daily_quota - (user_day_count + 1),
                            self.global_daily_cap - (global_today + 1),
                        )
                        return True, None, max(0, remaining), 0
                    except Exception:
                        try:
                            conn.execute("ROLLBACK")
                        except Exception:
                            pass
                        raise
            except Exception:
                # Fail-closed on any database/storage failure
                return False, "QUOTA_STORAGE_FAILURE", 0, 60

    def record_tokens_and_cost(
        self,
        user_id: str,
        *,
        tokens: int = 0,
        is_paid: bool = False,
        cost_usd: float = 0.0,
        now_ts: float | None = None,
    ) -> None:
        uid = str(user_id or "").strip()
        if not uid:
            return
        now = float(now_ts if now_ts is not None else time.time())
        day_str = self._utc_day(now)
        tok = max(0, int(tokens or 0))
        cost = max(0.0, float(cost_usd or 0.0))
        with self._lock:
            try:
                with closing(self._connect()) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute(
                        """
                        UPDATE quota_usage
                        SET tokens = tokens + ?, updated_at = ?
                        WHERE uid = ? AND day = ?
                        """,
                        (tok, now, uid, day_str),
                    )
                    if is_paid or tok > 0 or cost > 0.0:
                        conn.execute(
                            """
                            UPDATE quota_events
                            SET tokens = ?, is_paid = ?, cost_usd = ?
                            WHERE id = (
                                SELECT id FROM quota_events
                                WHERE uid = ? AND day = ?
                                ORDER BY id DESC LIMIT 1
                            )
                            """,
                            (tok, 1 if is_paid else 0, cost, uid, day_str),
                        )
                    conn.execute("COMMIT")
            except Exception:
                pass

    def get_user_usage(self, user_id: str, *, now_ts: float | None = None) -> dict[str, Any]:
        day_str = self._utc_day(now_ts)
        with self._lock:
            try:
                with closing(self._connect()) as conn:
                    row = conn.execute(
                        "SELECT count, tokens FROM quota_usage WHERE uid = ? AND day = ?",
                        (str(user_id), day_str),
                    ).fetchone()
                    return {
                        "uid": str(user_id),
                        "day": day_str,
                        "count": int(row[0]) if row else 0,
                        "tokens": int(row[1]) if row else 0,
                    }
            except Exception:
                return {"uid": str(user_id), "day": day_str, "count": 0, "tokens": 0, "error": "storage_error"}


# Alias for backward compatibility with Phase 19 imports
PerUserQuotaManager = PersistentQuotaManager


# ============================================================================
# C3 — COST & PROVIDER GOVERNANCE + SECURE AI GATEWAY
# ============================================================================


@dataclass
class GatewayResponse:
    ok: bool
    provider: str
    model: str
    content: str
    status_code: int = 200
    latency_ms: float = 0.0
    retries: int = 0
    attempted_providers: list[str] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    cancelled: bool = False
    tokens_used: int | None = None
    estimated_cost_usd: float | None = None
    retry_after_seconds: int = 0
    stage_trace: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "provider": self.provider,
            "model": self.model,
            "content": redact_secrets(self.content),
            "status_code": self.status_code,
            "latency_ms": round(self.latency_ms, 2),
            "retries": self.retries,
            "attempted_providers": list(self.attempted_providers),
            "error_code": self.error_code,
            "error_message": redact_secrets(self.error_message or "") if self.error_message else None,
            "cancelled": self.cancelled,
            "tokens_used": self.tokens_used,
            "estimated_cost_usd": round(self.estimated_cost_usd, 6) if self.estimated_cost_usd is not None else None,
            "retry_after_seconds": self.retry_after_seconds,
            "stage_trace": self.stage_trace,
        }


HttpTransportFn = Callable[[str, str, dict[str, str], dict[str, Any], float], tuple[int, str]]


def default_http_transport(
    url: str,
    method: str,
    headers: dict[str, str],
    body: dict[str, Any],
    timeout_sec: float,
) -> tuple[int, str]:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            status = getattr(resp, "status", 200)
            raw = resp.read().decode("utf-8", errors="replace")
            return int(status), raw
    except urllib.error.HTTPError as exc:
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            err_body = str(exc)
        return int(exc.code), err_body


class SecureAIGateway:
    """
    Production-Hardened Secure AI Gateway (Phase 20):
    - Server-only API keys.
    - Persistent SQLite quotas bound to verified UIDs (minute, hour, day, global daily cap).
    - Strict cost governance: ALLOW_PAID_PROVIDERS=false by default, Kill Switch, PAID_DAILY_REQUEST_CAP, PAID_DAILY_COST_USD_CAP.
    - Never fails over from a free provider to a paid provider unless paid providers are explicitly enabled and within budget.
    - Redacts all secrets from logs, telemetry, exceptions, and responses.
    """

    PROVIDER_SPECS: tuple[dict[str, Any], ...] = (
        {
            "name": "gemini",
            "env_key": "GEMINI_API_KEY",
            "model": "gemini-2.0-flash",
            "url": "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent",
            "paid": False,
            "input_cost_per_1k": 0.0,
            "output_cost_per_1k": 0.0,
        },
        {
            "name": "groq",
            "env_key": "GROQ_API_KEY",
            "model": "llama-3.3-70b-versatile",
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "paid": False,
            "input_cost_per_1k": 0.0,
            "output_cost_per_1k": 0.0,
        },
        {
            "name": "openrouter",
            "env_key": "OPENROUTER_API_KEY",
            "model": "meta-llama/llama-3.1-8b-instruct:free",
            "url": "https://openrouter.ai/api/v1/chat/completions",
            "paid": False,
            "input_cost_per_1k": 0.0,
            "output_cost_per_1k": 0.0,
        },
        {
            "name": "openai",
            "env_key": "OPENAI_API_KEY",
            "model": "gpt-4o-mini",
            "url": "https://api.openai.com/v1/chat/completions",
            "paid": True,
            "input_cost_per_1k": 0.00015,
            "output_cost_per_1k": 0.00060,
        },
        {
            "name": "pollinations",
            "env_key": "",
            "model": "openai-fast",
            "url": "https://text.pollinations.ai/openai",
            "paid": False,
            "input_cost_per_1k": None,
            "output_cost_per_1k": None,
        },
    )

    def __init__(
        self,
        *,
        env_overrides: dict[str, str] | None = None,
        http_transport: HttpTransportFn | None = None,
        timeout_seconds: float = 10.0,
        max_requests_per_minute: int = 20,
        max_requests_per_hour: int = 60,
        max_daily_quota_per_user: int = 200,
        global_daily_cap: int = 2000,
        paid_daily_request_cap: int = 50,
        paid_daily_cost_usd_cap: float = 1.00,
        allow_paid_providers: bool | None = None,
        paid_kill_switch: bool | None = None,
        enable_free_pollinations: bool = False,
        quota_db_path: str | Path | None = None,
        quota_manager: PersistentQuotaManager | None = None,
        auth_verifier: AuthVerifierProtocol | None = None,
    ) -> None:
        self._env_overrides = dict(env_overrides or {})
        self._transport = http_transport or default_http_transport
        self.timeout_seconds = float(timeout_seconds)
        self.enable_free_pollinations = bool(enable_free_pollinations)

        if allow_paid_providers is None:
            env_paid = (self._env_overrides.get("ALLOW_PAID_PROVIDERS") or os.environ.get("ALLOW_PAID_PROVIDERS") or "false").strip().lower()
            self.allow_paid_providers = env_paid == "true"
        else:
            self.allow_paid_providers = bool(allow_paid_providers)

        if paid_kill_switch is None:
            env_kill = (self._env_overrides.get("PAID_KILL_SWITCH") or os.environ.get("PAID_KILL_SWITCH") or "false").strip().lower()
            self.paid_kill_switch = env_kill == "true"
        else:
            self.paid_kill_switch = bool(paid_kill_switch)

        self.quota = quota_manager or PersistentQuotaManager(
            db_path=quota_db_path,
            max_per_minute=max_requests_per_minute,
            max_per_hour=max_requests_per_hour,
            max_daily_quota=max_daily_quota_per_user,
            global_daily_cap=global_daily_cap,
            paid_daily_request_cap=paid_daily_request_cap,
            paid_daily_cost_usd_cap=paid_daily_cost_usd_cap,
        )
        self.auth_verifier: AuthVerifierProtocol = auth_verifier or FirebaseIDTokenVerifier()
        self._telemetry_lock = threading.Lock()
        self._telemetry_log: list[dict[str, Any]] = []

    def activate_paid_kill_switch(self) -> None:
        """Immediately disable all paid providers."""
        self.paid_kill_switch = True

    def is_paid_allowed(self) -> bool:
        return bool(self.allow_paid_providers and not self.paid_kill_switch)

    def _get_server_key(self, env_name: str) -> str:
        if not env_name:
            return ""
        if env_name in self._env_overrides:
            return (self._env_overrides.get(env_name) or "").strip()
        return (os.environ.get(env_name) or "").strip()

    def configured_providers(self) -> list[str]:
        out: list[str] = []
        for spec in self.PROVIDER_SPECS:
            pname = spec["name"]
            if spec.get("paid", False) and not self.is_paid_allowed():
                continue
            if pname == "pollinations":
                if self.enable_free_pollinations:
                    out.append("pollinations")
            elif self._get_server_key(spec["env_key"]):
                out.append(pname)
        return out

    @staticmethod
    def format_stage_trace(
        provider: str,
        status: str | int,
        duration_ms: float,
        tokens_used: int | None,
        estimated_cost_usd: float | None,
    ) -> str:
        tok_str = str(tokens_used) if tokens_used is not None else "N/A"
        cost_str = f"${estimated_cost_usd:.6f}" if estimated_cost_usd is not None else "N/A"
        return (
            f"Provider: {provider} | Status: {status} | "
            f"Duration: {round(duration_ms, 2)}ms | Tokens: {tok_str} | EstCost: {cost_str}"
        )

    def _record_telemetry(
        self,
        *,
        user_id: str,
        provider: str,
        status_code: int,
        latency_ms: float,
        ok: bool,
        tokens_used: int | None = None,
        estimated_cost_usd: float | None = None,
        error_code: str | None = None,
    ) -> None:
        anon_user = hashlib.sha256(str(user_id or "anon").encode("utf-8")).hexdigest()[:12]
        entry = {
            "ts": round(time.time(), 3),
            "user_hash": anon_user,
            "provider": provider,
            "status_code": int(status_code),
            "latency_ms": round(float(latency_ms), 2),
            "ok": bool(ok),
            "tokens_used": tokens_used,
            "estimated_cost_usd": round(estimated_cost_usd, 6) if estimated_cost_usd is not None else None,
            "error_code": redact_secrets(error_code or "") if error_code else None,
        }
        with self._telemetry_lock:
            self._telemetry_log.append(entry)
            if len(self._telemetry_log) > 500:
                self._telemetry_log = self._telemetry_log[-500:]

    def get_telemetry_summary(self) -> dict[str, Any]:
        with self._telemetry_lock:
            logs = list(self._telemetry_log)
        total = len(logs)
        succ = sum(1 for x in logs if x["ok"])
        avg_ms = round(sum(x["latency_ms"] for x in logs) / total, 2) if total else 0.0
        total_tokens = sum(int(x["tokens_used"]) for x in logs if x.get("tokens_used") is not None)
        total_cost = round(sum(float(x["estimated_cost_usd"]) for x in logs if x.get("estimated_cost_usd") is not None), 6)
        return {
            "total_calls": total,
            "successful_calls": succ,
            "success_rate": round(succ / total, 4) if total else 1.0,
            "avg_latency_ms": avg_ms,
            "total_tokens_recorded": total_tokens,
            "total_estimated_cost_usd": total_cost,
            "allow_paid_providers": self.is_paid_allowed(),
            "recent_events": logs[-20:],
        }

    def generate(
        self,
        prompt: str,
        *,
        user_id: str = "anonymous",
        system_prompt: str = "",
        history: list[dict[str, str]] | None = None,
        preferred_provider: str | None = None,
        allow_paid_for_request: bool = False,
        temperature: float = 0.7,
        cancel_check: Callable[[], bool] | None = None,
    ) -> GatewayResponse:
        t0 = time.perf_counter()
        if cancel_check and cancel_check():
            return GatewayResponse(
                ok=False,
                provider="none",
                model="none",
                content="",
                status_code=499,
                latency_ms=0.0,
                error_code="REQUEST_CANCELLED",
                error_message="تم إلغاء الطلب.",
                cancelled=True,
                stage_trace=self.format_stage_trace("none", "CANCELLED", 0.0, None, None),
            )

        clean_prompt = sanitize_untrusted_text((prompt or "").strip())
        if not clean_prompt:
            return GatewayResponse(
                ok=False,
                provider="none",
                model="none",
                content="",
                status_code=400,
                latency_ms=0.0,
                error_code="EMPTY_PROMPT",
                error_message="الرسالة فارغة.",
                stage_trace=self.format_stage_trace("none", 400, 0.0, None, None),
            )

        pref = (preferred_provider or "").lower().strip()
        wants_paid = bool(allow_paid_for_request or pref == "openai")
        if pref == "openai" and not self.is_paid_allowed():
            elapsed = (time.perf_counter() - t0) * 1000.0
            self._record_telemetry(
                user_id=user_id,
                provider="paid_gate",
                status_code=403,
                latency_ms=elapsed,
                ok=False,
                error_code="PAID_PROVIDER_DISABLED",
            )
            return GatewayResponse(
                ok=False,
                provider="none",
                model="none",
                content="",
                status_code=403,
                latency_ms=elapsed,
                error_code="PAID_PROVIDER_DISABLED",
                error_message="المزودات المدفوعة معطلة افتراضياً لحماية الميزانية.",
                stage_trace=self.format_stage_trace("openai", "BLOCKED_PAID_DISABLED", elapsed, None, None),
            )

        allowed, quota_err, _, retry_after = self.quota.check_and_consume(
            user_id,
            require_paid_budget=(wants_paid and self.is_paid_allowed()),
        )
        if not allowed:
            elapsed = (time.perf_counter() - t0) * 1000.0
            status_out = 503 if quota_err == "QUOTA_STORAGE_FAILURE" else 429
            self._record_telemetry(
                user_id=user_id,
                provider="quota_gate",
                status_code=status_out,
                latency_ms=elapsed,
                ok=False,
                error_code=quota_err,
            )
            return GatewayResponse(
                ok=False,
                provider="none",
                model="none",
                content="",
                status_code=status_out,
                latency_ms=elapsed,
                error_code=quota_err,
                error_message="تم تجاوز الحد المسموح للطلبات أو تعذر التحقق من الحصة.",
                retry_after_seconds=retry_after,
                stage_trace=self.format_stage_trace("quota_gate", f"{status_out}_{quota_err}", elapsed, None, None),
            )

        specs = [dict(s) for s in self.PROVIDER_SPECS]
        if pref:
            specs.sort(key=lambda s: 0 if s["name"] == pref else 1)

        attempted: list[str] = []
        last_status = 503
        last_err_code = "NO_PROVIDER_AVAILABLE"
        last_err_msg = "لا يوجد مزود ذكاء اصطناعي متاح حالياً."
        retries = 0
        paid_attempts = 0

        for spec in specs:
            if cancel_check and cancel_check():
                elapsed = (time.perf_counter() - t0) * 1000.0
                return GatewayResponse(
                    ok=False,
                    provider="none",
                    model="none",
                    content="",
                    status_code=499,
                    latency_ms=elapsed,
                    retries=retries,
                    attempted_providers=attempted,
                    error_code="REQUEST_CANCELLED",
                    error_message="تم إلغاء الطلب أثناء التنفيذ.",
                    cancelled=True,
                    stage_trace=self.format_stage_trace("none", "CANCELLED", elapsed, None, None),
                )

            pname = spec["name"]
            is_paid = bool(spec.get("paid", False))

            # C3: Paid providers are disabled by default and NEVER reached unless
            # BOTH `is_paid_allowed()` is True AND `wants_paid` is True (which enforces paid caps).
            if is_paid:
                if not self.is_paid_allowed() or not wants_paid:
                    continue
                if paid_attempts >= 1:
                    # Prevent unnecessary paid retries
                    continue

            if pname == "pollinations" and not self.enable_free_pollinations:
                continue
            key = self._get_server_key(spec["env_key"])
            if pname != "pollinations" and not key:
                continue

            if attempted:
                retries += 1
            attempted.append(pname)
            if is_paid:
                paid_attempts += 1
            call_t0 = time.perf_counter()

            try:
                status, text, tokens_used, est_cost = self._call_single_provider(
                    spec=spec,
                    api_key=key,
                    system_prompt=system_prompt,
                    history=history or [],
                    user_prompt=clean_prompt,
                    temperature=temperature,
                )
            except TimeoutError:
                call_ms = (time.perf_counter() - call_t0) * 1000.0
                last_status = 504
                last_err_code = "PROVIDER_TIMEOUT"
                last_err_msg = f"انتهت مهلة الاتصال بالمزود {pname}."
                self._record_telemetry(
                    user_id=user_id,
                    provider=pname,
                    status_code=504,
                    latency_ms=call_ms,
                    ok=False,
                    error_code="PROVIDER_TIMEOUT",
                )
                continue
            except Exception as exc:
                call_ms = (time.perf_counter() - call_t0) * 1000.0
                last_status = 502
                last_err_code = "NETWORK_ERROR"
                last_err_msg = redact_secrets(str(exc))
                self._record_telemetry(
                    user_id=user_id,
                    provider=pname,
                    status_code=502,
                    latency_ms=call_ms,
                    ok=False,
                    error_code="NETWORK_ERROR",
                )
                continue

            call_ms = (time.perf_counter() - call_t0) * 1000.0
            if status == 200 and text and len(text.strip()) >= 2:
                self.quota.record_tokens_and_cost(
                    user_id,
                    tokens=tokens_used or 0,
                    is_paid=is_paid,
                    cost_usd=est_cost or 0.0,
                )
                self._record_telemetry(
                    user_id=user_id,
                    provider=pname,
                    status_code=200,
                    latency_ms=call_ms,
                    ok=True,
                    tokens_used=tokens_used,
                    estimated_cost_usd=est_cost,
                )
                total_ms = (time.perf_counter() - t0) * 1000.0
                return GatewayResponse(
                    ok=True,
                    provider=pname,
                    model=spec["model"],
                    content=redact_secrets(text.strip()),
                    status_code=200,
                    latency_ms=total_ms,
                    retries=retries,
                    attempted_providers=attempted,
                    tokens_used=tokens_used,
                    estimated_cost_usd=est_cost,
                    stage_trace=self.format_stage_trace(pname, 200, total_ms, tokens_used, est_cost),
                )

            last_status = status
            if status == 400:
                last_err_code = "HTTP_400_BAD_REQUEST"
            elif status in (401, 403):
                last_err_code = f"HTTP_{status}_AUTH_ERROR"
            elif status == 402:
                last_err_code = "HTTP_402_PAYMENT_REQUIRED"
            elif status == 429:
                last_err_code = "HTTP_429_RATE_LIMITED"
            elif status >= 500:
                last_err_code = f"HTTP_{status}_UPSTREAM_ERROR"
            else:
                last_err_code = f"HTTP_{status}_INVALID_RESPONSE"
            last_err_msg = f"فشل المزود {pname} بكود {status}."
            self._record_telemetry(
                user_id=user_id,
                provider=pname,
                status_code=status,
                latency_ms=call_ms,
                ok=False,
                error_code=last_err_code,
            )

        total_ms = (time.perf_counter() - t0) * 1000.0
        return GatewayResponse(
            ok=False,
            provider="none",
            model="none",
            content="",
            status_code=last_status,
            latency_ms=total_ms,
            retries=retries,
            attempted_providers=attempted,
            error_code=last_err_code,
            error_message=redact_secrets(last_err_msg),
            stage_trace=self.format_stage_trace(
                attempted[-1] if attempted else "none",
                f"FAILED_{last_err_code}",
                total_ms,
                None,
                None,
            ),
        )

    def _call_single_provider(
        self,
        *,
        spec: dict[str, Any],
        api_key: str,
        system_prompt: str,
        history: list[dict[str, str]],
        user_prompt: str,
        temperature: float,
    ) -> tuple[int, str, int | None, float | None]:
        pname = spec["name"]
        url = spec["url"]
        in_rate = spec.get("input_cost_per_1k")
        out_rate = spec.get("output_cost_per_1k")

        if pname == "gemini":
            headers = {
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            }
            contents: list[dict[str, Any]] = []
            for turn in history[-8:]:
                role = "model" if turn.get("role") == "assistant" else "user"
                contents.append({"role": role, "parts": [{"text": str(turn.get("content", ""))[:800]}]})
            contents.append({"role": "user", "parts": [{"text": user_prompt}]})
            body: dict[str, Any] = {
                "contents": contents,
                "generationConfig": {"temperature": float(temperature)},
            }
            if system_prompt:
                body["system_instruction"] = {"parts": [{"text": system_prompt}]}
            status, raw = self._transport(url, "POST", headers, body, self.timeout_seconds)
            if status != 200:
                return status, "", None, None
            try:
                data = json.loads(raw)
                parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                txt = "".join(str(p.get("text", "")) for p in parts).strip()
                usage = data.get("usageMetadata") or {}
                in_tok = usage.get("promptTokenCount")
                out_tok = usage.get("candidatesTokenCount")
                tot_tok = usage.get("totalTokenCount")
                if tot_tok is None and isinstance(in_tok, int) and isinstance(out_tok, int):
                    tot_tok = in_tok + out_tok
                est_cost: float | None = None
                if isinstance(tot_tok, int) and in_rate is not None and out_rate is not None:
                    p_in = int(in_tok or 0)
                    p_out = int(out_tok or max(0, tot_tok - p_in))
                    est_cost = round((p_in / 1000.0) * float(in_rate) + (p_out / 1000.0) * float(out_rate), 6)
                return (200, txt, int(tot_tok) if isinstance(tot_tok, int) else None, est_cost) if txt else (502, "", None, None)
            except Exception:
                return 502, "", None, None

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        msgs: list[dict[str, str]] = []
        if system_prompt:
            msgs.append({"role": "system", "content": system_prompt})
        for turn in history[-8:]:
            r = "assistant" if turn.get("role") == "assistant" else "user"
            msgs.append({"role": r, "content": str(turn.get("content", ""))[:800]})
        msgs.append({"role": "user", "content": user_prompt})
        body = {
            "model": spec["model"],
            "messages": msgs,
            "temperature": float(temperature),
        }
        status, raw = self._transport(url, "POST", headers, body, self.timeout_seconds)
        if status != 200:
            return status, "", None, None
        try:
            data = json.loads(raw)
            txt = str(data.get("choices", [{}])[0].get("message", {}).get("content", "")).strip()
            usage = data.get("usage") or {}
            in_tok = usage.get("prompt_tokens")
            out_tok = usage.get("completion_tokens")
            tot_tok = usage.get("total_tokens")
            if tot_tok is None and isinstance(in_tok, int) and isinstance(out_tok, int):
                tot_tok = in_tok + out_tok
            est_cost = None
            if isinstance(tot_tok, int) and in_rate is not None and out_rate is not None:
                p_in = int(in_tok or 0)
                p_out = int(out_tok or max(0, tot_tok - p_in))
                est_cost = round((p_in / 1000.0) * float(in_rate) + (p_out / 1000.0) * float(out_rate), 6)
            return (200, txt, int(tot_tok) if isinstance(tot_tok, int) else None, est_cost) if txt else (502, "", None, None)
        except Exception:
            return 502, "", None, None
