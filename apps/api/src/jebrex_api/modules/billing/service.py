"""JEBREX AI Phase 3 — Billing, Free-Credits Wallet, Vouchers RBAC & Two-Phase Settlement Service."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
import hashlib
import json
import uuid

from fastapi import HTTPException

from jebrex_api.core.config import Settings
from jebrex_api.core.redis_limiter import AuthRuntimeStore
from jebrex_api.core.security import compute_ip_hmac
from jebrex_api.modules.auth.repository import UserAuthSnapshot
from jebrex_api.modules.auth.schemas import format_credits_from_micro

from .math import compute_settlement_micro, compute_worst_case_reserve_micro
from .payment_gateways import GATEWAY_PROFILES, validate_gateway_for_market
from .repository import (
    BillingRepository,
    ReservationSnapshot,
    VoucherSnapshot,
    WalletDomainError,
)
from .schemas import (
    AdminCreateVoucherRequest,
    AdminCreateVoucherResponse,
    AdminVoucherOut,
    CreditTransactionItemOut,
    DeferredCheckoutRequest,
    LedgerPageResponse,
    PaymentStatusResponse,
    RedeemVoucherResponse,
    WalletDetailResponse,
    decode_ledger_cursor,
    encode_ledger_cursor,
)
from .vouchers import generate_voucher_code, hash_voucher_code


def compute_canonical_request_hash(payload: dict[str, object]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _has_voucher_permission(actor: UserAuthSnapshot, permission: str) -> bool:
    return actor.role == "admin" or permission in actor.permissions


def _to_admin_voucher_out(v: VoucherSnapshot) -> AdminVoucherOut:
    return AdminVoucherOut(
        id=v.id,
        code_prefix=v.code_prefix,
        description=v.description,
        credit_amount_micro=v.credit_amount_micro,
        credit_amount_display=format_credits_from_micro(v.credit_amount_micro),
        max_redemptions=v.max_redemptions,
        redeemed_count=v.redeemed_count,
        status=v.status,
        expires_at=v.expires_at,
        created_by_user_id=v.created_by_user_id,
        revoked_by_user_id=v.revoked_by_user_id,
        revoked_at=v.revoked_at,
        revoke_reason=v.revoke_reason,
        created_at=v.created_at,
    )


def _raise_http_from_domain(err: WalletDomainError) -> HTTPException:
    return HTTPException(
        status_code=err.status_code,
        detail={
            "code": err.code,
            "message": err.message,
            "details": err.details,
        },
    )


class BillingService:
    """Orchestrates Free-Credits Wallet, Two-Phase Reservations, Keyset Ledger, Vouchers & Deferred Payments."""

    def __init__(
        self,
        *,
        settings: Settings,
        repo: BillingRepository,
        runtime_store: AuthRuntimeStore,
    ) -> None:
        self._settings = settings
        self._repo = repo
        self._runtime = runtime_store

    @property
    def settings(self) -> Settings:
        return self._settings

    async def get_wallet(self, user_id: uuid.UUID) -> WalletDetailResponse:
        snap = await self._repo.get_wallet_detail(user_id)
        if snap is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "WALLET_NOT_FOUND", "message": "المحفظة غير موجودة."},
            )
        return WalletDetailResponse(
            user_id=snap.user_id,
            available_micro=snap.available_micro,
            reserved_micro=snap.reserved_micro,
            lifetime_credited_micro=snap.lifetime_credited_micro,
            lifetime_refunded_micro=snap.lifetime_refunded_micro,
            lifetime_debited_micro=snap.lifetime_debited_micro,
            available_credits_display=format_credits_from_micro(snap.available_micro),
            reserved_credits_display=format_credits_from_micro(snap.reserved_micro),
            is_frozen=snap.is_frozen,
            billing_mode=self._settings.billing_mode,
            payment_checkout_enabled=self._settings.billing_mode == "paid_enabled",
            vouchers_enabled=True,
        )

    async def list_ledger_transactions(
        self,
        *,
        user_id: uuid.UUID,
        limit: int = 20,
        cursor: str | None = None,
    ) -> LedgerPageResponse:
        bounded_limit = max(1, min(100, int(limit)))
        parsed_cursor = None
        if cursor:
            try:
                parsed_cursor = decode_ledger_cursor(cursor)
            except ValueError as exc:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "INVALID_CURSOR", "message": str(exc)},
                ) from exc

        rows = await self._repo.list_transactions_keyset(
            user_id=user_id,
            limit=bounded_limit + 1,
            cursor=parsed_cursor,
        )
        has_more = len(rows) > bounded_limit
        visible = rows[:bounded_limit]
        next_cursor = (
            encode_ledger_cursor(visible[-1].created_at, visible[-1].id) if has_more and visible else None
        )

        return LedgerPageResponse(
            items=[
                CreditTransactionItemOut(
                    id=r.id,
                    direction=r.direction,
                    tx_type=r.tx_type,
                    amount_micro=r.amount_micro,
                    amount_credits_display=format_credits_from_micro(r.amount_micro),
                    balance_after_micro=r.balance_after_micro,
                    balance_after_credits_display=format_credits_from_micro(r.balance_after_micro),
                    description=r.description,
                    reservation_id=r.reservation_id,
                    voucher_id=r.voucher_id,
                    created_at=r.created_at,
                )
                for r in visible
            ],
            next_cursor=next_cursor,
            has_more=has_more,
        )

    async def reserve_for_inference(
        self,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        ai_model_id: uuid.UUID,
        stream_id: uuid.UUID,
        idempotency_key: str,
        request_hash: str,
        prompt_tokens: int,
        max_output_tokens: int,
        input_micro_per_1k: int,
        output_micro_per_1k: int,
        min_reserve_micro: int = 1_000,
        language_weight: Decimal = Decimal("1.000"),
    ) -> ReservationSnapshot:
        worst_case_micro = compute_worst_case_reserve_micro(
            prompt_tokens=prompt_tokens,
            max_output_tokens=max_output_tokens,
            input_micro_per_1k=input_micro_per_1k,
            output_micro_per_1k=output_micro_per_1k,
            min_reserve_micro=min_reserve_micro,
            language_weight=language_weight,
        )
        try:
            return await self._repo.reserve_credits(
                user_id=user_id,
                conversation_id=conversation_id,
                ai_model_id=ai_model_id,
                stream_id=stream_id,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                prompt_tokens=prompt_tokens,
                max_output_tokens=max_output_tokens,
                reserved_micro=worst_case_micro,
                ttl_seconds=self._settings.reservation_ttl_seconds,
                max_concurrent_streams=self._settings.default_max_concurrent_streams,
            )
        except WalletDomainError as err:
            raise _raise_http_from_domain(err) from err

    async def settle_inference(
        self,
        *,
        reservation: ReservationSnapshot,
        actual_output_tokens: int,
        input_micro_per_1k: int,
        output_micro_per_1k: int,
        server_fault: bool = False,
        failure_reason: str | None = None,
        language_weight: Decimal = Decimal("1.000"),
        request_id: str = "system",
    ) -> ReservationSnapshot:
        settled_micro, refunded_micro = compute_settlement_micro(
            reserved_micro=reservation.reserved_micro,
            prompt_tokens=reservation.prompt_tokens,
            actual_output_tokens=actual_output_tokens,
            input_micro_per_1k=input_micro_per_1k,
            output_micro_per_1k=output_micro_per_1k,
            server_fault=server_fault,
            language_weight=language_weight,
        )
        try:
            return await self._repo.finalize_reservation(
                reservation_id=reservation.id,
                settled_micro=settled_micro,
                refunded_micro=refunded_micro,
                actual_output_tokens=actual_output_tokens,
                failure_reason=failure_reason,
                request_id=request_id,
            )
        except WalletDomainError as err:
            raise _raise_http_from_domain(err) from err

    async def reap_orphan_reservations(self, *, batch_size: int = 100) -> int:
        return await self._repo.reap_expired_reservations(batch_size=batch_size)

    async def redeem_voucher_code(
        self,
        *,
        actor: UserAuthSnapshot,
        raw_code: str,
        idempotency_key: str,
        client_ip: str | None,
        request_id: str,
    ) -> RedeemVoucherResponse:
        decision = await self._runtime.check_rate_limit(
            f"wallet:voucher:user:{actor.id}",
            limit=8,
            window_seconds=300,
        )
        if not decision.allowed:
            raise HTTPException(
                status_code=429,
                detail={
                    "code": "RATE_LIMIT_EXCEEDED",
                    "message": "تم تجاوز حد محاولات استرداد القسائم. يرجى المحاولة بعد قليل.",
                    "details": {"retry_after_ms": decision.retry_after_ms},
                },
            )

        clean_idemp = (idempotency_key or "").strip()
        if len(clean_idemp) < 8 or len(clean_idemp) > 128:
            raise HTTPException(
                status_code=422,
                detail={"code": "MISSING_IDEMPOTENCY_KEY", "message": "ترويسة Idempotency-Key مطلوبة وصالحة (8..128 حرفاً)."},
            )

        try:
            code_hash = hash_voucher_code(raw_code)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "VOUCHER_FORMAT_INVALID", "message": "صيغة رمز القسيمة غير صالحة."},
            ) from exc

        try:
            out = await self._repo.redeem_voucher(
                user_id=actor.id,
                code_hash=code_hash,
                idempotency_key=clean_idemp,
                request_id=request_id,
                ip_hmac=compute_ip_hmac(client_ip, self._settings.audit_ip_hmac_secret),
            )
        except WalletDomainError as err:
            raise _raise_http_from_domain(err) from err

        return RedeemVoucherResponse(
            redeemed=True,
            idempotent_replay=out.idempotent_replay,
            voucher_id=out.voucher_id,
            credited_micro=out.credited_micro,
            credited_credits_display=format_credits_from_micro(out.credited_micro),
            available_micro=out.available_micro,
            available_credits_display=format_credits_from_micro(out.available_micro),
        )

    async def admin_create_voucher(
        self,
        *,
        actor: UserAuthSnapshot,
        payload: AdminCreateVoucherRequest,
        request_id: str,
    ) -> AdminCreateVoucherResponse:
        if not _has_voucher_permission(actor, "vouchers:create"):
            raise HTTPException(
                status_code=403,
                detail={"code": "INSUFFICIENT_PERMISSIONS", "message": "صلاحية إنشاء القسائم (vouchers:create) مطلوبة."},
            )

        plaintext, code_hash, prefix_hint = generate_voucher_code(payload.prefix)
        expires_at = (
            datetime.now(UTC) + timedelta(days=payload.expires_in_days)
            if payload.expires_in_days is not None
            else None
        )
        snap = await self._repo.create_voucher(
            code_hash=code_hash,
            code_prefix=prefix_hint,
            description=payload.description.strip(),
            credit_amount_micro=payload.credit_amount_micro,
            max_redemptions=payload.max_redemptions,
            expires_at=expires_at,
            admin_user_id=actor.id,
            request_id=request_id,
        )
        return AdminCreateVoucherResponse(
            voucher=_to_admin_voucher_out(snap),
            plaintext_code_once=plaintext,
        )

    async def admin_list_vouchers(self, *, actor: UserAuthSnapshot, limit: int = 50) -> list[AdminVoucherOut]:
        if not (
            _has_voucher_permission(actor, "vouchers:inspect")
            or _has_voucher_permission(actor, "vouchers:create")
        ):
            raise HTTPException(
                status_code=403,
                detail={"code": "INSUFFICIENT_PERMISSIONS", "message": "صلاحية استعراض القسائم مطلوبة."},
            )
        rows = await self._repo.list_vouchers(limit=max(1, min(200, limit)))
        return [_to_admin_voucher_out(r) for r in rows]

    async def admin_revoke_voucher(
        self,
        *,
        actor: UserAuthSnapshot,
        voucher_id: uuid.UUID,
        reason: str,
        request_id: str,
    ) -> AdminVoucherOut:
        if not _has_voucher_permission(actor, "vouchers:revoke"):
            raise HTTPException(
                status_code=403,
                detail={"code": "INSUFFICIENT_PERMISSIONS", "message": "صلاحية إلغاء القسائم (vouchers:revoke) مطلوبة."},
            )
        try:
            snap = await self._repo.revoke_voucher(
                voucher_id=voucher_id,
                admin_user_id=actor.id,
                reason=reason,
                request_id=request_id,
            )
        except WalletDomainError as err:
            raise _raise_http_from_domain(err) from err
        return _to_admin_voucher_out(snap)

    def get_payment_status(self) -> PaymentStatusResponse:
        checkout_on = self._settings.billing_mode == "paid_enabled"
        msg = (
            "المنصة تعمل حالياً بشكل مجاني بنظام الرصيد الترحيبي وقسائم الشحن؛ ستُضاف بوابات الدفع الإلكتروني لاحقاً."
            if not checkout_on
            else f"الشحن الإلكتروني مفعّل عبر المزود ({self._settings.active_payment_provider})."
        )
        return PaymentStatusResponse(
            billing_mode=self._settings.billing_mode,
            payment_checkout_enabled=checkout_on,
            active_provider=self._settings.active_payment_provider,
            vouchers_enabled=True,
            welcome_grant_credits_display=format_credits_from_micro(self._settings.welcome_grant_micro_credits),
            message_ar=msg,
            future_ready_providers=[
                {
                    "provider_code": p.provider_code,
                    "display_name": p.display_name,
                    "supports_mada": p.supports_mada,
                    "supports_apple_pay": p.supports_apple_pay,
                    "supported_countries": sorted(p.supported_countries),
                    "supported_currencies": sorted(p.supported_currencies),
                }
                for p in GATEWAY_PROFILES.values()
            ],
        )

    async def initiate_checkout(
        self,
        *,
        actor: UserAuthSnapshot,
        payload: DeferredCheckoutRequest,
    ) -> dict[str, object]:
        if self._settings.billing_mode == "free_credits" or self._settings.active_payment_provider == "none":
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "PAYMENT_CHECKOUT_DEFERRED",
                    "message": "المنصة متاحة حالياً مجاناً بنظام الرصيد الترحيبي وقسائم الشحن؛ سيتم تفعيل الشحن الإلكتروني لاحقاً.",
                    "details": {"billing_mode": self._settings.billing_mode, "vouchers_enabled": True},
                },
            )

        try:
            profile = validate_gateway_for_market(
                self._settings.active_payment_provider,
                country_code=payload.country_code,
                currency_code=payload.currency_code,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "UNSUPPORTED_BILLING_MARKET", "message": str(exc)},
            ) from exc

        return {
            "status": "READY_FOR_PROVIDER_ADAPTER",
            "user_id": str(actor.id),
            "provider_code": profile.provider_code,
            "package_credits": payload.package_credits,
        }
