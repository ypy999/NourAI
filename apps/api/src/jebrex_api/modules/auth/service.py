"""JEBREX AI Phase 2 — Auth & Session Service Orchestrator."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
import uuid

from fastapi import HTTPException

from jebrex_api.core.config import Settings
from jebrex_api.core.redis_limiter import AuthRuntimeStore
from jebrex_api.core.security import (
    Argon2idGate,
    CSRFProtector,
    compute_ip_hmac,
    compute_ua_hash,
    generate_opaque_token,
    hash_opaque_token,
    normalize_email,
    validate_and_normalize_password,
)

from .repository import ActiveSessionResolution, AuthRepository, UserAuthSnapshot, WalletSnapshot
from .schemas import (
    AuthenticatedSessionResponse,
    LogoutResponse,
    RegisterAcceptedResponse,
    UserProfileOut,
    VerifyEmailResponse,
    WalletSummaryOut,
    format_credits_from_micro,
)


ANTI_ENUMERATION_REGISTER_MSG = (
    "تم استلام الطلب. إذا كان البريد الإلكتروني صالحاً وغير مفعل مسبقاً، ستصلك رسالة لتوثيق الحساب وتفعيل المنحة الترحيبية."
)


@dataclass(frozen=True, slots=True)
class VerificationEmailEnvelope:
    recipient_email: str
    display_name: str
    raw_token: str
    expires_in_seconds: int


class EmailOutbox(Protocol):
    async def enqueue_verification_email(self, envelope: VerificationEmailEnvelope) -> None: ...


class InMemoryEmailOutbox:
    """Outbox collector for local development & automated tests (never exposes tokens in HTTP bodies)."""

    def __init__(self) -> None:
        self.sent: list[VerificationEmailEnvelope] = []

    async def enqueue_verification_email(self, envelope: VerificationEmailEnvelope) -> None:
        self.sent.append(envelope)

    def latest_token_for(self, email: str) -> str | None:
        norm = email.strip().lower()
        for item in reversed(self.sent):
            if item.recipient_email.lower() == norm:
                return item.raw_token
        return None


def _build_user_profile(u: UserAuthSnapshot) -> UserProfileOut:
    return UserProfileOut(
        id=u.id,
        email=u.email,
        display_name=u.display_name,
        role=u.role,
        status=u.status,
        email_verified=u.email_verified_at is not None,
        welcome_grant_claimed=u.welcome_grant_at is not None,
        created_at=u.created_at,
    )


def _build_wallet_summary(w: WalletSnapshot) -> WalletSummaryOut:
    return WalletSummaryOut(
        available_micro=w.available_micro,
        reserved_micro=w.reserved_micro,
        available_credits_display=format_credits_from_micro(w.available_micro),
        reserved_credits_display=format_credits_from_micro(w.reserved_micro),
        is_frozen=w.is_frozen,
    )


class AuthService:
    """High-assurance authentication, session lifecycle, CSRF & single-claim Welcome Grant service."""

    def __init__(
        self,
        *,
        settings: Settings,
        repo: AuthRepository,
        runtime_store: AuthRuntimeStore,
        argon2_gate: Argon2idGate,
        csrf_protector: CSRFProtector,
        email_outbox: EmailOutbox,
    ) -> None:
        self._settings = settings
        self._repo = repo
        self._runtime = runtime_store
        self._argon2 = argon2_gate
        self._csrf = csrf_protector
        self._outbox = email_outbox

    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def csrf(self) -> CSRFProtector:
        return self._csrf

    async def _enforce_rate_limit(self, bucket_key: str, *, limit: int, window_seconds: int) -> None:
        decision = await self._runtime.check_rate_limit(
            bucket_key,
            limit=limit,
            window_seconds=window_seconds,
        )
        if not decision.allowed:
            raise HTTPException(
                status_code=429,
                detail={
                    "code": "RATE_LIMIT_EXCEEDED",
                    "message": "تم تجاوز الحد المسموح للطلبات. يرجى الانتظار قليلاً ثم المحاولة مجدداً.",
                    "details": {"retry_after_ms": decision.retry_after_ms},
                },
            )

    async def register(
        self,
        *,
        email: str,
        password: str,
        display_name: str,
        client_ip: str | None,
        user_agent: str | None,
        request_id: str,
    ) -> RegisterAcceptedResponse:
        ip_hmac = compute_ip_hmac(client_ip, self._settings.audit_ip_hmac_secret) or "local"
        await self._enforce_rate_limit(f"auth:register:ip:{ip_hmac}", limit=10, window_seconds=300)

        try:
            email_norm = normalize_email(email)
            validate_and_normalize_password(password)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "VALIDATION_FAILED", "message": str(exc)},
            ) from exc

        cleaned_name = display_name.strip()
        if len(cleaned_name) < 2:
            raise HTTPException(
                status_code=422,
                detail={"code": "VALIDATION_FAILED", "message": "Display name must be at least 2 characters"},
            )

        # Always execute Argon2id under Semaphore(4) BEFORE DB lookup to prevent timing enumeration
        pw_hash = await self._argon2.hash_password(password)
        ua_hash = compute_ua_hash(user_agent)

        user, created = await self._repo.create_unverified_user_if_absent(
            email=email.strip(),
            email_normalized=email_norm,
            password_hash=pw_hash,
            display_name=cleaned_name,
            request_id=request_id,
            ip_hmac=ip_hmac,
            ua_hash=ua_hash,
        )

        # Send verification link ONLY if account is not yet verified (never re-awards credits either way)
        if (created or user.email_verified_at is None) and user.status == "ACTIVE":
            raw_token, token_hash = generate_opaque_token(32)
            await self._runtime.store_one_time_token(
                "verify_email",
                token_hash,
                str(user.id),
                self._settings.email_verification_ttl_seconds,
            )
            await self._outbox.enqueue_verification_email(
                VerificationEmailEnvelope(
                    recipient_email=user.email,
                    display_name=user.display_name,
                    raw_token=raw_token,
                    expires_in_seconds=self._settings.email_verification_ttl_seconds,
                )
            )

        return RegisterAcceptedResponse(message=ANTI_ENUMERATION_REGISTER_MSG, verification_required=True)

    async def resend_verification(
        self,
        *,
        email: str,
        client_ip: str | None,
        RequestId: str,
    ) -> RegisterAcceptedResponse:
        ip_hmac = compute_ip_hmac(client_ip, self._settings.audit_ip_hmac_secret) or "local"
        await self._enforce_rate_limit(f"auth:resend:ip:{ip_hmac}", limit=5, window_seconds=300)

        try:
            email_norm = normalize_email(email)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "VALIDATION_FAILED", "message": str(exc)},
            ) from exc

        await self._enforce_rate_limit(f"auth:resend:email:{email_norm}", limit=3, window_seconds=300)
        user = await self._repo.get_user_by_email(email_norm)
        if user is not None and user.email_verified_at is None and user.status == "ACTIVE":
            raw_token, token_hash = generate_opaque_token(32)
            await self._runtime.store_one_time_token(
                "verify_email",
                token_hash,
                str(user.id),
                self._settings.email_verification_ttl_seconds,
            )
            await self._outbox.enqueue_verification_email(
                VerificationEmailEnvelope(
                    recipient_email=user.email,
                    display_name=user.display_name,
                    raw_token=raw_token,
                    expires_in_seconds=self._settings.email_verification_ttl_seconds,
                )
            )

        return RegisterAcceptedResponse(message=ANTI_ENUMERATION_REGISTER_MSG, verification_required=True)

    async def verify_email(
        self,
        *,
        raw_token: str,
        client_ip: str | None,
        user_agent: str | None,
        request_id: str,
    ) -> VerifyEmailResponse:
        ip_hmac = compute_ip_hmac(client_ip, self._settings.audit_ip_hmac_secret) or "local"
        await self._enforce_rate_limit(f"auth:verify:ip:{ip_hmac}", limit=15, window_seconds=300)

        try:
            token_hash = hash_opaque_token(raw_token.strip())
        except UnicodeEncodeError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_OR_EXPIRED_TOKEN", "message": "رابط التوثيق غير صالح أو منتهي الصلاحية."},
            ) from exc

        user_id_str = await self._runtime.consume_one_time_token("verify_email", token_hash)
        if not user_id_str:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_OR_EXPIRED_TOKEN", "message": "رابط التوثيق غير صالح أو استُخدم مسبقاً."},
            )

        outcome = await self._repo.verify_email_and_grant_welcome_once(
            user_id=uuid.UUID(user_id_str),
            welcome_grant_micro=self._settings.welcome_grant_micro_credits,
            request_id=request_id,
            ip_hmac=ip_hmac,
            ua_hash=compute_ua_hash(user_agent),
        )
        if outcome is None:
            raise HTTPException(
                status_code=403,
                detail={"code": "ACCOUNT_INACTIVE", "message": "الحساب غير نشط."},
            )

        return VerifyEmailResponse(
            verified=outcome.verified,
            welcome_grant_awarded=outcome.welcome_grant_awarded,
            welcome_grant_micro=outcome.welcome_grant_micro,
            available_micro=outcome.available_micro,
            available_credits_display=format_credits_from_micro(outcome.available_micro),
        )

    async def login(
        self,
        *,
        email: str,
        password: str,
        client_ip: str | None,
        user_agent: str | None,
        request_id: str,
    ) -> tuple[str, AuthenticatedSessionResponse]:
        ip_hmac = compute_ip_hmac(client_ip, self._settings.audit_ip_hmac_secret) or "local"
        await self._enforce_rate_limit(f"auth:login:ip:{ip_hmac}", limit=10, window_seconds=300)

        try:
            email_norm = normalize_email(email)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "VALIDATION_FAILED", "message": str(exc)},
            ) from exc

        await self._enforce_rate_limit(f"auth:login:acct:{email_norm}", limit=6, window_seconds=300)
        ua_hash = compute_ua_hash(user_agent)

        user = await self._repo.get_user_by_email(email_norm)
        matched, rehashed_pw = await self._argon2.verify_password_constant_time(
            password,
            user.password_hash if user is not None else None,
        )

        if user is None or not matched:
            await self._repo.record_failed_login(
                user_id=user.id if user else None,
                reason="invalid_credentials",
                request_id=request_id,
                ip_hmac=ip_hmac,
                ua_hash=ua_hash,
            )
            raise HTTPException(
                status_code=401,
                detail={"code": "INVALID_CREDENTIALS", "message": "البريد الإلكتروني أو كلمة المرور غير صحيحة."},
            )

        if user.status != "ACTIVE":
            await self._repo.record_failed_login(
                user_id=user.id,
                reason=f"status_{user.status.lower()}",
                request_id=request_id,
                ip_hmac=ip_hmac,
                ua_hash=ua_hash,
            )
            raise HTTPException(
                status_code=403,
                detail={"code": "ACCOUNT_SUSPENDED", "message": "هذا الحساب موقوف حالياً."},
            )

        if user.email_verified_at is None:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "EMAIL_NOT_VERIFIED",
                    "message": "يرجى توثيق بريدك الإلكتروني أولاً لتفعيل الحساب واستلام المنحة الترحيبية.",
                },
            )

        raw_sid, sid_hash = generate_opaque_token(32)
        updated_user, wallet, expires_at, _ = await self._repo.create_session_and_record_login(
            user_id=user.id,
            sid_hash=sid_hash,
            ip_hmac=ip_hmac,
            ua_hash=ua_hash,
            idle_ttl_seconds=self._settings.session_idle_seconds,
            absolute_ttl_seconds=self._settings.session_ttl_seconds,
            rehashed_password=rehashed_pw,
            request_id=request_id,
        )

        await self._runtime.cache_session(
            sid_hash,
            {
                "user_id": str(updated_user.id),
                "role": updated_user.role,
                "expires_at_ts": int(expires_at.timestamp()),
            },
            ttl_seconds=self._settings.session_idle_seconds,
        )

        csrf_token = self._csrf.issue_token(sid_hash)
        return raw_sid, AuthenticatedSessionResponse(
            user=_build_user_profile(updated_user),
            wallet=_build_wallet_summary(wallet),
            csrf_token=csrf_token,
        )

    async def authenticate_cookie(self, raw_sid: str | None) -> ActiveSessionResolution:
        if not raw_sid:
            raise HTTPException(
                status_code=401,
                detail={"code": "AUTH_REQUIRED", "message": "يجب تسجيل الدخول للوصول إلى هذا المورد."},
            )
        try:
            sid_hash = hash_opaque_token(raw_sid)
        except UnicodeEncodeError as exc:
            raise HTTPException(
                status_code=401,
                detail={"code": "AUTH_REQUIRED", "message": "جلسة الدخول غير صالحة."},
            ) from exc

        now = datetime.now(UTC)
        cached = await self._runtime.get_cached_session(sid_hash)
        if cached is not None:
            exp_ts = int(cached.get("expires_at_ts", 0))
            if exp_ts > int(now.timestamp()):
                pair = await self._repo.get_active_user_and_wallet(uuid.UUID(cached["user_id"]))
                if pair is not None:
                    user, wallet = pair
                    # Refresh sliding 15-min Redis cache TTL bounded by absolute session expiry
                    remaining_abs = max(1, exp_ts - int(now.timestamp()))
                    ttl = min(self._settings.session_idle_seconds, remaining_abs)
                    await self._runtime.cache_session(sid_hash, cached, ttl_seconds=ttl)
                    return ActiveSessionResolution(
                        sid_hash=sid_hash,
                        user=user,
                        wallet=wallet,
                        expires_at=datetime.fromtimestamp(exp_ts, tz=UTC),
                        idle_expires_at=datetime.fromtimestamp(int(now.timestamp()) + ttl, tz=UTC),
                    )
            await self._runtime.evict_session(sid_hash)

        resolved = await self._repo.resolve_and_touch_session(
            sid_hash=sid_hash,
            idle_ttl_seconds=self._settings.session_idle_seconds,
        )
        if resolved is None:
            raise HTTPException(
                status_code=401,
                detail={"code": "SESSION_EXPIRED_OR_REVOKED", "message": "انتهت صلاحية الجلسة. يرجى تسجيل الدخول مجدداً."},
            )

        remaining_abs = max(1, int(resolved.expires_at.timestamp() - now.timestamp()))
        await self._runtime.cache_session(
            sid_hash,
            {
                "user_id": str(resolved.user.id),
                "role": resolved.user.role,
                "expires_at_ts": int(resolved.expires_at.timestamp()),
            },
            ttl_seconds=min(self._settings.session_idle_seconds, remaining_abs),
        )
        return resolved

    def build_session_response(self, resolved: ActiveSessionResolution) -> AuthenticatedSessionResponse:
        return AuthenticatedSessionResponse(
            user=_build_user_profile(resolved.user),
            wallet=_build_wallet_summary(resolved.wallet),
            csrf_token=self._csrf.issue_token(resolved.sid_hash),
        )

    def assert_csrf(
        self,
        *,
        sid_hash: str,
        csrf_token: str | None,
        origin: str | None,
        content_type: str | None,
        require_json_content_type: bool = True,
    ) -> None:
        ok = self._csrf.verify_request(
            sid_hash=sid_hash,
            csrf_token=csrf_token,
            origin=origin,
            content_type=content_type,
            require_json_content_type=require_json_content_type,
        )
        if not ok:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "CSRF_VALIDATION_FAILED",
                    "message": "فشل التحقق الأمني من الطلب (CSRF / Origin).",
                },
            )

    async def logout_current(
        self,
        *,
        resolved: ActiveSessionResolution,
        client_ip: str | None,
        user_agent: str | None,
        request_id: str,
    ) -> LogoutResponse:
        # Evict from Redis FIRST for 0ms revocation across all workers, then seal PostgreSQL
        await self._runtime.evict_session(resolved.sid_hash)
        revoked = await self._repo.revoke_session(
            sid_hash=resolved.sid_hash,
            actor_user_id=resolved.user.id,
            reason="user_logout",
            request_id=request_id,
            ip_hmac=compute_ip_hmac(client_ip, self._settings.audit_ip_hmac_secret),
            ua_hash=compute_ua_hash(user_agent),
        )
        return LogoutResponse(revoked=revoked, revoked_count=1 if revoked else 0)

    async def logout_all_devices(
        self,
        *,
        resolved: ActiveSessionResolution,
        client_ip: str | None,
        user_agent: str | None,
        request_id: str,
    ) -> LogoutResponse:
        sid_hashes = await self._repo.revoke_all_user_sessions(
            user_id=resolved.user.id,
            reason="user_logout_all",
            request_id=request_id,
            ip_hmac=compute_ip_hmac(client_ip, self._settings.audit_ip_hmac_secret),
            ua_hash=compute_ua_hash(user_agent),
        )
        await self._runtime.evict_sessions(sid_hashes)
        return LogoutResponse(revoked=True, revoked_count=len(sid_hashes))
