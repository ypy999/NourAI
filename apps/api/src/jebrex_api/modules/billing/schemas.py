"""Strict Pydantic v2 Contracts for Phase 3 Wallet, Ledger History, Vouchers & Deferred Payments."""
from __future__ import annotations

import base64
from datetime import datetime
from typing import Any, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field


def encode_ledger_cursor(created_at: datetime, tx_id: uuid.UUID) -> str:
    raw = f"{created_at.isoformat()}|{tx_id}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_ledger_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    padded = cursor.strip() + "=" * (-len(cursor.strip()) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        ts_str, id_str = decoded.split("|", 1)
        return datetime.fromisoformat(ts_str), uuid.UUID(id_str)
    except Exception as exc:
        raise ValueError("Invalid pagination cursor") from exc


class WalletDetailResponse(BaseModel):
    user_id: uuid.UUID
    available_micro: int
    reserved_micro: int
    lifetime_credited_micro: int
    lifetime_refunded_micro: int
    lifetime_debited_micro: int
    available_credits_display: str
    reserved_credits_display: str
    is_frozen: bool
    billing_mode: Literal["free_credits", "paid_enabled"]
    payment_checkout_enabled: bool
    vouchers_enabled: bool = True


class CreditTransactionItemOut(BaseModel):
    id: uuid.UUID
    direction: str
    tx_type: str
    amount_micro: int
    amount_credits_display: str
    balance_after_micro: int
    balance_after_credits_display: str
    description: str
    reservation_id: uuid.UUID | None = None
    voucher_id: uuid.UUID | None = None
    created_at: datetime


class LedgerPageResponse(BaseModel):
    items: list[CreditTransactionItemOut]
    next_cursor: str | None = None
    has_more: bool = False


class RedeemVoucherRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., min_length=12, max_length=40)


class RedeemVoucherResponse(BaseModel):
    redeemed: bool
    idempotent_replay: bool = False
    voucher_id: uuid.UUID
    credited_micro: int
    credited_credits_display: str
    available_micro: int
    available_credits_display: str


class AdminCreateVoucherRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prefix: str = Field(default="JBX", min_length=2, max_length=4)
    description: str = Field(..., min_length=3, max_length=255)
    credit_amount_micro: int = Field(..., gt=0, le=1_000_000_000_000)
    max_redemptions: int = Field(default=1, ge=1, le=100_000)
    expires_in_days: int | None = Field(default=90, ge=1, le=3650)


class AdminVoucherOut(BaseModel):
    id: uuid.UUID
    code_prefix: str
    description: str
    credit_amount_micro: int
    credit_amount_display: str
    max_redemptions: int
    redeemed_count: int
    status: str
    expires_at: datetime | None
    created_by_user_id: uuid.UUID
    revoked_by_user_id: uuid.UUID | None = None
    revoked_at: datetime | None = None
    revoke_reason: str | None = None
    created_at: datetime


class AdminCreateVoucherResponse(BaseModel):
    voucher: AdminVoucherOut
    plaintext_code_once: str


class AdminRevokeVoucherRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(..., min_length=4, max_length=255)


class DeferredCheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package_credits: int = Field(..., ge=10, le=100_000)
    country_code: str = Field(default="SA", min_length=2, max_length=2)
    currency_code: str = Field(default="SAR", min_length=3, max_length=3)


class PaymentStatusResponse(BaseModel):
    billing_mode: Literal["free_credits", "paid_enabled"]
    payment_checkout_enabled: bool
    active_provider: str
    vouchers_enabled: bool
    welcome_grant_credits_display: str
    message_ar: str
    future_ready_providers: list[dict[str, Any]]
