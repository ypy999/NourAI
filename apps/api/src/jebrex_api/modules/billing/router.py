"""FastAPI Routers for Phase 3 Free-Credits Wallet, Keyset Ledger, Voucher Redemption & Admin RBAC."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Query, Request

from jebrex_api.modules.auth.repository import ActiveSessionResolution
from jebrex_api.modules.auth.router import (
    require_authenticated_session,
    require_csrf_protected_session,
)

from .schemas import (
    AdminCreateVoucherRequest,
    AdminCreateVoucherResponse,
    AdminRevokeVoucherRequest,
    AdminVoucherOut,
    DeferredCheckoutRequest,
    LedgerPageResponse,
    PaymentStatusResponse,
    RedeemVoucherRequest,
    RedeemVoucherResponse,
    WalletDetailResponse,
)
from .service import BillingService


wallet_router = APIRouter(prefix="/api/v1/wallet", tags=["wallet"])
admin_vouchers_router = APIRouter(prefix="/api/v1/admin/vouchers", tags=["admin-vouchers"])


def get_billing_service(request: Request) -> BillingService:
    return request.app.state.billing_service


@wallet_router.get("", response_model=WalletDetailResponse)
async def get_wallet_endpoint(
    resolved: ActiveSessionResolution = Depends(require_authenticated_session),
    svc: BillingService = Depends(get_billing_service),
) -> WalletDetailResponse:
    return await svc.get_wallet(resolved.user.id)


@wallet_router.get("/transactions", response_model=LedgerPageResponse)
async def list_wallet_transactions_endpoint(
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=256),
    resolved: ActiveSessionResolution = Depends(require_authenticated_session),
    svc: BillingService = Depends(get_billing_service),
) -> LedgerPageResponse:
    return await svc.list_ledger_transactions(
        user_id=resolved.user.id,
        limit=limit,
        cursor=cursor,
    )


@wallet_router.get("/payment-status", response_model=PaymentStatusResponse)
async def get_payment_status_endpoint(
    svc: BillingService = Depends(get_billing_service),
) -> PaymentStatusResponse:
    return svc.get_payment_status()


@wallet_router.post("/redeem-voucher", response_model=RedeemVoucherResponse)
async def redeem_voucher_endpoint(
    payload: RedeemVoucherRequest,
    request: Request,
    idempotency_key: str = Header(default="", alias="Idempotency-Key"),
    resolved: ActiveSessionResolution = Depends(require_csrf_protected_session),
    svc: BillingService = Depends(get_billing_service),
) -> RedeemVoucherResponse:
    client_ip = request.client.host if request.client else None
    return await svc.redeem_voucher_code(
        actor=resolved.user,
        raw_code=payload.code,
        idempotency_key=idempotency_key,
        client_ip=client_ip,
        request_id=getattr(request.state, "request_id", "unknown"),
    )


@wallet_router.post("/checkout")
async def deferred_checkout_endpoint(
    payload: DeferredCheckoutRequest,
    resolved: ActiveSessionResolution = Depends(require_csrf_protected_session),
    svc: BillingService = Depends(get_billing_service),
) -> dict[str, object]:
    return await svc.initiate_checkout(actor=resolved.user, payload=payload)


@admin_vouchers_router.post("", status_code=201, response_model=AdminCreateVoucherResponse)
async def admin_create_voucher_endpoint(
    payload: AdminCreateVoucherRequest,
    request: Request,
    resolved: ActiveSessionResolution = Depends(require_csrf_protected_session),
    svc: BillingService = Depends(get_billing_service),
) -> AdminCreateVoucherResponse:
    return await svc.admin_create_voucher(
        actor=resolved.user,
        payload=payload,
        request_id=getattr(request.state, "request_id", "unknown"),
    )


@admin_vouchers_router.get("", response_model=list[AdminVoucherOut])
async def admin_list_vouchers_endpoint(
    limit: int = Query(default=50, ge=1, le=200),
    resolved: ActiveSessionResolution = Depends(require_authenticated_session),
    svc: BillingService = Depends(get_billing_service),
) -> list[AdminVoucherOut]:
    return await svc.admin_list_vouchers(actor=resolved.user, limit=limit)


@admin_vouchers_router.post("/{voucher_id}/revoke", response_model=AdminVoucherOut)
async def admin_revoke_voucher_endpoint(
    voucher_id: uuid.UUID,
    payload: AdminRevokeVoucherRequest,
    request: Request,
    resolved: ActiveSessionResolution = Depends(require_csrf_protected_session),
    svc: BillingService = Depends(get_billing_service),
) -> AdminVoucherOut:
    return await svc.admin_revoke_voucher(
        actor=resolved.user,
        voucher_id=voucher_id,
        reason=payload.reason,
        request_id=getattr(request.state, "request_id", "unknown"),
    )
